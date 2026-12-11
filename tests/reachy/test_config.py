"""Functional tests for the Reachy Mini embodiment's config loader (specs/reachy-embodiment.md).

The shared sections are tested in ``tests/test_config.py``; what is pinned here is this loader's
own section — the verbatim bridge config — and that a computer section next to it is refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.config import load_config as load_any_config
from wica_interaction.reachy.config import ReachyConfig


def load_config(path: str) -> ReachyConfig:
    """The file at *path* through the app's one loader, which must describe this body."""
    config = load_any_config(path)
    assert isinstance(config, ReachyConfig)
    return config


def _composed() -> dict:
    """A full, valid reachy config: the shared sections plus a `reachy` block."""
    return {
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "claude-sonnet-5",
                "api_key_env": "WICA_ANTHROPIC_API_KEY",
                "system_prompt_file": "prompts/reachy.md",
            }
        },
        "asr": {
            "engine": {
                "module": {
                    "type": "deepgram-v2",
                    "api_key_env": "DEEPGRAM_API_KEY",
                    "model": "nova-3",
                },
                "audio_source": {"type": "custom"},
            }
        },
        "reachy": {
            "tts": {
                "module": {"type": "pocket", "voice": "george", "device": "auto"},
                "player": {"device": None},
            }
        },
    }


def _write(tmp_path: Path, config: dict, name: str = "app.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def test_happy_path_yields_the_shared_config_and_a_bridge_config(
    tmp_path: Path,
) -> None:
    cfg = load_config(_write(tmp_path, _composed()))

    assert isinstance(cfg, ReachyConfig)
    # The shared sections live under `.app`, untouched by this loader.
    assert cfg.app.wica.agent.provider == "anthropic"
    assert cfg.app.asr_engine is not None
    assert cfg.app.asr_engine.module.type == "deepgram-v2"

    # The `reachy` section is a verbatim bridge config, delegated to ReachyMiniConfig.from_dict.
    assert isinstance(cfg.reachy, ReachyMiniConfig)
    assert cfg.reachy.backend == "real"
    assert cfg.reachy.tts is not None
    assert cfg.reachy.tts["module"]["type"] == "pocket"
    # The module block is carried through verbatim, extra fields intact.
    assert cfg.reachy.tts["module"]["voice"] == "george"


@pytest.mark.parametrize("backend", ["real", "sim", "fake"])
def test_reachy_backend_round_trips(tmp_path: Path, backend: str) -> None:
    config = _composed()
    config["reachy"]["backend"] = backend
    cfg = load_config(_write(tmp_path, config))
    assert cfg.reachy.backend == backend


def test_reachy_daemon_block_is_parsed(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["backend"] = "sim"
    config["reachy"]["daemon"] = {"spawn": "auto", "headless": False}
    cfg = load_config(_write(tmp_path, config))
    assert cfg.reachy.daemon.spawn == "auto"
    assert cfg.reachy.daemon.headless is False


def test_reachy_audio_profile_is_carried(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["audio"] = {"xvf3800": [["AEC_ENABLE", [1]]]}
    cfg = load_config(_write(tmp_path, config))
    assert cfg.reachy.audio.xvf3800 == [["AEC_ENABLE", [1]]]


def test_an_empty_reachy_section_is_the_bridges_own_defaults(tmp_path: Path) -> None:
    # `{}` still selects the robot: the section is present, every field at the bridge's default.
    config = _composed()
    config["reachy"] = {}
    cfg = load_config(_write(tmp_path, config))
    assert cfg.reachy == ReachyMiniConfig()
    assert cfg.reachy.backend == "real"
    assert cfg.reachy.tts is None


def test_invalid_reachy_backend_raises(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["backend"] = "hologram"
    with pytest.raises(ValueError, match="'backend' must be one of"):
        load_config(_write(tmp_path, config))


def test_unknown_reachy_key_raises(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["bogus"] = True
    with pytest.raises(ValueError, match="unknown key"):
        load_config(_write(tmp_path, config))


def test_daemon_spawn_on_fake_backend_raises(tmp_path: Path) -> None:
    # The bridge spawns a daemon for `sim` (MuJoCo) and `real` (a USB-attached robot); only the
    # in-package `fake` has none, so that is the combination its loader rejects.
    config = _composed()
    config["reachy"]["backend"] = "fake"
    config["reachy"]["daemon"] = {"spawn": "auto"}
    with pytest.raises(ValueError, match="requires backend 'sim' or 'real'"):
        load_config(_write(tmp_path, config))


def test_daemon_spawn_on_real_backend_is_accepted(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["backend"] = "real"
    config["reachy"]["daemon"] = {"spawn": "auto"}
    loaded = load_config(_write(tmp_path, config))
    assert loaded.reachy.backend == "real"
    assert loaded.reachy.daemon.spawn == "auto"


def test_reachy_not_an_object_raises(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"] = "real"
    with pytest.raises(ValueError, match="section 'reachy' must be an object"):
        load_config(_write(tmp_path, config))


def test_a_missing_required_section_still_raises(tmp_path: Path) -> None:
    config = _composed()
    del config["wica"]
    with pytest.raises(ValueError, match="missing required section.*'wica'"):
        load_config(_write(tmp_path, config))


@pytest.mark.parametrize(
    ("section", "document"),
    [
        ("tts", {"engine": {}}),
        ("audio_processing", {}),
        ("camera", {"device": 0}),
    ],
)
def test_a_computer_section_next_to_the_robots_is_refused(
    tmp_path: Path, section: str, document: dict
) -> None:
    # The robot has its own voice, microphone and camera: a computer section in the same file is
    # refused with the reason, not silently ignored (specs/configuration.md, "Rules across sections").
    config = _composed()
    config[section] = document
    with pytest.raises(
        ValueError, match=f"'reachy' and '{section}' cannot both be set"
    ):
        load_config(_write(tmp_path, config))


# --- Face detection and head tracking: the bridge's `face_detection` block ------------------------


def test_a_face_detection_block_reaches_the_bridge_config(tmp_path: Path) -> None:
    config = _composed()
    config["reachy"]["face_detection"] = {
        "detector": "yunet",
        "enabled": True,
        "width": 640,
        "score_threshold": 0.75,
        "target_fps": 5,
        "max_distance_m": 1.5,
    }
    config["reachy"]["motion"] = {"tracking": {"enabled": True}}
    cfg = load_config(_write(tmp_path, config))
    assert cfg.reachy.face_detection.detector == "yunet"
    assert cfg.reachy.face_detection.enabled is True
    assert cfg.reachy.face_detection.width == 640
    assert cfg.reachy.face_detection.score_threshold == 0.75
    assert cfg.reachy.face_detection.target_fps == 5
    assert cfg.reachy.face_detection.max_distance_m == 1.5
    assert cfg.reachy.motion.tracking.enabled is True


@pytest.mark.parametrize("threshold", [0, 1, 1.5, True])
def test_a_score_threshold_outside_0_1_is_the_bridges_config_error(
    tmp_path: Path, threshold: object
) -> None:
    """The detector's confidence cut is strictly between 0 and 1: anything else is rejected at load
    as a ValueError naming the field, not handed to the detector."""
    config = _composed()
    config["reachy"]["face_detection"] = {
        "detector": "yunet",
        "score_threshold": threshold,
    }
    with pytest.raises(ValueError, match="score_threshold"):
        load_config(_write(tmp_path, config))


@pytest.mark.parametrize("distance", [0, -1, True, "2"])
def test_a_max_distance_that_is_not_positive_is_the_bridges_config_error(
    tmp_path: Path, distance: object
) -> None:
    """The range is a positive number of metres (or null): anything else is rejected at load as a
    ValueError naming the field."""
    config = _composed()
    config["reachy"]["face_detection"] = {
        "detector": "yunet",
        "max_distance_m": distance,
    }
    with pytest.raises(ValueError, match="max_distance_m"):
        load_config(_write(tmp_path, config))


def test_tracking_without_a_detector_is_the_bridges_config_error(
    tmp_path: Path,
) -> None:
    """The bridge's head tracker needs a detector (detection is opt-in since 2026-09-29): tracking
    on with no `face_detection.detector` is rejected at load, naming both fields, as a ValueError."""
    config = _composed()
    config["reachy"]["motion"] = {"tracking": {"enabled": True}}
    with pytest.raises(ValueError, match="motion.tracking.*face_detection.detector"):
        load_config(_write(tmp_path, config))


def test_a_boolean_tracking_is_the_bridges_config_error(tmp_path: Path) -> None:
    """`motion.tracking` is an object since the bridge's tracking posture: a config still written
    with the old boolean is rejected at load, the message saying what to write instead."""
    config = _composed()
    config["reachy"]["face_detection"] = {"detector": "yunet"}
    config["reachy"]["motion"] = {"tracking": True}
    with pytest.raises(ValueError, match=r'motion.tracking.*\{"enabled": true\}'):
        load_config(_write(tmp_path, config))


def test_the_committed_template_loads() -> None:
    """The shipped template must open, seeing people (a detector, detection on) with tracking off:
    tracking is the agent's to start (specs/reachy-embodiment.md, "Configuration")."""
    cfg = load_config(
        str(Path(__file__).resolve().parents[2] / "config.reachy.example.json")
    )
    assert cfg.reachy.face_detection.detector == "yunet"
    assert cfg.reachy.face_detection.enabled is True
    assert cfg.reachy.face_detection.score_threshold == 0.6
    assert cfg.reachy.face_detection.max_distance_m == 2.0
    assert cfg.reachy.motion.tracking.enabled is False
