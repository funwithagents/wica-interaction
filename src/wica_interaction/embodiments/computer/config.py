"""The computer embodiment's config: the ``config`` of its definition under ``embodiments``.

The computer is a body of devices only (specs/computer-embodiment.md): ``microphone`` (asr-engine's
``audio_source`` document, verbatim), ``speaker`` (the output device a voice plays on) and
``camera`` (the webcam), each on by default and turned off with ``"enabled": false``, plus
``audio_processing`` (app-owned: it couples this body's microphone and speaker). Its catalogue is
empty: what the agent hears, sees and says through it are the app's capabilities. See
specs/audio-processing.md for the processing section.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from asr_engine.config import ASREngineConfig, AudioSourceConfig

from wica_interaction.config import config_keys
from wica_interaction.device import (
    CameraDevice,
    Device,
    MicrophoneDevice,
    SpeakerDevice,
)

_CONFIG_KEYS = frozenset({"microphone", "speaker", "camera", "audio_processing"})
# Where each key of the shape this one replaced went: the message a file still holding it gets.
_MOVED_KEYS = {
    "mic": "it is now 'microphone'",
    "tts": (
        "the voice is now a capability: define one of type 'speech' under 'capabilities', "
        "with this block as its config, and name the output device in 'speaker'"
    ),
}
_SPEAKER_KEYS = frozenset({"device", "enabled"})
_CAMERA_KEYS = frozenset({"device", "enabled"})
_AUDIO_PROCESSING_KEYS = frozenset({"echo_cancellation", "noise_suppression"})
_ECHO_CANCELLATION_KEYS = frozenset({"enabled", "stream_delay_ms"})
_NOISE_SUPPRESSION_KEYS = frozenset({"enabled", "level"})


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


@dataclass(frozen=True)
class CameraConfig:
    """The optional `camera` block: the webcam.

    `device` is whatever `cv2.VideoCapture` takes — an index (default `0`) or a path/URL. Absent ⇒
    device `0`. `enabled` false: this body has no camera.
    """

    device: int | str = 0
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> CameraConfig:
        if not isinstance(data, dict):
            # ValueError (not TypeError) keeps one uniform error surface for a malformed file.
            message = f"config file {path!r}: 'camera' must be an object"
            raise ValueError(message)  # noqa: TRY004
        unknown = sorted(set(data) - _CAMERA_KEYS)
        if unknown:
            raise ValueError(
                f"config file {path!r}: 'camera' has unknown key(s): "
                f"{', '.join(repr(k) for k in unknown)}"
            )
        device = data.get("device", cls.device)
        # bool is a subclass of int, so guard the index from silently accepting True/False.
        if isinstance(device, bool) or not isinstance(device, (int, str)):
            message = (
                f"config file {path!r}: camera.device must be an integer or a string"
            )
            raise ValueError(message)  # noqa: TRY004
        return cls(device=device, enabled=_enabled(data, "camera", path=path))


@dataclass(frozen=True)
class SpeakerConfig:
    """The optional `speaker` block: where a voice plays.

    `device` is the output device, as `sounddevice` takes it (a name or an index); `None`, the
    default one. `enabled` false: this body has no speaker.
    """

    device: int | str | None = None
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: Any, *, path: str) -> SpeakerConfig:
        if not isinstance(data, dict):
            message = f"config file {path!r}: 'speaker' must be an object"
            raise ValueError(message)  # noqa: TRY004
        unknown = sorted(set(data) - _SPEAKER_KEYS)
        if unknown:
            raise ValueError(
                f"config file {path!r}: 'speaker' has unknown key(s): "
                f"{', '.join(repr(k) for k in unknown)}"
            )
        device = data.get("device")
        if device is not None and (
            isinstance(device, bool) or not isinstance(device, (int, str))
        ):
            message = f"config file {path!r}: speaker.device must be an integer, a string or null"
            raise ValueError(message)
        return cls(device=device, enabled=_enabled(data, "speaker", path=path))


def _enabled(data: Mapping[str, Any], section: str, *, path: str) -> bool:
    """A device section's `enabled` (default on), which must be a boolean."""
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        message = f"config file {path!r}: {section}.enabled must be true or false"
        raise ValueError(message)  # noqa: TRY004
    return enabled


@dataclass
class ComputerConfig:
    """This embodiment's whole config: its microphone, speaker, webcam and processing."""

    body: ClassVar[Literal["computer"]] = "computer"

    name: str
    # The activated capabilities of its catalogue: always empty, the catalogue is.
    capabilities: tuple[str, ...]
    # asr-engine's `audio_source` block for the microphone; `None`: the microphone is off.
    microphone: AudioSourceConfig | None
    speaker: SpeakerConfig
    audio_processing: AudioProcessingConfig
    camera: CameraConfig

    @property
    def slots(self) -> Mapping[str, type[Device]]:
        """The slots this body fills, and their kinds: each device unless turned off."""
        slots: dict[str, type[Device]] = {}
        if self.microphone is not None:
            slots["microphone"] = MicrophoneDevice
        if self.speaker.enabled:
            slots["speaker"] = SpeakerDevice
        if self.camera.enabled:
            slots["camera"] = CameraDevice
        return slots

    @property
    def echo_cancellation_on(self) -> bool:
        """Whether echo cancellation runs: asked for, with a microphone to clean and a speaker to
        take the reference from. It no longer depends on a voice being configured: with nothing
        played, the canceller subtracts silence."""
        return (
            self.audio_processing.echo_cancellation.enabled
            and self.microphone is not None
            and self.speaker.enabled
        )

    @property
    def processing_on(self) -> bool:
        """Whether the processing coordinator should be built: a feature that runs is on, and
        there is a microphone to process."""
        return self.microphone is not None and (
            self.echo_cancellation_on or self.audio_processing.noise_suppression.enabled
        )


def from_definition(
    name: str,
    config: Mapping[str, Any],
    *,
    capabilities: tuple[str, ...],
    path: str,
) -> ComputerConfig:
    """This body's config from its definition's *config* (specs/computer-embodiment.md,
    "Configuration"). Its catalogue is empty, so *capabilities* is. Field-level errors of the
    microphone document are asr-engine's, unchanged."""
    for key, where in _MOVED_KEYS.items():
        if key in config:
            raise ValueError(
                f"config file {path!r}: {key!r} is no longer a key of embodiment {name!r}: {where}"
            )
    config_keys(config, _CONFIG_KEYS, name=name, path=path)
    return ComputerConfig(
        name=name,
        capabilities=tuple(capabilities),
        microphone=_microphone(config.get("microphone"), name=name, path=path),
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


def _microphone(document: Any, *, name: str, path: str) -> AudioSourceConfig | None:
    """The `microphone` section: asr-engine's `audio_source` document plus `enabled`. Absent: the
    default input device. `None` when turned off. A `custom` source is refused: this body has to
    open something."""
    if document is None:
        return AudioSourceConfig()
    if not isinstance(document, Mapping):
        raise ValueError(  # noqa: TRY004
            f"config file {path!r}: 'microphone' of embodiment {name!r} must be an object "
            "(asr-engine's audio_source document)"
        )
    block = dict(document)
    if not _enabled(block, "microphone", path=path):
        return None
    block.pop("enabled", None)
    # asr-engine checks this block as part of an engine block, and offers no loader for it alone:
    # it is handed over next to the library's built-in stand-in module, which needs nothing.
    source = ASREngineConfig.from_dict(
        {"module": {"type": "fake"}, "audio_source": block}
    ).audio_source
    if source.type == "custom":
        raise ValueError(
            f"config file {path!r}: 'microphone' of embodiment {name!r} cannot be of type "
            "'custom': name an input device or a file"
        )
    return source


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
