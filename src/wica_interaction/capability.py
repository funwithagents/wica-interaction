"""The capability: a package of everything the agent needs for one thing (specs/capability.md).

A capability groups the World entries it owns, the Commands it gives, the output Command when it
is the voice, the instructions that teach the model to use them, the response guards and effect
declarations that go with them, and the producer that writes its entries while the agent runs. The
session (session.py) registers what it holds and never asks what kind it is.

``Capability`` is an ordinary class: usable directly for a simple one, and subclassed by each
capability with parts of its own (``HearingCapability`` holds its recognizer and the mic the person
mutes), whose constructor builds them from typed arguments. A capability a config file can define
also sets ``type_name`` and implements ``parse`` and ``from_definition``, the config path, which
ends in the constructor; such a class is found by Python entry point (group
``wica_interaction.capabilities``), so a package installed next to the app adds one without the
app naming it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, Self, TypeVar

from wica import Command, Content

from wica_interaction.device import Device

if TYPE_CHECKING:
    import asyncio

    from wica.guards import ResponseGuard

    from wica_interaction.embodiment import Embodiment
    from wica_interaction.latency import EffectStart, LatencyCollector
    from wica_interaction.session import Session
    from wica_interaction.voice import Voice

D = TypeVar("D", bound=Device)
E = TypeVar("E", bound="Embodiment")

# How a producer writes one of its capability's World entries: `deliver(key, value)`. The lifecycle
# builds it (system.py): it accepts the capability's declared keys only and drops a write while the
# agent is not running.
Deliver = Callable[[str, Any], None]


@dataclass(frozen=True)
class InputEntry:
    """One World entry a capability owns: what ``world.register`` takes, and how the transcript
    names it. The wording is the capability's, so it is declared here, with it.

    ``display_fn`` turns a value into the transcript's label (``None``: the page's default).
    ``include_in_prompt=False`` keeps the entry out of every prompt: a capability's own state that
    its other parts read and the model does not need (specs/session.md, "Entries out of the
    prompt")."""

    key: str
    type: type
    serialize_fn: Callable[[Any, Any], Content]
    include_in_prompt: bool = True
    triggers_llm_call: bool = False
    trigger_condition_fn: Callable[[Any, Any], bool] | None = None
    ttl: timedelta | None = None
    display_fn: Callable[[Any], str] | None = None


class Producer(Protocol):
    """What writes a capability's entries while the agent runs. Both coroutines run on the app
    loop: ``start`` once the agent runs (so it may deliver at once), ``stop`` before the body
    exits."""

    async def start(self, deliver: Deliver) -> None: ...

    async def stop(self) -> None: ...


@dataclass(frozen=True)
class Fallback:
    """An output Command for when no activated capability carries one (specs/activation.md, "The
    fallback output"): the session sets it while no voice is activated, with its *instructions* as a
    section of their own."""

    output: Voice
    instructions: str = ""


class Capability:
    """Everything the agent needs for one thing (specs/capability.md, "The unit").

    Only ``name`` and ``description`` are required. ``output`` is the output Command, the voice:
    the session keeps the first one added. A subclass builds its parts in its constructor, keeps
    them as attributes for a UI to read, and passes the agent-facing ones here.

    A capability a config can define sets ``type_name`` and overrides ``parse`` and
    ``from_definition`` (checked when the class is defined): ``parse`` checks a definition's
    settings when the file loads (``ValueError`` on bad ones), ``from_definition`` builds the
    capability once the body is entered, ending in the constructor (a raise costs that capability
    only). It may also override ``prepare``, run before the body is entered."""

    type_name: ClassVar[str | None] = None
    # The libraries this capability type drives, by logger name, each with its default level: their
    # records are the component's when no step names one. Its own package needs no entry: it is
    # found, at INFO (specs/logging.md, "The component of a line", "The levels").
    loggers: ClassVar[Mapping[str, int]] = {}
    # The slots it needs, and the kind of device it needs in each: checked against the body's
    # when a file loads, and given at build (specs/device.md, "Needs").
    needs: ClassVar[Mapping[str, type[Device]]] = {}
    # The body type it is written for, by type name: it reads that body, is added to it, and is
    # refused in another (specs/capability.md, "Capabilities bound to a body"). None: any body.
    embodiment: ClassVar[str | None] = None
    # One line, what the type gives the agent: listed without building (specs/activation.md). The
    # constructor's `description` defaults to it.
    description: str = ""
    # The capabilities, by name, that must be activated for it; the constructor's defaults to it.
    requires: Sequence[str] = ()
    # Never deactivated once added: the page, the agent's own (specs/activation.md, "Words").
    pinned: bool = False

    def __init__(
        self,
        name: str,
        description: str | None = None,
        *,
        entries: Sequence[InputEntry] = (),
        commands: Sequence[Command | Callable[..., Any]] = (),
        output: Voice | None = None,
        instructions: str = "",
        guards: Sequence[ResponseGuard] = (),
        effects: Mapping[str, EffectStart] | None = None,
        requires: Sequence[str] | None = None,
        producer: Producer | None = None,
        fallback: Fallback | None = None,
    ) -> None:
        self.name = name
        self.description = description if description is not None else self.description
        self.entries = tuple(entries)
        self.commands = tuple(commands)
        self.output = output
        self.instructions = instructions
        self.guards = tuple(guards)
        self.effects: Mapping[str, EffectStart] = dict(effects or {})
        self.requires = tuple(requires if requires is not None else type(self).requires)
        self.producer = producer
        self.fallback = fallback

    def __repr__(self) -> str:
        return f"{type(self).__name__}(name={self.name!r})"

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.type_name is None:
            return
        missing = [
            method
            for method in ("parse", "from_definition")
            if getattr(cls, method).__func__ is getattr(Capability, method).__func__
        ]
        if missing:
            raise TypeError(
                f"capability {cls.__name__} sets type_name {cls.type_name!r} but does not "
                f"implement {' and '.join(missing)}"
            )

    def refuses_deactivation(self) -> str | None:
        """Why it cannot be turned off right now, as a sentence the agent or the person reads, or
        ``None``. Asked on the loop; must not block (specs/activation.md, "What ``Capability``
        gains")."""
        return None

    def mute(self, muted: bool) -> None:
        """The person muted the microphone, or unmuted it: one that listens to them hears silence
        while *muted*. Called from any thread, and with ``True`` before it starts while the mute is
        on (specs/asr-bridge.md, "Muting the microphone"). Nothing by default."""

    async def rebind(self, context: BuildContext) -> None:
        """Take the devices of the body in *context* in place of the ones it was built over, staying
        the same object under the same name (specs/embodiment-switch.md, "Rebinding a
        capability"): the same calls on *context* as ``from_definition``. Called on the loop with
        its producer stopped and none of its Commands running; its entries, Commands, guards and
        section stay registered, and the session sets its section and its output again afterwards.
        A raise suspends it. Optional: a class that does not implement it is built again from its
        definition instead, and one with no definition cannot change body (specs/embodiment-switch.md,
        "Without `rebind`: built again"); the session reads whether a class overrides it."""
        raise NotImplementedError(f"{type(self).__name__} cannot change body")

    @classmethod
    def parse(cls, settings: Mapping[str, Any], context: ParseContext) -> Any:
        """A definition's settings, checked when the file loads; ``ValueError`` on bad ones."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")

    @classmethod
    def prepare(cls, settings: Any) -> None:
        """What a definition needs done on the main thread before the body is entered and before
        any worker thread starts (a native library imported early, say), from what ``parse``
        returned. Nothing by default; never raising."""

    @classmethod
    async def before_enter(cls, settings: Any, embodiment: Embodiment) -> None:
        """What a definition gives the body before it is entered, on the app loop, from what
        ``parse`` returned: what a body takes only before it connects (a face detector handed to the
        robot's bridge). Nothing by default; a raise costs this capability only."""

    @classmethod
    def from_definition(cls, name: str, settings: Any, context: BuildContext) -> Self:
        """The capability a definition describes, built once the body is entered from what
        ``parse`` returned and what *context* holds; it ends in the constructor."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")


class BodyConfig(Protocol):
    """A body's parsed config, as the rest of the app reads it: the definition's name, the
    activated capabilities of its catalogue, the slots the body will fill, with their kinds (its
    activated devices), and what of its catalogue it cannot serve."""

    @property
    def name(self) -> str: ...

    @property
    def capabilities(self) -> tuple[str, ...]: ...

    @property
    def slots(self) -> Mapping[str, type[Device]]: ...

    # What of the body's catalogue its config cannot serve, with why (specs/activation.md, "The
    # body's catalogue").
    @property
    def unavailable(self) -> Mapping[str, str]: ...


@dataclass(frozen=True)
class ParseContext:
    """What ``parse`` is given besides the settings: the file, and the body's config."""

    path: str
    body: BodyConfig


@dataclass(frozen=True)
class BuildContext:
    """What ``from_definition`` is given besides its settings, once the body is entered."""

    embodiment: Embodiment
    loop: asyncio.AbstractEventLoop
    latency: LatencyCollector | None
    base_dir: str
    # The session being built: what a capability that changes others (`self_setup`) is built over.
    session: Session | None = None

    def device(self, slot: str, kind: type[D]) -> D:
        """The body's device in *slot*, checked to be a *kind*: what a capability that needs the
        slot is built over. ``LookupError`` when the slot is empty (its device failed to open) or
        holds another kind."""
        return self.embodiment.device(slot, kind)

    def embodiment_of(self, kind: type[E]) -> E:
        """The entered body, checked to be a *kind*: what a capability written for that body type
        reads. ``LookupError`` when it is another."""
        body = self.embodiment
        if not isinstance(body, kind):
            # One error type for "this body cannot serve", as for a device.
            raise LookupError(  # noqa: TRY004
                f"{body.display_name} is a {type(body).__name__}, not a {kind.__name__}"
            )
        return body


def written_for(capability: type[Capability], body: type[Embodiment]) -> bool:
    """Whether *capability* may run in a body of class *body*: it names no body type, or the type
    name of *body* or of a class it subclasses (specs/capability.md, "Capabilities bound to a
    body")."""
    wanted = capability.embodiment
    if wanted is None:
        return True
    return any(getattr(c, "type_name", None) == wanted for c in body.__mro__)
