"""The Reachy Mini embodiment's config: the ``config`` of its definition under ``embodiments``.

``from_definition`` is what ``wica_interaction.config.WicaInteractionConfig`` calls for a ``reachy``
definition. Its ``config`` is a bridge config, whole and untouched: every field, default and
validation rule the bridge's own, handed to ``ReachyMiniConfig.from_dict``. The body's catalogue —
``speech``, ``robot_control``, ``people``, ``tracking`` — takes no settings: what each needs is in
the bridge's config, and the rules here refuse an activated capability the bridge's config cannot
serve (``speech`` without its ``tts`` block, ``people`` without face detection running). See
specs/reachy-embodiment.md, "Configuration".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.camera_device import CameraDevice
from wica_interaction.device import Device
from wica_interaction.microphone_device import MicrophoneDevice
from wica_interaction.speaker_device import SpeakerDevice

# The devices a Reachy Mini has, by slot: its own microphone, camera and speaker. Its voice is its
# own capability (specs/device.md, "``speech``"); the speaker slot is for what plays audio it
# already has, the realtime agent's voice (specs/realtime-agent.md, "The Reachy Mini's speaker").
DEVICES: Mapping[str, type[Device]] = {
    "microphone": MicrophoneDevice,
    "camera": CameraDevice,
    "speaker": SpeakerDevice,
}


@dataclass
class ReachyConfig:
    """This embodiment's whole config: the bridge's config, and which of its capabilities are
    activated."""

    body: ClassVar[Literal["reachy"]] = "reachy"

    name: str
    reachy: ReachyMiniConfig
    # The activated capabilities of its catalogue, in order.
    capabilities: tuple[str, ...]
    # The activated devices, in the order the file lists them.
    devices: tuple[str, ...] = ()

    @property
    def unavailable(self) -> Mapping[str, str]:
        """What of its catalogue the bridge's config cannot serve, with why: not built, not
        activatable (specs/activation.md, "The body's catalogue")."""
        return _unavailable(self.reachy)

    @property
    def slots(self) -> Mapping[str, type[Device]]:
        """The slots the robot fills, and their kinds: its activated devices."""
        return {name: DEVICES[name] for name in self.devices}


def from_definition(
    name: str,
    config: Mapping[str, Any],
    *,
    devices: tuple[str, ...],
    capabilities: tuple[str, ...],
    path: str,
) -> ReachyConfig:
    """This body's config from its definition's *config*, the bridge's config, with
    *capabilities* the activated ones of its catalogue. ``{}`` is the bridge's own defaults (the
    ``real`` backend, upstream defaults). Field-level errors propagate from the bridge's loader
    unchanged (its ``ConfigError`` is a ``ValueError`` subclass)."""
    if not isinstance(config, Mapping):
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: 'config' of embodiment {name!r} must be an object "
            "(the bridge's config)"
        )
    bridge = ReachyMiniConfig.from_dict(dict(config))
    unavailable = _unavailable(bridge)
    for capability in ("speech", "people"):
        if capability in capabilities and capability in unavailable:
            raise ValueError(
                f"config file {path!r}: {capability!r} is activated but embodiment {name!r} "
                f"{unavailable[capability]}"
            )
    return ReachyConfig(
        name=name,
        reachy=bridge,
        capabilities=tuple(capabilities),
        devices=tuple(devices),
    )


def _unavailable(bridge: ReachyMiniConfig) -> dict[str, str]:
    """What of the robot's catalogue *bridge* cannot serve, with why (specs/activation.md, "The
    body's catalogue")."""
    unavailable: dict[str, str] = {}
    if bridge.tts is None:
        unavailable["speech"] = (
            "has no 'tts' in its config: the voice the robot speaks with"
        )
    detection = bridge.face_detection
    if detection.detector is None or not detection.enabled:
        unavailable["people"] = (
            "runs no face detection: set 'face_detection.detector' and "
            "'face_detection.enabled' in its config"
        )
        unavailable["tracking"] = "needs people, which is not available"
    return unavailable
