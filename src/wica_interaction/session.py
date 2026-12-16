"""The session: a body, the capabilities added to it and a WICA agent, on one loop
(specs/session.md).

This is what an app builds on, whatever its UI: WICA Interaction's own app (system.py) is one
consumer, another app composes the same pieces in code. It is Gradio-free.

A ``Session`` owns the event loop (WICA exposes no accessor for a loop it creates, so the session
creates one and hands it to ``Wica.init``) and runs it in a daemon thread from construction. Then:

- ``enter(embodiment)`` enters the body on the loop;
- ``init_agent(config, persona=…)`` builds WICA's agent, or ``init_external_agent(definition, …)``
  an external one over a ``Wica`` with no agent of its own (specs/external-agent.md);
- ``add(capability)`` wires one capability at once: its entries, Commands, guards, prompt section,
  output and effects. One that fails to be added costs only itself, everything it had registered
  undone;
- ``start()`` starts the agent then the producers; ``close()`` tears everything down;
- ``find(kind)`` returns the first capability added of a class, for a UI that did not build it.

Each step that can fail on a missing key, extra or device leaves one line in ``missing`` and the
session goes on without that part.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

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


@dataclass(frozen=True)
class Added:
    """One capability the session holds: the record, and the ``deliver`` its producer writes
    through (``None`` without an agent: nothing to deliver to)."""

    capability: Capability
    deliver: Deliver | None


class Session:
    """A body, its capabilities and a WICA agent on one owned loop (specs/session.md, "The
    session"). Build it, ``enter`` a body, ``init_agent``, ``add`` capabilities, ``start``, then
    ``close``."""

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
        self._added: list[Added] = []
        # The output Command and the capability it came from: the first added that carries one.
        self._output: Voice | None = None
        self._output_holder: str | None = None
        self._labels: dict[str, Callable[[Any], str]] = {}
        self._effects: dict[str, EffectStart] = {}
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
        """What *config* describes, built (specs/session.md, "A session from a config"): the body
        entered, its activated capabilities and each activated definition built and added, the
        agent with the config's persona. Entered and wired, **not started**; nothing is added
        that the config does not name (a page's capability, an app's own: the caller adds them
        before ``start()``).

        *embodiment* is the body to enter, for a caller that changed it first (its devices added
        or removed); by default the one the config describes, constructed through its class.
        Each failure is one line in ``missing``, the rest up."""
        session = cls(latency=latency)
        # What a definition needs on this thread before the body and any worker thread: the hand
        # models' imports for `hand_signs` (specs/capability.md, "Capabilities a config can
        # define").
        for definition in config.capabilities:
            definition.type.prepare(definition.settings)

        body = embodiment if embodiment is not None else config.embodiment()
        # What a definition gives the body before it connects (a face detector handed to the
        # robot's bridge); one that raises is not built (specs/capability.md, "Capabilities a
        # config can define").
        failed = session._before_enter(config, body)
        session.enter(body)
        built = session._build(config, skip=failed)

        # The agent: its persona, read here; then each capability added, which wires it. An external
        # agent's own capabilities come first (specs/external-agent.md, "The session").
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
            built = [
                (f"agent.{c.name}", c) for c in session.external_agent.capabilities()
            ] + built
        for section, capability in built:
            session.add(capability, section=section)
        return session

    def _before_enter(
        self, config: WicaInteractionConfig, body: Embodiment
    ) -> set[str]:
        """Each activated definition's ``before_enter``, given *body* on the loop, in order. One
        that raises is its ``missing`` line; returns their names."""
        failed: set[str] = set()
        for definition in config.capabilities:
            try:
                asyncio.run_coroutine_threadsafe(
                    definition.type.before_enter(definition.settings, body), self.loop
                ).result()
            except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                self.missing.append(f"{definition.name}: {exc}")
                failed.add(definition.name)
        return failed

    def _build(
        self, config: WicaInteractionConfig, *, skip: set[str] | None = None
    ) -> list[tuple[str, Capability]]:
        """The activated capabilities of *config*, in order, each with the name of its prompt
        section: the body's (taken from what it provides, their sections named after the body,
        since a definition may share a capability's name), then each activated definition built
        through its class's ``from_definition``. Without a body, none: they are built over it."""
        body = self.embodiment
        if body is None:
            return []
        provided = {c.name: c for c in body.capabilities()}
        # A body capability the body did not provide degraded inside it: its line is in `missing`.
        built: list[tuple[str, Capability]] = [
            (f"{config.body.name}.{name}", provided[name])
            for name in config.body.capabilities
            if name in provided
        ]
        context = BuildContext(
            embodiment=body,
            loop=self.loop,
            latency=self.latency,
            base_dir=config.base_dir,
        )
        for definition in config.capabilities:
            name = definition.name
            if skip and name in skip:
                continue
            try:
                capability = definition.type.from_definition(
                    name, definition.settings, context
                )
                # One written for the body is the body's: it holds it with its own, and its
                # section is named after it (specs/capability.md, "Capabilities bound to a body").
                if definition.type.embodiment is not None:
                    body.add_capability(capability)
                    name = f"{config.body.name}.{name}"
            except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                self.missing.append(f"{name}: {exc}")
                continue
            built.append((name, capability))
        return built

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
        """What `add` wires a capability into: the external agent, else WICA's."""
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

    def add(self, capability: Capability, *, section: str | None = None) -> bool:
        """Add *capability*, wired at once (specs/session.md, "The session"): its entries, its
        Commands, its guards, its prompt section (named *section*, else after the capability), its
        output and its effects. Returns whether it was added; a refusal is one line in
        ``missing``, and whatever it had registered is undone."""
        name = capability.name
        absent = [r for r in capability.requires if r not in self._names()]
        if absent:
            self.missing.append(f"{name}: needs {', '.join(absent)}")
            return False
        first = self._output_holder
        # Its output is the voice only when none is yet; a second one is left unused.
        voice = capability.output if first is None else None
        if capability.output is not None and first is not None:
            self.missing.append(
                f"{name}: a second output; {first!r} is the voice, {name!r}'s output is not used"
            )
        wica = self.wica
        if wica is None:
            self._added.append(Added(capability, None))
            self._take_output(voice, name)
            return True

        world = wica.world
        setup = self._setup()
        keys: list[str] = []
        commands: list[str] = []
        guards: list[str] = []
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
                keys.append(entry.key)
            for command in capability.commands:
                setup.register_command(command)
                commands.append(_command_name(command))
            for index, guard in enumerate(capability.guards):
                guard_name = f"{name}:{index}"
                setup.add_response_guard(guard, name=guard_name)
                guards.append(guard_name)
            # Its instructions are a prompt section of its own, added only once the rest is in: a
            # capability refused teaches the model nothing.
            # It is the last step that can raise, so nothing undoes it.
            if capability.instructions.strip():
                setup.add_prompt_section(section or name, capability.instructions)
        except ValueError as exc:
            for guard_name in guards:
                setup.remove_response_guard(guard_name)
            for command_name in commands:
                setup.unregister_command(command_name)
            for key in keys:
                world.unregister(key)
            self.missing.append(f"{name}: {exc}")
            return False

        if voice is not None:
            setup.set_output_command(voice)
        self._take_output(voice, name)
        self._added.append(
            Added(capability, self._deliver(wica, name, frozenset(keys)))
        )
        for entry in capability.entries:
            if entry.display_fn is not None:
                self._labels[entry.key] = entry.display_fn
        self._effects.update(capability.effects)
        if self.latency is not None:
            self.latency.set_effects(
                self._effects, output_command=self.output_command_name
            )
        if self._started:
            # Added to a running session: its producer starts now, as `start()` would have.
            self._start_producer(self._added[-1])
        return True

    def _take_output(self, voice: Voice | None, name: str) -> None:
        if voice is not None:
            self._output, self._output_holder = voice, name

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

    def _names(self) -> set[str]:
        """What the session holds, for `requires`: the capabilities added, and the types the
        external agent does the job of (specs/external-agent.md, "The config")."""
        return {a.capability.name for a in self._added} | set(self._stands_for)

    def holds(self, name: str) -> bool:
        """Whether the session holds a capability of *name*: one added, or one the external agent
        does the job of (specs/external-agent.md, "The config")."""
        return name in self._names()

    @property
    def capabilities(self) -> tuple[Added, ...]:
        """The capabilities added, in order."""
        return tuple(self._added)

    @property
    def output(self) -> Voice | None:
        """The output Command: the first added capability's that carries one."""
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
        """The first capability added that is a *kind* (``HearingCapability``), else ``None``: how
        a UI that did not build it reaches its parts."""
        return next(
            (a.capability for a in self._added if isinstance(a.capability, kind)), None
        )

    # --- Running ---------------------------------------------------------------------------------

    def start(self) -> None:
        """Start the agent, then each capability's producer with its ``deliver``, in the order
        added, on the loop. Without an agent nothing starts, there being nothing to consume what the
        producers deliver. A producer that raises is logged and stays silent; the next still
        starts."""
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
        self._started = True
        for added in self._added:
            self._start_producer(added)

    def _start_producer(self, added: Added) -> None:
        """Start *added*'s producer on the loop with its ``deliver``; one that raises is logged
        and stays silent."""
        producer = added.capability.producer
        if producer is None or added.deliver is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(
                producer.start(added.deliver), self.loop
            ).result()
        except Exception:
            logger.exception("capability %r failed to start", added.capability.name)

    def close(self) -> None:
        """Tear down in dependency order: the agent, each producer in reverse order, the body, then
        the loop. The producers stop before the body exits, since what they read is the body's.
        Each step is isolated and bounded: one that raises or hangs is logged and the rest still
        run. A second call does nothing. Never call it from the loop's own thread."""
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
        for added in reversed(self._added):
            producer = added.capability.producer
            if producer is not None and added.deliver is not None:
                self._run_bounded(producer.stop(), step=f"{added.capability.name}.stop")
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
