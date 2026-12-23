"""Functional tests for the computer embodiment's definition (specs/computer-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
``config`` — ``microphone``, ``speaker``, ``camera``, each on by default — through
``from_definition``, the parser the loader calls. The ``audio_processing`` cases live with that
feature, in ``test_audio_processing.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from asr_engine.config import AudioSourceConfig

from wica_interaction.config import WicaInteractionConfig
from wica_interaction.device import CameraDevice, MicrophoneDevice, SpeakerDevice
from wica_interaction.embodiments.computer.config import (
    CameraConfig,
    ComputerConfig,
    SpeakerConfig,
    from_definition,
)

PATH = "app.json"


ALL = ("microphone", "speaker", "camera")


def _parse(config: dict, devices: tuple[str, ...] = ALL) -> ComputerConfig:
    return from_definition(
        "laptop", config, devices=devices, capabilities=(), path=PATH
    )


def test_an_empty_config_is_the_three_devices_at_their_defaults() -> None:
    cfg = _parse({})

    assert cfg.name == "laptop" and cfg.capabilities == ()
    # Absent `microphone`: the default input device.
    assert cfg.microphone == AudioSourceConfig()
    assert cfg.speaker == SpeakerConfig(device=None)
    assert cfg.camera == CameraConfig(device=0)
    assert not cfg.audio_processing.any_enabled  # absent ⇒ every feature off
    assert dict(cfg.slots) == {
        "microphone": MicrophoneDevice,
        "speaker": SpeakerDevice,
        "camera": CameraDevice,
    }


def test_the_microphone_is_asr_engines_audio_source_document() -> None:
    cfg = _parse({"microphone": {"type": "input-device", "device": "BlackHole 2ch"}})
    assert cfg.microphone is not None
    assert cfg.microphone.type == "input-device"
    assert cfg.microphone.device == "BlackHole 2ch"

    file = _parse({"microphone": {"type": "file", "audio_file": "speech.wav"}})
    assert file.microphone is not None and file.microphone.audio_file == "speech.wav"


def test_a_microphone_that_is_not_an_object_raises() -> None:
    with pytest.raises(
        ValueError, match="'microphone' of embodiment 'laptop' must be an object"
    ):
        _parse({"microphone": "BlackHole"})


def test_a_microphone_field_error_is_asr_engines_own() -> None:
    with pytest.raises(ValueError, match="audio_file does not apply"):
        _parse({"microphone": {"type": "input-device", "audio_file": "x.wav"}})


def test_a_custom_microphone_is_refused() -> None:
    """The body has to open something: `custom` names nothing to open."""
    with pytest.raises(ValueError, match="cannot be of type 'custom'"):
        _parse({"microphone": {"type": "custom"}})


@pytest.mark.parametrize(
    "devices",
    [(), ("microphone",), ("camera", "speaker"), ALL],
)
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


@pytest.mark.parametrize("device", [True, 1.5, []])
def test_speaker_device_of_the_wrong_type_raises(device: object) -> None:
    with pytest.raises(ValueError, match="speaker.device must be an integer, a string"):
        _parse({"speaker": {"device": device}})


# --- The `camera` block ---------------------------------------------------------------------------


@pytest.mark.parametrize("device", [0, 2, "/dev/video0", "http://cam.local/stream"])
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


@pytest.mark.parametrize("device", [True, 1.5, None, []])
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
