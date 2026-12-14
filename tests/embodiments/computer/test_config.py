"""Functional tests for the computer embodiment's definition (specs/computer-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
``config`` — ``mic``, ``tts``, ``camera`` — and its one capability, ``speech``, through
``from_definition``, the parser the loader calls. The ``audio_processing`` cases live with that feature, in
``test_audio_processing.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tts_engine.config import TTSEngineConfig

from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.computer.config import (
    CameraConfig,
    ComputerConfig,
    from_definition,
)

PATH = "app.json"


def _tts() -> dict:
    return {
        "module": {
            "type": "elevenlabs",
            "api_key_env": "ELEVENLABS_API_KEY",
            "voice_id": "JBFqnCBsd6RMkjVDRZzb",
        },
        "player": {"device": None},
    }


def _definition(**changes: Any) -> dict:
    """A full, valid computer config using env-reference keys."""
    config: dict[str, Any] = {"tts": _tts()}
    config.update(changes)
    return config


def _parse(config: dict, capabilities: tuple[str, ...] = ("speech",)) -> ComputerConfig:
    return from_definition("laptop", config, capabilities=capabilities, path=PATH)


def test_happy_path_yields_this_bodys_voice_mic_and_camera() -> None:
    cfg = _parse(_definition())

    assert cfg.name == "laptop"
    assert isinstance(cfg.tts_engine, TTSEngineConfig)
    # The `tts` block goes verbatim to tts-engine's own loader, module dict and all.
    assert cfg.tts_engine.module["type"] == "elevenlabs"
    assert cfg.tts_engine.module["voice_id"] == "JBFqnCBsd6RMkjVDRZzb"
    assert not cfg.audio_processing.any_enabled  # absent ⇒ every feature off
    assert cfg.camera == CameraConfig(device=0)  # absent ⇒ the default device
    # Absent `mic`: the default input device, which is what the recognizer is given.
    assert cfg.audio_source == {"type": "input-device", "device": None}


def test_the_mic_document_is_what_the_recognizer_is_given() -> None:
    mic = {"type": "input-device", "device": "BlackHole 2ch"}
    assert _parse(_definition(mic=mic)).audio_source == mic


def test_a_mic_that_is_not_an_object_raises() -> None:
    with pytest.raises(
        ValueError, match="'mic' of embodiment 'laptop' must be an object"
    ):
        _parse(_definition(mic="BlackHole"))


def test_without_speech_the_config_has_no_voice() -> None:
    """`speech` is optional: not activated, the body has no voice to build, even with a `tts`
    configured (checked, and left unused)."""
    cfg = _parse(_definition(), capabilities=())
    assert cfg.tts_engine is None and cfg.capabilities == ()
    cfg = _parse(_definition(tts=None), capabilities=())
    assert cfg.tts_engine is None


def test_speech_activated_needs_a_tts() -> None:
    with pytest.raises(
        ValueError, match="'speech' is activated but embodiment 'laptop' has no 'tts'"
    ):
        _parse(_definition(tts=None))


def test_a_tts_left_unused_is_still_checked() -> None:
    tts = _tts()
    tts["module"] = "elevenlabs"
    with pytest.raises(ValueError, match="'engine.module' must be an object"):
        _parse(_definition(tts=tts), capabilities=())


def test_echo_cancellation_runs_only_with_a_voice_to_cancel() -> None:
    """Asked for without `speech`, echo cancellation is off rather than an error; noise
    suppression, which needs no voice, still turns the processing on."""
    processing: dict[str, Any] = {"echo_cancellation": {"enabled": True}}
    cfg = _parse(_definition(audio_processing=processing), capabilities=())
    assert cfg.audio_processing.echo_cancellation.enabled  # the file, as written
    assert not cfg.echo_cancellation_on
    assert not cfg.processing_on

    processing["noise_suppression"] = {"enabled": True}
    cfg = _parse(_definition(audio_processing=processing), capabilities=())
    assert not cfg.echo_cancellation_on
    assert cfg.processing_on

    cfg = _parse(_definition(audio_processing={"echo_cancellation": {"enabled": True}}))
    assert cfg.echo_cancellation_on and cfg.processing_on


def test_a_tts_that_is_not_an_object_raises() -> None:
    with pytest.raises(
        ValueError, match="'tts' of embodiment 'laptop' must be an object"
    ):
        _parse(_definition(tts="phonon"))


def test_tts_field_error_propagates_from_the_engines_loader() -> None:
    # A field-level error is tts-engine's own, raised as-is — its ConfigError is a ValueError
    # subclass, so `run_app` still has one error type to catch.
    tts = _tts()
    tts["module"] = "elevenlabs"  # a string where the block belongs
    with pytest.raises(ValueError, match="'engine.module' must be an object"):
        _parse(_definition(tts=tts))


def test_an_unknown_key_of_the_config_is_named() -> None:
    with pytest.raises(ValueError, match="'config' of embodiment 'laptop'.*'speech'"):
        _parse(_definition(speech={"engine": {}}))


def test_loads_with_credentials_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    cfg = _parse(_definition())
    assert cfg.tts_engine is not None
    assert cfg.tts_engine.module["api_key_env"] == "ELEVENLABS_API_KEY"


# --- The `camera` block ---------------------------------------------------------------------------


@pytest.mark.parametrize("device", [0, 2, "/dev/video0", "http://cam.local/stream"])
def test_camera_device_round_trips(device: int | str) -> None:
    assert _parse(_definition(camera={"device": device})).camera == CameraConfig(
        device=device
    )


def test_camera_empty_object_takes_the_default() -> None:
    assert _parse(_definition(camera={})).camera == CameraConfig(device=0)


def test_camera_null_takes_the_default() -> None:
    assert _parse(_definition(camera=None)).camera == CameraConfig(device=0)


def test_camera_not_an_object_raises() -> None:
    with pytest.raises(ValueError, match="'camera' must be an object"):
        _parse(_definition(camera=0))


def test_camera_unknown_key_names_it() -> None:
    with pytest.raises(ValueError, match="'mirror'"):
        _parse(_definition(camera={"device": 0, "mirror": True}))


@pytest.mark.parametrize("device", [True, 1.5, None, []])
def test_camera_device_of_the_wrong_type_raises(device: object) -> None:
    # `None` here is an explicit null *inside* the block — an absent block is the default, but a
    # null device is a typo worth naming. `True` must not pass for the index 1 (bool subclasses int).
    with pytest.raises(
        ValueError, match="camera.device must be an integer or a string"
    ):
        _parse(_definition(camera={"device": device}))


def test_the_committed_template_loads() -> None:
    """The shipped template must open, and run without a hosted speech key: a local recognizer and
    a local voice, echo cancellation and hand signs activated, the webcam device 0."""
    cfg = WicaInteractionConfig.from_json_file(
        str(Path(__file__).resolve().parents[3] / "config.computer.example.json")
    )
    assert isinstance(cfg.body, ComputerConfig)
    hearing = next(d for d in cfg.capabilities if d.name == "hearing")
    assert hearing.settings.module.type == "mlx-audio"
    assert cfg.body.tts_engine is not None
    assert cfg.body.tts_engine.module["type"] == "phonon"
    assert cfg.body.audio_processing.echo_cancellation.enabled is True
    assert cfg.body.capabilities == ("speech",)
    assert [d.name for d in cfg.capabilities] == ["hearing", "hand_signs"]
    assert cfg.body.camera == CameraConfig()
