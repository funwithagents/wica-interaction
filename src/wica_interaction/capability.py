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

import importlib.metadata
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
    from wica_interaction.voice import Voice

D = TypeVar("D", bound=Device)

# The entry point group a package declares its capability types under.
ENTRY_POINT_GROUP = "wica_interaction.capabilities"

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
    # The slots it needs, and the kind of device it needs in each: checked against the body's
    # when a file loads, and given at build (specs/device.md, "Needs").
    needs: ClassVar[Mapping[str, type[Device]]] = {}

    def __init__(
        self,
        name: str,
        description: str,
        *,
        entries: Sequence[InputEntry] = (),
        commands: Sequence[Command | Callable[..., Any]] = (),
        output: Voice | None = None,
        instructions: str = "",
        guards: Sequence[ResponseGuard] = (),
        effects: Mapping[str, EffectStart] | None = None,
        requires: Sequence[str] = (),
        producer: Producer | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.entries = tuple(entries)
        self.commands = tuple(commands)
        self.output = output
        self.instructions = instructions
        self.guards = tuple(guards)
        self.effects: Mapping[str, EffectStart] = dict(effects or {})
        self.requires = tuple(requires)
        self.producer = producer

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
    def from_definition(cls, name: str, settings: Any, context: BuildContext) -> Self:
        """The capability a definition describes, built once the body is entered from what
        ``parse`` returned and what *context* holds; it ends in the constructor."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")


class BodyConfig(Protocol):
    """A body's parsed config, as the rest of the app reads it: the definition's name, the
    activated capabilities of its catalogue, and the slots the body will fill, with their kinds (a
    device turned off is not listed)."""

    @property
    def name(self) -> str: ...

    @property
    def capabilities(self) -> tuple[str, ...]: ...

    @property
    def slots(self) -> Mapping[str, type[Device]]: ...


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

    def device(self, slot: str, kind: type[D]) -> D:
        """The body's device in *slot*, checked to be a *kind*: what a capability that needs the
        slot is built over. ``LookupError`` when the slot is empty (its device failed to open) or
        holds another kind."""
        return self.embodiment.device(slot, kind)


def load_types() -> dict[str, type[Capability]]:
    """The capabilities a config can define, by type name, from the ``wica_interaction.capabilities``
    entry points. An entry that fails to load, or that is not a ``Capability`` subclass with that
    ``type_name``, is a ``ValueError`` naming it: a broken install must not pass for an unknown
    type."""
    types: dict[str, type[Capability]] = {}
    for entry in importlib.metadata.entry_points(group=ENTRY_POINT_GROUP):
        try:
            loaded = entry.load()
        except Exception as exc:
            raise ValueError(
                f"capability type {entry.name!r} ({entry.value}) failed to load: {exc}"
            ) from exc
        if (
            not isinstance(loaded, type)
            or not issubclass(loaded, Capability)
            or loaded.type_name != entry.name
        ):
            raise ValueError(
                f"capability type {entry.name!r} ({entry.value}) is not a capability type "
                f"named {entry.name!r}"
            )
        types[entry.name] = loaded
    return types
