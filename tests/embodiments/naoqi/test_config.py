"""Functional tests for the NAOqi embodiment's definition (specs/naoqi-embodiment.md,
"Configuration").

The file as a whole is tested in ``tests/test_config.py``; what is pinned here is this body's own
``config``, through ``from_definition``, the parser the loader calls: the bridge's config, whole
and untouched, next to the body's two small blocks, and the rules that refuse what is activated
and the bridge's config does not run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from naoqi_bridge import NaoqiBridgeConfig

from wica_interaction.config import WicaInteractionConfig, config_problems
from wica_interaction.device import CameraDevice, MicrophoneDevice
from wica_interaction.embodiments.naoqi.config import NaoqiConfig, from_definition

PATH = "app.json"
REPO = Path(__file__).resolve().parents[3]

_ON = {
    "streams": {
        "audio": {"enabled": True},
        "cameras": {"top": {"enabled": True}},
    },
    "perception": {"people": {"enabled": True}},
}


def _parse(
    config: Any,
    capabilities: tuple[str, ...] = ("speech",),
    devices: tuple[str, ...] = ("microphone", "camera"),
) -> NaoqiConfig:
    return from_definition(
        "naoqi", config, devices=devices, capabilities=capabilities, path=PATH
    )


def test_the_bridge_block_is_the_bridges_own_config_untouched() -> None:
    bridge = {
        "backend": "real",
        "robot": {"ip": "192.168.1.42"},
        "streams": {
            "audio": {"enabled": True, "channel": "rear"},
            "cameras": {"top": {"enabled": True, "resolution": "vga"}},
        },
        "perception": {"people": {"enabled": True}},
        "state": {"awareness": {"engagement_mode": "SemiEngaged"}},
    }
    cfg = _parse(
        {
            "bridge": bridge,
            "voice": {"language": "French"},
            "microphone": {"while_speaking": True, "resume_after_s": 1},
        },
        ("speech", "people", "tracking"),
    )

    assert cfg.bridge == NaoqiBridgeConfig.from_dict(bridge)
    assert cfg.voice.language == "French"
    assert cfg.microphone.while_speaking
    assert cfg.microphone.resume_after_s == 1.0
    assert cfg.capabilities == ("speech", "people", "tracking")
    # Its own microphone and camera, and no speaker: the robot speaks by itself.
    assert dict(cfg.slots) == {"microphone": MicrophoneDevice, "camera": CameraDevice}


def test_an_empty_config_is_the_offline_fake_with_the_bodys_defaults() -> None:
    cfg = _parse({}, (), ())

    assert cfg.bridge == NaoqiBridgeConfig()
    assert cfg.bridge.backend == "fake"
    assert cfg.voice.language is None
    assert not cfg.microphone.while_speaking
    assert cfg.microphone.resume_after_s == 0.5
    assert not cfg.wake_on_activation
    assert dict(cfg.slots) == {}
    assert _parse({"wake_on_activation": True}, (), ()).wake_on_activation


def test_what_is_configured_but_not_activated_stays_in_the_bridges_config() -> None:
    """Activation picks what the agent gets; the bridge's config is never rewritten from it."""
    cfg = _parse({"bridge": _ON}, (), ())
    assert cfg.bridge.streams.audio.enabled
    assert cfg.bridge.streams.cameras.top.enabled
    assert cfg.bridge.perception.people.enabled


@pytest.mark.parametrize(
    ("devices", "capabilities", "bridge", "named"),
    [
        (
            ("microphone",),
            (),
            {"streams": {"cameras": {"top": {"enabled": True}}}},
            "bridge.streams.audio.enabled",
        ),
        (
            ("camera",),
            (),
            {"streams": {"audio": {"enabled": True}}},
            "bridge.streams.cameras.top.enabled",
        ),
        ((), ("people",), {}, "bridge.perception.people.enabled"),
    ],
)
def test_what_is_activated_needs_the_bridge_to_run_it(
    devices: tuple[str, ...],
    capabilities: tuple[str, ...],
    bridge: dict[str, Any],
    named: str,
) -> None:
    with pytest.raises(ValueError, match=f"is activated but .* set '{named}'"):
        _parse({"bridge": bridge}, capabilities, devices)
    # The same file with nothing activated loads.
    _parse({"bridge": bridge}, (), ())


@pytest.mark.parametrize(
    ("config", "named"),
    [
        ({"bridge": {"backend": "real"}}, "robot.ip"),  # the bridge's own rule
        ({"bridge": {"nope": 1}}, "nope"),
        ({"tts": {}}, "'tts'"),
        ({"hearing": {}}, "'hearing'"),
        ({"voice": {"speed": 2}}, "'speed'"),
        ({"voice": {"language": 3}}, "'language' must be"),
        ({"microphone": {"while_speaking": "no"}}, "'while_speaking' must be"),
        ({"microphone": {"resume_after_s": -1}}, "'resume_after_s' must be"),
        ({"microphone": {"resume_after_s": True}}, "'resume_after_s' must be"),
        ({"wake_on_activation": "yes"}, "'wake_on_activation' must be a boolean"),
        ("sim", "must be an object"),
    ],
)
def test_a_malformed_config_is_a_value_error_naming_the_field(
    config: Any, named: str
) -> None:
    with pytest.raises(ValueError, match=named):
        _parse(config, (), ())


def test_tracking_without_people_is_refused_by_the_loader() -> None:
    file = {
        "wica": {"agent": {"provider": "fake", "model": "scripted"}},
        "embodiments": {"naoqi": {"type": "naoqi", "config": {}}},
        "activated": {"embodiment": {"name": "naoqi", "capabilities": ["tracking"]}},
    }
    assert "'tracking' needs 'people' activated" in config_problems(file)


def test_the_committed_template_loads() -> None:
    cfg = WicaInteractionConfig.from_json_file(
        str(REPO / "examples/configs/naoqi.json")
    )

    assert isinstance(cfg.body, NaoqiConfig)
    assert cfg.body.bridge.backend == "real"
    assert cfg.body.devices == ("microphone", "camera")
    assert cfg.body.capabilities == (
        "speech",
        "robot_control",
        "people",
        "tracking",
        "touch",
    )
    assert [definition.name for definition in cfg.capabilities] == [
        "hearing",
        "hand_signs",
    ]
    assert cfg.persona_file is not None
    # As POSIX: the loader resolves the path with the platform's separators. The character is
    # shared; the body's part is the robot's own.
    assert Path(cfg.persona_file).as_posix().endswith("prompts/character.md")
    part = next(iter(cfg.bodies.values())).persona_file
    assert part is not None and Path(part).as_posix().endswith("prompts/naoqi.md")
