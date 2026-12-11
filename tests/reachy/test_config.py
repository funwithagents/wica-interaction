"""Functional tests for the Reachy Mini embodiment's definition (specs/reachy-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
definition, through ``from_definition``, the parser the loader calls: the ``reachy`` block is a
bridge config, and the bridge's config is composed from it and the capabilities listed — ``speech``
as its voice, ``people`` as its face detection (always enabled), ``tracking`` as its head tracking.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.config import config_problems, load_config
from wica_interaction.reachy.config import ReachyConfig, from_definition

PATH = "app.json"


def _definition(
    reachy: dict | None = None, capabilities: dict | None = None
) -> dict[str, Any]:
    return {
        "type": "reachy",
        "reachy": reachy if reachy is not None else {},
        "capabilities": capabilities
        if capabilities is not None
        else {
            "speech": {
                "module": {"type": "pocket", "voice": "george", "device": "auto"},
                "player": {"device": None},
            }
        },
    }


def _parse(definition: dict) -> ReachyConfig:
    return from_definition("reachy", definition, path=PATH)


def test_speech_becomes_the_bridges_voice() -> None:
    cfg = _parse(_definition())
    assert isinstance(cfg.reachy, ReachyMiniConfig)
    assert cfg.reachy.backend == "real"
    assert cfg.reachy.tts is not None
    # The module block is carried through verbatim, extra fields intact.
    assert cfg.reachy.tts["module"]["voice"] == "george"
    assert cfg.capabilities == frozenset({"speech"})
    assert cfg.audio_source == {"type": "custom"}  # the robot's own mic


def test_nothing_listed_is_a_robot_with_no_voice_no_detector_and_tracking_off() -> None:
    cfg = _parse(_definition(capabilities={}))
    assert cfg.reachy.tts is None
    assert cfg.reachy.face_detection.detector is None
    assert cfg.reachy.motion.tracking.enabled is False


def test_an_empty_reachy_block_is_the_bridges_own_defaults() -> None:
    assert _parse(_definition(capabilities={})).reachy == ReachyMiniConfig()


@pytest.mark.parametrize("backend", ["real", "sim", "fake"])
def test_reachy_backend_round_trips(backend: str) -> None:
    assert _parse(_definition({"backend": backend})).reachy.backend == backend


def test_reachy_daemon_block_is_parsed() -> None:
    cfg = _parse(
        _definition({"backend": "sim", "daemon": {"spawn": "auto", "headless": False}})
    )
    assert cfg.reachy.daemon.spawn == "auto"
    assert cfg.reachy.daemon.headless is False


def test_reachy_audio_profile_is_carried() -> None:
    cfg = _parse(_definition({"audio": {"xvf3800": [["AEC_ENABLE", [1]]]}}))
    assert cfg.reachy.audio.xvf3800 == [["AEC_ENABLE", [1]]]


def test_invalid_reachy_backend_raises() -> None:
    with pytest.raises(ValueError, match="'backend' must be one of"):
        _parse(_definition({"backend": "hologram"}))


def test_unknown_reachy_key_raises() -> None:
    with pytest.raises(ValueError, match="unknown key"):
        _parse(_definition({"bogus": True}))


def test_daemon_spawn_on_fake_backend_raises() -> None:
    # The bridge spawns a daemon for `sim` and `real`; only the in-package `fake` has none.
    with pytest.raises(ValueError, match="requires backend 'sim' or 'real'"):
        _parse(_definition({"backend": "fake", "daemon": {"spawn": "auto"}}))


def test_reachy_not_an_object_raises() -> None:
    with pytest.raises(
        ValueError, match="'reachy' of embodiment 'reachy' must be an object"
    ):
        _parse(_definition("real"))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("block", "part", "capability"),
    [
        ({"tts": {"module": {"type": "phonon"}}}, "tts", "speech"),
        ({"face_detection": {"detector": "yunet"}}, "face_detection", "people"),
        ({"motion": {"tracking": {"enabled": False}}}, "motion.tracking", "tracking"),
    ],
)
def test_a_part_that_is_a_capability_is_refused_in_the_block(
    block: dict, part: str, capability: str
) -> None:
    with pytest.raises(
        ValueError, match=f"cannot hold '{part}': it is the '{capability}' capability"
    ):
        _parse(_definition(block))


@pytest.mark.parametrize("key", ["mic", "audio_processing", "camera"])
def test_a_computer_key_is_refused(key: str) -> None:
    # The robot has its own microphone and camera, and cancels its own echo.
    definition = _definition()
    definition[key] = {}
    with pytest.raises(ValueError, match=f"unknown key.*'{key}'"):
        _parse(definition)


# --- `people` and `tracking`: face detection and head tracking ----------------------------------


def test_people_become_the_bridges_face_detection_always_enabled() -> None:
    people = {
        "detector": "yunet",
        "width": 640,
        "score_threshold": 0.75,
        "target_fps": 5,
        "max_distance_m": 1.5,
    }
    tracking = {"enabled": True, "mirroring": {"enabled": False}}
    cfg = _parse(_definition(capabilities={"people": people, "tracking": tracking}))
    detection = cfg.reachy.face_detection
    assert detection.detector == "yunet"
    assert detection.enabled is True
    assert detection.width == 640
    assert detection.score_threshold == 0.75
    assert detection.target_fps == 5
    assert detection.max_distance_m == 1.5
    assert cfg.reachy.motion.tracking.enabled is True


def test_people_default_to_the_shipped_detector() -> None:
    cfg = _parse(_definition(capabilities={"people": {}}))
    assert cfg.reachy.face_detection.detector == "yunet"
    assert cfg.reachy.face_detection.enabled is True


def test_tracking_keeps_the_rest_of_the_motion_block() -> None:
    cfg = _parse(
        _definition(
            {"motion": {"wobbling": False}},
            {"people": {}, "tracking": {"enabled": False}},
        )
    )
    assert cfg.reachy.motion.wobbling is False
    assert cfg.reachy.motion.tracking.enabled is False


@pytest.mark.parametrize(
    ("people", "match"),
    [
        ({"detector": None}, "needs a detector"),
        ({"enabled": False}, "no 'enabled'"),
    ],
)
def test_people_settings_that_cannot_hold_are_refused(people: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        _parse(_definition(capabilities={"people": people}))


@pytest.mark.parametrize("threshold", [0, 1, 1.5, True])
def test_a_score_threshold_outside_0_1_is_the_bridges_config_error(
    threshold: object,
) -> None:
    with pytest.raises(ValueError, match="score_threshold"):
        _parse(_definition(capabilities={"people": {"score_threshold": threshold}}))


@pytest.mark.parametrize("distance", [0, -1, True, "2"])
def test_a_max_distance_that_is_not_positive_is_the_bridges_config_error(
    distance: object,
) -> None:
    with pytest.raises(ValueError, match="max_distance_m"):
        _parse(_definition(capabilities={"people": {"max_distance_m": distance}}))


def test_a_boolean_tracking_is_refused() -> None:
    with pytest.raises(
        ValueError, match="'tracking' of embodiment 'reachy' must be an object"
    ):
        _parse(_definition(capabilities={"people": {}, "tracking": True}))


def test_robot_control_takes_no_settings() -> None:
    with pytest.raises(ValueError, match="takes no settings"):
        _parse(_definition(capabilities={"robot_control": {"fast": True}}))


def test_tracking_without_people_is_refused_by_the_loader() -> None:
    file = {
        "wica": {"agent": {"provider": "fake", "model": "scripted"}},
        "embodiments": {"reachy": _definition(capabilities={"tracking": {}})},
        "activated": {"embodiment": "reachy", "capabilities": ["tracking"]},
    }
    assert "'tracking' needs 'people' activated" in config_problems(file)


def test_the_committed_template_loads() -> None:
    """The shipped template must open, seeing people (a detector, detection on) with tracking off:
    tracking is the agent's to start (specs/reachy-embodiment.md, "Configuration")."""
    cfg = load_config(
        str(Path(__file__).resolve().parents[2] / "config.reachy.example.json")
    )
    assert isinstance(cfg.body, ReachyConfig)
    reachy = cfg.body.reachy
    assert reachy.face_detection.detector == "yunet"
    assert reachy.face_detection.enabled is True
    assert reachy.face_detection.score_threshold == 0.6
    assert reachy.face_detection.max_distance_m == 2.0
    assert reachy.motion.tracking.enabled is False
    assert cfg.body.capabilities == frozenset(
        {"speech", "robot_control", "people", "tracking"}
    )
