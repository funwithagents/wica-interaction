"""The computer embodiment's config: the ``config`` of its definition under ``embodiments``.

The computer is a body of devices only (specs/computer-embodiment.md): ``microphone``, ``speaker`` and
``camera``, a block per device, plus ``audio_processing`` (it couples this body's microphone and
speaker). Nothing of the ``computer`` extra is imported, so a file is checked on an install without
it. Which of the three devices are on is not said here: the file activates them, under
``activated.embodiment.devices``. Its catalogue is empty: what the agent hears, sees and says
through it are the app's capabilities. See specs/audio-processing.md for the processing section.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from wica_interaction.camera_device import CameraDevice
from wica_interaction.config import config_keys
from wica_interaction.device import Device
from wica_interaction.microphone_device import AudioFormat, MicrophoneDevice
from wica_interaction.speaker_device import SpeakerDevice

_CONFIG_KEYS = frozenset({"microphone", "speaker", "camera", "audio_processing"})
# Where each key of the shape this one replaced went: the message a file still holding it gets.
_MOVED_KEYS = {
    "mic": "it is now 'microphone'",
    "tts": (
        "the voice is now a capability: define one of type 'speech' under 'capabilities', "
        "with this block as its config, and name the output device in 'speaker'"
    ),
}
_AUDIO_PROCESSING_KEYS = frozenset({"echo_cancellation", "noise_suppression"})
_ECHO_CANCELLATION_KEYS = frozenset({"enabled", "stream_delay_ms"})
_NOISE_SUPPRESSION_KEYS = frozenset({"enabled", "level"})
_SPEAKER_KEYS = frozenset({"device"})
_CAMERA_KEYS = frozenset({"device"})
# What each type of microphone takes, beside `type`.
_MICROPHONE_KEYS: Mapping[str, tuple[str, ...]] = {
    "input-device": ("device", "audio_format"),
    "file": ("audio_file", "trailing_silence_s"),
}
_AUDIO_FORMAT_KEYS = frozenset({"sample_rate", "channels", "encoding"})


def _object(data: Any, name: str, *, path: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        # ValueError (not TypeError) keeps one uniform error surface for a malformed file.
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: '{name}' must be an object"
        )
    return data


def _known(data: Mapping[str, Any], keys: frozenset[str], name: str, path: str) -> None:
    unknown = sorted(set(data) - keys)
    if unknown:
        raise ValueError(
            f"config file {path!r}: '{name}' has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )


def _is_device(value: Any) -> bool:
    # bool is a subclass of int, so guard the index from silently accepting True/False.
    return isinstance(value, (int, str)) and not isinstance(value, bool)


@dataclass(frozen=True)
class AskedFormat:
    """The format a config asks an input device to be opened at; a field left ``None`` is the
    listener's own."""

    sample_rate: int | None = None
    channels: int | None = None
    encoding: str | None = None

    def over(self, preferred: AudioFormat) -> AudioFormat:
        """*preferred*, each field set here replacing its own."""
        return AudioFormat(
            sample_rate=self.sample_rate or preferred.sample_rate,
            channels=self.channels or preferred.channels,
            encoding=self.encoding or preferred.encoding,
        )

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> AskedFormat:
        name = "microphone.audio_format"
        block = _object(data, name, path=path)
        _known(block, _AUDIO_FORMAT_KEYS, name, path)
        for key in ("sample_rate", "channels"):
            value = block.get(key)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value <= 0
            ):
                raise ValueError(
                    f"config file {path!r}: {name}.{key} must be a positive integer or null"
                )
        encoding = block.get("encoding")
        if encoding is not None:
            try:
                AudioFormat(encoding=encoding)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"config file {path!r}: {name}.encoding must be 'linear16', 'mulaw' or null"
                ) from exc
        return cls(block.get("sample_rate"), block.get("channels"), encoding)


@dataclass(frozen=True)
class MicrophoneConfig:
    """The ``microphone`` block: an input device, or a sound file played as one.

    ``device`` is the input device, by index or name (``None``: the system's default), opened at
    ``audio_format``. ``audio_file`` is the file, followed by ``trailing_silence_s`` of silence."""

    type: str = "input-device"
    device: int | str | None = None
    audio_format: AskedFormat = field(default_factory=AskedFormat)
    audio_file: str | None = None
    trailing_silence_s: float = 0.0

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> MicrophoneConfig:
        block = _object(data, "microphone", path=path)
        kind = block.get("type", cls.type)
        takes = _MICROPHONE_KEYS.get(kind) if isinstance(kind, str) else None
        if takes is None:
            raise ValueError(
                f"config file {path!r}: microphone.type cannot be {kind!r}: it is "
                f"{' or '.join(repr(k) for k in _MICROPHONE_KEYS)}"
            )
        misplaced = sorted(set(block) - {"type", *takes})
        if misplaced:
            raise ValueError(
                f"config file {path!r}: 'microphone' of type {kind!r} does not take "
                f"{', '.join(repr(k) for k in misplaced)}; it takes "
                f"{' and '.join(repr(k) for k in takes)}"
            )
        if kind == "file":
            return cls._file(block, path=path)
        device = block.get("device")
        if device is not None and not _is_device(device):
            raise ValueError(
                f"config file {path!r}: microphone.device must be an integer, a string or null"
            )
        asked = block.get("audio_format")
        return cls(
            type=kind,
            device=device,
            audio_format=(
                AskedFormat.from_dict(asked, path=path)
                if asked is not None
                else AskedFormat()
            ),
        )

    @classmethod
    def _file(cls, block: Mapping[str, Any], *, path: str) -> MicrophoneConfig:
        audio_file = block.get("audio_file")
        if not isinstance(audio_file, str) or not audio_file:
            raise ValueError(
                f"config file {path!r}: a microphone of type 'file' needs 'audio_file', the "
                "path of a sound file"
            )
        silence = block.get("trailing_silence_s", 0.0)
        if (
            isinstance(silence, bool)
            or not isinstance(silence, (int, float))
            or not math.isfinite(silence)
            or silence < 0
        ):
            raise ValueError(
                f"config file {path!r}: microphone.trailing_silence_s must be a number of "
                "seconds, 0 or more"
            )
        return cls(
            type="file", audio_file=audio_file, trailing_silence_s=float(silence)
        )


@dataclass(frozen=True)
class SpeakerConfig:
    """The ``speaker`` block: where a voice plays.

    ``device`` is the output device, by index or name; ``None``, the system's default."""

    device: int | str | None = None

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> SpeakerConfig:
        block = _object(data, "speaker", path=path)
        _known(block, _SPEAKER_KEYS, "speaker", path)
        device = block.get("device")
        if device is not None and not _is_device(device):
            raise ValueError(
                f"config file {path!r}: speaker.device must be an integer, a string or null"
            )
        return cls(device=device)


@dataclass(frozen=True)
class CameraConfig:
    """The ``camera`` block: the webcam.

    ``device`` is what OpenCV opens: an index (default ``0``), a path or a URL."""

    device: int | str = 0

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> CameraConfig:
        block = _object(data, "camera", path=path)
        _known(block, _CAMERA_KEYS, "camera", path)
        device = block.get("device", cls.device)
        if not _is_device(device):
            raise ValueError(
                f"config file {path!r}: camera.device must be an integer or a string"
            )
        return cls(device=device)


@dataclass(frozen=True)
class EchoCancellationConfig:
    """Echo-cancellation feature settings (a sub-section of ``audio_processing``)."""

    enabled: bool = False
    stream_delay_ms: int = 0


@dataclass(frozen=True)
class NoiseSuppressionConfig:
    """Noise-suppression feature settings; ``level`` is the WebRTC aggressiveness 0 (mild)–3 (max)."""

    enabled: bool = False
    level: int = 2


@dataclass(frozen=True)
class AudioProcessingConfig:
    """Mic/playback audio processing — app-owned, not delegated to an engine loader.

    Unlike the engine sections, this is a bridge the embodiment builds itself, so its (optional)
    ``audio_processing`` section is parsed here. It groups the independent features that share the
    one WebRTC processor: ``echo_cancellation`` (removes the app's own TTS from the mic) and
    ``noise_suppression`` (attenuates ambient noise). Absent ⇒ all defaults ⇒ everything disabled.
    See specs/audio-processing.md.
    """

    echo_cancellation: EchoCancellationConfig = field(
        default_factory=EchoCancellationConfig
    )
    noise_suppression: NoiseSuppressionConfig = field(
        default_factory=NoiseSuppressionConfig
    )

    @property
    def any_enabled(self) -> bool:
        """Whether any feature is on — i.e. whether the processing coordinator should be built."""
        return self.echo_cancellation.enabled or self.noise_suppression.enabled


# The devices a computer has, by slot: a file activates the ones to fill.
DEVICES: Mapping[str, type[Device]] = {
    "microphone": MicrophoneDevice,
    "speaker": SpeakerDevice,
    "camera": CameraDevice,
}


@dataclass
class ComputerConfig:
    """This embodiment's whole config: its microphone, speaker, webcam and processing, and which
    of its devices are activated."""

    body: ClassVar[Literal["computer"]] = "computer"

    name: str
    # The activated devices, in the order the file lists them.
    devices: tuple[str, ...]
    # The activated capabilities of its catalogue: always empty, the catalogue is.
    capabilities: tuple[str, ...]
    microphone: MicrophoneConfig
    speaker: SpeakerConfig
    audio_processing: AudioProcessingConfig
    camera: CameraConfig
    # Its catalogue is empty: nothing it cannot serve.
    unavailable: Mapping[str, str] = field(default_factory=dict)

    @property
    def slots(self) -> Mapping[str, type[Device]]:
        """The slots this body fills, and their kinds: its activated devices."""
        return {name: DEVICES[name] for name in self.devices}

    @property
    def echo_cancellation_on(self) -> bool:
        """Whether echo cancellation runs: asked for, with a microphone to clean and a speaker to
        take the reference from. It no longer depends on a voice being configured: with nothing
        played, the canceller subtracts silence."""
        return (
            self.audio_processing.echo_cancellation.enabled
            and "microphone" in self.devices
            and "speaker" in self.devices
        )

    @property
    def processing_on(self) -> bool:
        """Whether the processing coordinator should be built: a feature that runs is on, and
        there is a microphone to process."""
        return "microphone" in self.devices and (
            self.echo_cancellation_on or self.audio_processing.noise_suppression.enabled
        )


def from_definition(
    name: str,
    config: Mapping[str, Any],
    *,
    devices: tuple[str, ...],
    capabilities: tuple[str, ...],
    path: str,
) -> ComputerConfig:
    """This body's config from its definition's *config*, with *devices* the ones the file
    activates (specs/computer-embodiment.md, "Configuration"). Its catalogue is empty, so
    *capabilities* is. A device's block is checked whether or not the device is activated."""
    for key, where in _MOVED_KEYS.items():
        if key in config:
            raise ValueError(
                f"config file {path!r}: {key!r} is no longer a key of embodiment {name!r}: {where}"
            )
    config_keys(config, _CONFIG_KEYS, name=name, path=path)
    return ComputerConfig(
        name=name,
        devices=tuple(devices),
        capabilities=tuple(capabilities),
        microphone=(
            MicrophoneConfig.from_dict(config["microphone"], path=path)
            if config.get("microphone") is not None
            else MicrophoneConfig()
        ),
        speaker=(
            SpeakerConfig.from_dict(config["speaker"], path=path)
            if config.get("speaker") is not None
            else SpeakerConfig()
        ),
        audio_processing=_audio_processing_config(
            config.get("audio_processing"), path=path
        ),
        camera=(
            CameraConfig.from_dict(config["camera"], path=path)
            if config.get("camera") is not None
            else CameraConfig()
        ),
    )


def _typed(
    section: dict[str, Any], key: str, expected: type, default: Any, *, path: str
) -> Any:
    """Read ``section[key]`` (or *default*), asserting its type; ``key`` is a dotted path for errors."""
    value = section.get(key.rsplit(".", 1)[-1], default)
    # bool is a subclass of int, so guard int fields from silently accepting True/False.
    if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
        raise ValueError(
            f"config file {path!r}: '{key}' must be a {expected.__name__}, got {value!r}"
        )
    return value


def _reject_unknown(
    section: dict[str, Any], known: frozenset[str], name: str, *, path: str
) -> None:
    unknown = sorted(set(section) - known)
    if unknown:
        raise ValueError(
            f"config file {path!r}: section {name!r} has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )


def _feature_section(section: dict[str, Any], key: str, *, path: str) -> dict[str, Any]:
    """One feature's sub-section: absent or ``null`` ⇒ ``{}`` (all defaults); anything else that is
    not an object — ``false``, a list — is an error rather than a silent "off"."""
    raw = section.get(key)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: 'audio_processing.{key}' must be an object"
        )
    return raw


def _audio_processing_config(section: Any, *, path: str) -> AudioProcessingConfig:
    """Parse the optional ``audio_processing`` section (absent ⇒ all features disabled)."""
    if section is None:
        return AudioProcessingConfig()
    if not isinstance(section, dict):
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: section 'audio_processing' must be an object"
        )

    # Strict like every other app-owned section: a misspelt `echo_cancelation` must not load as
    # "echo cancellation off" — the assistant would then answer its own voice with nothing to say why.
    _reject_unknown(section, _AUDIO_PROCESSING_KEYS, "audio_processing", path=path)
    aec_raw = _feature_section(section, "echo_cancellation", path=path)
    ns_raw = _feature_section(section, "noise_suppression", path=path)
    _reject_unknown(
        aec_raw,
        _ECHO_CANCELLATION_KEYS,
        "audio_processing.echo_cancellation",
        path=path,
    )
    _reject_unknown(
        ns_raw, _NOISE_SUPPRESSION_KEYS, "audio_processing.noise_suppression", path=path
    )

    echo = EchoCancellationConfig(
        enabled=_typed(
            aec_raw,
            "audio_processing.echo_cancellation.enabled",
            bool,
            False,
            path=path,
        ),
        stream_delay_ms=_typed(
            aec_raw,
            "audio_processing.echo_cancellation.stream_delay_ms",
            int,
            0,
            path=path,
        ),
    )
    level = _typed(
        ns_raw, "audio_processing.noise_suppression.level", int, 2, path=path
    )
    if not 0 <= level <= 3:
        raise ValueError(
            f"config file {path!r}: 'audio_processing.noise_suppression.level' must be 0-3, "
            f"got {level}"
        )
    noise = NoiseSuppressionConfig(
        enabled=_typed(
            ns_raw, "audio_processing.noise_suppression.enabled", bool, False, path=path
        ),
        level=level,
    )
    return AudioProcessingConfig(echo_cancellation=echo, noise_suppression=noise)
