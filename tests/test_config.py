"""Functional tests for the one config file (specs/configuration.md).

Drives the loader the way the entry point does — ``load_config`` — plus the pieces it is made of:
``read_config_file`` (the file rules), ``load_app_config`` (the shared sections), ``body_of`` and
``config_problems`` (which body the sections describe, and the rules across them). The sections a
body adds are tested with that body (``tests/reachy/test_config.py``,
``tests/computer/test_config.py``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from asr_engine.config import ASREngineConfig
from wica.config import WicaConfig

from wica_interaction.computer.config import ComputerConfig
from wica_interaction.config import (
    COMPUTER,
    AppConfig,
    VisionConfig,
    body_of,
    config_problems,
    load_app_config,
    load_config,
    read_config_file,
)
from wica_interaction.reachy.config import ReachyConfig


def _composed(system_prompt_file: str = "prompts/reachy.md") -> dict:
    """A full, valid shared config using env-reference keys (no literals, no env reads at load)."""
    return {
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "claude-sonnet-5",
                "api_key_env": "WICA_ANTHROPIC_API_KEY",
                "system_prompt_file": system_prompt_file,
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
                "dictation_default_segmentation_mode": "timeout",
                "segmentation": {"end_of_speech_timeout_s": 2.0},
            }
        },
    }


def _write(tmp_path: Path, config: dict, name: str = "app.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def _load(tmp_path: Path, config: dict) -> AppConfig:
    """The shared part of *config*, loaded from a file the way the entry point loads it."""
    return load_config(_write(tmp_path, config)).app


def test_happy_path_builds_both_engine_configs(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _composed())

    assert isinstance(cfg, AppConfig)

    assert isinstance(cfg.wica, WicaConfig)
    assert cfg.wica.agent.provider == "anthropic"
    assert cfg.wica.agent.model == "claude-sonnet-5"

    assert isinstance(cfg.asr_engine, ASREngineConfig)
    assert cfg.asr_engine.module.type == "deepgram-v2"
    assert cfg.asr_engine.dictation_default_segmentation_mode == "timeout"


def test_system_prompt_file_is_located_against_config_dir(tmp_path: Path) -> None:
    # A relative system_prompt_file must resolve against the config file's own directory,
    # proving base_dir was threaded into WicaConfig.from_dict. Compare *resolved* paths:
    # WICA calls Path.resolve(), which canonicalizes symlinks (macOS /var -> /private/var).
    cfg = _load(tmp_path, _composed(system_prompt_file="prompts/reachy.md"))

    located = cfg.wica.agent.system_prompt_file
    assert located is not None
    expected = (tmp_path / "prompts" / "reachy.md").resolve()
    assert Path(located).resolve() == expected
    # Located, not read: the file need not exist.
    assert not expected.exists()


def test_missing_file_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="could not read config file"):
        read_config_file(str(tmp_path / "does-not-exist.json"))


def test_invalid_json_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "app.json"
    path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        read_config_file(str(path))


def test_non_object_top_level_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "app.json"
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(ValueError, match="must contain a JSON object"):
        read_config_file(str(path))


@pytest.mark.parametrize("wica", ["absent", None])
def test_missing_section_names_the_missing_key(tmp_path: Path, wica: object) -> None:
    config = _composed()
    if wica == "absent":
        del config["wica"]
    else:
        config["wica"] = None  # `null` is absent: off, and this one is required
    with pytest.raises(ValueError, match="missing required section.*'wica'"):
        _load(tmp_path, config)


@pytest.mark.parametrize("asr", ["absent", None])
def test_without_an_asr_section_there_is_no_recognizer(
    tmp_path: Path, asr: object
) -> None:
    # Speech recognition is optional: the file loads, and the person types.
    config = _composed()
    if asr == "absent":
        del config["asr"]
    else:
        config["asr"] = None
    cfg = _load(tmp_path, config)
    assert cfg.asr_engine is None
    assert cfg.wica.agent.provider == "anthropic"


def test_load_app_config_alone_takes_a_parsed_object(tmp_path: Path) -> None:
    # The step a host composing its own file reuses: the shared sections of an object it parsed.
    path = _write(tmp_path, _composed())
    cfg = load_app_config(read_config_file(path), path=path)
    assert isinstance(cfg.asr_engine, ASREngineConfig)
    assert cfg.vision is None


def test_section_without_engine_block_raises(tmp_path: Path) -> None:
    config = _composed()
    config["asr"] = {"not_engine": {}}
    with pytest.raises(
        ValueError, match="section 'asr' must be an object with an 'engine' block"
    ):
        _load(tmp_path, config)


def test_unknown_top_level_section_names_it(tmp_path: Path) -> None:
    # A misspelt section is an error, not a module silently off.
    config = {**_composed(), "visoin": {"enabled": True}}
    with pytest.raises(ValueError, match="unknown section.*'visoin'"):
        _load(tmp_path, config)


# --- One file, one body (specs/configuration.md, "One file, one body") -------------------------


def test_a_file_naming_no_robot_is_the_computer(tmp_path: Path) -> None:
    config = {**_composed(), "tts": {"engine": {"module": {"type": "elevenlabs"}}}}
    assert body_of(config) is COMPUTER
    loaded = load_config(_write(tmp_path, config))
    assert isinstance(loaded, ComputerConfig)
    assert loaded.tts_engine is not None
    assert loaded.tts_engine.module["type"] == "elevenlabs"


def test_a_reachy_section_makes_the_file_the_robots(tmp_path: Path) -> None:
    config = {**_composed(), "reachy": {"backend": "fake"}}
    assert body_of(config).name == "reachy"
    loaded = load_config(_write(tmp_path, config))
    assert isinstance(loaded, ReachyConfig)
    assert loaded.reachy.backend == "fake"
    # The shared part is the same object shape whatever the body.
    assert loaded.app.wica.agent.provider == "anthropic"


def test_a_null_robot_section_is_off_so_the_file_is_the_computers(
    tmp_path: Path,
) -> None:
    config = {**_composed(), "reachy": None, "camera": {"device": 1}}
    assert config_problems(config) == []
    loaded = load_config(_write(tmp_path, config))
    assert isinstance(loaded, ComputerConfig)
    assert loaded.camera.device == 1


def test_audio_processing_needs_a_recognizer(tmp_path: Path) -> None:
    config = _composed()
    del config["asr"]
    config["audio_processing"] = {"noise_suppression": {"enabled": True}}
    assert config_problems(config) == [
        "'audio_processing' needs 'asr': it cleans the microphone the recognizer reads"
    ]
    with pytest.raises(ValueError, match="'audio_processing' needs 'asr'"):
        load_config(_write(tmp_path, config))


def test_a_valid_file_has_no_problem_across_its_sections() -> None:
    computer = {**_composed(), "tts": {"engine": {}}, "audio_processing": {}}
    assert config_problems(computer) == []
    assert config_problems({**_composed(), "reachy": {}}) == []


def test_every_computer_section_next_to_a_robot_is_named() -> None:
    config = {**_composed(), "reachy": {}, "tts": {"engine": {}}, "camera": {}}
    problems = config_problems(config)
    assert [p.split(":")[0] for p in problems] == [
        "'reachy' and 'camera' cannot both be set",
        "'reachy' and 'tts' cannot both be set",
    ]


def test_a_body_whose_extra_is_missing_is_a_value_error_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The robot's package is imported only for a robot's file. Without its extra that import fails:
    # the loader says which extra to install, as the one error type the entry point catches.
    monkeypatch.setitem(sys.modules, "wica_interaction.reachy.config", None)
    path = _write(tmp_path, {**_composed(), "reachy": {"backend": "fake"}})
    with pytest.raises(ValueError, match=r"install wica-interaction\[reachy\]"):
        load_config(path)
    # A computer file never touches it.
    assert isinstance(load_config(_write(tmp_path, _composed())), ComputerConfig)


def test_loads_with_credentials_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The composed file references keys by env-var name; with those vars unset, loading must still
    # succeed (no env read at load — the "app opens without credentials" contract).
    for var in ("WICA_ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    cfg = _load(tmp_path, _composed())
    assert cfg.wica.agent.api_key_env == "WICA_ANTHROPIC_API_KEY"


def test_engine_validation_error_propagates(tmp_path: Path) -> None:
    # A field-level error is the engine's own, raised as-is — not swallowed or re-wrapped here.
    config = _composed()
    config["asr"]["engine"]["dictation_default_segmentation_mode"] = "nonsense"
    with pytest.raises(ValueError, match="dictation_default_segmentation_mode"):
        _load(tmp_path, config)


# --- The optional `vision` section (specs/configuration.md, "The `vision` section") ------------


def test_vision_absent_means_off(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _composed())
    assert cfg.vision is None


def test_vision_null_means_off(tmp_path: Path) -> None:
    cfg = _load(tmp_path, {**_composed(), "vision": None})
    assert cfg.vision is None


def test_vision_empty_object_takes_the_defaults(tmp_path: Path) -> None:
    cfg = _load(tmp_path, {**_composed(), "vision": {}})
    assert cfg.vision == VisionConfig(
        enabled=False,
        threshold=0.55,
        fps=10.0,
        max_hands=2,
        hold_s=0.3,
        release_hold_s=0.5,
        device=None,
    )


def test_vision_fields_are_carried(tmp_path: Path) -> None:
    section = {
        "enabled": True,
        "threshold": 0.7,
        "fps": 20,
        "max_hands": 1,
        "hold_s": 0,
        "release_hold_s": 1,
        "device": "cpu",
    }
    cfg = _load(tmp_path, {**_composed(), "vision": section})
    assert cfg.vision is not None
    assert cfg.vision == VisionConfig(
        enabled=True,
        threshold=0.7,
        fps=20.0,
        max_hands=1,
        hold_s=0.0,
        release_hold_s=1.0,
        device="cpu",
    )
    assert isinstance(cfg.vision.hold_s, float)  # the integer 0 is carried as a float


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ({"enabled": "yes"}, "vision.enabled"),
        ({"enabled": 1}, "vision.enabled"),
        ({"threshold": 1.5}, "vision.threshold"),
        ({"threshold": "high"}, "vision.threshold"),
        ({"threshold": True}, "vision.threshold"),
        ({"fps": 0}, "vision.fps"),
        ({"fps": -5}, "vision.fps"),
        ({"max_hands": 0}, "vision.max_hands"),
        ({"max_hands": 1.5}, "vision.max_hands"),
        ({"max_hands": 2.0}, "vision.max_hands"),
        ({"max_hands": True}, "vision.max_hands"),
        ({"max_hands": "two"}, "vision.max_hands"),
        ({"hold_s": -0.1}, "vision.hold_s"),
        ({"hold_s": "0.5"}, "vision.hold_s"),
        ({"hold_s": True}, "vision.hold_s"),
        ({"release_hold_s": -0.1}, "vision.release_hold_s"),
        ({"release_hold_s": "0.5"}, "vision.release_hold_s"),
        ({"device": 3}, "vision.device"),
    ],
)
def test_vision_invalid_value_names_the_field(
    tmp_path: Path, section: dict, field: str
) -> None:
    with pytest.raises(ValueError, match=field):
        _load(tmp_path, {**_composed(), "vision": section})


def test_vision_unknown_key_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'mirror'"):
        _load(tmp_path, {**_composed(), "vision": {"mirror": True}})


def test_vision_not_an_object_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'vision' must be an object"):
        _load(tmp_path, {**_composed(), "vision": "on"})
