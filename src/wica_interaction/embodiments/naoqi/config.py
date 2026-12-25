"""The NAOqi embodiment's config: the ``config`` of its definition under ``embodiments``.

``from_definition`` is what ``wica_interaction.config.WicaInteractionConfig`` calls for a ``naoqi``
definition. Its ``config`` wraps the bridge's config the way the bridge's own servers do —
``{"bridge": …, "voice": …, "microphone": …}``: ``bridge`` is handed whole to
``NaoqiBridgeConfig.from_dict``, so every field, default and validation rule is the bridge's own,
and the two small blocks next to it are this body's. The body's catalogue — ``speech``,
``robot_control``, ``people``, ``tracking``, ``touch`` — takes no settings: what each needs is in
the bridge's config, which is never rewritten from what is activated. The rules here refuse what
the bridge's config cannot serve: the ``microphone`` without its audio stream, the ``camera``
without the top camera's, ``people`` without people perception. See specs/naoqi-embodiment.md,
"Configuration".
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from naoqi_bridge import NaoqiBridgeConfig

from wica_interaction.camera_device import CameraDevice
from wica_interaction.device import Device
from wica_interaction.microphone_device import MicrophoneDevice

# The devices a NAOqi robot has, by slot: its own microphone and its top camera. No speaker: the
# robot speaks through NAOqi's own text-to-speech (specs/device.md, "``speech``").
DEVICES: Mapping[str, type[Device]] = {
    "microphone": MicrophoneDevice,
    "camera": CameraDevice,
}

_KEYS = frozenset({"bridge", "voice", "microphone"})
_VOICE_KEYS = frozenset({"language"})
_MICROPHONE_KEYS = frozenset({"while_speaking", "resume_after_s"})


@dataclass(frozen=True)
class VoiceConfig:
    """The ``voice`` block: the robot's own text-to-speech. ``language`` is one the robot has
    installed (``"English"``, ``"French"``); ``None`` keeps the one it is set to."""

    language: str | None = None


@dataclass(frozen=True)
class MicrophoneConfig:
    """The ``microphone`` block: what a recognizer is fed while the robot speaks. The robot's
    microphones hear its own loudspeakers and nothing cancels that echo, so by default the
    recognizer is fed silence from the first word of a reply until ``resume_after_s`` after its
    last. ``while_speaking`` keeps the microphone open instead: for a robot whose voice is muted or
    played elsewhere."""

    while_speaking: bool = False
    resume_after_s: float = 0.5


@dataclass
class NaoqiConfig:
    """This embodiment's whole config: the bridge's config, its own two blocks, and what of the
    body is activated."""

    body: ClassVar[Literal["naoqi"]] = "naoqi"

    name: str
    bridge: NaoqiBridgeConfig
    # The activated capabilities of its catalogue, in order.
    capabilities: tuple[str, ...]
    # The activated devices, in the order the file lists them.
    devices: tuple[str, ...] = ()
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    microphone: MicrophoneConfig = field(default_factory=MicrophoneConfig)

    @property
    def unavailable(self) -> Mapping[str, str]:
        """What of its catalogue the bridge's config cannot serve, with why: not built, not
        activatable (specs/activation.md, "The body's catalogue")."""
        return _unavailable(self.bridge)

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
) -> NaoqiConfig:
    """This body's config from its definition's *config*, with *devices* and *capabilities* what
    the file activates of it. ``{}`` is the bridge's own defaults (the ``fake`` backend).
    Field-level errors propagate from the bridge's loader unchanged (its ``ConfigError`` is a
    ``ValueError`` subclass)."""
    where = f"'config' of embodiment {name!r}"
    block = _object(config, where, _KEYS, path=path)
    bridge = (
        NaoqiBridgeConfig.from_dict(block["bridge"])
        if "bridge" in block
        else NaoqiBridgeConfig()
    )
    _check_activated(
        bridge, name, devices=devices, capabilities=capabilities, path=path
    )
    return NaoqiConfig(
        name=name,
        bridge=bridge,
        capabilities=tuple(capabilities),
        devices=tuple(devices),
        voice=_voice(block.get("voice", {}), f"{where}, 'voice'", path=path),
        microphone=_microphone(
            block.get("microphone", {}), f"{where}, 'microphone'", path=path
        ),
    )


def _unavailable(bridge: NaoqiBridgeConfig) -> dict[str, str]:
    """What of the robot's catalogue *bridge* cannot serve, with why (specs/activation.md, "The
    body's catalogue")."""
    unavailable: dict[str, str] = {}
    if not bridge.perception.people.enabled:
        unavailable["people"] = (
            "does not run people perception: set 'bridge.perception.people.enabled' in its "
            "config"
        )
        unavailable["tracking"] = "needs people, which is not available"
    return unavailable


def _check_activated(
    bridge: NaoqiBridgeConfig,
    name: str,
    *,
    devices: tuple[str, ...],
    capabilities: tuple[str, ...],
    path: str,
) -> None:
    """Refuse what is activated and the bridge's config does not run: each stream and perception
    is off by default there, and activation never rewrites it."""
    needed = (
        (
            "microphone" in devices and not bridge.streams.audio.enabled,
            "the 'microphone' device",
            "streams the robot's audio",
            "bridge.streams.audio.enabled",
        ),
        (
            "camera" in devices and not bridge.streams.cameras.top.enabled,
            "the 'camera' device",
            "streams the robot's top camera",
            "bridge.streams.cameras.top.enabled",
        ),
        (
            "people" in capabilities and not bridge.perception.people.enabled,
            "'people'",
            "runs people perception",
            "bridge.perception.people.enabled",
        ),
    )
    for missing, what, does, field_name in needed:
        if missing:
            raise ValueError(
                f"config file {path!r}: {what} is activated but embodiment {name!r} does "
                f"not have what {does}: set '{field_name}' in its config"
            )
    _check_sim_inputs(bridge, name, devices=devices, path=path)


def _check_sim_inputs(
    bridge: NaoqiBridgeConfig, name: str, *, devices: tuple[str, ...], path: str
) -> None:
    """Refuse a device the simulator feeds from nothing: naoqi-sim's audio input and top camera
    are ``"none"`` by default, and a silent microphone says nothing about why
    (specs/naoqi-embodiment.md, "Configuration"). Only a sim the bridge starts: one it borrows
    (``spawn: "never"``) runs what it was started with."""
    if bridge.backend != "sim" or bridge.sim.spawn == "never":
        return
    sim = bridge.sim.config
    if sim is None:
        # No `sim.config`: naoqi-sim's defaults. Without naoqi-sim the bridge refused the backend.
        from naoqi_sim.config import AudioInputSettings, VideoInputSettings

        audio, video = AudioInputSettings(), VideoInputSettings()
    else:
        audio, video = sim.audio_input, sim.video_input
    fed = (
        (
            "microphone",
            audio.source,
            "bridge.sim.config.audio_input.source",
            "'mic' (the computer's microphone) or 'fake' (what code plays into it)",
        ),
        (
            "camera",
            video.top.source,
            "bridge.sim.config.video_input.top.source",
            "'webcam' or 'render' (the simulated scene)",
        ),
    )
    for device, source, field_name, choices in fed:
        if device in devices and source == "none":
            raise ValueError(
                f"config file {path!r}: the {device!r} device is activated but the simulator of "
                f"embodiment {name!r} feeds it nothing: set '{field_name}' to {choices}"
            )


def _object(value: Any, where: str, keys: frozenset[str], *, path: str) -> Mapping:
    """*value* as the object *where* must be, holding only *keys*."""
    if not isinstance(value, Mapping):
        raise ValueError(f"config file {path!r}: {where} must be an object")  # noqa: TRY004
    unknown = sorted(set(value) - keys)
    if unknown:
        raise ValueError(
            f"config file {path!r}: {where} has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
    return value


def _voice(value: Any, where: str, *, path: str) -> VoiceConfig:
    block = _object(value, where, _VOICE_KEYS, path=path)
    language = block.get("language")
    if language is not None and (not isinstance(language, str) or not language):
        raise ValueError(
            f"config file {path!r}: {where}: 'language' must be a language name or null"
        )
    return VoiceConfig(language=language)


def _microphone(value: Any, where: str, *, path: str) -> MicrophoneConfig:
    block = _object(value, where, _MICROPHONE_KEYS, path=path)
    while_speaking = block.get("while_speaking", MicrophoneConfig.while_speaking)
    resume_after_s = block.get("resume_after_s", MicrophoneConfig.resume_after_s)
    if not isinstance(while_speaking, bool):
        message = f"config file {path!r}: {where}: 'while_speaking' must be a boolean"
        raise ValueError(message)  # noqa: TRY004
    if (
        isinstance(resume_after_s, bool)
        or not isinstance(resume_after_s, int | float)
        or not math.isfinite(resume_after_s)
        or resume_after_s < 0
    ):
        raise ValueError(
            f"config file {path!r}: {where}: 'resume_after_s' must be a number >= 0"
        )
    return MicrophoneConfig(
        while_speaking=while_speaking, resume_after_s=float(resume_after_s)
    )
