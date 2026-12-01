"""Functional tests for the computer embodiment's config loader (specs/computer-embodiment.md).

The shared sections are tested in ``tests/test_config.py``; what is pinned here is this loader's own
sections — ``tts`` and ``camera`` — and that it rejects a section belonging to another body. The
``audio_processing`` cases live with that feature, in ``test_audio_processing.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tts_engine.config import TTSEngineConfig

from wica_interaction.computer.config import CameraConfig, ComputerConfig, load_config


def _composed() -> dict:
    """A full, valid computer config using env-reference keys (no literals, no env reads at load)."""
    return {
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "claude-sonnet-5",
                "api_key_env": "WICA_ANTHROPIC_API_KEY",
                "system_prompt_file": "prompts/computer.md",
            }
        },
        "tts": {
            "engine": {
                "module": {
                    "type": "elevenlabs",
                    "api_key_env": "ELEVENLABS_API_KEY",
                    "voice_id": "JBFqnCBsd6RMkjVDRZzb",
                },
                "player": {"device": None},
            }
        },
        "asr": {
            "engine": {
                "module": {
                    "type": "deepgram-v2",
                    "api_key_env": "DEEPGRAM_API_KEY",
                    "model": "nova-3",
                },
                "audio_source": {"type": "input-device", "device": None},
            }
        },
    }


def _write(tmp_path: Path, config: dict, name: str = "app.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def test_happy_path_yields_the_shared_config_plus_this_bodys_sections(
    tmp_path: Path,
) -> None:
    cfg = load_config(_write(tmp_path, _composed()))

    assert isinstance(cfg, ComputerConfig)
    # The shared sections live under `.app`, untouched by this loader.
    assert cfg.app.wica.agent.provider == "anthropic"
    assert cfg.app.asr_engine.module.type == "deepgram-v2"
    assert cfg.app.vision is None

    assert isinstance(cfg.tts_engine, TTSEngineConfig)
    # The `engine` block goes verbatim to tts-engine's own loader, module dict and all.
    assert cfg.tts_engine.module["type"] == "elevenlabs"
    assert cfg.tts_engine.module["voice_id"] == "JBFqnCBsd6RMkjVDRZzb"
    assert not cfg.audio_processing.any_enabled  # absent ⇒ every feature off
    assert cfg.camera == CameraConfig(device=0)  # absent ⇒ the default device


@pytest.mark.parametrize("absent", ["missing", "null"])
def test_without_a_tts_section_the_config_has_no_voice(
    tmp_path: Path, absent: str
) -> None:
    """`tts` is optional: absent or `null`, the file loads with no voice to build."""
    config = _composed()
    if absent == "missing":
        del config["tts"]
    else:
        config["tts"] = None
    cfg = load_config(_write(tmp_path, config))

    assert cfg.tts_engine is None
    assert cfg.app.asr_engine.module.type == "deepgram-v2"  # the rest is untouched


def test_echo_cancellation_runs_only_with_a_voice_to_cancel(tmp_path: Path) -> None:
    """Asked for in a file with no `tts`, echo cancellation is off rather than an error; noise
    suppression, which needs no voice, still turns the processing on."""
    config = _composed()
    del config["tts"]
    config["audio_processing"] = {"echo_cancellation": {"enabled": True}}
    cfg = load_config(_write(tmp_path, config))
    assert cfg.audio_processing.echo_cancellation.enabled  # the file, as written
    assert not cfg.echo_cancellation_on
    assert not cfg.processing_on

    config["audio_processing"]["noise_suppression"] = {"enabled": True}
    cfg = load_config(_write(tmp_path, config))
    assert not cfg.echo_cancellation_on
    assert cfg.processing_on

    with_voice = _composed()
    with_voice["audio_processing"] = {"echo_cancellation": {"enabled": True}}
    cfg = load_config(_write(tmp_path, with_voice))
    assert cfg.echo_cancellation_on and cfg.processing_on


def test_tts_without_an_engine_block_raises(tmp_path: Path) -> None:
    config = _composed()
    config["tts"] = {"module": {"type": "elevenlabs"}}  # the engine block, one level up
    with pytest.raises(
        ValueError, match="section 'tts' must be an object with an 'engine' block"
    ):
        load_config(_write(tmp_path, config))


def test_tts_field_error_propagates_from_the_engines_loader(tmp_path: Path) -> None:
    # A field-level error is tts-engine's own, raised as-is — its ConfigError is a ValueError
    # subclass, so `run_app` still has one error type to catch.
    config = _composed()
    config["tts"]["engine"]["module"] = "elevenlabs"  # a string where the block belongs
    with pytest.raises(ValueError, match="'engine.module' must be an object"):
        load_config(_write(tmp_path, config))


def test_loads_with_credentials_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("WICA_ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    cfg = load_config(_write(tmp_path, _composed()))
    assert cfg.tts_engine is not None
    assert cfg.tts_engine.module["api_key_env"] == "ELEVENLABS_API_KEY"


def test_a_reachy_section_is_rejected(tmp_path: Path) -> None:
    # A robot file handed to the computer command fails on its own section, rather than being
    # silently ignored (specs/configuration.md, "Each embodiment loads its own file").
    config = _composed()
    config["reachy"] = {"backend": "sim"}
    with pytest.raises(ValueError, match="unknown section.*'reachy'"):
        load_config(_write(tmp_path, config))


# --- The `camera` section (specs/computer-embodiment.md, "Configuration") ----------------------


@pytest.mark.parametrize("device", [0, 2, "/dev/video0", "http://cam.local/stream"])
def test_camera_device_round_trips(tmp_path: Path, device: int | str) -> None:
    cfg = load_config(_write(tmp_path, {**_composed(), "camera": {"device": device}}))
    assert cfg.camera == CameraConfig(device=device)


def test_camera_empty_object_takes_the_default(tmp_path: Path) -> None:
    cfg = load_config(_write(tmp_path, {**_composed(), "camera": {}}))
    assert cfg.camera == CameraConfig(device=0)


def test_camera_null_takes_the_default(tmp_path: Path) -> None:
    cfg = load_config(_write(tmp_path, {**_composed(), "camera": None}))
    assert cfg.camera == CameraConfig(device=0)


def test_camera_not_an_object_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="section 'camera' must be an object"):
        load_config(_write(tmp_path, {**_composed(), "camera": 0}))


def test_camera_unknown_key_names_it(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'mirror'"):
        load_config(
            _write(tmp_path, {**_composed(), "camera": {"device": 0, "mirror": True}})
        )


@pytest.mark.parametrize("device", [True, 1.5, None, []])
def test_camera_device_of_the_wrong_type_raises(tmp_path: Path, device: object) -> None:
    # `None` here is an explicit null *inside* the section — an absent section is the default, but a
    # null device is a typo worth naming. `True` must not pass for the index 1 (bool subclasses int).
    with pytest.raises(
        ValueError, match="camera.device must be an integer or a string"
    ):
        load_config(_write(tmp_path, {**_composed(), "camera": {"device": device}}))


def test_the_committed_template_loads() -> None:
    """The shipped template must open, and run without a hosted speech key: a local recognizer and
    a local voice, echo cancellation and hand signs on, everything else at its default (the
    webcam is device 0)."""
    cfg = load_config(
        str(Path(__file__).resolve().parents[2] / "config.computer.example.json")
    )
    assert cfg.app.asr_engine.module.type == "mlx-audio"
    assert cfg.tts_engine is not None
    assert cfg.tts_engine.module["type"] == "phonon"
    assert cfg.audio_processing.echo_cancellation.enabled is True
    assert cfg.app.vision is not None and cfg.app.vision.enabled is True
    assert cfg.camera == CameraConfig()
