"""Functional tests for the Reachy Mini embodiment's definition (specs/reachy-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
``config``, through ``from_definition``, the parser the loader calls: a bridge config, whole and
untouched, and the rules that refuse an activated capability it cannot serve.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.config import WicaInteractionConfig, config_problems
from wica_interaction.device import CameraDevice, MicrophoneDevice
from wica_interaction.embodiments.reachy.config import ReachyConfig, from_definition

PATH = "app.json"

_TTS = {
    "module": {"type": "pocket", "voice": "george", "device": "auto"},
    "player": {"device": None},
}
_DETECTION = {"detector": "yunet", "enabled": True}


def _config(**changes: Any) -> dict[str, Any]:
    """A bridge config with a voice; *changes* set or (``None``) drop its blocks."""
    config: dict[str, Any] = {"tts": _TTS}
    for key, value in changes.items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value
    return config


def _parse(config: dict, capabilities: tuple[str, ...] = ("speech",)) -> ReachyConfig:
    return from_definition(
        "reachy",
        config,
        devices=("microphone", "camera"),
        capabilities=capabilities,
        path=PATH,
    )


def test_the_config_is_the_bridges_config_untouched() -> None:
    config = _config(
        face_detection={**_DETECTION, "width": 640, "score_threshold": 0.75},
        motion={"wobbling": False, "tracking": {"enabled": True}},
    )
    cfg = _parse(config, ("speech", "people", "tracking"))
    assert isinstance(cfg.reachy, ReachyMiniConfig)
    assert cfg.reachy == ReachyMiniConfig.from_dict(config)
    assert cfg.reachy.backend == "real"
    # The module block is carried through verbatim, extra fields intact.
    assert cfg.reachy.tts is not None and cfg.reachy.tts["module"]["voice"] == "george"
    assert cfg.reachy.face_detection.score_threshold == 0.75
    assert cfg.reachy.motion.tracking.enabled is True
    assert cfg.capabilities == ("speech", "people", "tracking")
    # Its own microphone and camera, and no speaker: its bridge speaks by itself.
    assert dict(cfg.slots) == {"microphone": MicrophoneDevice, "camera": CameraDevice}


def test_an_empty_config_is_the_bridges_own_defaults() -> None:
    assert _parse({}, ()).reachy == ReachyMiniConfig()


def test_what_is_configured_but_not_activated_stays_in_the_bridges_config() -> None:
    """Activation picks what the agent gets; the bridge's config is never rewritten from it."""
    cfg = _parse(_config(face_detection=_DETECTION), ())
    assert cfg.reachy.tts is not None
    assert cfg.reachy.face_detection.enabled is True
    assert cfg.capabilities == ()


def test_speech_activated_needs_the_bridges_tts() -> None:
    with pytest.raises(
        ValueError, match="'speech' is activated but embodiment 'reachy' has no 'tts'"
    ):
        _parse(_config(tts=None))


@pytest.mark.parametrize("detection", [None, {"detector": "yunet"}])
def test_people_activated_need_face_detection_running(detection: dict | None) -> None:
    # (Detection on with no detector is the bridge's own error, before this rule.)
    with pytest.raises(
        ValueError, match="'people' is activated but .* runs no face detection"
    ):
        _parse(_config(face_detection=detection), ("people",))


@pytest.mark.parametrize("backend", ["real", "sim", "fake"])
def test_reachy_backend_round_trips(backend: str) -> None:
    assert _parse(_config(backend=backend)).reachy.backend == backend


def test_reachy_daemon_block_is_parsed() -> None:
    cfg = _parse(_config(backend="sim", daemon={"spawn": "auto", "headless": False}))
    assert cfg.reachy.daemon.spawn == "auto"
    assert cfg.reachy.daemon.headless is False


def test_reachy_audio_profile_is_carried() -> None:
    cfg = _parse(_config(audio={"xvf3800": [["AEC_ENABLE", [1]]]}))
    assert cfg.reachy.audio.xvf3800 == [["AEC_ENABLE", [1]]]


def test_invalid_reachy_backend_raises() -> None:
    with pytest.raises(ValueError, match="'backend' must be one of"):
        _parse(_config(backend="hologram"))


def test_unknown_reachy_key_raises() -> None:
    with pytest.raises(ValueError, match="unknown key"):
        _parse(_config(bogus=True))


def test_daemon_spawn_on_fake_backend_raises() -> None:
    # The bridge spawns a daemon for `sim` and `real`; only the in-package `fake` has none.
    with pytest.raises(ValueError, match="requires backend 'sim' or 'real'"):
        _parse(_config(backend="fake", daemon={"spawn": "auto"}))


@pytest.mark.parametrize("key", ["mic", "audio_processing", "camera"])
def test_a_computer_key_is_refused(key: str) -> None:
    # The robot has its own microphone and camera, and cancels its own echo.
    with pytest.raises(ValueError, match="unknown key"):
        _parse(_config(**{key: {}}))


@pytest.mark.parametrize("threshold", [0, 1, 1.5, True])
def test_a_score_threshold_outside_0_1_is_the_bridges_config_error(
    threshold: object,
) -> None:
    with pytest.raises(ValueError, match="score_threshold"):
        _parse(_config(face_detection={**_DETECTION, "score_threshold": threshold}))


def test_tracking_without_people_is_refused_by_the_loader() -> None:
    file = {
        "wica": {"agent": {"provider": "fake", "model": "scripted"}},
        "embodiments": {"reachy": {"type": "reachy", "config": _config()}},
        "activated": {"embodiment": {"name": "reachy", "capabilities": ["tracking"]}},
    }
    assert "'tracking' needs 'people' activated" in config_problems(file)


def test_the_committed_template_loads() -> None:
    """The shipped template must open, seeing people (a detector, detection on) with tracking off:
    tracking is the agent's to start (specs/reachy-embodiment.md, "Configuration")."""
    cfg = WicaInteractionConfig.from_json_file(
        str(Path(__file__).resolve().parents[3] / "examples/configs/reachy.json")
    )
    assert isinstance(cfg.body, ReachyConfig)
    reachy = cfg.body.reachy
    assert reachy.face_detection.detector == "yunet"
    assert reachy.face_detection.enabled is True
    assert reachy.face_detection.score_threshold == 0.6
    assert reachy.face_detection.max_distance_m == 2.0
    assert reachy.motion.tracking.enabled is False
    assert cfg.body.capabilities == ("speech", "robot_control", "people", "tracking")


# --- Presets (specs/reachy-embodiment.md, "Presets") -----------------------------------------------

_PRESET_AGENT = {
    "agent": {
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "api_key_env": "WICA_ANTHROPIC_API_KEY",
    }
}


@pytest.mark.parametrize("preset", ["robot", "sim-desktop", "sim-headless"])
def test_a_file_over_each_preset_activates_the_whole_body(preset: str) -> None:
    """Each preset switches face detection on, so a file activating the whole catalogue over it
    says no more than the voice."""
    loaded = WicaInteractionConfig.from_dict(
        {
            "wica": _PRESET_AGENT,
            "embodiments": {
                "reachy": {
                    "type": "reachy",
                    "config": {
                        "extends": f"reachy:{preset}",
                        "tts": {"module": {"type": "phonon", "voice": "Micah"}},
                    },
                }
            },
            "activated": {
                "embodiment": {
                    "name": "reachy",
                    "devices": ["microphone", "camera"],
                    "capabilities": ["speech", "robot_control", "people", "tracking"],
                }
            },
        }
    )
    assert isinstance(loaded.body, ReachyConfig)
    assert loaded.body.reachy.backend == ("real" if preset == "robot" else "sim")
    assert loaded.body.reachy.face_detection.enabled


def test_the_template_runs_on_the_fake_backend_with_the_change_its_guide_gives() -> (
    None
):
    """docs/guides/embodiments/reachy-mini.md, "Offline: the fake backend"."""
    root = Path(__file__).resolve().parents[3]
    guide = (root / "docs/guides/embodiments/reachy-mini.md").read_text("utf-8")
    change = json.loads("{" + guide.split("```json\n", 1)[1].split("```", 1)[0] + "}")
    assert change["backend"] == "fake"
    document = json.loads((root / "examples/configs/reachy.json").read_text("utf-8"))
    document["embodiments"]["reachy"]["config"].update(change)
    loaded = WicaInteractionConfig.from_dict(
        document, base_dir=str(root / "examples/configs")
    )
    assert isinstance(loaded.body, ReachyConfig)
    assert loaded.body.reachy.backend == "fake"
