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
- ``find(kind)`` returns the capability of a class that is activated, else the first held, for a UI that
  did not build it;
- ``add_embodiment`` holds another body, ``prepare_embodiment`` makes it ready,
  ``plan_embodiment_switch`` says what a switch to it would do and ``switch_embodiment`` does it:
  the old body deactivated, then the new one activated (specs/embodiment-switch.md).

Every change runs on the loop, one at a time: ``aadd``, ``aactivate``, ``adeactivate`` and
``aremove`` for a caller on the loop (a Command), the plain calls for any other thread.

Each step that can fail on a missing key, extra or device leaves one line in ``missing`` and the
session goes on without that part.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import threading
import time
from collections.abc import Callable, Coroutine, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast

from wica import Wica
from wica.config import ConfigError, MissingSecretError, WicaConfig

from wica_interaction.capability import BuildContext, Capability, written_for
from wica_interaction.device import MicrophoneDevice
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiment_switch import (
    BodyRecord,
    CapabilityRecord,
    EmbodimentSwitchPlan,
    misfit,
    not_for,
    plan_switch,
)
from wica_interaction.external_agent import ExternalAgent, ExternalAgentContext
from wica_interaction.log_context import (
    APP,
    belongs,
    claim,
    in_component,
    outside_component,
    type_loggers,
)
from wica_interaction.log_context import reset as reset_claims

if TYPE_CHECKING:
    from wica_interaction.capability import Deliver
    from wica_interaction.config import (
        AgentDefinition,
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )
    from wica_interaction.embodiment import Voice
    from wica_interaction.external_agent import AgentSetup
    from wica_interaction.latency import EffectStart, LatencyCollector

logger = logging.getLogger(__name__)

C = TypeVar("C", bound="Capability")


@dataclass(frozen=True)
class Problem:
    """One thing that is not working, as the page groups it (specs/session.md, "What is not
    working"): the kind of part it is about, the part's name, and why."""

    kind: Literal["agent", "body", "capability", "app"]
    part: str
    reason: str
    # The body a capability belongs to (None: none).
    body: str | None = None
    # The part runs, with something missing in it (a robot whose emotions cannot be read).
    partial: bool = False
    # It can be tried again while the session runs; else a restart is needed.
    retry: bool = False
    # A body that did not start with the session and was made ready since: it can be used, and is
    # not.
    ready: bool = False
    # Whether the session has it on: false for what the file does not turn on, and for what
    # belongs to a body that is not the one in use.
    active: bool = True


class MissingLines(list[str]):
    """The session's ``missing``: a list of banner lines that logs each line, at WARNING, as it is
    added, so a degraded part is in the terminal when it degrades (specs/session.md, "What the
    session logs"). ``about`` is what a line says, as a ``Problem``, for those the session adds."""

    def __init__(self) -> None:
        super().__init__()
        self.about: dict[str, Problem] = {}

    def append(self, line: str, about: Problem | None = None) -> None:
        logger.warning("%s", line)
        if about is not None:
            self.about[line] = about
        super().append(line)

    def discard(self, line: str) -> None:
        """Take *line* off: what it says is no longer so."""
        if line in self:
            self.remove(line)

    def extend(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.append(line)


def _label(name: str, embodiment: Embodiment) -> str:
    """A body as the logs name it: its name, then its type when it has one."""
    kind = type(embodiment).type_name
    return f"{name} ({kind})" if kind and kind != name else name


def _microphones(embodiment: Embodiment) -> list[MicrophoneDevice]:
    """The body's microphones, whatever their slots."""
    devices = list(embodiment.devices.values())
    return [device for device in devices if isinstance(device, MicrophoneDevice)]


def _took(began: float) -> str:
    return f"{time.monotonic() - began:.1f} s"


def _overrides(cls: type, name: str) -> bool:
    """Whether *cls* has its own *name*, not ``Capability``'s: looked up along the MRO, so a
    staticmethod or a plain function counts as well as a classmethod."""
    owner = next((k for k in cls.__mro__ if name in vars(k)), None)
    return owner is not None and owner is not Capability


# The agent's component, WICA's own or an external one (specs/logging.md).
_AGENT = "agent"


def _claim_body(name: str, embodiment: Embodiment) -> None:
    """Body *name* owns the records of the loggers its type drives."""
    kind = type(embodiment).type_name or name
    claim(name, type_loggers(type(embodiment)), kind=kind)


# Per-step bound on each teardown coroutine, so a hung provider connection or media session cannot
# wedge the close.
_SHUTDOWN_TIMEOUT_S = 5.0

# The World key prefix WICA tracks each running Command under (`agent:command:<call_id>`).
_COMMAND_KEY = "agent:command:"

# The bound on each of a body's hooks, and on the exit of a body a switch deactivated.
_HOOK_TIMEOUT_S = 10.0
# A body's start: a robot's bridge starting its feeds and setting the robot's state.
_START_TIMEOUT_S = 30.0
_EXIT_TIMEOUT_S = 30.0
# How long `close` lets a preparation or a switch in progress end before it cancels it.
_SETTLE_TIMEOUT_S = 30.0
# How often a blocking call looks at whether the loop it waits on still runs.
_RUN_POLL_S = 0.5
# How often a switch looks again at the Commands it waits for.
_WAIT_POLL_S = 0.05
# Why a capability that reads a device cannot change body (specs/embodiment-switch.md, "Without
# `rebind`: built again").
_CANNOT_CHANGE = (
    "cannot change body: it has no rebind and no definition to build it from"
)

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
    # The body it belongs to (None: none), and why it is suspended (None: it is not)
    # (specs/embodiment-switch.md, "The session").
    body: str | None = None
    suspended: str | None = None
    # The bodies it is for (None: every body), from its definition or from `add`
    # (specs/embodiment-switch.md, "A definition for some bodies only").
    embodiments: tuple[str, ...] | None = None
    # Off, and cannot be turned on with the activated body, which it is not for: why (None: it
    # can, or it is on or suspended).
    unavailable: str | None = None
    # Off because it could not start: why. It can be turned on again.
    error: str = ""


@dataclass(frozen=True)
class HeldBody:
    """One body the session holds (specs/embodiment-switch.md, "The session"): its name, the body,
    its state (``"defined"``, ``"preparing"``, ``"ready"`` or ``"activated"``), why its last
    preparation failed, and whether it is kept ready (specs/embodiment-switch.md, "A body kept
    ready")."""

    name: str
    embodiment: Embodiment
    state: str
    error: str = ""
    keep_ready: bool = False


@dataclass(frozen=True)
class EmbodimentSwitch:
    """One switch, as ``on_embodiment_switch`` subscribers are told of it."""

    source: str | None
    target: str
    by: By
    plan: EmbodimentSwitchPlan
    # The outcome's sentence: the body, what is on, what is suspended.
    message: str = ""
    # Whether who asked for it cancelled it, too late: they have not read the outcome.
    cancelled: bool = False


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
    # Whether it came with the session's start, a capability that could not start: a state to
    # show, not news to tell the agent, which has said nothing yet.
    at_start: bool = False
    # Whether only what is held changed: a capability added off, or removed while off. Nothing
    # went on or off: a list to refresh, not news to tell the agent.
    held_only: bool = False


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
    # The body it belongs to (None: none) and why it is suspended (None: it is not).
    body: str | None = None
    suspended: str | None = None
    # The body, and which entry of it, whose devices it reads: (name, entry); None when it reads
    # none, or when the session does not know.
    bound: tuple[str, int] | None = None
    # What it was built from, to build it again over another body (None: added in code).
    definition: CapabilityDefinition | None = None
    # The bodies it is for (None: every body).
    embodiments: tuple[str, ...] | None = None
    # Why its last start failed, and the banner line saying so.
    error: str = ""
    line: str = ""
    # What it requires and that could not start, when that is why it is off.
    lacks: tuple[str, ...] = ()
    # The banner line saying that its output is not used, another being the voice.
    unused: str = ""

    def held(self, current: str | None = None) -> Held:
        """Its record, with the body named *current* activated."""
        off_here = (
            self.body is None
            and not self.activated
            and self.suspended is None
            and current is not None
        )
        return Held(
            self.name,
            self.capability,
            self.activated,
            self.pinned,
            self.body,
            self.suspended,
            self.embodiments,
            self.not_for(current) if off_here and current is not None else None,
            self.error if not self.activated and self.suspended is None else "",
        )

    def not_for(self, body: str) -> str | None:
        """Why it cannot be on with the body named *body* because it is for other bodies;
        ``None`` when it is for that one."""
        if self.embodiments is None or body in self.embodiments:
            return None
        return not_for(self.embodiments)


@dataclass
class _Body:
    """What the session keeps of one body."""

    name: str
    embodiment: Embodiment
    persona: str = ""
    state: str = "defined"
    error: str = ""
    # How many times it was entered: a capability bound to an earlier entry reads devices that
    # were closed since.
    entry: int = 0
    entered: bool = False
    # Whether it was started (`Embodiment.start`): what it runs while it is the agent's body.
    started: bool = False
    # Whether what is its own was built, and its definition from the file (None: built in code).
    built: bool = False
    definition: BodyDefinition | None = None
    # Its own capabilities that come on when it is activated, by name in the session.
    own_on: list[str] = field(default_factory=list)
    # The own capabilities on at first, by name in its catalogue (None: all of them).
    first_on: tuple[str, ...] | None = None
    lock: asyncio.Lock | None = None
    # Made ready when the session starts, and only stopped, not exited, once switched away from.
    keep_ready: bool = False
    # The banner line saying it did not start: taken off once it is in use, or ready with another
    # body in use.
    line: str = ""
    # The lines on what its last entry could not give: taken off at the next one.
    lacking: list[str] = field(default_factory=list)

    def held(self) -> HeldBody:
        return HeldBody(
            self.name, self.embodiment, self.state, self.error, self.keep_ready
        )


class _Refused(Exception):
    """An activation refused: *line* for ``missing`` when the refusal came through ``add``,
    *sentence* for whoever asked at runtime."""

    def __init__(self, line: str, sentence: str | None = None) -> None:
        super().__init__(line)
        self.line = line
        self.sentence = sentence if sentence is not None else line


@dataclass(frozen=True)
class _NotStarted:
    """A try at a switch whose target did not start, and why."""

    why: str


@dataclass(frozen=True)
class _Applied:
    """A try at a switch that went through: what the bodies' ends and the listeners need."""

    plan: EmbodimentSwitchPlan
    source: _Body | None
    was_started: bool
    lines: list[str]


class _StartFailed(_Refused):
    """A capability that could not start: turned off again, held, its line already in
    ``missing``."""


def _reason(exc: BaseException) -> str:
    """What *exc* says, as one line: its first, else its type."""
    line = next((t.strip() for t in str(exc).splitlines() if t.strip()), "")
    return line or type(exc).__name__


def _why(exc: BaseException) -> str:
    """What *exc* says, else its type: a ``TimeoutError()`` says nothing."""
    return str(exc).strip() or type(exc).__name__


def _component(slot: _Slot) -> str:
    """The component *slot* logs as: its name, after its body's for a body's own capability."""
    if slot.body is None or slot.name.startswith(f"{slot.body}."):
        return slot.name
    return f"{slot.body}.{slot.name}"


def kind_of(capability: Capability) -> str:
    """What "one capability of a kind at a time" compares: its class's ``type_name``, else its own
    name (the robot's ``speech`` and a ``speech`` definition are one kind)."""
    return type(capability).type_name or capability.name


class Session:
    """A body, its capabilities and a WICA agent on one owned loop (specs/session.md, "The
    session"). Build it, ``enter`` a body, ``init_agent``, ``add`` capabilities, ``start``, then
    ``close``; ``activate`` and ``deactivate`` while it runs (specs/activation.md)."""

    def __init__(self, *, latency: LatencyCollector | None = None) -> None:
        # One session per process: the loggers its components claim start afresh
        # (specs/logging.md, "The component of a line").
        reset_claims()
        # The parts the check at launch found cannot run: never built (specs/setup.md).
        self._blocked: set[str] = set()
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
        self.missing: MissingLines = MissingLines()
        # Why no agent runs (empty: one does, or none was asked for yet). Its line is in
        # `missing` too.
        self.agent_down = ""
        # Whether `start` was called: an agent built again at a switch is then started, even when
        # the first one failed to. And the banner line on its last change of body, when it failed.
        self._start_asked = False
        self._agent_unchanged = ""
        # The body the session starts with, by name, and the problems with no line: those of
        # parts the file does not turn on.
        self._start_name = ""
        self._quiet: list[Problem] = []
        # What could not be built, by name, with why: it cannot be activated in this run.
        self.unavailable: dict[str, str] = {}
        self._slots: list[_Slot] = []
        # The output Command, the name of the capability it came from, and whether it is that
        # capability's fallback rather than its voice.
        self._output: Voice | None = None
        self._output_holder: str | None = None
        self._output_is_fallback = False
        # The fallback's prompt section, when it has one on the agent.
        self._output_section: str | None = None
        self._labels: dict[str, Callable[[Any], str]] = {}
        self._effects: dict[str, EffectStart] = {}
        self._listeners: list[Callable[[Change], None]] = []
        self._lock: asyncio.Lock | None = None
        self._started = False
        self._closed = False
        # The bodies, by name, in the order added; the activated one's name; the bodies the file
        # defines that cannot be held in this run, with why (specs/embodiment-switch.md).
        self._bodies: dict[str, _Body] = {}
        self.embodiment_name: str | None = None
        self.unavailable_bodies: dict[str, str] = {}
        # The persona's shared part, the character (None: the persona given to `init_agent`).
        self._character: str | None = None
        # The file's definitions, what it activates, and those not built yet: name → why it is
        # suspended when it is activated, None when it is not.
        self._definitions: dict[str, CapabilityDefinition] = {}
        self._wanted: set[str] = set()
        self._unbuilt: dict[str, str | None] = {}
        # The line of each definition that could not be built, until another body builds it.
        self._not_built: dict[str, str] = {}
        self._base_dir = "."
        self._agent_definition: AgentDefinition | None = None
        self._switching = False
        self._switch_listeners: list[Callable[[EmbodimentSwitch], None]] = []
        # Whether the switch in progress is past its last refusal: a cancel cuts nothing more.
        self._committed = False
        # Whether who asked for the switch in progress cancelled it past that.
        self._too_late = False
        # The Command that asked for it, by name (None: none did).
        self._asking: str | None = None
        # Whether the person muted the microphone (specs/device.md, "Muting the microphone"). The
        # lock keeps a body being entered from taking the state just before it changes.
        self.muted = False
        self._mute_lock = threading.Lock()
        # The preparations, switches and releases in progress, each in its task: what `close`
        # waits for before it tears anything down.
        self._body_tasks: set[asyncio.Task[Any]] = set()
        # The preparations of the bodies kept ready, started with the session, not awaited: what
        # `close` cancels at once, nobody waiting for them.
        self._preparing: set[asyncio.Task[Outcome]] = set()
        # The changes in progress (an add, an activation, a deactivation, a removal), each in a
        # task of the session's: `close` lets them end before it tears anything down.
        self._changes: set[asyncio.Task[Any]] = set()

    # --- Building --------------------------------------------------------------------------------

    @classmethod
    def from_config(
        cls,
        config: WicaInteractionConfig,
        *,
        embodiment: Embodiment | None = None,
        embodiments: Mapping[str, Embodiment] | None = None,
        latency: LatencyCollector | None = None,
        blocked: Mapping[str, str] | None = None,
    ) -> Session:
        """What *config* describes, built (specs/session.md, "A session from a config";
        specs/activation.md, "A session from a config"; specs/embodiment-switch.md, "A session from
        a config"): every body constructed and held, the starting one entered and activated, its
        whole catalogue and every definition that can run with it built, the agent with the
        character and that body's part of the persona; what ``activated`` names activated, the rest
        held ready. The other bodies stay defined until they are prepared. Entered and wired,
        **not started**; nothing is added that the config does not name (a page's capability, an
        app's own: the caller adds them before ``start()``).

        *embodiment* is the starting body, for a caller that changed it first (its devices added
        or removed); *embodiments* does the same for any body, by name. By default each is the
        one the config describes, constructed through its class. *blocked* names the parts the
        check at launch found cannot run, with why (specs/setup.md, "The check at launch"): none
        of them is started. Each failure is one line in ``missing``, the rest up."""
        session = cls(latency=latency)
        # What the loader took out (config.blocked, with what follows from it) and what the
        # caller adds: none of it is started (specs/setup.md, "The check at launch").
        blocked = {**(blocked or {}), **config.blocked}
        # A blocked body's reason covers its own capabilities: the loader took them out with it.
        blocked = {
            name: why
            for name, why in blocked.items()
            if "." not in name or name.partition(".")[0] not in blocked
        }
        session._blocked = set(blocked)
        session._base_dir = config.base_dir
        session.unavailable.update(config.unavailable)
        bodies = config.bodies or {config.body.name: _single_body(config)}
        start = config.start or next(iter(bodies))
        session._start_name = start
        session.unavailable_bodies.update(config.unavailable_bodies)
        definitions = _all_definitions(config)
        session._definitions = definitions
        # A line for each blocked part; the starting body's and the agent's come where they
        # would have started.
        for name, why in blocked.items():
            if name in (start, _AGENT):
                continue
            owner = name.partition(".")[0]
            if name in bodies or name in config.unavailable_bodies:
                about = Problem("body", name, why)
            else:
                about = Problem(
                    "capability", name, why, body=owner if owner != name else None
                )
            if name in config.blocked_off:
                # No line: the file does not turn it on. The page says why all the same.
                session._quiet.append(replace(about, active=False))
            else:
                with in_component(name):
                    session.missing.append(f"{name}: {why}", about)
            if name in bodies or name in config.unavailable_bodies:
                session.unavailable_bodies[name] = why
            else:
                session.unavailable[name] = why
        session._wanted = (
            set(config.activated_names)
            if config.activated_names
            else {d.name for d in config.capabilities}
        )
        # What a definition needs on this thread before any body and any worker thread: the hand
        # models' imports for `hand_signs` (specs/capability.md, "Capabilities a config can
        # define").
        for definition in definitions.values():
            if not _overrides(definition.type, "prepare"):
                continue
            began = time.monotonic()
            with in_component(definition.name):
                logger.info("Preparing %s", definition.name)
                definition.type.prepare(definition.settings)
                logger.info("Prepared %s (%s)", definition.name, _took(began))

        given = dict(embodiments or {})
        if embodiment is not None:
            given[start] = embodiment
        for name, body_definition in bodies.items():
            if name in blocked:
                # The starting one too: not held, so that nothing switches to it.
                session.unavailable_bodies[name] = blocked[name]
                continue
            try:
                body = given[name] if name in given else config.embodiment(name)
            except Exception as exc:
                if name == start:
                    raise
                session.unavailable_bodies[name] = _why(exc)
                session._quiet.append(Problem("body", name, _why(exc), active=False))
                continue
            part = ""
            if body_definition.persona_file is not None:
                try:
                    part = _read_persona(body_definition.persona_file)
                except ConfigError as exc:
                    session.missing.append(
                        f"{name}: {_why(exc)}",
                        Problem("body", name, _why(exc), partial=True),
                    )
            session.add_embodiment(
                name, body, persona=part, keep_ready=body_definition.keep_ready
            )
            held = session._bodies[name]
            held.definition = body_definition
            held.first_on = tuple(body_definition.config.capabilities)

        first = session._bodies.get(start)
        # What a definition gives the body before it connects (a face detector handed to the
        # robot's bridge); one that raises is not built (specs/capability.md, "Capabilities a
        # config can define").
        failed: set[str] = set()
        entered = False
        if first is None:
            # Not started: the session runs with no body, as when entering fails.
            with in_component(start):
                session.missing.append(
                    f"{start}: {blocked[start]}", Problem("body", start, blocked[start])
                )
            no_body = f"needs {start}, which cannot start: {blocked[start]}"
        else:
            failed = session._before_enter(first)
            entered = session.enter(first.embodiment)
            no_body = f"needs {start}, which could not start: {first.error}"
        built: list[_Built] = []
        start_definition = bodies[start]
        if first is not None and entered:
            built = session._build_body(
                first,
                wanted={d.name for d in start_definition.capabilities},
                suspended=start_definition.suspended,
                skip=failed,
                allowed={
                    d.name
                    for d in (*start_definition.capabilities, *start_definition.ready)
                }
                | set(start_definition.suspended),
                starting=True,
            )
            first.built = True
        else:
            # What needs nothing of a body runs without one: the agent can still change body.
            built = session._build_body(
                _Body(start, Embodiment("no body")),
                wanted={d.name for d in start_definition.capabilities},
                suspended=start_definition.suspended,
                skip=failed,
                allowed={
                    d.name
                    for d in (*start_definition.capabilities, *start_definition.ready)
                    if not d.type.needs
                    and not d.type.requires
                    and d.type.embodiment is None
                    and d.embodiments is None
                },
                starting=True,
            )
        # What was not built with the starting body waits for the first body it can run with.
        for name, definition in definitions.items():
            if (
                definition.type.embodiment is not None
                or name in failed
                or name in blocked
            ):
                continue
            if any(b.name == name for b in built):
                continue
            why = bodies[start].suspended.get(name) or session.unavailable.get(name)
            if why is None and not entered and name in session._wanted:
                # Turned on by the file: it comes on with the first body it can run with.
                why = no_body
            if name in session._wanted and why is not None:
                session._unbuilt[name] = why
            else:
                session._unbuilt[name] = None
            if why is not None:
                session.unavailable.setdefault(name, why)

        # The agent: its persona, read here; then each capability added, which wires it. An external
        # agent's own capabilities come first, pinned (specs/external-agent.md, "The session").
        if _AGENT in blocked:
            with in_component(_AGENT):
                session._no_agent(blocked[_AGENT])
            character = None
        else:
            try:
                character = _read_persona(config.persona_file)
            except ConfigError as exc:
                session._no_agent(_why(exc))
                character = None
        if character is not None:
            session._character = character
            persona = session._persona_for(start)
            if config.agent is not None:
                session._agent_definition = config.agent
                session.init_external_agent(
                    config.agent, persona=persona, base_dir=config.base_dir
                )
            else:
                session.init_agent(config.wica, persona=persona)
        if session.external_agent is not None:
            for capability in session.external_agent.capabilities():
                section = f"{_AGENT}.{capability.name}"
                belongs(section, _AGENT)
                session.add(capability, section=section, pinned=True)
        for item in built:
            held = item.wanted and session._run(
                session._ahold(item, activate=True), "_ahold", default=False
            )
            if item.wanted and not held:
                session.unavailable.setdefault(item.name, session.missing[-1])
        for item in built:
            if not item.wanted:
                session._run(
                    session._ahold(item, activate=False), "_ahold", default=False
                )
        return session

    def _before_enter(self, body: _Body) -> set[str]:
        """``before_enter`` of each definition that can run with *body*'s type, given the body, on
        the loop, in order. One that raises is its ``missing`` line; returns their names."""
        return self._run(self._abefore_enter(body), "_abefore_enter", default=set())

    async def _abefore_enter(self, body: _Body) -> set[str]:
        failed: set[str] = set()
        for definition in self._definitions.values():
            if not written_for(definition.type, type(body.embodiment)):
                continue
            if (
                definition.embodiments is not None
                and body.name not in definition.embodiments
            ):
                continue  # not for this body
            try:
                with in_component(definition.name):
                    await definition.type.before_enter(
                        definition.settings, body.embodiment
                    )
            except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                self._could_not_build(definition.name, definition.name, exc)
                failed.add(definition.name)
        return failed

    def _build_body(
        self,
        body: _Body,
        *,
        wanted: set[str],
        suspended: Mapping[str, str],
        skip: set[str] | None = None,
        allowed: set[str] | None = None,
        starting: bool = False,
        again: bool = False,
    ) -> list[_Built]:
        """What is *body*'s, built once it is entered: its catalogue, as the body holds it, named
        after the body, since a definition may share a capability's name; then, in the order of
        the definitions, each one written for its type (the body's too) and each one that belongs
        to no body, was never built, and can run with it (specs/embodiment-switch.md, "Making a
        body ready"). Each through its class's ``from_definition``; one that raises is its
        ``missing`` line. *wanted* are the definitions activated with it, *suspended* those
        activated and suspended with it, with why; *allowed*, when given, the only definitions
        considered (the starting body's, as the file lists them). *again*: only the definitions
        never built, the rest being held already."""
        embodiment = body.embodiment
        prefix = body.name
        for name, why in embodiment.unavailable.items():
            if f"{prefix}.{name}" not in self._blocked:  # the check's reason stays
                self.unavailable[f"{prefix}.{name}"] = why
        held = {c.name: c for c in embodiment.capabilities()}
        first_on = body.first_on
        on = list(first_on) if first_on is not None else list(held)
        built = [
            _Built(f"{prefix}.{name}", held[name], body=prefix, wanted=True)
            for name in on
            if name
            in held  # one the body did not provide degraded inside it: its line is in `missing`
        ]
        built += [
            _Built(f"{prefix}.{name}", capability, body=prefix, wanted=False)
            for name, capability in held.items()
            if name not in on
        ]
        if again:
            built = []
        context = self._context(embodiment)
        ordered = sorted(self._definitions.values(), key=lambda d: d.name not in wanted)
        for definition in ordered:
            name = definition.name
            if (
                (skip and name in skip)
                or (allowed is not None and name not in allowed)
                or name in self._blocked
            ):
                continue
            if (
                definition.embodiments is not None
                and prefix not in definition.embodiments
            ):
                continue  # for other bodies: built with the first of them made ready
            own = definition.type.embodiment is not None
            if own and (
                not written_for(definition.type, type(embodiment))
                or (again and self._slot(f"{prefix}.{name}") is not None)
            ):
                continue
            if not own:
                why = _needs_misfit(definition.type, embodiment, prefix)
                if not starting and (name not in self._unbuilt or why is not None):
                    continue  # built already with another body, or cannot run with this one
                if starting and name in suspended and why is not None:
                    continue  # suspended with the starting body: built with another one
                # With the starting body, one whose slot is empty is tried all the same: its
                # build fails with its own line, next to the device's.
            try:
                began = time.monotonic()
                component = f"{prefix}.{name}" if own else name
                if own:
                    belongs(component, name, prefix)
                with in_component(component):
                    logger.info("Building %s (%s)", name, definition.type.type_name)
                    capability = definition.type.from_definition(
                        name, definition.settings, context
                    )
                    logger.info("Built %s (%s)", name, _took(began))
                # One written for the body is the body's: it holds it with its own, and its
                # section is named after it (specs/capability.md, "Capabilities bound to a body").
                if own:
                    embodiment.add_capability(capability)
            except Exception as exc:  # noqa: BLE001 - a capability degrades alone, whatever broke it
                label = f"{prefix}.{name}" if own else name
                self._could_not_build(name, label, exc, body=prefix if own else None)
                self._unbuilt.pop(name, None)
                continue
            if own:
                built.append(
                    _Built(
                        f"{prefix}.{name}",
                        capability,
                        body=prefix,
                        wanted=name in self._wanted,
                        definition=definition,
                    )
                )
                continue
            reason = suspended.get(name)
            if name in self._unbuilt:
                reason = self._unbuilt[name]
            built.append(
                _Built(
                    name,
                    capability,
                    wanted=name in wanted and reason is None,
                    suspended=reason,
                    definition=definition,
                    bound=(prefix, body.entry) if type(capability).needs else None,
                )
            )
        return built

    def _could_not_build(
        self, name: str, label: str, exc: Exception, *, body: str | None = None
    ) -> None:
        """Definition *name*, which the session names *label*, raised *exc* as it was built: its
        one line in ``missing``, in place of an earlier one, and why it is unavailable."""
        why = _why(exc)
        self.missing.discard(self._not_built.get(label, ""))
        self._not_built[label] = line = f"{name}: {why}"
        self.missing.append(
            line,
            Problem("capability", label, why, body=body, active=name in self._wanted),
        )
        self.unavailable[label] = why

    def _context(self, embodiment: Embodiment) -> BuildContext:
        return BuildContext(
            embodiment=embodiment,
            loop=self.loop,
            latency=self.latency,
            base_dir=self._base_dir,
            session=self,
        )

    def enter(self, embodiment: Embodiment) -> bool:
        """Enter *embodiment* on the loop, then start it, and make it the activated body: the one
        held under a name by ``add_embodiment``, else one held now under its ``display_name``. Any
        exception is one ``<display_name>: …`` line and no body, a body that failed to start exited
        again; after a successful enter, the body's own ``missing`` lines are appended. Nothing is
        entered once the session is closed."""
        self._off_loop("enter()")
        if self._closed:
            logger.warning(
                "%s not entered: the session is closed", embodiment.display_name
            )
            return False
        body = next(
            (b for b in self._bodies.values() if b.embodiment is embodiment), None
        )
        if body is None:
            name = embodiment.display_name
            while name in self._bodies:
                name += "'"
            body = self._bodies[name] = _Body(name, embodiment)
            _claim_body(name, embodiment)
        with in_component(body.name):
            return self._enter(body)

    def _enter(self, body: _Body) -> bool:
        """``enter``, working for *body*."""
        embodiment = body.embodiment
        label = _label(body.name, embodiment)
        self._start_name = self._start_name or body.name
        logger.info("Entering %s", label)
        began = time.monotonic()
        before = len(embodiment.missing)
        try:
            asyncio.run_coroutine_threadsafe(embodiment.enter(), self.loop).result()
        except Exception as exc:  # noqa: BLE001 - any enter failure degrades, it never crashes
            body.line = f"{embodiment.display_name}: {_why(exc)}"
            self.missing.append(
                body.line, Problem("body", body.name, _why(exc), retry=True)
            )
            body.error = _why(exc)
            return False
        self._mute_microphones(embodiment)
        logger.info("%s connected (%s)", body.name, _took(began))
        # What the body could not give is known once it is entered: said now, not after the start
        # (a minute later on a simulator).
        for line in embodiment.missing[before:]:
            self.missing.append(line, Problem("body", body.name, line, partial=True))
            body.lacking.append(line)
        began = time.monotonic()
        body.entry += 1
        body.entered = True
        try:
            # The starting body is the agent's from the first step: it runs at once
            # (specs/session.md, "enter").
            asyncio.run_coroutine_threadsafe(embodiment.start(), self.loop).result()
        except Exception as exc:  # noqa: BLE001 - a body that cannot start is no body
            body.line = f"{embodiment.display_name}: {_why(exc)}"
            self.missing.append(
                body.line, Problem("body", body.name, _why(exc), retry=True)
            )
            body.error = _why(exc)
            asyncio.run_coroutine_threadsafe(self._exit_body(body), self.loop).result()
            return False
        logger.info("%s started (%s)", body.name, _took(began))
        body.started = True
        body.state = "activated"
        self.embodiment = embodiment
        self.embodiment_name = body.name
        return True

    def init_agent(self, config: WicaConfig, *, persona: str = "") -> bool:
        """``_init_agent``, working for the agent, which claims WICA's loggers."""
        claim(_AGENT, ("wica",), kind=_AGENT)
        with in_component(_AGENT):
            return self._init_agent(config, persona=persona)

    def _init_agent(self, config: WicaConfig, *, persona: str = "") -> bool:
        """Build the WICA agent on the session's loop, its persona set to *persona*, and attach the
        latency collector. A key unset, any other WICA config error and a provider whose extra is
        not installed, or anything else, are each one ``Agent: …`` line; returns whether the agent was
        built."""
        if self._character is None:
            # Built in code: the persona given is the character; the body's part joins it.
            self._character = persona
            persona = self._persona_for(self.embodiment_name)
        agent = config.agent
        logger.info(
            "Building the agent (%s)",
            f"{agent.provider}, {agent.model}" if agent is not None else "none",
        )
        try:
            wica = Wica.init(config, loop=self.loop)
            wica.set_persona_prompt(persona)
        except MissingSecretError as exc:
            self._no_agent(f"environment variable {exc.variable!r} is not set")
            return False
        except Exception as exc:  # noqa: BLE001 - an agent that cannot be built degrades
            # Whatever broke it: a config error, the provider's extra, a provider unknown to the
            # library behind WICA (its message lists every one it knows: the first line says it).
            self._no_agent(_reason(exc))
            return False
        self.wica = wica
        if self.latency is not None:
            self.latency.attach(wica)
        return True

    def init_external_agent(
        self, definition: AgentDefinition, *, persona: str = "", base_dir: str = ""
    ) -> bool:
        """``_init_external_agent``, working for the agent, which claims WICA's loggers and its
        class's."""
        claim(_AGENT, ("wica", *type_loggers(definition.type)), kind=_AGENT)
        with in_component(_AGENT):
            return self._init_external_agent(
                definition, persona=persona, base_dir=base_dir
            )

    def _init_external_agent(
        self, definition: AgentDefinition, *, persona: str = "", base_dir: str = ""
    ) -> bool:
        """Build the external agent *definition* names (specs/external-agent.md, "The session"): a ``Wica``
        with no agent of its own on the session's loop (the World, the agent Events), then the
        agent over it through its class's ``from_definition``, its persona set, the latency
        collector attached to the ``Wica``. Any failure is one ``Agent: …`` line and no agent;
        returns whether the agent was built."""
        if self._character is None:
            self._character = persona
            persona = self._persona_for(self.embodiment_name)
        logger.info("Building the agent (%s)", definition.type.type_name)
        try:
            wica = Wica.init(WicaConfig(), loop=self.loop)
        except (ConfigError, ImportError) as exc:
            self._no_agent(_why(exc))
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
            self._no_agent(_why(exc))
            return False
        self.wica = wica
        self.external_agent = agent
        self._agent_definition = definition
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

    def _persona_for(self, name: str | None) -> str:
        """The persona with body *name*: the character, then that body's part."""
        body = self._bodies.get(name) if name is not None else None
        return _join(self._character or "", body.persona if body is not None else "")

    def _set_persona(self) -> None:
        """Set the persona again, for the activated body; logged when the agent refuses it."""
        if self.wica is None:
            return
        try:
            self._setup().set_persona_prompt(self._persona_for(self.embodiment_name))
        except ValueError:
            logger.exception("setting the persona failed")

    # --- The bodies --------------------------------------------------------------------------------

    def add_embodiment(
        self,
        name: str,
        embodiment: Embodiment,
        *,
        persona: str = "",
        capabilities: Sequence[str] | None = None,
        keep_ready: bool = False,
    ) -> None:
        """Hold *embodiment* under *name*, defined, with its part of the persona
        (specs/embodiment-switch.md, "The session"). *capabilities* are the names, in its
        catalogue, of its own that are on the first time it is activated (all of them when
        ``None``). With *keep_ready*, it is made ready when the session starts and only stopped
        once switched away from ("A body kept ready"). ``ValueError`` for a name or a body
        already held."""
        if name in self._bodies:
            raise ValueError(f"a body named {name!r} is already held")
        if any(b.embodiment is embodiment for b in self._bodies.values()):
            raise ValueError(f"{embodiment.display_name} is already held")
        self._bodies[name] = _Body(
            name,
            embodiment,
            persona=persona,
            first_on=tuple(capabilities) if capabilities is not None else None,
            keep_ready=keep_ready,
        )
        _claim_body(name, embodiment)

    @property
    def bodies(self) -> tuple[HeldBody, ...]:
        """Every body held, in the order added, with its state."""
        return tuple(b.held() for b in self._bodies.values())

    def embodiment_named(self, name: str) -> Embodiment | None:
        """The body held under *name*, else ``None``."""
        body = self._bodies.get(name)
        return body.embodiment if body is not None else None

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
        body: str | None = None,
        embodiments: Sequence[str] | None = None,
    ) -> bool:
        """Hold *capability*, named *section* (else after itself), and activate it unless
        *activated* is false (specs/activation.md, "The session"). *pinned* overrides the
        capability's own. With *body*, it is that body's own: on the agent only while that body is
        activated, and on when it is if *activated* (specs/embodiment-switch.md, "The session").
        With *embodiments*, it belongs to no body and is for those bodies only: with another it is
        suspended. Returns whether it is held; a refusal is one line in ``missing``, and whatever
        it had registered is undone."""
        return self._run(
            self.aadd(
                capability,
                section=section,
                activated=activated,
                pinned=pinned,
                body=body,
                embodiments=embodiments,
            ),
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
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        while True:
            try:
                return future.result(_RUN_POLL_S)
            except concurrent.futures.CancelledError:
                # `close` cancelled it: a change, a preparation or a switch that did not end in
                # time.
                return default
            except TimeoutError:
                if future.done():
                    raise  # the coroutine's own TimeoutError, not the poll's
                if self._closed and not self.loop.is_running():
                    # Asked as the session closed, and never run: nothing will answer.
                    future.cancel()
                    return default

    def _off_loop(self, call: str) -> None:
        """Refuse *call*, which blocks on the loop, on the loop's own thread: it would wait for
        itself."""
        if threading.current_thread() is self._thread:
            raise RuntimeError(
                f"{call} called on the session's loop: call it from another thread"
            )

    async def _owned(self, coro: Coroutine[Any, Any, Any], *, default: Any) -> Any:
        """Run one change in a task of the session's, so that it ends whole: a caller that is
        cancelled (the agent cancelling the Command that asked) does not cut it in the middle,
        and ``close`` waits for it (specs/activation.md, "The session")."""
        if self._closed:
            coro.close()
            return default
        task = asyncio.create_task(coro)
        self._changes.add(task)
        task.add_done_callback(self._changes.discard)
        # Retrieved even when the caller was cancelled and no longer waits for it.
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return await asyncio.shield(task)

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
        body: str | None = None,
        embodiments: Sequence[str] | None = None,
    ) -> bool:
        """``add``, on the loop."""
        return await self._owned(
            self._add(
                capability,
                section=section,
                activated=activated,
                pinned=pinned,
                body=body,
                embodiments=embodiments,
            ),
            default=False,
        )

    async def _add(
        self,
        capability: Capability,
        *,
        section: str | None,
        activated: bool,
        pinned: bool | None,
        body: str | None,
        embodiments: Sequence[str] | None,
    ) -> bool:
        """``aadd``, in its own task. A running session's subscribers are told: a capability
        added is one more in what is held."""
        if body is not None and body not in self._bodies:
            self.missing.append(f"{capability.name}: there is no body named {body!r}")
            return False
        if body is not None and embodiments is not None:
            self.missing.append(
                f"{capability.name}: a body's own capability is for its body only; "
                "give 'body' or 'embodiments', not both"
            )
            return False
        if embodiments is not None:
            if not embodiments:
                self.missing.append(
                    f"{capability.name}: 'embodiments' names no body; leave it out for every body"
                )
                return False
            unknown = [n for n in embodiments if n not in self._bodies]
            if unknown:
                self.missing.append(
                    f"{capability.name}: there is no body named {unknown[0]!r}"
                )
                return False
        for_bodies = tuple(embodiments) if embodiments is not None else None
        current = self.embodiment_name
        why = (
            not_for(for_bodies)
            if for_bodies is not None
            and current is not None
            and current not in for_bodies
            else None
        )
        item = _Built(
            section or capability.name,
            capability,
            body=body,
            wanted=activated,
            suspended=why if activated else None,
            bound=self._bound_now()
            if body is None and type(capability).needs and why is None
            else None,
            embodiments=for_bodies,
        )
        held = await self._ahold(item, activate=activated, pinned=pinned)
        slot = self._slot(item.name)
        if held and slot is not None and self._started:
            self._changed(
                Change(item.name, slot.activated, "app", held_only=not slot.activated)
            )
        return held

    def _bound_now(self) -> tuple[str, int] | None:
        """The activated body's entry: what a capability added now reads."""
        body = self._bodies.get(self.embodiment_name) if self.embodiment_name else None
        return (body.name, body.entry) if body is not None else None

    async def _ahold(
        self, item: _Built, *, activate: bool, pinned: bool | None = None
    ) -> bool:
        """Hold *item*, activating it when *activate* and it can be on now: not suspended, and
        not the own capability of a body that is not the activated one (that body's list then
        records it)."""
        capability = item.capability
        name = item.name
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
                body=item.body,
                suspended=item.suspended,
                bound=item.bound,
                definition=item.definition,
                embodiments=item.definition.embodiments
                if item.definition is not None
                else item.embodiments,
            )
            component = _component(slot)
            if item.body is not None:
                definition = (item.definition.name,) if item.definition else ()
                belongs(component, *definition, item.body)
            elsewhere = item.body is not None and item.body != self.embodiment_name
            # Held before it is activated: its producer, started with it on a running session,
            # may ask the session about itself.
            self._slots.append(slot)
            if activate and elsewhere:
                self._bodies[item.body].own_on.append(name)  # type: ignore[index]
            elif activate and item.suspended is None:
                try:
                    await self._activate(slot)
                except _StartFailed:
                    pass  # held all the same, off: it can be turned on again
                except _Refused as refused:
                    self._slots.remove(slot)
                    self._refused_line(slot, refused.line)
                    return False
                except BaseException:
                    self._slots.remove(slot)  # cut while starting, and undone: not held
                    raise
            # A body's own too: what its body also claims stays under the body's name.
            claim(
                component,
                type_loggers(type(capability)),
                kind=type(capability).type_name or component,
            )
            if slot.activated:
                state = "activated"
            elif activate and elsewhere:
                state = f"activated with {item.body}"
            elif item.suspended is not None:
                state = f"suspended: {item.suspended}"
            elif slot.error:
                state = f"off: could not start: {slot.error}"
            else:
                state = "ready"
            with in_component(component):
                logger.info("Added %s, %s", name, state)
            for entry in capability.entries:
                if entry.display_fn is not None:
                    self._labels[entry.key] = entry.display_fn
            if item.definition is not None:
                if item.body is None:
                    self._unbuilt.pop(name, None)
                self.unavailable.pop(name, None)
                # Built at last, with a body it can run with: the earlier failure is over.
                self.missing.discard(self._not_built.pop(name, ""))
        return True

    async def aactivate(self, name: str, *, by: By = "app") -> Outcome:
        """``activate``, on the loop."""
        return await self._owned(
            self._turn_on(name, by=by),
            default=Outcome(False, "the session is closed"),
        )

    async def _turn_on(self, name: str, *, by: By) -> Outcome:
        """``aactivate``, in its own task."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                why = self.unavailable.get(name)
                if why is not None:
                    return Outcome(False, f"{name} is not available: {why}")
                return Outcome(False, f"there is no capability named {name}")
            if slot.activated:
                return Outcome(True, f"{name} is already on")
            if slot.body is not None and slot.body != self.embodiment_name:
                return Outcome(
                    False,
                    f"{name} is not available: {slot.body} is not the activated body",
                )
            current = self._bodies.get(self.embodiment_name or "")
            if current is not None and slot.body is None and slot.not_for(current.name):
                return Outcome(
                    False,
                    f"{name} cannot be turned on with {current.name}: "
                    f"{slot.not_for(current.name)}",
                )
            if current is not None and len(self._bodies) > 1 and slot.body is None:
                why = misfit(slot.capability, current.embodiment, current.name)
                if why is None and self._needs_rebind(slot, current):
                    why = None if self._changeable(slot) else _CANNOT_CHANGE
                if why is None and self._needs_rebind(slot, current):
                    try:
                        await self._bind(slot, current)
                    except Exception as exc:  # noqa: BLE001 - a capability degrades alone
                        why = f"could not change body: {_why(exc)}"
                if why is not None:
                    return Outcome(
                        False, f"{name} cannot be turned on with {current.name}: {why}"
                    )
            try:
                await self._activate(slot)
            except _Refused as refused:
                if isinstance(refused, _StartFailed):
                    slot.suspended = None  # off, not waiting for a body
                logger.info("%s not turned on: %s", name, refused.sentence)
                return Outcome(False, refused.sentence)
            slot.suspended = None
        logger.info("%s turned on (by the %s)", name, by)
        self._changed(Change(name, True, by))
        return Outcome(True, f"{name} is on")

    async def adeactivate(
        self, name: str, *, by: By = "app", force: bool = False
    ) -> Outcome:
        """``deactivate``, on the loop. A suspended capability turned off is ready: it does not
        come back at a switch."""
        return await self._owned(
            self._turn_off(name, by=by, force=force),
            default=Outcome(False, "the session is closed"),
        )

    async def _turn_off(self, name: str, *, by: By, force: bool) -> Outcome:
        """``adeactivate``, in its own task."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                return Outcome(False, f"there is no capability named {name}")
            if slot.suspended is not None:
                slot.suspended = None
            else:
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
                            False,
                            f"{other.name} needs {own}; turn {other.name} off first",
                        )
                if not force:
                    refusal = slot.capability.refuses_deactivation()
                    if refusal:
                        return Outcome(False, refusal)
                await self._deactivate(slot)
        logger.info("%s turned off (by the %s)", name, by)
        self._changed(Change(name, False, by))
        return Outcome(True, f"{name} is off")

    async def aremove(self, name: str) -> bool:
        """``remove``, on the loop."""
        return await self._owned(self._forget(name), default=False)

    async def _forget(self, name: str) -> bool:
        """``aremove``, in its own task."""
        async with self._locked():
            slot = self._slot(name)
            if slot is None:
                return False
            was_on = slot.activated
            if was_on:
                await self._deactivate(slot)
            self.missing.discard(slot.line)  # nothing to turn on again
            self._slots.remove(slot)
        logger.info("%s removed", name)
        if was_on or self._started:
            self._changed(Change(name, False, "app", held_only=not was_on))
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
        # What an earlier start failed on is tried again: said again if it still fails.
        self.missing.discard(slot.line)
        self.missing.discard(slot.unused)
        slot.error, slot.line, slot.lacks, slot.unused = "", "", (), ""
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
                slot.unused = (
                    f"{own}: a second output; {self._output_holder!r} is the voice, "
                    f"{own!r}'s output is not used"
                )
                self._refused_line(slot, slot.unused, partial=True)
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
            elif (
                capability.fallback is not None
                and self._output_holder is None
                and not self._agent_speaks()
            ):
                self._set_output(
                    capability.fallback.output,
                    name,
                    fallback=True,
                    setup=setup,
                    instructions=capability.fallback.instructions,
                )
        except Exception as exc:  # whatever refuses it, nothing of it is left
            self.missing.discard(slot.unused)  # it is not on: no output of its to use
            slot.unused = ""
            self._unwire(slot, setup, world)
            if self._output_holder == name:
                self._clear_output(setup)
            if self._output_holder is None:
                self._fall_back(setup)
            raise _Refused(f"{own}: {_why(exc)}", f"{name}: {_why(exc)}") from exc

        slot.activated = True
        slot.deliver = self._deliver(wica, slot)
        self._effects.update(capability.effects)
        self._push_effects()
        if self._started:
            # Activated on a running session: its producer starts now, as `start()` would have.
            await self._start_producer(slot)
        for other in self._slots:
            if own in other.lacks and not set(other.lacks) - self._active_names():
                other.error, other.lacks = "", ()  # off, with nothing wrong any more

    async def _deactivate(self, slot: _Slot, *, fall_back: bool = True) -> None:
        """Take *slot* off the agent (specs/activation.md, "Deactivating"): its producer stopped,
        its running Commands cancelled, its section, guards, Commands and entries removed, the
        output handed to a fallback when it carried it (cleared only, without *fall_back*: a
        switch settles it once), its effects dropped."""
        capability = slot.capability
        cut = False
        if slot.producing and capability.producer is not None:
            try:
                await asyncio.wait_for(capability.producer.stop(), _SHUTDOWN_TIMEOUT_S)
            except asyncio.CancelledError:
                # Cut while its producer stopped (the session closing): it is taken off all the
                # same, so that nothing shows as on with a producer stopping.
                cut = True
            except Exception:
                logger.exception("capability %r failed to stop", slot.name)
        self._take_off(slot, fall_back=fall_back)
        if cut:
            raise asyncio.CancelledError

    def _take_off(self, slot: _Slot, *, fall_back: bool) -> None:
        """``_deactivate`` once the producer is stopped: nothing here waits."""
        capability = slot.capability
        slot.producing = False
        slot.activated = False
        slot.deliver = None
        self.missing.discard(slot.unused)
        slot.unused = ""
        wica = self.wica
        if wica is None:
            if self._output_holder == slot.name:
                self._clear_output(None)
                if fall_back:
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
            if fall_back:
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
        """Cancel each running execution of a Command in *names*, read from the World; the one
        asking for the switch in progress is left to end with it."""
        names = names - {self._asking}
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
                self._output_section = f"{holder}.fallback"
        self._output, self._output_holder = voice, holder
        self._output_is_fallback = fallback

    def _clear_output(self, setup: AgentSetup | None) -> None:
        """Clear the output Command, and a fallback's section with it."""
        holder, section = self._output_holder, self._output_section
        self._output, self._output_holder, self._output_is_fallback = None, None, False
        self._output_section = None
        if setup is None or holder is None:
            return
        try:
            setup.set_output_command(None)
        except ValueError:
            logger.exception("clearing the output Command failed")
        if section is not None:
            try:
                setup.remove_prompt_section(section)
            except ValueError:
                logger.exception("removing the fallback's section failed")

    def _fall_back(self, setup: AgentSetup | None) -> None:
        """With no output Command, the first activated capability's fallback, when there is one;
        none while the external agent says the replies itself."""
        if self._agent_speaks():
            return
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
                    self.missing.append(f"{slot.name}: {_why(exc)}")
                return

    def _agent_speaks(self) -> bool:
        """Whether the external agent says the replies itself."""
        agent = self.external_agent
        return agent is not None and agent.current_reply_mode == "audio"

    def _push_effects(self) -> None:
        if self.latency is not None:
            self.latency.set_effects(
                self._effects, output_command=self.output_command_name
            )

    @staticmethod
    def _deliver(wica: Wica, slot: _Slot) -> Deliver:
        """``deliver(key, value)``: ``world.update`` for the capability's own keys only (another
        is logged and dropped), only while the agent runs (``world.update`` raises while it is
        stopped; a perception before start or after teardown is dropped), and only while *slot*
        is on with this very ``deliver``: a producer that delivers after its capability was turned
        off (a recognizer's last words) is dropped, its entries being gone."""
        name, keys = slot.name, frozenset(slot.keys)

        def deliver(key: str, value: Any) -> None:
            if slot.deliver is not deliver:
                return
            if key not in keys:
                logger.warning(
                    "capability %r delivered %r, which it did not declare; dropped",
                    name,
                    key,
                )
                return
            if wica.is_running:
                # WICA carries the caller's context into the trigger and the listeners: none of
                # the producer's, so the agent's reaction is not logged as it (specs/logging.md).
                with outside_component():
                    try:
                        wica.world.update(key, value)
                    except (KeyError, RuntimeError):
                        # Turned off, or the agent stopped, between the checks and the write.
                        logger.debug("capability %r delivered %r too late", name, key)

        return deliver

    # --- The switch ------------------------------------------------------------------------------

    def prepare_embodiment(self, name: str) -> Outcome:
        """Make the body *name* ready: entered, what is its own built and held, nothing of it on
        the agent (specs/embodiment-switch.md, "Making a body ready"). A refusal is a sentence."""
        return self._run(
            self.aprepare_embodiment(name),
            "aprepare_embodiment",
            default=Outcome(False, "the session is closed"),
        )

    def plan_embodiment_switch(
        self, name: str, *, force: bool = False
    ) -> EmbodimentSwitchPlan:
        """What a switch to *name* would do, computed now and changing nothing
        (specs/embodiment-switch.md, "The plan")."""
        return self._run(
            self.aplan_embodiment_switch(name, force=force),
            "aplan_embodiment_switch",
            default=EmbodimentSwitchPlan(
                self.embodiment_name, name, problems=("the session is closed",)
            ),
        )

    def switch_embodiment(
        self,
        name: str,
        *,
        by: By = "app",
        force: bool = False,
        wait_s: float = 10.0,
    ) -> Outcome:
        """Make *name* the agent's body: prepared when it is not ready, then the plan computed,
        checked and applied at once (specs/embodiment-switch.md, "Applying it"). *force* passes a
        capability's refusal to be turned off and cancels the Commands the switch would wait for;
        *wait_s* bounds that wait. A refusal is a sentence, nothing changed."""
        return self._run(
            self.aswitch_embodiment(name, by=by, force=force, wait_s=wait_s),
            "aswitch_embodiment",
            default=Outcome(False, "the session is closed"),
        )

    def release_embodiment(self, name: str) -> Outcome:
        """Exit the ready body *name*, which was not switched to. The activated body cannot be
        released."""
        return self._run(
            self.arelease_embodiment(name),
            "arelease_embodiment",
            default=Outcome(False, "the session is closed"),
        )

    def on_embodiment_switch(
        self, callback: Callable[[EmbodimentSwitch], None]
    ) -> Callable[[], None]:
        """Call *callback* on the loop after each switch; returns the call that unsubscribes."""
        self._switch_listeners.append(callback)

        def unsubscribe() -> None:
            if callback in self._switch_listeners:
                self._switch_listeners.remove(callback)

        return unsubscribe

    async def aprepare_embodiment(self, name: str) -> Outcome:
        """``prepare_embodiment``, on the loop. It does not take the session's lock while the body
        enters: the agent goes on with its body meanwhile."""
        if self._closed:
            return Outcome(False, "the session is closed")
        with self._body_task():
            return await self._prepare(name)

    @contextlib.contextmanager
    def _body_task(self) -> Iterator[None]:
        """Record the current task as a preparation or a switch in progress, for ``close``."""
        task = asyncio.current_task()
        if task is None or task in self._body_tasks:
            yield
            return
        self._body_tasks.add(task)
        try:
            yield
        finally:
            self._body_tasks.discard(task)

    async def _prepare(self, name: str) -> Outcome:
        """Make *name* ready (specs/embodiment-switch.md, "Making a body ready"). A body whose
        entry ends once the session is closing is exited again; one whose entry is cancelled (by
        ``close``) is exited too, so that nothing it opened is left connected."""
        body = self._bodies.get(name)
        if body is None:
            return Outcome(False, self._no_body(name))
        if body.state in ("ready", "activated"):
            return Outcome(True, f"{name} is ready")
        if body.lock is None:
            body.lock = asyncio.Lock()
        # Another preparation of this body is running (a body kept ready, getting ready in the
        # background): this one waits for it and takes its outcome, rather than trying again.
        waited = body.lock.locked()
        async with body.lock:
            if body.state in ("ready", "activated"):
                return Outcome(True, f"{name} is ready")
            if self._closed:
                return Outcome(False, "the session is closed")
            if waited and body.error:
                return Outcome(False, f"could not start {name}: {body.error}")
            with in_component(name):
                return await self._aprepare(body)

    async def _aprepare(self, body: _Body) -> Outcome:
        """``aprepare_embodiment`` once *body*'s lock is held, working for it. Cancelled, it leaves
        the body defined and exited."""
        try:
            return await self._make_ready(body)
        except asyncio.CancelledError:
            body.state = "defined"
            await self._exit_entered(body)
            raise

    async def _make_ready(self, body: _Body) -> Outcome:
        """Enter *body* and build what is its own."""
        name = body.name
        body.state, body.error = "preparing", ""
        label = _label(name, body.embodiment)
        logger.info(
            "Getting %s ready%s",
            label,
            " in the background" if body.keep_ready and not self._switching else "",
        )
        began = time.monotonic()
        await self._exit_entered(body)  # what a release cut short left open
        failed = await self._abefore_enter(body)
        before = len(body.embodiment.missing)
        try:
            await body.embodiment.enter()
        except asyncio.CancelledError:
            body.entered = True  # in part: what it opened is closed by its exit
            raise
        except Exception as exc:  # noqa: BLE001 - a body that cannot be entered costs nothing
            body.state, body.error = "defined", _why(exc)
            logger.info("%s not ready: %s", name, exc)
            return Outcome(False, f"could not start {name}: {_why(exc)}")
        self._mute_microphones(body.embodiment)
        body.entry += 1
        body.entered = True
        for line in body.lacking:
            self.missing.discard(line)
        body.lacking.clear()
        # Its own lines, named after it: another body is the agent's (specs/session.md, "What
        # the session logs").
        for line in body.embodiment.missing[before:]:
            self.missing.append(
                f"{name}: {line}", Problem("body", name, line, partial=True)
            )
            body.lacking.append(f"{name}: {line}")
        if self._closed:
            body.state, body.entered = "defined", False
            await _bounded(body.embodiment.exit(), "exit", timeout=_EXIT_TIMEOUT_S)
            return Outcome(False, "the session is closed")
        # Whole even when this is cancelled: a body half built could not be built again.
        building = asyncio.create_task(self._hold_built(body, skip=failed))
        try:
            await asyncio.shield(building)
        except asyncio.CancelledError:
            await asyncio.wait({building})
            raise
        body.state = "ready"
        if self.embodiment_name is not None:
            self._body_said(body)
        logger.info("%s ready (%s)", name, _took(began))
        return Outcome(True, f"{name} is ready")

    async def _hold_built(self, body: _Body, *, skip: set[str]) -> None:
        """Build and hold what is *body*'s, the first time; at a later entry only the definitions
        still not built, as when a device that failed to open now does."""
        definition = body.definition
        built = self._build_body(
            body,
            wanted=set(),
            suspended={},
            skip=skip,
            allowed=None
            if definition is None
            else {d.name for d in (*definition.capabilities, *definition.ready)}
            | set(definition.suspended),
            again=body.built,
        )
        body.built = True
        for item in built:
            await self._ahold(item, activate=item.wanted)

    def _body_said(self, body: _Body) -> None:
        """Take off the line saying that *body* did not start."""
        self.missing.discard(body.line)
        body.line = ""

    async def arelease_embodiment(self, name: str) -> Outcome:
        """``release_embodiment``, on the loop."""
        if self._closed:
            return Outcome(False, "the session is closed")
        body = self._bodies.get(name)
        if body is None:
            return Outcome(False, self._no_body(name))
        if body.state == "activated":
            return Outcome(False, f"{name} is the activated body")
        if self._switching:
            # The body may be the switch's target, about to be started and activated.
            return Outcome(False, f"cannot release {name}: a switch is in progress")
        if body.state == "preparing":
            return Outcome(False, f"cannot release {name}: it is getting ready")
        if body.state != "ready" and not body.entered:
            return Outcome(True, f"{name} is not ready")
        with self._body_task():
            await self._exit_body(body)
        logger.info("%s shut down", name)
        return Outcome(True, f"{name} is stopped")

    async def aplan_embodiment_switch(
        self, name: str, *, force: bool = False
    ) -> EmbodimentSwitchPlan:
        """``plan_embodiment_switch``, on the loop."""
        return self._plan(name, force=force, switching=self._switching)

    def _no_body(self, name: str) -> str:
        why = self.unavailable_bodies.get(name)
        if why is not None:
            return f"{name} is not available: {why}"
        return f"there is no body named {name}"

    def _needs_rebind(self, slot: _Slot, body: _Body) -> bool:
        """Whether *slot* must be given *body*'s devices before it is on with it."""
        return (
            slot.body is None
            and bool(type(slot.capability).needs)
            and slot.bound != (body.name, body.entry)
        )

    @staticmethod
    def _changeable(slot: _Slot) -> bool:
        """Whether *slot* can be given another body's devices: its class implements ``rebind``, or
        it can be built again from its definition."""
        return _rebinds(slot.capability) or slot.definition is not None

    def _misfit(self, slot: _Slot, target: _Body) -> str | None:
        """Why *slot*, which belongs to no body, cannot run with *target*; ``None`` when it can."""
        if slot.body is not None:
            return None
        why = slot.not_for(target.name) or misfit(
            slot.capability, target.embodiment, target.name
        )
        if (
            why is None
            and self._needs_rebind(slot, target)
            and not self._changeable(slot)
        ):
            why = _CANNOT_CHANGE
        return why

    def _plan(self, name: str, *, force: bool, switching: bool) -> EmbodimentSwitchPlan:
        """The plan of a switch to *name*, from what the session holds now."""
        source = self.embodiment_name
        target = self._bodies.get(name)
        if target is None:
            return EmbodimentSwitchPlan(source, name, problems=(self._no_body(name),))
        refusals: list[str] = []
        if target.state != "ready" and name != source:
            refusals.append(f"{name} is not ready")
        if switching:
            refusals.append("another switch is in progress")
        if self.external_agent is not None and name != source:
            refusal = self._agent_refusal(target)
            if refusal:
                refusals.append(refusal)
        records = []
        for slot in self._slots:
            capability = slot.capability
            refusal = None
            if slot.activated:
                try:
                    refusal = capability.refuses_deactivation()
                except Exception:
                    logger.exception(
                        "asking %r whether it can be turned off failed", slot.name
                    )
            records.append(
                CapabilityRecord(
                    name=slot.name,
                    own_name=capability.name,
                    kind=kind_of(capability),
                    body=slot.body,
                    activated=slot.activated,
                    suspended=slot.suspended,
                    pinned=slot.pinned,
                    misfit=self._misfit(slot, target),
                    rebind=self._needs_rebind(slot, target),
                    requires=tuple(capability.requires),
                    commands=tuple(slot.commands),
                    voice=capability.output is not None,
                    refusal=refusal,
                    embodiments=slot.embodiments,
                )
            )
        return plan_switch(
            source,
            BodyRecord(name, target.state, tuple(target.own_on)),
            records,
            output_holder=self._output_holder,
            output_is_fallback=self._output_is_fallback,
            output_command=self.output_command_name,
            agent_voice=self._agent_speaks(),
            stands_for=self._stands_for,
            refusals=refusals,
            force=force,
        )

    def _agent_refusal(self, target: _Body) -> str | None:
        """Why the external agent cannot change to *target*: a slot it needs that the body does not
        fill with a device of its kind, or the agent's own refusal (specs/embodiment-switch.md,
        "With an external agent")."""
        agent = self.external_agent
        assert agent is not None
        definition = self._agent_definition
        if definition is not None:
            devices = target.embodiment.devices
            for slot, kind in definition.type.needs(definition.settings).items():
                if not isinstance(devices.get(slot), kind):
                    return f"the agent needs a {slot}; {target.name} has none activated"
        try:
            return agent.refuses_embodiment(target.embodiment)
        except Exception as exc:  # noqa: BLE001 - an agent that cannot answer refuses
            return f"the agent: {_why(exc)}"

    async def aswitch_embodiment(
        self,
        name: str,
        *,
        by: By = "app",
        force: bool = False,
        wait_s: float = 10.0,
        command: str | None = None,
    ) -> Outcome:
        """``switch_embodiment``, on the loop. *command* names the Command that asks, when one
        does: the switch neither waits for it nor cancels it, since it ends with the switch.

        The switch runs in a task of the session's: cancelling this call undoes it until it is
        committed, and past that lets it end whole (specs/embodiment-switch.md, "Cancelling a
        switch")."""
        if self._closed:
            return Outcome(False, "the session is closed")
        if name == self.embodiment_name:
            return Outcome(True, f"{name} is already your body")
        if name not in self._bodies:
            return Outcome(False, self._no_body(name))
        if self._switching:
            return Outcome(False, "another switch is in progress")
        self._switching, self._committed, self._asking = True, False, command
        self._too_late = False
        task = asyncio.create_task(
            self._switch(name, by=by, force=force, wait_s=wait_s)
        )
        self._body_tasks.add(task)
        task.add_done_callback(self._body_tasks.discard)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.done():
                pass
            elif self._committed:
                self._too_late = True
            else:
                logger.info("Switch to %s cancelled", name)
                task.cancel()
            raise

    async def _switch(
        self, name: str, *, by: By, force: bool, wait_s: float
    ) -> Outcome:
        """The switch itself: tried, then what surrounds it: the target connected again when it
        was ready and does not start, released when the switch is refused or cancelled, the bodies'
        ends, the listeners (specs/embodiment-switch.md, "Applying it")."""
        logger.info("Switching to %s (asked by the %s)", name, by)
        target = self._bodies[name]
        # A body this switch makes ready is released again when it refuses
        # (specs/embodiment-switch.md, "Making a body ready").
        ready_before = target.state == "ready"
        keep = ready_before or target.keep_ready
        try:
            tried = await self._try_switch(target, force=force, wait_s=wait_s)
            if isinstance(tried, _NotStarted) and ready_before:
                # Ready said it was connected once: its link may have dropped since.
                logger.info(
                    "%s did not start (%s): connecting it again", name, tried.why
                )
                await self._exit_body(target)
                tried = await self._try_switch(target, force=force, wait_s=wait_s)
            if isinstance(tried, _NotStarted):
                # Not left ready, which it is not: preparing it next really connects.
                await self._exit_body(target)
                target.error = tried.why
                tried = Outcome(False, f"could not start {name}: {tried.why}")
            if isinstance(tried, Outcome):
                logger.info("Switch to %s refused: %s", name, tried.message)
                await self._let_go(target, keep=keep)
                return tried
            plan, lines = tried.plan, tried.lines
            await self._ends(tried.source, target, was_started=tried.was_started)
        except asyncio.CancelledError:
            if not self._committed:
                await self._let_go(target, keep=keep)
            raise
        finally:
            self._switching, self._asking = False, None
        message = self._switched(plan, lines)
        logger.info("%s", message)
        event = EmbodimentSwitch(
            plan.source, name, by, plan, message, cancelled=self._too_late
        )
        for callback in list(self._switch_listeners):
            try:
                callback(event)
            except Exception:
                logger.exception("an embodiment-switch listener failed")
        return Outcome(True, message)

    async def _try_switch(
        self, target: _Body, *, force: bool, wait_s: float
    ) -> _Applied | _NotStarted | Outcome:
        """One try at a switch to *target*: made ready, planned, started, waited for, applied
        (specs/embodiment-switch.md, "Applying it", steps 1 to 4). An ``Outcome`` is a refusal."""
        name = target.name
        prepared = await self._prepare(name)
        if not prepared.done:
            return prepared
        async with self._locked():
            if self._closed:
                return Outcome(False, "the session is closed")
            plan = self._plan(name, force=force, switching=False)
            if plan.ok:
                logger.info("Switch plan: %s", _describe(plan))
                # Started before the wait, so that what begins during a slow start is still
                # waited for (specs/embodiment-switch.md, "Applying it", step 1).
                began = time.monotonic()
                why = await self._start_body(target)
                if why is not None:
                    return _NotStarted(why)
                target.error = ""
                logger.info("%s started (%s)", name, _took(began))
                waited = [c for c in plan.commands if c != self._asking]
                if waited:
                    logger.info("Waiting for %s before switching", ", ".join(waited))
                running = await self._wait_for(plan.commands, wait_s, force=force)
                if running:
                    return Outcome(
                        False,
                        f"cannot switch to {name} now: still running: "
                        + ", ".join(running),
                    )
                # Waiting let what ran end: the plan is taken again over what is held.
                plan = self._plan(name, force=force, switching=False)
            if not plan.ok:
                return Outcome(
                    False, f"cannot switch to {name}: " + "; ".join(plan.problems)
                )
            source = self._bodies.get(plan.source or "")
            was_started = self._started
            # From here the agent changes: a cancel cuts nothing any more.
            self._committed = True
            return _Applied(plan, source, was_started, await self._apply(plan))

    async def _let_go(self, target: _Body, *, keep: bool) -> None:
        """Leave *target* as it was before a switch that did not happen: stopped, and exited
        unless *keep*, or when an exit of it was cut short."""
        cut = target.state == "defined" and target.entered
        if cut or (target.state == "ready" and not keep):
            await self._exit_body(target)
        else:
            await self._stop_body(target)

    def _switched(self, plan: EmbodimentSwitchPlan, lines: list[str]) -> str:
        """The outcome's sentence: the body, what is on, what is suspended, what failed."""
        on = [s.name for s in self._slots if s.activated and not s.pinned]
        suspended = [
            f"{s.name} ({s.suspended})" for s in self._slots if s.suspended is not None
        ]
        sentence = f"Your body is now {plan.target}."
        if on:
            sentence += f" On: {', '.join(on)}."
        if suspended:
            sentence += f" Suspended: {', '.join(suspended)}."
        if lines:
            sentence += f" Not turned on: {'; '.join(lines)}."
        return sentence

    def _running(self, names: set[str]) -> list[str]:
        """The Commands of *names* that are running, read from the World, by name."""
        wica = self.wica
        if wica is None or not names:
            return []
        world = wica.world
        found: list[str] = []
        for key in world.keys():  # noqa: SIM118 - the World's own method, not a dict's
            if not key.startswith(_COMMAND_KEY):
                continue
            execution = world.get(key)
            command = getattr(execution, "name", None)
            if command in names and getattr(execution, "state", None) == "running":
                found.append(command)
        return list(dict.fromkeys(found))

    async def _wait_for(
        self, commands: tuple[str, ...], wait_s: float, *, force: bool
    ) -> list[str]:
        """Wait until none of *commands* runs, at most *wait_s*; with *force*, cancel them instead.
        Returns those still running when the wait gave up."""
        names = set(commands) - {self._asking}
        if force:
            if self.wica is not None:
                self._cancel_running(self.wica, names)
            return []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_s
        while True:
            running = self._running(names)
            if not running or loop.time() >= deadline:
                return running
            await asyncio.sleep(_WAIT_POLL_S)

    async def _apply(self, plan: EmbodimentSwitchPlan) -> list[str]:
        """The old body deactivated, then the new one activated, back to back
        (specs/embodiment-switch.md, "Applying it", steps 3 and 4). Returns a line per capability
        that could not be turned on. Never raises for one capability."""
        source = self._bodies.get(plan.source or "")
        target = self._bodies[plan.target]
        slots = {s.name: s for s in self._slots}
        leaving = {*plan.deactivated, *plan.suspended, *plan.rebound}
        # A capability's voice, not a fallback: what decides an external agent's reply mode.
        voice = plan.output is not None
        lines: list[str] = []

        # The old body deactivated: producers stopped, then what goes taken off.
        logger.info("Deactivating %s", plan.source or "no body")
        for name in leaving:
            await self._stop_producer(slots[name])
        if source is not None:
            source.own_on = list(plan.deactivated)
        for slot in reversed(self._slots):
            if slot.name in plan.deactivated or slot.name in plan.suspended:
                await self._deactivate(slot, fall_back=False)
            if slot.name in plan.suspended:
                slot.suspended = plan.suspended[slot.name]
            elif slot.name in plan.still_suspended:
                slot.suspended = plan.still_suspended[slot.name]

        # The new body activated.
        logger.info("Activating %s", plan.target)
        if source is not None:
            source.state = "ready"
        target.state = "activated"
        self.embodiment = target.embodiment
        self.embodiment_name = target.name
        for body in self._bodies.values():
            if body is target or body.state == "ready":
                self._body_said(body)
        self._set_persona()
        was_started = self._started
        await self._change_agent(target, voice=voice)
        for name in plan.rebound:
            slot = slots[name]
            try:
                await self._bind(slot, target)
            except _StartFailed as failed:
                lines.append(failed.sentence)  # off, not waiting for a body
                continue
            except Exception as exc:
                logger.exception("rebinding %r failed", name)
                await self._deactivate(slot, fall_back=False)
                slot.suspended = f"could not change body: {_why(exc)}"
                lines.append(f"{name}: could not change body: {_why(exc)}")
                continue
            if self._started and slot.activated and not slot.producing:
                try:
                    await self._start_producer(slot)
                except _StartFailed as failed:
                    lines.append(failed.sentence)
        for name in (*plan.activated, *plan.resumed):
            slot = slots[name]
            if self._needs_rebind(slot, target):
                try:
                    await self._bind(slot, target)
                except Exception as exc:
                    logger.exception("rebinding %r failed", name)
                    slot.suspended = f"could not change body: {_why(exc)}"
                    lines.append(f"{name}: could not change body: {_why(exc)}")
                    continue
            try:
                await self._activate(slot)
            except _Refused as refused:
                lines.append(refused.sentence)
                if isinstance(refused, _StartFailed):
                    slot.suspended = None  # off, not waiting for a body
                elif slot.body is None:
                    slot.suspended = refused.sentence
                continue
            slot.suspended = None
        if self._started and not was_started:
            # The agent started at this switch, having failed to with the session: what stayed on
            # starts with it.
            for slot in list(self._slots):
                if slot.activated and not slot.producing:
                    try:
                        await self._start_producer(slot)
                    except _StartFailed as failed:
                        lines.append(failed.sentence)
        if self._output_is_fallback and (
            self._agent_speaks()
            or (self.external_agent is not None and not self._started)
        ):
            # The agent says the replies itself now, or, not started, chooses by what it was
            # given: a fallback is not a voice.
            self._clear_output(self._setup() if self.wica is not None else None)
        if self._output_holder is None:
            self._fall_back(self._setup() if self.wica is not None else None)
        self._push_effects()
        return lines

    async def _stop_producer(self, slot: _Slot) -> None:
        producer = slot.capability.producer
        if slot.producing and producer is not None:
            try:
                with in_component(_component(slot)):
                    await asyncio.wait_for(producer.stop(), _SHUTDOWN_TIMEOUT_S)
            except Exception:
                logger.exception("capability %r failed to stop", slot.name)
        slot.producing = False

    async def _change_agent(self, target: _Body, *, voice: bool) -> None:
        """The external agent changes body, and what it does the job of is read again."""
        agent = self.external_agent
        if agent is None or self.wica is None:
            return
        context = ExternalAgentContext(
            wica=self.wica,
            embodiment=target.embodiment,
            loop=self.loop,
            latency=self.latency,
            base_dir=self._base_dir,
            voice=voice,
        )
        definition = self._agent_definition
        if _changes_embodiment(agent):
            self.missing.discard(self._agent_unchanged)
            self._agent_unchanged = ""
            try:
                await agent.change_embodiment(context)
            except Exception as exc:
                logger.exception("the agent could not change body")
                self._agent_unchanged = f"Agent: {_why(exc)}"
                self.missing.append(
                    self._agent_unchanged,
                    Problem("agent", _AGENT, _why(exc), partial=True),
                )
        elif definition is not None and definition.type.needs(definition.settings):
            # Without code of its own, an agent that reads a device is built again over the new
            # body (specs/embodiment-switch.md, "With an external agent").
            await self._rebuild_agent(agent, context)
            return
        now = agent.stands_for_now()
        if now is not None:
            self._stands_for = tuple(now)

    async def _bind(self, slot: _Slot, body: _Body) -> None:
        """Give *slot* the devices of *body*, through its ``rebind``; its section and its output
        are set again from what it is now. Raises when it cannot."""
        if not _rebinds(slot.capability):
            await self._rebuild(slot, body)
            return
        capability = slot.capability
        await capability.rebind(self._context(body.embodiment))
        slot.bound = (body.name, body.entry)
        if not slot.activated or self.wica is None:
            return
        capability = slot.capability
        setup = self._setup()
        if slot.section and capability.instructions.strip():
            setup.update_prompt_section(slot.name, capability.instructions)
        if self._output_holder == slot.name and capability.output is not None:
            setup.set_output_command(capability.output)
            self._output = capability.output
        self._effects.update(capability.effects)

    async def _rebuild(self, slot: _Slot, body: _Body) -> None:
        """Build *slot*'s capability again from its definition over *body*, the fallback of a class
        without ``rebind`` (specs/embodiment-switch.md, "Without `rebind`: built again"): taken off
        when it is on, built under the same name, put on again. Raises when it cannot; it is then
        left off, the caller suspending it."""
        definition = slot.definition
        if definition is None:
            raise RuntimeError(_CANNOT_CHANGE.removeprefix("cannot change body: "))
        if slot.activated:
            was_on = True
            await self._deactivate(slot, fall_back=False)
        else:
            was_on = False
            await self._stop_producer(slot)
        capability = definition.type.from_definition(
            definition.name, definition.settings, self._context(body.embodiment)
        )
        slot.capability = capability
        slot.bound = (body.name, body.entry)
        for entry in capability.entries:
            if entry.display_fn is not None:
                self._labels[entry.key] = entry.display_fn
        if was_on:
            try:
                await self._activate(slot)
            except _StartFailed:
                raise
            except _Refused as refused:
                raise RuntimeError(refused.sentence) from refused

    async def _rebuild_agent(
        self, old: ExternalAgent, context: ExternalAgentContext
    ) -> None:
        """Build the external agent again over the new body in *context*, the fallback of a class
        without ``change_embodiment`` (specs/embodiment-switch.md, "With an external agent"): its
        own capabilities taken off and it stopped; built over the same ``Wica``; the persona and
        every capability that is on wired into it; its own capabilities replaced and put on; started
        when the session was. A failure is one ``Agent:`` line and no agent running: the old one kept,
        stopped, when the new one was not built."""
        definition = self._agent_definition
        assert definition is not None
        own = [
            slot
            for capability in old.capabilities()
            if (slot := self._slot(f"agent.{capability.name}")) is not None
        ]
        for slot in own:
            await self._deactivate(slot, fall_back=False)
        if self._started:
            try:
                await asyncio.wait_for(old.stop(), _SHUTDOWN_TIMEOUT_S)
            except Exception:
                logger.exception("stopping the agent failed")
        try:
            agent = definition.type.from_definition(definition.settings, context)
        except Exception as exc:
            logger.exception("building the agent again failed")
            self._no_agent(f"could not change body: {_why(exc)}")
            return
        self.external_agent = agent
        self._stands_for = definition.type.stands_for(definition.settings)
        self._set_persona()
        for slot in self._slots:
            if slot.activated:
                self._rewire(slot, agent)
        if self._output is not None:
            self._rewire_output(agent)
        for capability in agent.capabilities():
            slot = self._slot(f"agent.{capability.name}")
            if slot is None:
                continue
            slot.capability = capability
            for entry in capability.entries:
                if entry.display_fn is not None:
                    self._labels[entry.key] = entry.display_fn
            try:
                await self._activate(slot)
            except _StartFailed:
                pass  # its line is there
            except _Refused as refused:
                self._refused_line(slot, refused.line)
        if self._start_asked:
            assert self.wica is not None
            self.wica.start()  # stopped when the first agent failed to start; else no effect
            try:
                await agent.start()
            except Exception as exc:
                logger.exception("starting the agent again failed")
                self._no_agent(f"could not change body: {_why(exc)}")
                if not self._started:
                    self.wica.stop()
                return
            self._started = True
        if self.agent_down:
            self.missing.discard(f"Agent: {self.agent_down}")
            self.agent_down = ""
        now = agent.stands_for_now()
        if now is not None:
            self._stands_for = tuple(now)

    def _rewire(self, slot: _Slot, setup: AgentSetup) -> None:
        """Wire the activated *slot* into a new agent: its Commands, guards and section; its
        entries are the World's and stay. One the agent refuses is taken off, with its line."""
        capability = slot.capability
        try:
            for command in capability.commands:
                setup.register_command(command)
            for index, guard in enumerate(capability.guards):
                setup.add_response_guard(guard, name=f"{slot.name}:{index}")
            if slot.section:
                setup.add_prompt_section(slot.name, capability.instructions)
        except ValueError as exc:
            self._refused_line(slot, f"{capability.name}: {_why(exc)}")
            slot.activated = False
            slot.deliver = None
            assert self.wica is not None
            self._unwire(slot, setup, self.wica.world)

    def _rewire_output(self, setup: AgentSetup) -> None:
        """Give a new agent the output Command, and a fallback's section with it."""
        holder = self._slot(self._output_holder or "")
        self._output_section = None
        try:
            setup.set_output_command(self._output)
            fallback = holder.capability.fallback if holder is not None else None
            if (
                self._output_is_fallback
                and fallback is not None
                and fallback.instructions.strip()
            ):
                setup.add_prompt_section(
                    f"{self._output_holder}.fallback", fallback.instructions
                )
                self._output_section = f"{self._output_holder}.fallback"
        except ValueError as exc:
            self.missing.append(
                f"Agent: {_why(exc)}", Problem("agent", _AGENT, _why(exc), partial=True)
            )

    async def _ends(
        self, source: _Body | None, target: _Body, *, was_started: bool
    ) -> None:
        """The bodies' own ends, side by side: the old body's ``on_deactivation``, its stop and its
        exit, the new body's ``on_activation`` (specs/embodiment-switch.md, "Applying it", step
        5). Before the session starts there are no hooks: no body has been activated yet, and
        ``start`` runs ``on_activation`` of the body activated then. A body kept ready is stopped
        and stays ready, not exited ("A body kept ready"). *was_started*: whether the old body was
        the agent's, which it was not when the agent started at this very switch."""
        hooks = self._started

        async def old() -> None:
            if source is None:
                return
            if was_started:
                with in_component(source.name):
                    await _bounded(
                        source.embodiment.on_deactivation(), "on_deactivation"
                    )
            if source.keep_ready:
                await self._stop_body(source)
            else:
                await self._exit_body(source)

        async def new() -> None:
            if hooks:
                with in_component(target.name):
                    await _bounded(target.embodiment.on_activation(), "on_activation")

        await asyncio.gather(old(), new())

    async def _start_body(self, body: _Body) -> str | None:
        """Start *body*, entered, unless it runs already; bounded. ``None`` once it runs, else
        why it did not start."""
        if body.started:
            return None
        with in_component(body.name):
            return await self._start_entered(body)

    async def _start_entered(self, body: _Body) -> str | None:
        """``_start_body``, working for *body*."""
        try:
            await asyncio.wait_for(body.embodiment.start(), _START_TIMEOUT_S)
        except asyncio.CancelledError:
            await self._stop_body(body, force=True)
            raise
        except TimeoutError:
            await self._stop_body(body, force=True)
            return f"it did not start within {_START_TIMEOUT_S:g} s"
        except Exception as exc:
            logger.exception("starting %r failed", body.name)
            # What the start brought up before it raised is stopped, as after a timeout.
            await self._stop_body(body, force=True)
            return _why(exc)
        body.started = True
        return None

    async def _stop_body(self, body: _Body, *, force: bool = False) -> None:
        """Stop *body* when it was started (or, with *force*, a start that was cut short); bounded,
        a failure logged."""
        if not (body.started or force):
            return
        # Until it has stopped: a stop cut short is asked again.
        body.started = True
        with in_component(body.name):
            await _bounded(body.embodiment.stop(), "stop", timeout=_EXIT_TIMEOUT_S)
        body.started = False

    async def _exit_body(self, body: _Body) -> None:
        """Stop *body*, then exit it, which nothing on the agent reads any more; bounded."""
        if body.lock is None:
            body.lock = asyncio.Lock()
        async with body.lock:
            body.state = "defined"
            await self._exit_entered(body)

    async def _exit_entered(self, body: _Body) -> None:
        """``_exit_body`` once *body*'s lock is held; nothing for a body not entered."""
        await self._stop_body(body)
        if not body.entered:
            return
        with in_component(body.name):
            await _bounded(body.embodiment.exit(), "exit", timeout=_EXIT_TIMEOUT_S)
        # Not before: an exit cut short leaves it entered, to be exited again.
        body.entered = False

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
        return tuple(s.held(self.embodiment_name) for s in self._slots)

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
        """The activated capability that is a *kind* (``HearingCapability``), else the first held
        that is, else ``None``: how a UI that did not build it reaches its parts. A switch of body
        may change which one is on: ask again at each use."""
        found = [s for s in list(self._slots) if isinstance(s.capability, kind)]
        on = next((s for s in found if s.activated), found[0] if found else None)
        return cast(C, on.capability) if on is not None else None

    @property
    def can_mute(self) -> bool:
        """Whether the body in use has a microphone, for a page to show its mute button."""
        body = self.embodiment
        return body is not None and bool(_microphones(body))

    def mute(self, muted: bool) -> None:
        """Mute the microphone, or unmute it, from any thread: on every body held, so a switch lets
        no word through. Whatever reads one hears silence (specs/device.md, "Muting the
        microphone")."""
        with self._mute_lock:
            self.muted = muted
            for body in list(self._bodies.values()):
                for microphone in _microphones(body.embodiment):
                    microphone.muted = muted

    def _mute_microphones(self, embodiment: Embodiment) -> None:
        """Give *embodiment*, just entered, the mute's state, before anything reads it: until then
        its devices may change."""
        with self._mute_lock:
            for microphone in _microphones(embodiment):
                microphone.muted = self.muted

    # --- Running ---------------------------------------------------------------------------------

    def start(self) -> None:
        """Start the agent, then each activated capability's producer with its ``deliver``, in the
        order added, on the loop. Without an agent nothing starts, there being nothing to consume
        what the producers deliver. A producer that raises turns its capability off, with its line;
        the next still starts. The bodies kept ready are made ready in the background all the same, with an
        agent or without one, or one that failed to start: the session runs, and can switch."""
        self._off_loop("start()")
        if self._closed or self._started:
            return  # a second start starts nothing twice
        try:
            self._start_agent()
        finally:
            # The bodies kept ready, made ready in the background: the session runs meanwhile
            # (specs/embodiment-switch.md, "A body kept ready").
            asyncio.run_coroutine_threadsafe(self._prepare_kept(), self.loop).result()

    def _start_agent(self) -> None:
        """``start`` but the bodies kept ready: the agent, the producers, the starting body's
        ``on_activation``."""
        if self.wica is None:
            return
        logger.info("Starting the agent and the capabilities")
        self._start_asked = True
        with in_component(_AGENT):
            self.wica.start()
        agent = self.external_agent
        if agent is not None:
            try:
                with in_component(_AGENT):
                    asyncio.run_coroutine_threadsafe(agent.start(), self.loop).result()
            except Exception as exc:  # noqa: BLE001 - the session runs on, without an agent
                self._no_agent(_why(exc))
                self.wica.stop()
                return
            notice = agent.notice()
            if notice:
                self.missing.append(
                    f"Agent: {notice}", Problem("agent", _AGENT, notice, partial=True)
                )
        asyncio.run_coroutine_threadsafe(self._start_producers(), self.loop).result()
        if self.embodiment is not None:
            # The starting body is the agent's now (specs/embodiment-switch.md, "The hooks").
            with in_component(self.embodiment_name or APP):
                asyncio.run_coroutine_threadsafe(
                    _bounded(self.embodiment.on_activation(), "on_activation"),
                    self.loop,
                ).result()

    async def _prepare_kept(self) -> None:
        """Start making each defined body kept ready ready, without waiting for it."""
        for body in self._bodies.values():
            if body.keep_ready and body.state == "defined":
                task = asyncio.create_task(self._prepare_kept_one(body.name))
                self._preparing.add(task)
                task.add_done_callback(self._preparing.discard)

    async def _prepare_kept_one(self, name: str) -> Outcome:
        outcome = await self.aprepare_embodiment(name)
        if not outcome.done:
            logger.warning("%s is not kept ready: %s", name, outcome.message)
        return outcome

    def _no_agent(self, why: str) -> None:
        """No agent runs, for *why*: its banner line, and what the page says first."""
        if self.agent_down:
            self.missing.discard(f"Agent: {self.agent_down}")
        self.agent_down = why
        self.missing.append(f"Agent: {why}", Problem("agent", _AGENT, why))

    def _refused_line(self, slot: _Slot, line: str, *, partial: bool = False) -> None:
        """The banner line of *slot*, refused by the agent or used in part."""
        reason = line.removeprefix(f"{slot.capability.name}: ")
        self.missing.append(
            line,
            Problem("capability", slot.name, reason, body=slot.body, partial=partial),
        )

    def problems(self) -> tuple[Problem, ...]:
        """What is not working now, by part: each line of ``missing``, a line the session did not
        add being about the app, then what is wrong with the parts that are not on. A problem of
        a body, or of a body's own capability, is active while that body is the one in use, or
        the one the session tried to start with while there is none."""
        current = self.embodiment_name or self._start_name
        found: list[Problem] = []
        for line in list(self.missing):
            about = self.missing.about.get(line) or Problem("app", "", line)
            of = about.part if about.kind == "body" else about.body
            held = self._bodies.get(about.part) if about.kind == "body" else None
            if held is not None and not about.partial:
                if held.error:
                    about = replace(about, reason=held.error)  # the last try's
                elif held.state == "ready":
                    about = replace(about, reason="it is ready now", ready=True)
                elif held.state == "defined":
                    # Made ready since, and stopped again: the launch's reason is an old one.
                    about = replace(about, reason="it is stopped now", ready=True)
            found.append(
                replace(about, active=about.active and (of is None or of == current))
            )
        found.extend(self._quiet)
        said = {p.part for p in found if p.kind == "body" and not p.partial}
        found.extend(
            Problem("body", b.name, b.error, retry=True, active=False)
            for b in list(self._bodies.values())
            if b.error and b.name not in said
        )
        return tuple(dict.fromkeys(found))

    def waiting(self) -> tuple[str, ...]:
        """With no body in use, what the file turns on and comes on with one: the capabilities of
        the body that did not start, then those that need a body."""
        if self.embodiment_name is not None:
            return ()
        first = self._bodies.get(self._start_name)
        own = first.first_on or () if first is not None else ()
        needy = (
            n for n, why in list(self._unbuilt.items()) if why and n in self._wanted
        )
        # Built with a body made ready and not used: held, and waiting all the same.
        held = (s.name for s in list(self._slots) if s.suspended is not None)
        return tuple(dict.fromkeys((*own, *needy, *held)))

    async def _start_producers(self) -> None:
        async with self._locked():
            self._started = True
            on = [slot for slot in self._slots if slot.activated]
            for slot in on:
                if slot.activated:  # not turned off with one it requires
                    with contextlib.suppress(_StartFailed):
                        await self._start_producer(slot)
            off = [slot.name for slot in on if not slot.activated]
        for name in off:
            self._changed(Change(name, False, "app", at_start=True))

    async def _start_producer(self, slot: _Slot) -> None:
        """Start *slot*'s producer with its ``deliver``. One that raises turns its capability off,
        with what requires it, and raises ``_StartFailed``: nothing shows as on while it is not
        working. It can be turned on again."""
        producer = slot.capability.producer
        if producer is None or slot.deliver is None:
            return
        try:
            with in_component(_component(slot)):
                await producer.start(slot.deliver)
        except asyncio.CancelledError:
            # Cut while starting (the session closing): stopped all the same, a half-started one
            # releasing there, and off. Nothing shows as on while it is not working.
            slot.producing = True
            await self._deactivate(slot)
            raise
        except Exception as exc:
            logger.exception("capability %r failed to start", slot.name)
            # Stopped all the same: a half-started one releases there.
            slot.producing = True
            why = _reason(exc)
            dropped = await self._turn_off_failed(slot, why)
            sentence = f"{slot.name} could not start: {why}"
            if dropped:
                sentence += f" (off with it: {', '.join(dropped)})"
            raise _StartFailed(slot.line, sentence) from exc
        slot.producing = True
        slot.error = ""

    async def _turn_off_failed(self, slot: _Slot, why: str) -> list[str]:
        """Turn *slot* off, whose start failed for *why*, and each capability that requires it,
        until nothing more does; returns those. One banner line: the first's. Only what needs
        *slot*: at a switch, what another capability requires may be coming on next."""
        slot.error = why
        slot.line = f"{_component(slot)}: could not start: {why}"
        with in_component(_component(slot)):
            self.missing.append(
                slot.line,
                Problem(
                    "capability",
                    slot.name,
                    why,
                    body=slot.body,
                    retry=not slot.pinned,  # a pinned one has no box to tick again
                ),
            )
        await self._deactivate(slot)
        lost = {slot.capability.name}
        dropped: list[str] = []
        while True:
            gone = lost - self._active_names()
            other = next(
                (
                    s
                    for s in self._slots
                    if s.activated and gone.intersection(s.capability.requires)
                ),
                None,
            )
            if other is None:
                return dropped
            other.lacks = tuple(r for r in other.capability.requires if r in gone)
            other.error = f"needs {', '.join(other.lacks)}, which could not start"
            await self._deactivate(other)
            lost.add(other.capability.name)
            dropped.append(other.name)

    def close(self) -> None:
        """Tear down in dependency order: the agent, each running producer in reverse order, the
        body, then the loop. The producers stop before the body exits, since what they read is the
        body's. Each step is isolated and bounded: one that raises or hangs is logged and the rest
        still run. A second call does nothing. Never call it from the loop's own thread.

        A preparation or a switch in progress ends first, so that no body is entered behind the
        teardown and none is exited in the middle of a switch (specs/embodiment-switch.md,
        "Closing during a switch")."""
        self._off_loop("close()")
        if self._closed:
            return
        self._closed = True
        logger.info("Closing")
        began = time.monotonic()
        self._run_bounded(
            self._settle_bodies(),
            step="bodies.settle",
            timeout=_SETTLE_TIMEOUT_S + _EXIT_TIMEOUT_S + _SHUTDOWN_TIMEOUT_S,
        )
        if self.external_agent is not None and self._started:
            with in_component(_AGENT):
                self._run_bounded(self.external_agent.stop(), step="agent.stop")
        if self.wica is not None:
            step_began = time.monotonic()
            try:
                with in_component(_AGENT):
                    self.wica.close()
            except Exception:  # one teardown step must not abort the rest
                logger.exception("teardown step 'wica.close' failed")
            else:
                logger.info("Closing: wica.close (%s)", _took(step_began))
        for slot in reversed(self._slots):
            producer = slot.capability.producer
            if producer is not None and slot.producing:
                slot.producing = False
                with in_component(_component(slot)):
                    self._run_bounded(producer.stop(), step=f"{slot.name}.stop")
        # Every body entered exits, the activated one last, after its `on_deactivation` and its
        # stop.
        activated = self._bodies.get(self.embodiment_name or "")
        for body in self._bodies.values():
            if body.entered and body is not activated:
                with in_component(body.name):
                    if body.started:
                        body.started = False
                        self._run_bounded(
                            body.embodiment.stop(),
                            step=f"{body.name}.stop",
                            timeout=_EXIT_TIMEOUT_S,
                        )
                    body.entered = False
                    self._run_bounded(
                        body.embodiment.exit(),
                        step=f"{body.name}.exit",
                        timeout=_EXIT_TIMEOUT_S,
                    )
        if self.embodiment is not None:
            with in_component(self.embodiment_name or APP):
                self._close_activated(activated)
        logger.info("Closed (%s)", _took(began))
        self.loop.call_soon_threadsafe(self.loop.stop)

    def _close_activated(self, activated: _Body | None) -> None:
        """``close``'s last steps: the activated body deactivated, stopped and exited."""
        assert self.embodiment is not None
        if self._started:
            self._run_bounded(
                self.embodiment.on_deactivation(),
                step=f"{self.embodiment_name}.on_deactivation",
                timeout=_HOOK_TIMEOUT_S,
            )
        if activated is None or activated.started:
            if activated is not None:
                activated.started = False
            self._run_bounded(
                self.embodiment.stop(),
                step=f"{self.embodiment_name}.stop",
                timeout=_EXIT_TIMEOUT_S,
            )
        if activated is not None:
            activated.entered = False
        self._run_bounded(
            self.embodiment.exit(),
            step=f"{self.embodiment_name}.exit",
            timeout=_EXIT_TIMEOUT_S,
        )

    async def _settle_bodies(self) -> None:
        """Cancel at once the preparations of bodies kept ready, which nobody waits for; let the
        other preparations, the switches and the changes (an activation, a deactivation, an add,
        a removal) in progress end, up to ``_SETTLE_TIMEOUT_S``, then
        cancel them; and wait for what the cancelled do (a preparation exits the body it was
        entering), up to ``_EXIT_TIMEOUT_S``."""
        kept = {t for t in self._preparing if not t.done()}
        for task in kept:
            task.cancel()
        others = {t for t in self._body_tasks | self._changes if not t.done()} - kept
        pending: set[asyncio.Task[Any]] = set()
        if others:
            _, pending = await asyncio.wait(others, timeout=_SETTLE_TIMEOUT_S)
            if pending:
                logger.warning(
                    "closing: %d change(s), body preparation(s) or switch(es) still running "
                    "after %g s, cancelled",
                    len(pending),
                    _SETTLE_TIMEOUT_S,
                )
                for task in pending:
                    task.cancel()
        cancelled = kept | pending
        if cancelled:
            await asyncio.wait(cancelled, timeout=_EXIT_TIMEOUT_S)

    def _run_bounded(
        self,
        coro: Coroutine[Any, Any, Any],
        *,
        step: str,
        timeout: float | None = None,
    ) -> None:
        """Run one teardown coroutine on the loop, bounded by *timeout* (``_SHUTDOWN_TIMEOUT_S``
        by default; a body's stop and exit have the bound a switch gives them); log and swallow
        any failure (a timeout cancels it) so the next step still runs. A step that ends is one
        INFO line with its time (specs/session.md, "What the session logs")."""
        began = time.monotonic()
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            future.result(_SHUTDOWN_TIMEOUT_S if timeout is None else timeout)
        except (
            Exception
        ):  # one teardown step must not abort the rest (a timeout lands here too)
            future.cancel()
            logger.exception("teardown step %r failed", step)
            return
        logger.info("Closing: %s (%s)", step, _took(began))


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
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"could not read persona file {path}: it is not UTF-8 text"
        ) from exc


@dataclass(frozen=True)
class _Built:
    """One capability built for a body, before the session holds it: its name in the session,
    the body it belongs to, whether it is on at first, why it is suspended, its definition and
    the body entry it reads."""

    name: str
    capability: Capability
    body: str | None = None
    wanted: bool = False
    suspended: str | None = None
    definition: CapabilityDefinition | None = None
    bound: tuple[str, int] | None = None
    embodiments: tuple[str, ...] | None = None


def _rebinds(capability: Capability) -> bool:
    """Whether *capability*'s class implements ``rebind``, rather than being built again."""
    return type(capability).rebind is not Capability.rebind


def _changes_embodiment(agent: ExternalAgent) -> bool:
    """Whether *agent*'s class implements ``change_embodiment``, rather than being built again."""
    return type(agent).change_embodiment is not ExternalAgent.change_embodiment


async def _bounded(
    coro: Coroutine[Any, Any, Any], step: str, *, timeout: float = _HOOK_TIMEOUT_S
) -> None:
    """Await one of a body's own steps, bounded; one that raises or hangs is logged."""
    try:
        await asyncio.wait_for(coro, timeout)
    except Exception:
        logger.exception("the body's %s failed", step)


def _single_body(config: WicaInteractionConfig) -> BodyDefinition:
    """The one body of a config that lists no bodies (built in code): its fields as one body's."""
    from wica_interaction.config import BodyDefinition

    return BodyDefinition(
        name=config.body.name,
        type=config.body_type,
        config=config.body,
        persona_file=None,
        capabilities=tuple(config.capabilities),
        ready=tuple(config.ready),
        suspended={},
        unavailable=dict(config.unavailable),
    )


def _all_definitions(
    config: WicaInteractionConfig,
) -> dict[str, CapabilityDefinition]:
    """Every definition of *config* that was parsed, the activated ones first, in their order."""
    found: dict[str, CapabilityDefinition] = {}
    for definition in (
        *config.capabilities,
        *config.ready,
        *config.definitions.values(),
    ):
        found.setdefault(definition.name, definition)
    return found


def _needs_misfit(
    capability_type: type[Capability], body: Embodiment, name: str
) -> str | None:
    """Why a capability of *capability_type* cannot run with *body*, by the slots it needs."""
    devices = body.devices
    for slot, kind in capability_type.needs.items():
        device = devices.get(slot)
        if device is None:
            return f"needs a {slot}; {name} has none"
        if not isinstance(device, kind):
            return f"needs a {kind.__name__} in the {slot} slot; {name} has a {type(device).__name__}"
    return None


def _join(character: str, part: str) -> str:
    """The persona: the character, then the body's part, joined by a blank line; either alone
    when the other is empty, unchanged."""
    if not part.strip():
        return character
    if not character.strip():
        return part
    return f"{character.rstrip()}\n\n{part.lstrip()}"


def _describe(plan: EmbodimentSwitchPlan) -> str:
    """A switch's plan in one line, for the logs: what each part of it changes."""
    parts = [f"{plan.source or 'no body'} to {plan.target}"]
    for label, names in (
        ("off", plan.deactivated),
        ("on", plan.activated),
        ("suspended", tuple(plan.suspended)),
        ("resumed", plan.resumed),
        ("rebound", plan.rebound),
    ):
        if names:
            parts.append(f"{label}: {', '.join(names)}")
    return "; ".join(parts)
