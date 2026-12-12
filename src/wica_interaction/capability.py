"""The capability: everything the agent needs for one thing, named (specs/capability.md).

A capability groups the World entries it owns, the Commands it gives, the output Command when it
is the voice, the instructions that teach the model to use them, the response guards and effect
declarations that go with them, and the producer that writes its entries while the agent runs. It
is data: the lifecycle (system.py) registers what the record holds and never asks what kind it is.

Capabilities come from two places: the activated embodiment provides some (its voice, its actions,
its perceptions), and **capability types** build the others from the config's definitions. A type
is found by Python entry point (group ``wica_interaction.capabilities``), so a package installed
next to the app adds one without the app naming it.
"""

from __future__ import annotations

import importlib.metadata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from wica import Command, Content

if TYPE_CHECKING:
    import asyncio

    from wica.guards import ResponseGuard

    from wica_interaction.embodiment import Embodiment, Voice
    from wica_interaction.latency import EffectStart, LatencyCollector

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


@dataclass(frozen=True)
class Capability:
    """Everything the agent needs for one thing (specs/capability.md, "The unit").

    Only ``name`` and ``description`` are required. ``output`` is the output Command, the voice:
    at most one activated capability has one. ``state`` is what the app's own page reads of it (the
    hearing's bridge and mic, the hand signs' gesture input); ``None`` for any other."""

    name: str
    description: str
    entries: Sequence[InputEntry] = ()
    commands: Sequence[Command | Callable[..., Any]] = ()
    output: Voice | None = None
    instructions: str = ""
    guards: Sequence[ResponseGuard] = ()
    effects: Mapping[str, EffectStart] = field(default_factory=dict)
    requires: Sequence[str] = ()
    producer: Producer | None = None
    state: object | None = None


class BodyConfig(Protocol):
    """What a capability type may read of the body's parsed config when the file loads."""

    @property
    def name(self) -> str: ...

    @property
    def audio_source(self) -> Mapping[str, Any]:
        """The recognizer's ``audio_source`` document for this body's microphone."""
        ...


@dataclass(frozen=True)
class ParseContext:
    """What a type's ``parse`` is given besides the settings: the file, and the body's config."""

    path: str
    body: BodyConfig


@dataclass(frozen=True)
class BuildContext:
    """What a type's ``build`` is given besides its settings, once the body is entered.

    ``asr_engine_factory`` and ``gesture_models`` are the app's test seams for its own two types
    (``None``: the real engine and models); a type that is not the app's ignores them."""

    embodiment: Embodiment
    loop: asyncio.AbstractEventLoop
    latency: LatencyCollector | None
    base_dir: str
    asr_engine_factory: Any = None
    gesture_models: Any = None


@runtime_checkable
class CapabilityType(Protocol):
    """What a definition's ``type`` names: it checks the settings when the file loads (``parse``,
    raising ``ValueError``) and builds the capability once the body is entered (``build``; a raise
    costs that capability only)."""

    type_name: str

    def parse(self, settings: Mapping[str, Any], context: ParseContext) -> Any: ...

    def build(self, name: str, settings: Any, context: BuildContext) -> Capability: ...


def load_types() -> dict[str, CapabilityType]:
    """The installed capability types, by name, from the ``wica_interaction.capabilities`` entry
    points. An entry that fails to load, or whose object is not a type of that name, is a
    ``ValueError`` naming it: a broken install must not pass for an unknown type."""
    types: dict[str, CapabilityType] = {}
    for entry in importlib.metadata.entry_points(group=ENTRY_POINT_GROUP):
        try:
            loaded = entry.load()
        except Exception as exc:
            raise ValueError(
                f"capability type {entry.name!r} ({entry.value}) failed to load: {exc}"
            ) from exc
        if not isinstance(loaded, CapabilityType) or loaded.type_name != entry.name:
            raise ValueError(
                f"capability type {entry.name!r} ({entry.value}) is not a capability type "
                f"named {entry.name!r}"
            )
        types[entry.name] = loaded
    return types
