"""Functional tests for the computer embodiment's definition (specs/computer-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
``config`` — ``microphone``, ``speaker``, ``camera``, each on by default — through
``from_definition``, the parser the loader calls. The ``audio_processing`` cases live with that
feature, in ``test_audio_processing.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from wica_interaction.camera_device import CameraDevice
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.computer.config import (
    AskedFormat,
    CameraConfig,
    ComputerConfig,
    MicrophoneConfig,
    SpeakerConfig,
    from_definition,
)
from wica_interaction.microphone_device import AudioFormat, MicrophoneDevice
from wica_interaction.speaker_device import SpeakerDevice

PATH = "app.json"
REPO = Path(__file__).resolve().parents[3]


ALL = ("microphone", "speaker", "camera")


def _parse(config: dict, devices: tuple[str, ...] = ALL) -> ComputerConfig:
    return from_definition(
        "laptop", config, devices=devices, capabilities=(), path=PATH
    )


def test_an_empty_config_is_the_three_devices_at_their_defaults() -> None:
    cfg = _parse({})

    assert cfg.name == "laptop" and cfg.capabilities == ()
    # Absent `microphone`: the default input device.
    assert cfg.microphone == MicrophoneConfig()
    assert cfg.speaker == SpeakerConfig(device=None)
    assert cfg.camera == CameraConfig(device=0)
    assert not cfg.audio_processing.any_enabled  # absent ⇒ every feature off
    assert dict(cfg.slots) == {
        "microphone": MicrophoneDevice,
        "speaker": SpeakerDevice,
        "camera": CameraDevice,
    }


def test_the_microphone_is_an_input_device_or_a_file() -> None:
    cfg = _parse({"microphone": {"type": "input-device", "device": "BlackHole 2ch"}})
    assert cfg.microphone is not None
    assert cfg.microphone.type == "input-device"
    assert cfg.microphone.device == "BlackHole 2ch"

    file = _parse({"microphone": {"type": "file", "audio_file": "speech.wav"}})
    assert file.microphone is not None and file.microphone.audio_file == "speech.wav"


@pytest.mark.parametrize("devices", [(), ("microphone",)])
def test_the_slots_are_the_devices_the_file_activates(devices: tuple[str, ...]) -> None:
    """Which devices are on is said by the file's `activated` block, not here: none listed is
    none filled. A device's block is checked all the same."""
    cfg = _parse({"camera": {"device": 2}}, devices)
    assert cfg.devices == devices and list(cfg.slots) == list(devices)
    assert cfg.camera == CameraConfig(device=2)


@pytest.mark.parametrize("section", ["speaker", "camera"])
def test_enabled_is_not_a_key_of_a_device(section: str) -> None:
    """A device is turned on in `activated`, like a capability."""
    with pytest.raises(ValueError, match="'enabled'"):
        _parse({section: {"enabled": False}})


@pytest.mark.parametrize(
    ("key", "where"),
    [("mic", "it is now 'microphone'"), ("tts", "type 'speech' under 'capabilities'")],
)
def test_a_key_of_the_shape_this_one_replaced_is_refused_naming_the_new_place(
    key: str, where: str
) -> None:
    with pytest.raises(ValueError, match=f"'{key}' is no longer a key.*{where}"):
        _parse({key: {}})


def test_an_unknown_key_of_the_config_is_named() -> None:
    with pytest.raises(ValueError, match="'config' of embodiment 'laptop'.*'speech'"):
        _parse({"speech": {"engine": {}}})


def test_echo_cancellation_needs_the_microphone_and_the_speaker() -> None:
    """Asked for with one of the two devices not activated, echo cancellation is off rather than
    an error; noise suppression still turns the processing on, as long as there is a microphone.
    Whether a voice is configured plays no part."""
    processing: dict[str, Any] = {"echo_cancellation": {"enabled": True}}
    cfg = _parse({"audio_processing": processing})
    assert cfg.echo_cancellation_on and cfg.processing_on

    cfg = _parse({"audio_processing": processing}, ("microphone", "camera"))
    assert cfg.audio_processing.echo_cancellation.enabled  # the file, as written
    assert not cfg.echo_cancellation_on and not cfg.processing_on

    processing["noise_suppression"] = {"enabled": True}
    cfg = _parse({"audio_processing": processing}, ("microphone", "camera"))
    assert not cfg.echo_cancellation_on and cfg.processing_on

    cfg = _parse({"audio_processing": processing}, ("speaker", "camera"))
    assert not cfg.echo_cancellation_on and not cfg.processing_on


# --- The `microphone` block -----------------------------------------------------------------------


def _microphone(block: Any) -> MicrophoneConfig:
    return MicrophoneConfig.from_dict(block, path="app.json")


def test_an_empty_block_is_the_systems_input_at_the_listeners_format() -> None:
    config = _microphone({})
    assert config == MicrophoneConfig()
    preferred = AudioFormat(24000, 1, "mulaw")
    assert config.audio_format.over(preferred) == preferred


def test_each_field_of_the_asked_format_replaces_the_listeners() -> None:
    config = _microphone({"audio_format": {"sample_rate": 48000, "encoding": None}})
    assert config.audio_format == AskedFormat(sample_rate=48000)
    assert config.audio_format.over(AudioFormat(24000, 2, "mulaw")) == AudioFormat(
        48000, 2, "mulaw"
    )


def test_a_file_keeps_its_silence() -> None:
    block = {"type": "file", "audio_file": "a.wav", "trailing_silence_s": 2}
    config = _microphone(block)
    assert (config.type, config.audio_file, config.trailing_silence_s) == (
        "file",
        "a.wav",
        2.0,
    )


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ("BlackHole", "'microphone' must be an object"),
        ({"type": "custom"}, "cannot be 'custom'"),
        ({"type": ["file"]}, "microphone.type cannot be"),
        ({"device": True}, "microphone.device must be"),
        ({"audio_file": "x.wav"}, "'input-device' does not take 'audio_file'"),
        ({"type": "file"}, "needs 'audio_file'"),
        (
            {"type": "file", "audio_file": "x", "device": 1},
            "'file' does not take 'device'",
        ),
        (
            {"type": "file", "audio_file": "x", "trailing_silence_s": -1},
            "trailing_silence_s must be",
        ),
        ({"audio_format": {"sample_rate": 0}}, "audio_format.sample_rate must be"),
        ({"audio_format": {"channels": True}}, "audio_format.channels must be"),
        ({"audio_format": {"encoding": "opus"}}, "audio_format.encoding must be"),
        ({"audio_format": {"rate": 1}}, "unknown key.*'rate'"),
    ],
)
def test_a_wrong_microphone_is_refused_naming_the_file_and_the_field(
    block: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=f"app.json.*{message}"):
        _microphone(block)


def test_a_block_written_for_asr_engine_reads_as_asr_engine_read_it() -> None:
    """The block was asr-engine's `audio_source`: a file written then means the same microphone."""
    from asr_engine.config import ASREngineConfig

    presets = REPO / "src/wica_interaction/embodiments/computer/presets"
    blocks: list[dict[str, Any]] = [
        *(json.loads(p.read_text())["microphone"] for p in presets.glob("*.json")),
        {},
        {"type": "input-device", "device": "BlackHole 2ch"},
        {"device": "USB", "audio_format": {"sample_rate": 48000, "channels": 2}},
        {"audio_format": {"encoding": "mulaw"}},
        {"type": "file", "audio_file": "speech.wav", "trailing_silence_s": 1.5},
    ]
    for block in blocks:
        theirs = ASREngineConfig.from_dict(
            {"module": {"type": "fake"}, "audio_source": block}
        ).audio_source
        ours = _microphone(block)
        assert (ours.type, ours.device, ours.audio_file) == (
            theirs.type,
            theirs.device,
            theirs.audio_file,
        )
        assert ours.trailing_silence_s == (theirs.trailing_silence_s or 0.0)
        asked = theirs.audio_format
        assert (
            ours.audio_format.sample_rate,
            ours.audio_format.channels,
            ours.audio_format.encoding,
        ) == (asked.sample_rate, asked.channels, asked.encoding)


# --- The `speaker` block --------------------------------------------------------------------------


@pytest.mark.parametrize("device", [None, 3, "Desk Speakers"])
def test_speaker_device_round_trips(device: int | str | None) -> None:
    assert _parse({"speaker": {"device": device}}).speaker == SpeakerConfig(
        device=device
    )


def test_speaker_not_an_object_raises() -> None:
    with pytest.raises(ValueError, match="'speaker' must be an object"):
        _parse({"speaker": "Desk Speakers"})


def test_speaker_unknown_key_names_it() -> None:
    with pytest.raises(ValueError, match="'volume'"):
        _parse({"speaker": {"volume": 3}})


@pytest.mark.parametrize("device", [True, 1.5])
def test_speaker_device_of_the_wrong_type_raises(device: object) -> None:
    with pytest.raises(ValueError, match="speaker.device must be an integer, a string"):
        _parse({"speaker": {"device": device}})


# --- The `camera` block ---------------------------------------------------------------------------


@pytest.mark.parametrize("device", [2, "/dev/video0"])
def test_camera_device_round_trips(device: int | str) -> None:
    assert _parse({"camera": {"device": device}}).camera == CameraConfig(device=device)


def test_camera_empty_object_takes_the_default() -> None:
    assert _parse({"camera": {}}).camera == CameraConfig(device=0)


def test_camera_null_takes_the_default() -> None:
    assert _parse({"camera": None}).camera == CameraConfig(device=0)


def test_camera_not_an_object_raises() -> None:
    with pytest.raises(ValueError, match="'camera' must be an object"):
        _parse({"camera": 0})


def test_camera_unknown_key_names_it() -> None:
    with pytest.raises(ValueError, match="'mirror'"):
        _parse({"camera": {"device": 0, "mirror": True}})


@pytest.mark.parametrize("device", [True, 1.5, None])
def test_camera_device_of_the_wrong_type_raises(device: object) -> None:
    # `None` here is an explicit null *inside* the block — an absent block is the default, but a
    # null device is a typo worth naming. `True` must not pass for the index 1 (bool subclasses int).
    with pytest.raises(
        ValueError, match="camera.device must be an integer or a string"
    ):
        _parse({"camera": {"device": device}})


def test_the_committed_template_loads() -> None:
    """The shipped template must open, and run without a hosted speech key: a local recognizer and
    a local voice, echo cancellation and hand signs activated, the webcam device 0."""
    cfg = WicaInteractionConfig.from_json_file(
        str(Path(__file__).resolve().parents[3] / "examples/configs/computer.json")
    )
    assert isinstance(cfg.body, ComputerConfig)
    by_name = {d.name: d for d in cfg.capabilities}
    assert by_name["hearing"].settings.module.type == "mlx-audio"
    assert by_name["speech"].settings.module["type"] == "phonon"
    assert cfg.body.audio_processing.echo_cancellation.enabled is True
    assert cfg.body.capabilities == ()
    assert list(by_name) == ["speech", "hearing", "hand_signs"]
    assert cfg.body.camera == CameraConfig()
    assert list(cfg.body.slots) == ["microphone", "speaker", "camera"]


# --- The preset (specs/computer-embodiment.md, "Presets") ------------------------------------------

_PRESET_AGENT = {
    "agent": {
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "api_key_env": "WICA_ANTHROPIC_API_KEY",
    }
}


def test_the_laptop_preset_turns_the_echo_canceller_on_and_leaves_the_rest_at_defaults() -> (
    None
):
    loaded = WicaInteractionConfig.from_dict(
        {
            "wica": _PRESET_AGENT,
            "embodiments": {
                "laptop": {"type": "computer", "config": {"extends": "computer:laptop"}}
            },
            "activated": {
                "embodiment": {
                    "name": "laptop",
                    "devices": ["microphone", "speaker", "camera"],
                }
            },
        }
    )
    plain = WicaInteractionConfig.from_dict(
        {
            "wica": _PRESET_AGENT,
            "embodiments": {"laptop": {"type": "computer"}},
            "activated": {
                "embodiment": {
                    "name": "laptop",
                    "devices": ["microphone", "speaker", "camera"],
                }
            },
        }
    )
    body, default = loaded.body, plain.body
    assert isinstance(body, ComputerConfig) and isinstance(default, ComputerConfig)
    assert body.audio_processing.echo_cancellation.enabled is True
    assert body.audio_processing.echo_cancellation.stream_delay_ms == 50
    # Everything else is written out at the body's defaults.
    assert (
        body.audio_processing.noise_suppression
        == default.audio_processing.noise_suppression
    )
    assert (body.microphone, body.speaker, body.camera) == (
        default.microphone,
        default.speaker,
        default.camera,
    )
