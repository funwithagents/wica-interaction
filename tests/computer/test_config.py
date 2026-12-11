"""Functional tests for the computer embodiment's definition (specs/computer-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
definition — ``mic``, ``camera`` and its one capability, ``speech`` — through ``from_definition``,
the parser the loader calls. The ``audio_processing`` cases live with that feature, in
``test_audio_processing.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tts_engine.config import TTSEngineConfig

from wica_interaction.computer.config import (
    CameraConfig,
    ComputerConfig,
    from_definition,
)
from wica_interaction.config import load_config

PATH = "app.json"


def _speech() -> dict:
    return {
        "module": {
            "type": "elevenlabs",
            "api_key_env": "ELEVENLABS_API_KEY",
            "voice_id": "JBFqnCBsd6RMkjVDRZzb",
        },
        "player": {"device": None},
    }


def _definition(**changes: Any) -> dict:
    """A full, valid computer definition using env-reference keys."""
    definition: dict[str, Any] = {
        "type": "computer",
        "capabilities": {"speech": _speech()},
    }
    definition.update(changes)
    return definition


def _parse(definition: dict) -> ComputerConfig:
    return from_definition("laptop", definition, path=PATH)


def test_happy_path_yields_this_bodys_voice_mic_and_camera() -> None:
    cfg = _parse(_definition())

    assert cfg.name == "laptop"
    assert isinstance(cfg.tts_engine, TTSEngineConfig)
    # The `speech` settings go verbatim to tts-engine's own loader, module dict and all.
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
    """`speech` is optional: not listed, the body has no voice to build."""
    cfg = _parse(_definition(capabilities={}))
    assert cfg.tts_engine is None


def test_echo_cancellation_runs_only_with_a_voice_to_cancel() -> None:
    """Asked for without `speech`, echo cancellation is off rather than an error; noise
    suppression, which needs no voice, still turns the processing on."""
    processing: dict[str, Any] = {"echo_cancellation": {"enabled": True}}
    cfg = _parse(_definition(capabilities={}, audio_processing=processing))
    assert cfg.audio_processing.echo_cancellation.enabled  # the file, as written
    assert not cfg.echo_cancellation_on
    assert not cfg.processing_on

    processing["noise_suppression"] = {"enabled": True}
    cfg = _parse(_definition(capabilities={}, audio_processing=processing))
    assert not cfg.echo_cancellation_on
    assert cfg.processing_on

    cfg = _parse(_definition(audio_processing={"echo_cancellation": {"enabled": True}}))
    assert cfg.echo_cancellation_on and cfg.processing_on


def test_speech_that_is_not_an_object_raises() -> None:
    with pytest.raises(
        ValueError, match="'speech' of embodiment 'laptop' must be an object"
    ):
        _parse(_definition(capabilities={"speech": "phonon"}))


def test_speech_field_error_propagates_from_the_engines_loader() -> None:
    # A field-level error is tts-engine's own, raised as-is — its ConfigError is a ValueError
    # subclass, so `run_app` still has one error type to catch.
    speech = _speech()
    speech["module"] = "elevenlabs"  # a string where the block belongs
    with pytest.raises(ValueError, match="'engine.module' must be an object"):
        _parse(_definition(capabilities={"speech": speech}))


def test_an_unknown_key_of_the_definition_is_named() -> None:
    with pytest.raises(ValueError, match="unknown key.*'tts'"):
        _parse(_definition(tts={"engine": {}}))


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
    cfg = load_config(
        str(Path(__file__).resolve().parents[2] / "config.computer.example.json")
    )
    assert isinstance(cfg.body, ComputerConfig)
    hearing = next(d for d in cfg.capabilities if d.name == "hearing")
    assert hearing.settings.module.type == "mlx-audio"
    assert cfg.body.tts_engine is not None
    assert cfg.body.tts_engine.module["type"] == "phonon"
    assert cfg.body.audio_processing.echo_cancellation.enabled is True
    assert cfg.activated == ("hearing", "speech", "hand_signs")
    assert cfg.body.camera == CameraConfig()
