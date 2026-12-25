"""The ``Embodiment``: the body the agent has in a deployment (specs/embodiment.md,
specs/device.md).

The app is one program that can be embodied in different things — the computer it runs on, a Reachy
Mini, a rig a client assembles. Everything WICA-side is the same whatever the body; what varies is
**the devices the body has** (where audio comes in and goes out, what it sees through) **and the
capabilities it provides** (what the agent can act with, what the body itself perceives). This
module names that variation, and nothing else: it imports no robot SDK and no audio engine.

An ordinary class, usable directly as an empty body or subclassed, as ``Capability`` is. It holds
what every body shares: its devices by slot, adding and removing one, opening and closing them
around the body's own ``connect`` and ``disconnect``. See specs/embodiment.md for who calls each
member and when.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar

import numpy as np
import numpy.typing as npt

from wica_interaction.camera_device import CameraDevice

# Re-exported for the bodies: a body's capability declares its entries and delivers through these.
from wica_interaction.capability import Capability, Deliver, InputEntry, written_for
from wica_interaction.device import Device
from wica_interaction.voice import EMPTY_UTTERANCE, Voice

if TYPE_CHECKING:
    from wica_interaction.capability import Capability

logger = logging.getLogger(__name__)

__all__ = [
    "EMPTY_UTTERANCE",
    "VIEW_MAX_WIDTH",
    "Deliver",
    "Embodiment",
    "EmbodimentView",
    "InputEntry",
    "Voice",
    "display_frame",
]

D = TypeVar("D", bound=Device)

# The widest frame the page is sent: a camera's full frame is subsampled down to this, so a tick
# encodes a few hundred kilobytes, not a sensor's worth.
VIEW_MAX_WIDTH = 640


@dataclass(frozen=True)
class EmbodimentView:
    """What the page shows of the body, read on the page's own timer (specs/embodiment.md,
    "``view()`` is display-ready"): the camera's ``frame`` as the page shows it — (H, W, 3) uint8
    RGB, mirrored like a selfie, any overlay drawn — or ``None`` with nothing to show, and a
    ``status`` in Markdown under it (``""`` for none)."""

    frame: npt.NDArray[np.uint8] | None = None
    status: str = ""


def display_frame(
    image_bgr: npt.NDArray[np.uint8], *, max_width: int = VIEW_MAX_WIDTH
) -> npt.NDArray[np.uint8]:
    """A camera's BGR image as the page takes it: RGB, subsampled by a whole step down to at most
    *max_width* pixels wide — a copy, never the feed's shared array. Not mirrored: a body draws its
    overlay in the camera's own coordinates first, then flips."""
    step = max(1, math.ceil(image_bgr.shape[1] / max_width))
    return np.ascontiguousarray(image_bgr[::step, ::step, ::-1])


class Embodiment:
    """The body the agent has in a deployment (specs/device.md, "The embodiment").

    ``Embodiment("workbench")`` is an empty body: no device, no capability. A subclass declares its
    devices when it is constructed, unopened (construction does no I/O), and writes ``connect`` and
    ``disconnect``, its own way in and out.

    Degradation is per component, never per embodiment: ``enter()`` raises only when the body
    itself is unavailable, and anything narrower (a device that fails to open, an optional
    dependency absent) is one line in ``missing`` while the rest of the body stays up.

    A body a config can define sets ``type_name`` and overrides ``parse`` and ``from_config``
    (checked when the class is defined): ``parse`` checks a definition's config when the file
    loads, ``from_config`` constructs the body from what it returned."""

    type_name: ClassVar[str | None] = None
    # The libraries this body type drives, by logger name, each with its default level: their
    # records are the component's when no step names one. Its own package needs no entry: it is
    # found, at INFO (specs/logging.md, "The component of a line", "The levels").
    loggers: ClassVar[Mapping[str, int]] = {}
    # The devices it has, by slot, with their kinds: a config activates the ones to fill.
    fills: ClassVar[Mapping[str, type[Device]]] = {}
    # Its catalogue: the capabilities it can provide, by name, with their classes. What each gives
    # (`description`) and needs activated (`requires`) is its class's, read without building.
    catalogue: ClassVar[Mapping[str, type[Capability]]] = {}
    # One line, what this body is: what the agent's section and the page say of it
    # (specs/embodiment-switch.md, "The hooks").
    description: ClassVar[str] = ""

    def __init__(self, display_name: str) -> None:
        # "computer", "Reachy Mini": the page title, and the banner line when `enter` raises.
        self.display_name = display_name
        # Degrade lines gathered while entering, one per component; the banner shows them verbatim.
        self.missing: list[str] = []
        # The devices it was declared with, and those of them filling a slot now: one that failed
        # to open is out until the next entry.
        self._declared: dict[str, Device] = {}
        self._devices: dict[str, Device] = {}
        # The capabilities bound to it, in the order added: its own and anyone else's.
        self._capabilities: list[Capability] = []
        # What of its catalogue it did not build, and why: read after `enter()`
        # (specs/activation.md, "The body's catalogue").
        self.unavailable: dict[str, str] = {}
        self._entered = False

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.type_name is None:
            return
        absent = [
            method
            for method in ("parse", "from_config")
            if getattr(cls, method).__func__ is getattr(Embodiment, method).__func__
        ]
        if absent:
            raise TypeError(
                f"embodiment {cls.__name__} sets type_name {cls.type_name!r} but does not "
                f"implement {' and '.join(absent)}"
            )

    # --- The devices -----------------------------------------------------------------------------

    def add_device(self, slot: str, device: Device) -> None:
        """Fill *slot* with *device*, before the body is entered. A slot already filled is
        refused: replacing a device is ``remove_device`` then ``add_device``."""
        self._changeable()
        if slot in self._devices:
            raise ValueError(
                f"{self.display_name}: slot {slot!r} is already filled; remove its device first"
            )
        self._devices[slot] = self._declared[slot] = device

    def remove_device(self, slot: str) -> Device:
        """Empty *slot*, before the body is entered, and return its device (``KeyError`` on an
        empty one)."""
        self._changeable()
        self._devices.pop(slot, None)
        return self._declared.pop(slot)

    def _changeable(self) -> None:
        if self._entered:
            raise RuntimeError(
                f"{self.display_name}: its devices cannot change once the body is entered"
            )

    @property
    def devices(self) -> Mapping[str, Device]:
        """The devices, by slot, in the order the slots were filled."""
        return MappingProxyType(self._devices)

    def device(self, slot: str, kind: type[D]) -> D:
        """The device in *slot*, checked to be a *kind*. ``LookupError`` says what is missing: an
        empty slot, or a device of another kind."""
        found = self._devices.get(slot)
        if found is None:
            raise LookupError(f"no {slot}: {self.display_name} fills no such slot")
        if not isinstance(found, kind):
            # One error type for "this slot cannot serve": a caller catches a single thing.
            raise LookupError(  # noqa: TRY004
                f"the {slot} of {self.display_name} is a {type(found).__name__}, "
                f"not a {kind.__name__}"
            )
        return found

    # --- The lifecycle ---------------------------------------------------------------------------

    async def enter(self) -> None:
        """Connect, then open each device in the order the slots were filled, on the app loop. A
        raise from ``connect`` means "no embodiment"; a device that fails to open leaves its slot
        empty, with a ``missing`` line, until the next entry, which tries it again."""
        self._devices = dict(self._declared)
        await self.connect()
        for slot, device in list(self._devices.items()):
            try:
                await device.open()
            except Exception as exc:  # noqa: BLE001 - a device degrades alone, whatever broke it
                del self._devices[slot]
                self.missing.append(f"{slot}: {exc}")
        self._entered = True

    async def exit(self) -> None:
        """Close the devices, in reverse, then disconnect, on the app loop, after every
        capability's producer has stopped."""
        for slot, device in reversed(list(self._devices.items())):
            try:
                await device.close()
            except Exception:
                logger.exception("closing the %s failed", slot)
        self._entered = False
        await self.disconnect()

    async def connect(self) -> None:
        """The body's own way in (nothing to do for a body of devices only). A raise means "no
        embodiment"."""

    async def disconnect(self) -> None:
        """The body's own way out."""

    async def start(self) -> None:
        """Run what the body runs while it is the agent's body: a robot's behaviours and feeds
        (specs/embodiment.md, "A body that can be switched to"). An entered body is connected and
        runs nothing until the session starts it. Nothing by default; a raise means the body
        cannot be the agent's."""

    async def stop(self) -> None:
        """Stop what ``start`` began, the connection kept: run by the session when the body is no
        longer the agent's, before it is exited or while it is kept ready. Nothing by default."""

    async def on_activation(self) -> None:
        """This body was just activated: it is the agent's body now (specs/embodiment-switch.md,
        "The hooks"). Run on the loop, bounded, at a switch and once the session has started for
        the starting body. Nothing by default; a raise is logged."""

    async def on_deactivation(self) -> None:
        """This body was just deactivated: run at a switch before the body is exited, and at
        the session's close. Nothing by default; a raise is logged."""

    # --- What it provides and shows --------------------------------------------------------------

    def add_capability(self, capability: Capability) -> None:
        """Bind *capability* to the body (specs/capability.md, "Capabilities bound to a body"):
        the body's own way to add what it provides, in ``connect()``, and anyone's to add theirs. It
        is held for the body's lifetime, across an exit and a new entry.
        ``ValueError`` for a name the body already holds, or a capability written for another
        body type."""
        name = capability.name
        if any(held.name == name for held in self._capabilities):
            raise ValueError(f"{self.display_name} already holds a capability {name!r}")
        if not written_for(type(capability), type(self)):
            raise ValueError(
                f"{name!r} is for a {capability.embodiment} embodiment; "
                f"{self.display_name} is a {self.type_name or type(self).__name__}"
            )
        self._capabilities.append(capability)

    def remove_capability(self, name: str) -> Capability:
        """Stop holding the capability *name*, and return it (``KeyError`` for one it does not
        hold). Taking it off the agent is the session's ``remove``, done first."""
        for held in self._capabilities:
            if held.name == name:
                self._capabilities.remove(held)
                return held
        raise KeyError(name)

    def capabilities(self) -> Sequence[Capability]:
        """What the body holds for the agent, in the order added: what it provides itself (its
        Commands, its perceptions, a voice of its own, their instructions and effects), then what
        was added to it. Read after ``enter()``; the lifecycle orders the body's own by
        ``activated.embodiment.capabilities``."""
        return tuple(self._capabilities)

    def view(self) -> EmbodimentView:
        """What the page shows of the body, read on the page's timer from the Gradio thread —
        cheap, no I/O, never raising. By default the ``camera`` slot's newest frame, mirrored like
        a selfie, and nothing without one."""
        camera = self._devices.get("camera")
        image = camera.latest() if isinstance(camera, CameraDevice) else None
        if image is None:
            return EmbodimentView()
        return EmbodimentView(frame=display_frame(image)[:, ::-1].copy())

    # --- The config path -------------------------------------------------------------------------

    @classmethod
    def parse(
        cls,
        name: str,
        config: Mapping[str, Any],
        *,
        devices: tuple[str, ...],
        capabilities: tuple[str, ...],
        path: str,
    ) -> Any:
        """A definition's config, checked when the file loads, with the *devices* and the
        *capabilities* of the body the file activates; ``ValueError`` on a bad one."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")

    @classmethod
    def from_config(cls, config: Any) -> Self:
        """The body *config* (what ``parse`` returned) describes, constructed with no I/O."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")
