"""The session: a body, the capabilities it holds and a WICA agent, on one loop (specs/session.md,
specs/activation.md).

This is what an app builds on, whatever its UI: WICA Interaction's own app (system.py) is one
consumer, another app composes the same pieces in code. It is Gradio-free.

A ``Session`` owns the event loop (WICA exposes no accessor for a loop it creates, so the session
creates one and hands it to ``Wica.init``) and runs it in a daemon thread from construction. Then:

- ``enter(embodiment)`` enters the body on the loop;
- ``init_agent(config, persona=…)`` builds WICA's agent, or ``init_external_agent(definition, …)``
  an external one over a ``Wica`` with no agent of its own (specs/external-agent.md);
- ``add(capability)`` holds one capability and activates it at once: its entries, Commands, guards,
  prompt section, output and effects; ``add(capability, activated=False)`` holds it ready, nothing
  registered. One that fails to be activated costs only itself, everything it had registered undone;
- ``activate(name)`` and ``deactivate(name)`` turn a held capability on and off while the session
  runs, a refusal being a sentence; ``remove(name)`` forgets one;
- ``start()`` starts the agent then the activated producers; ``close()`` tears everything down;
- ``find(kind)`` returns the first capability held of a class, for a UI that did not build it.

Every change runs on the loop, one at a time: ``aadd``, ``aactivate``, ``adeactivate`` and
``aremove`` for a caller on the loop (a Command), the plain calls for any other thread.

Each step that can fail on a missing key, extra or device leaves one line in ``missing`` and the
session goes on without that part.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from wica import Wica
from wica.config import ConfigError, MissingSecretError, WicaConfig

from wica_interaction.capability import BuildContext
from wica_interaction.embodiment import Embodiment
from wica_interaction.external_agent import ExternalAgentContext

if TYPE_CHECKING:
    from wica_interaction.capability import Capability, Deliver
    from wica_interaction.config import AgentDefinition, WicaInteractionConfig
    from wica_interaction.embodiment import Voice
    from wica_interaction.external_agent import AgentSetup, ExternalAgent
    from wica_interaction.latency import EffectStart, LatencyCollector

logger = logging.getLogger(__name__)

C = TypeVar("C", bound="Capability")

# Per-step bound on each teardown coroutine, so a hung provider connection or media session cannot
# wedge the close.
_SHUTDOWN_TIMEOUT_S = 5.0

# The World key prefix WICA tracks each running Command under (`agent:command:<call_id>`).
_COMMAND_KEY = "agent:command:"

# Who asked for a change: the agent's Commands, the page, or the app's own code.
By = Literal["agent", "person", "app"]


@dataclass(frozen=True)
class Added:
    """One activated capability: the record, and the ``deliver`` its producer writes through
    (``None`` without an agent: nothing to deliver to)."""

    capability: Capability
    deliver: Deliver | None


@dataclass(frozen=True)
class Held:
    """One capability the session holds (specs/activation.md, "The session"): its name in the
    session (its section's name), whether it is on the agent, and whether it may ever leave it."""

    name: str
    capability: Capability
    activated: bool
    pinned: bool


@dataclass(frozen=True)
class Outcome:
    """What an activation or a deactivation did: ``done`` when the capability is now in the state
    asked for, and one sentence saying what happened or why not."""

    done: bool
    message: str


@dataclass(frozen=True)
class Change:
    """One activation or deactivation, as ``on_change`` subscribers are told of it."""

    name: str
    activated: bool
    by: By


@dataclass
class _Slot:
    """What the session keeps of one held capability."""

    name: str
    capability: Capability
    pinned: bool
    activated: bool = False
    deliver: Deliver | None = None
    keys: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    guards: list[str] = field(default_factory=list)
    section: bool = False
    producing: bool = False

    def held(self) -> Held:
        return Held(self.name, self.capability, self.activated, self.pinned)


class _Refused(Exception):
    """An activation refused: *line* for ``missing`` when the refusal came through ``add``,
    *sentence* for whoever asked at runtime."""

    def __init__(self, line: str, sentence: str | None = None) -> None:
        super().__init__(line)
        self.line = line
        self.sentence = sentence if sentence is not None else line


def kind_of(capability: Capability) -> str:
    """What "one capability of a kind at a time" compares: its class's ``type_name``, else its own
    name (the robot's ``speech`` and a ``speech`` definition are one kind)."""
    return type(capability).type_name or capability.name


class Session:
    """A body, its capabilities and a WICA agent on one owned loop (specs/session.md, "The
    session"). Build it, ``enter`` a body, ``init_agent``, ``add`` capabilities, ``start``, then
    ``close``; ``activate`` and ``deactivate`` while it runs (specs/activation.md)."""

    def __init__(self, *, latency: LatencyCollector | None = None) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self.loop.run_forever, name="wica-interaction-loop", daemon=True
        )
        self._thread.start()
        self.embodiment: Embodiment | None = None
        self.wica: Wica | None = None
        # The external agent, when the config names one (specs/external-agent.md); `wica` then holds the
        # World and the agent Events, with no agent of its own.
        self.external_agent: ExternalAgent | None = None
        # The capability types the external agent does the job of: held, for `requires`.
        self._stands_for: tuple[str, ...] = ()
        self.latency = latency
        self.missing: list[str] = []
        # What could not be built, by name, with why: it cannot be activated in this run.
        self.unavailable: dict[str, str] = {}
        self._slots: list[_Slot] = []
        # The output Command, the name of the capability it came from, and whether it is that
        # capability's fallback rather than its voice.
        self._output: Voice | None = None
        self._output_holder: str | None = None
        self._output_is_fallback = False
        self._labels: dict[str, Callable[[Any], str]] = {}
        self._effects: dict[str, EffectStart] = {}
        self._listeners: list[Callable[[Change], None]] = []
        self._lock: asyncio.Lock | None = None
        self._started = False
        self._closed = False

    # --- Building --------------------------------------------------------------------------------

    @classmethod
    def from_config(
        cls,
        config: WicaInteractionConfig,
        *,
        embodiment: Embodiment | None = None,
        latency: LatencyCollector | None = None,
    ) -> Session:
        """What *config* describes, built (specs/session.md, "A session from a config";
        specs/activation.md, "A session from a config"): the body entered, its whole catalogue and
        every definition that can run built, the agent with the config's persona; what ``activated``
        names activated, the rest held ready. Entered and wired, **not started**; nothing is added
        that the config does not name (a page's capability, an app's own: the caller adds them
        before ``start()``).

        *embodiment* is the body to enter, for a caller that changed it first (its devices added
        or removed); by default the one the config describes, constructed through its class.
        Each failure is one line in ``missing``, the rest up."""
        session = cls(latency=latency)
        session.unavailable.update(config.unavailable)
        definitions = (*config.capabilities, *config.ready)
        # What a definition needs on this thread before the body and any worker thread: the hand
        # models' imports for `hand_signs` (specs/capability.md, "Capabilities a config can
        # define").
        for definition in definitions:
            definition.type.prepare(definition.settings)

        body = embodiment if embodiment is not None else config.embodiment()
        # What a definition gives the body before it connects (a face detector handed to the
        # robot's bridge); one that raises is not built (specs/capability.md, "Capabilities a
        # config can define").
        failed = session._before_enter(config, body)
        session.enter(body)
        activated, ready = session._build(config, skip=failed)

        # The agent: its persona, read here; then each capability added, which wires it. An external
        # agent's own capabilities come first, pinned (specs/external-agent.md, "The session").
        try:
            persona = _read_persona(config.persona_file)
        except ConfigError as exc:
            session.missing.append(f"Agent: {exc}")
        else:
            if config.agent is not None:
                session.init_external_agent(
                    config.agent, persona=persona, base_dir=config.base_dir
                )
            else:
                session.init_agent(config.wica, persona=persona)
        if session.external_agent is not None:
            for capability in session.external_agent.capabilities():
                session.add(capability, section=f"agent.{capability.name}", pinned=True)
        for section, capability in activated:
            if not session.add(capability, section=section):
                session.unavailable.setdefault(section, session.missing[-1])
        for section, capability in ready:
            session.add(capability, section=section, activated=False)
        return session

    def _before_enter(
        self, config: WicaInteractionConfig, body: Embodiment
    ) -> set[str]:
        """Each definition's ``before_enter``, activated or ready, given *body* on the loop, in
        order. One that raises is its ``missing`` line; returns their names."""
        failed: set[str] = set()
        for definition in (*config.capabilities, *config.ready):
            try:
                asyncio.run_coroutine_threadsafe(
                    definition.type.before_enter(definition.settings, body), self.loop
                ).result()
            except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                self.missing.append(f"{definition.name}: {exc}")
                self.unavailable[definition.name] = str(exc)
                failed.add(definition.name)
        return failed

    def _build(
        self, config: WicaInteractionConfig, *, skip: set[str] | None = None
    ) -> tuple[list[tuple[str, Capability]], list[tuple[str, Capability]]]:
        """The capabilities of *config*, built, each with its name in the session: the activated
        ones in order (the body's, then the definitions'), and the ready ones (the rest of the
        body's catalogue, then the other definitions). The body's are taken from what it holds,
        named after the body, since a definition may share a capability's name; each definition is
        built through its class's ``from_definition``. Without a body, none: they are built over
        it."""
        body = self.embodiment
        if body is None:
            return [], []
        prefix = config.body.name
        held = {c.name: c for c in body.capabilities()}
        for name, why in body.unavailable.items():
            self.unavailable[f"{prefix}.{name}"] = why
        # A body capability the body did not provide degraded inside it: its line is in `missing`.
        on = [
            (f"{prefix}.{name}", held[name])
            for name in config.body.capabilities
            if name in held
        ]
        off = [
            (f"{prefix}.{name}", capability)
            for name, capability in held.items()
            if name not in config.body.capabilities
        ]
        context = BuildContext(
            embodiment=body,
            loop=self.loop,
            latency=self.latency,
            base_dir=config.base_dir,
            session=self,
        )
        for definitions, into in ((config.capabilities, on), (config.ready, off)):
            for definition in definitions:
                name = definition.name
                if skip and name in skip:
                    continue
                try:
                    capability = definition.type.from_definition(
                        name, definition.settings, context
                    )
                    # One written for the body is the body's: it holds it with its own, and its
                    # section is named after it (specs/capability.md, "Capabilities bound to a
                    # body").
                    if definition.type.embodiment is not None:
                        body.add_capability(capability)
                        name = f"{prefix}.{name}"
                except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                    self.missing.append(f"{name}: {exc}")
                    self.unavailable[name] = str(exc)
                    continue
                into.append((name, capability))
        return on, off

    def enter(self, embodiment: Embodiment) -> bool:
        """Enter *embodiment* on the loop. Any exception is one ``<display_name>: …`` line and no
        body; after a successful enter, the body's own ``missing`` lines are appended."""
        try:
            asyncio.run_coroutine_threadsafe(embodiment.enter(), self.loop).result()
        except Exception as exc:  # noqa: BLE001 - any enter failure degrades, it never crashes
            self.missing.append(f"{embodiment.display_name}: {exc}")
            return False
        self.embodiment = embodiment
        self.missing.extend(embodiment.missing)
        return True

    def init_agent(self, config: WicaConfig, *, persona: str = "") -> bool:
        """Build the WICA agent on the session's loop, its persona set to *persona*, and attach the
        latency collector. A key unset, any other WICA config error and a provider whose extra is
        not installed are each one ``Agent: …`` line; returns whether the agent was built."""
        try:
            wica = Wica.init(config, loop=self.loop)
            wica.set_persona_prompt(persona)
        except MissingSecretError as exc:
            self.missing.append(
                f"Agent: environment variable {exc.variable!r} is not set"
            )
            return False
        except (ConfigError, ImportError) as exc:
            # ConfigError after its subclass MissingSecretError; ImportError: the provider's extra.
            self.missing.append(f"Agent: {exc}")
            return False
        self.wica = wica
        if self.latency is not None:
            self.latency.attach(wica)
        return True

    def init_external_agent(
        self, definition: AgentDefinition, *, persona: str = "", base_dir: str = ""
    ) -> bool:
        """Build the external agent *definition* names (specs/external-agent.md, "The session"): a ``Wica``
        with no agent of its own on the session's loop (the World, the agent Events), then the
        agent over it through its class's ``from_definition``, its persona set, the latency
        collector attached to the ``Wica``. Any failure is one ``Agent: …`` line and no agent;
        returns whether the agent was built."""
        try:
            wica = Wica.init(WicaConfig(), loop=self.loop)
        except (ConfigError, ImportError) as exc:
            self.missing.append(f"Agent: {exc}")
            return False
        context = ExternalAgentContext(
            wica=wica,
            embodiment=self.embodiment
            if self.embodiment is not None
            else Embodiment("no body"),
            loop=self.loop,
            latency=self.latency,
            base_dir=base_dir,
        )
        try:
            agent = definition.type.from_definition(definition.settings, context)
            if persona:
                agent.set_persona_prompt(persona)
        except Exception as exc:  # noqa: BLE001 - an agent that cannot be built degrades
            wica.close()
            self.missing.append(f"Agent: {exc}")
            return False
        self.wica = wica
        self.external_agent = agent
        self._stands_for = definition.type.stands_for(definition.settings)
        if self.latency is not None:
            self.latency.attach(wica)
        return True

    def _setup(self) -> AgentSetup:
        """What a capability is wired into: the external agent, else WICA's."""
        if self.external_agent is not None:
            return self.external_agent
        assert self.wica is not None
        return self.wica

    @property
    def output_command_name(self) -> str | None:
        """The name of the output Command the agent was given, ``None`` without one."""
        if self.external_agent is not None:
            return self.external_agent.output_command_name
        if self.wica is not None and self.wica.agent is not None:
            return self.wica.agent.output_command_name
        return None

    # --- Changes, from any thread but the loop's ------------------------------------------------

    def add(
        self,
        capability: Capability,
        *,
        section: str | None = None,
        activated: bool = True,
        pinned: bool | None = None,
    ) -> bool:
        """Hold *capability*, named *section* (else after itself), and activate it unless
        *activated* is false (specs/activation.md, "The session"). *pinned* overrides the
        capability's own. Returns whether it is held; a refusal is one line in ``missing``, and
        whatever it had registered is undone."""
        return self._run(
            self.aadd(capability, section=section, activated=activated, pinned=pinned),
            "aadd",
            default=False,
        )

    def activate(self, name: str, *, by: By = "app") -> Outcome:
        """Put the held capability *name* on the agent; a refusal is a sentence."""
        return self._run(
            self.aactivate(name, by=by),
            "aactivate",
            default=Outcome(False, "the session is closed"),
        )

    def deactivate(self, name: str, *, by: By = "app", force: bool = False) -> Outcome:
        """Take the activated capability *name* off the agent; a refusal is a sentence. *force*
        passes the capability's own refusal, and only that."""
        return self._run(
            self.adeactivate(name, by=by, force=force),
            "adeactivate",
            default=Outcome(False, "the session is closed"),
        )

    def remove(self, name: str) -> bool:
        """Deactivate *name*, forced, pinned or not, and forget it; whether it was held."""
        return self._run(self.aremove(name), "aremove", default=False)

    def _run(
        self, coro: Coroutine[Any, Any, Any], awaitable: str, *, default: Any
    ) -> Any:
        """Run *coro* on the loop and wait for it. On the loop's own thread waiting would block the
        loop, so it raises, naming the coroutine to await instead."""
        if threading.current_thread() is self._thread:
            coro.close()
            raise RuntimeError(
                f"called on the session's loop: await session.{awaitable}(…) instead"
            )
        if self._closed:
            coro.close()
            return default
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    # --- Changes, on the loop --------------------------------------------------------------------

    def _locked(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def aadd(
        self,
        capability: Capability,
        *,
        section: str | None = None,
        activated: bool = True,
        pinned: bool | None = None,
    ) -> bool:
        """``add``, on the loop."""
        name = section or capability.name
        async with self._locked():
            if self._slot(name) is not None:
                self.missing.append(
                    f"{capability.name}: a capability named {name!r} is already held"
                )
                return False
            slot = _Slot(
                name,
                capability,
                pinned=capability.pinned if pinned is None else pinned,
            )
            if activated:
                try:
                    await self._activate(slot)
                except _Refused as refused:
                    self.missing.append(refused.line)
                    return False
            self._slots.append(slot)
            for entry in capability.entries:
                if entry.display_fn is not None:
                    self._labels[entry.key] = entry.display_fn
        return True

    async def aactivate(self, name: str, *, by: By = "app") -> Outcome:
        """``activate``, on the loop."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                why = self.unavailable.get(name)
                if why is not None:
                    return Outcome(False, f"{name} is not available: {why}")
                return Outcome(False, f"there is no capability named {name}")
            if slot.activated:
                return Outcome(True, f"{name} is already on")
            try:
                await self._activate(slot)
            except _Refused as refused:
                return Outcome(False, refused.sentence)
        self._changed(Change(name, True, by))
        return Outcome(True, f"{name} is on")

    async def adeactivate(
        self, name: str, *, by: By = "app", force: bool = False
    ) -> Outcome:
        """``deactivate``, on the loop."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                return Outcome(False, f"there is no capability named {name}")
            if not slot.activated:
                return Outcome(True, f"{name} is already off")
            if slot.pinned:
                return Outcome(False, f"{name} cannot be turned off")
            own = slot.capability.name
            for other in self._slots:
                if (
                    other.activated
                    and other is not slot
                    and own in other.capability.requires
                ):
                    return Outcome(
                        False, f"{other.name} needs {own}; turn {other.name} off first"
                    )
            if not force:
                refusal = slot.capability.refuses_deactivation()
                if refusal:
                    return Outcome(False, refusal)
            await self._deactivate(slot)
        self._changed(Change(name, False, by))
        return Outcome(True, f"{name} is off")

    async def aremove(self, name: str) -> bool:
        """``remove``, on the loop."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                return False
            was_on = slot.activated
            if was_on:
                await self._deactivate(slot)
            self._slots.remove(slot)
        if was_on:
            self._changed(Change(name, False, "app"))
        return True

    def update_instructions(self, name: str, text: str) -> None:
        """Replace the held capability *name*'s instructions with *text*, and its section in place
        when it is activated: how a capability rewrites what it teaches (``self_setup``'s catalog).
        On the loop. ``KeyError`` for a name not held."""
        slot = self._slot(name)
        if slot is None:
            raise KeyError(name)
        slot.capability.instructions = text
        if not slot.activated or self.wica is None:
            return
        setup = self._setup()
        if slot.section and text.strip():
            setup.update_prompt_section(name, text)
        elif slot.section:
            setup.remove_prompt_section(name)
            slot.section = False
        elif text.strip():
            setup.add_prompt_section(name, text)
            slot.section = True

    def on_change(self, callback: Callable[[Change], None]) -> Callable[[], None]:
        """Call *callback* on the loop after each activation and deactivation; returns the call
        that unsubscribes."""
        self._listeners.append(callback)

        def unsubscribe() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return unsubscribe

    def _changed(self, change: Change) -> None:
        for callback in list(self._listeners):
            try:
                callback(change)
            except Exception:
                logger.exception("a capability-change listener failed")

    # --- Activation and deactivation, under the lock ---------------------------------------------

    def _active_names(self) -> set[str]:
        """What `requires` is checked against: the activated capabilities' own names, and the
        types the external agent does the job of (specs/external-agent.md, "The config")."""
        return {s.capability.name for s in self._slots if s.activated} | set(
            self._stands_for
        )

    async def _activate(self, slot: _Slot) -> None:
        """Put *slot* on the agent (specs/session.md, "The session", steps 1 to 9). Raises
        ``_Refused``, everything registered undone."""
        capability = slot.capability
        name = slot.name
        # A banner line names the capability by its own name; a sentence by its name in the session.
        own = capability.name
        absent = [r for r in capability.requires if r not in self._active_names()]
        if absent:
            needed = ", ".join(absent)
            raise _Refused(
                f"{own}: needs {needed}",
                f"{name} needs {needed}; turn {needed} on first",
            )
        kind = kind_of(capability)
        # What the agent brings is pinned, and is the agent's own way of doing that job.
        if kind in self._stands_for and not slot.pinned:
            raise _Refused(
                f"{own}: the agent does the job of {kind} itself",
                f"the agent does the job of {kind} itself; {name} cannot be turned on with it",
            )
        same = next(
            (
                s
                for s in self._slots
                if s.activated and s is not slot and kind_of(s.capability) == kind
            ),
            None,
        )
        if same is not None:
            raise _Refused(
                f"{own}: {same.name} is a {kind} too and is activated",
                f"{same.name} is on and is a {kind} too; turn it off first",
            )
        # Its output is the voice only when none is yet (a fallback gives way); a second one is
        # left unused.
        voice: Voice | None = None
        if capability.output is not None:
            if self._output_holder is not None and not self._output_is_fallback:
                self.missing.append(
                    f"{own}: a second output; {self._output_holder!r} is the voice, "
                    f"{own!r}'s output is not used"
                )
            else:
                voice = capability.output

        wica = self.wica
        if wica is None:
            slot.activated = True
            if voice is not None:
                self._set_output(voice, name, fallback=False, setup=None)
            elif capability.fallback is not None and self._output_holder is None:
                self._set_output(
                    capability.fallback.output, name, fallback=True, setup=None
                )
            return

        world = wica.world
        setup = self._setup()
        slot.keys, slot.commands, slot.guards, slot.section = [], [], [], False
        try:
            for entry in capability.entries:
                world.register(
                    entry.key,
                    entry.type,
                    serialize_fn=entry.serialize_fn,
                    include_in_prompt=entry.include_in_prompt,
                    triggers_llm_call=entry.triggers_llm_call,
                    trigger_condition_fn=entry.trigger_condition_fn,
                    ttl=entry.ttl,
                )
                slot.keys.append(entry.key)
            for command in capability.commands:
                setup.register_command(command)
                slot.commands.append(_command_name(command))
            for index, guard in enumerate(capability.guards):
                guard_name = f"{name}:{index}"
                setup.add_response_guard(guard, name=guard_name)
                slot.guards.append(guard_name)
            # Its instructions are a prompt section of its own, added only once the rest is in: a
            # capability refused teaches the model nothing.
            if capability.instructions.strip():
                setup.add_prompt_section(name, capability.instructions)
                slot.section = True
            if voice is not None:
                if self._output_is_fallback:
                    # A voice takes the place of the fallback, its section with it.
                    self._clear_output(setup)
                self._set_output(voice, name, fallback=False, setup=setup)
            elif capability.fallback is not None and self._output_holder is None:
                self._set_output(
                    capability.fallback.output,
                    name,
                    fallback=True,
                    setup=setup,
                    instructions=capability.fallback.instructions,
                )
        except ValueError as exc:
            self._unwire(slot, setup, world)
            if self._output_holder == name:
                self._clear_output(setup)
            if self._output_holder is None:
                self._fall_back(setup)
            raise _Refused(f"{own}: {exc}", f"{name}: {exc}") from exc

        slot.activated = True
        slot.deliver = self._deliver(wica, name, frozenset(slot.keys))
        self._effects.update(capability.effects)
        self._push_effects()
        if self._started:
            # Activated on a running session: its producer starts now, as `start()` would have.
            await self._start_producer(slot)

    async def _deactivate(self, slot: _Slot) -> None:
        """Take *slot* off the agent (specs/activation.md, "Deactivating"): its producer stopped,
        its running Commands cancelled, its section, guards, Commands and entries removed, the
        output handed to a fallback when it carried it, its effects dropped."""
        capability = slot.capability
        if slot.producing and capability.producer is not None:
            try:
                await asyncio.wait_for(capability.producer.stop(), _SHUTDOWN_TIMEOUT_S)
            except Exception:
                logger.exception("capability %r failed to stop", slot.name)
        slot.producing = False
        slot.activated = False
        slot.deliver = None
        wica = self.wica
        if wica is None:
            if self._output_holder == slot.name:
                self._clear_output(None)
                self._fall_back(None)
            return
        setup = self._setup()
        names = set(slot.commands)
        if self._output_holder == slot.name and (output := self.output_command_name):
            names.add(output)
        self._cancel_running(wica, names)
        self._unwire(slot, setup, wica.world)
        if self._output_holder == slot.name:
            self._clear_output(setup)
            self._fall_back(setup)
        for key in capability.effects:
            self._effects.pop(key, None)
        self._push_effects()

    def _unwire(self, slot: _Slot, setup: AgentSetup, world: Any) -> None:
        """Remove what *slot* registered, the section first; each removal isolated."""
        steps: list[tuple[str, Callable[[], None]]] = []
        if slot.section:
            steps.append(("section", lambda: setup.remove_prompt_section(slot.name)))
        steps += [
            (g, (lambda g=g: setup.remove_response_guard(g))) for g in slot.guards
        ]
        steps += [(c, (lambda c=c: setup.unregister_command(c))) for c in slot.commands]
        steps += [(k, (lambda k=k: world.unregister(k))) for k in slot.keys]
        for what, step in steps:
            try:
                step()
            except Exception:
                logger.exception("removing %r of %r failed", what, slot.name)
        slot.keys, slot.commands, slot.guards, slot.section = [], [], [], False

    def _cancel_running(self, wica: Wica, names: set[str]) -> None:
        """Cancel each running execution of a Command in *names*, read from the World."""
        if not names:
            return
        world = wica.world
        for key in world.keys():  # noqa: SIM118 - the World's own method, not a dict's
            if not key.startswith(_COMMAND_KEY):
                continue
            execution = world.get(key)
            if getattr(execution, "name", None) not in names:
                continue
            if getattr(execution, "state", None) != "running":
                continue
            call_id = key.removeprefix(_COMMAND_KEY)
            try:
                if self.external_agent is not None:
                    self.external_agent.cancel_command(call_id)
                elif wica.agent is not None:
                    wica.agent.cancel_command(call_id)
            except Exception:
                logger.exception("cancelling %r failed", call_id)

    def _set_output(
        self,
        voice: Voice,
        holder: str,
        *,
        fallback: bool,
        setup: AgentSetup | None,
        instructions: str = "",
    ) -> None:
        """Make *voice* the output Command, *holder*'s; a fallback adds its *instructions* as a
        section of their own. Raises ``ValueError`` when the agent refuses either."""
        if setup is not None:
            setup.set_output_command(voice)
            if fallback and instructions.strip():
                try:
                    setup.add_prompt_section(f"{holder}.fallback", instructions)
                except ValueError:
                    setup.set_output_command(None)
                    raise
        self._output, self._output_holder = voice, holder
        self._output_is_fallback = fallback

    def _clear_output(self, setup: AgentSetup | None) -> None:
        """Clear the output Command, and a fallback's section with it."""
        holder, was_fallback = self._output_holder, self._output_is_fallback
        self._output, self._output_holder, self._output_is_fallback = None, None, False
        if setup is None or holder is None:
            return
        try:
            setup.set_output_command(None)
        except ValueError:
            logger.exception("clearing the output Command failed")
        slot = self._slot(holder)
        if (
            was_fallback
            and slot is not None
            and slot.capability.fallback is not None
            and slot.capability.fallback.instructions.strip()
        ):
            try:
                setup.remove_prompt_section(f"{holder}.fallback")
            except ValueError:
                logger.exception("removing the fallback's section failed")

    def _fall_back(self, setup: AgentSetup | None) -> None:
        """With no output Command, the first activated capability's fallback, when there is one."""
        for slot in self._slots:
            fallback = slot.capability.fallback
            if slot.activated and fallback is not None:
                try:
                    self._set_output(
                        fallback.output,
                        slot.name,
                        fallback=True,
                        setup=setup,
                        instructions=fallback.instructions,
                    )
                except ValueError as exc:
                    self.missing.append(f"{slot.name}: {exc}")
                return

    def _push_effects(self) -> None:
        if self.latency is not None:
            self.latency.set_effects(
                self._effects, output_command=self.output_command_name
            )

    @staticmethod
    def _deliver(wica: Wica, name: str, keys: frozenset[str]) -> Deliver:
        """``deliver(key, value)``: ``world.update`` for the capability's own *keys* only (another
        is logged and dropped), and only while the agent runs (``world.update`` raises while it is
        stopped; a perception before start or after teardown is dropped)."""

        def deliver(key: str, value: Any) -> None:
            if key not in keys:
                logger.warning(
                    "capability %r delivered %r, which it did not declare; dropped",
                    name,
                    key,
                )
                return
            if wica.is_running:
                wica.world.update(key, value)

        return deliver

    # --- What the session holds ------------------------------------------------------------------

    def _slot(self, name: str) -> _Slot | None:
        return next((s for s in self._slots if s.name == name), None)

    def holds(self, name: str) -> bool:
        """Whether a capability of *name* (its own name) is activated, or is one the external agent
        does the job of (specs/external-agent.md, "The config")."""
        return name in self._active_names()

    @property
    def held(self) -> tuple[Held, ...]:
        """Every capability held, activated or ready, in the order added."""
        return tuple(s.held() for s in self._slots)

    @property
    def capabilities(self) -> tuple[Added, ...]:
        """The activated capabilities, in the order added."""
        return tuple(Added(s.capability, s.deliver) for s in self._slots if s.activated)

    @property
    def output(self) -> Voice | None:
        """The output Command: the activated voice, else a fallback."""
        return self._output

    @property
    def output_holder(self) -> str | None:
        """The name of the capability whose output is the voice, ``None`` without one."""
        return self._output_holder

    @property
    def entry_labels(self) -> Mapping[str, Callable[[Any], str]]:
        """How a transcript labels the capabilities' entries: key → the entry's ``display_fn``."""
        return dict(self._labels)

    def find(self, kind: type[C]) -> C | None:
        """The first capability held, activated or ready, that is a *kind* (``HearingCapability``),
        else ``None``: how a UI that did not build it reaches its parts."""
        return next(
            (s.capability for s in self._slots if isinstance(s.capability, kind)), None
        )

    # --- Running ---------------------------------------------------------------------------------

    def start(self) -> None:
        """Start the agent, then each activated capability's producer with its ``deliver``, in the
        order added, on the loop. Without an agent nothing starts, there being nothing to consume
        what the producers deliver. A producer that raises is logged and stays silent; the next
        still starts."""
        if self.wica is None or self._closed:
            return
        self.wica.start()
        agent = self.external_agent
        if agent is not None:
            try:
                asyncio.run_coroutine_threadsafe(agent.start(), self.loop).result()
            except Exception as exc:  # noqa: BLE001 - the session runs on, without an agent
                self.missing.append(f"Agent: {exc}")
                self.wica.stop()
                return
            notice = agent.notice()
            if notice:
                self.missing.append(f"Agent: {notice}")
        asyncio.run_coroutine_threadsafe(self._start_producers(), self.loop).result()

    async def _start_producers(self) -> None:
        async with self._locked():
            self._started = True
            for slot in self._slots:
                if slot.activated:
                    await self._start_producer(slot)

    async def _start_producer(self, slot: _Slot) -> None:
        """Start *slot*'s producer with its ``deliver``; one that raises is logged and stays
        silent."""
        producer = slot.capability.producer
        if producer is None or slot.deliver is None:
            return
        try:
            await producer.start(slot.deliver)
        except Exception:
            logger.exception("capability %r failed to start", slot.name)
        # Stopped at a deactivation or at close all the same: a half-started one releases there.
        slot.producing = True

    def close(self) -> None:
        """Tear down in dependency order: the agent, each running producer in reverse order, the
        body, then the loop. The producers stop before the body exits, since what they read is the
        body's. Each step is isolated and bounded: one that raises or hangs is logged and the rest
        still run. A second call does nothing. Never call it from the loop's own thread."""
        if self._closed:
            return
        self._closed = True
        if self.external_agent is not None and self._started:
            self._run_bounded(self.external_agent.stop(), step="agent.stop")
        if self.wica is not None:
            try:
                self.wica.close()
            except Exception:  # one teardown step must not abort the rest
                logger.exception("teardown step 'wica.close' failed")
        for slot in reversed(self._slots):
            producer = slot.capability.producer
            if producer is not None and slot.producing:
                slot.producing = False
                self._run_bounded(producer.stop(), step=f"{slot.name}.stop")
        if self.embodiment is not None:
            self._run_bounded(self.embodiment.exit(), step="embodiment.exit")
        self.loop.call_soon_threadsafe(self.loop.stop)

    def _run_bounded(self, coro: Coroutine[Any, Any, Any], *, step: str) -> None:
        """Run one teardown coroutine on the loop, bounded by ``_SHUTDOWN_TIMEOUT_S``; log and
        swallow any failure (a timeout cancels it) so the next step still runs."""
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            future.result(_SHUTDOWN_TIMEOUT_S)
        except (
            Exception
        ):  # one teardown step must not abort the rest (a timeout lands here too)
            future.cancel()
            logger.exception("teardown step %r failed", step)


def _command_name(command: Any) -> str:
    """The name WICA registers *command* under: a ``Command``'s own, else the callable's."""
    name = getattr(command, "name", None)
    return name if isinstance(name, str) else command.__name__


def _read_persona(path: str | None) -> str:
    """The persona file's text, ``""`` without one; an unreadable file is a ``ConfigError``
    naming it, the agent's degrade (specs/app.md, "Wiring and lifecycle")."""
    if path is None:
        return ""
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except OSError as exc:
        raise ConfigError(f"could not read persona file {path}: {exc}") from exc
