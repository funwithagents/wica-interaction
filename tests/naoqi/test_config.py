"""Functional tests for the NAOqi embodiment's config loader (specs/naoqi-embodiment.md).

The shared sections are tested in ``tests/test_config.py``; what is pinned here is this loader's
own section — the bridge's config wrapped with the app's two small blocks — and the streams it
switches on.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from wica_interaction.naoqi.config import load_config

REPO = Path(__file__).resolve().parents[2]


def _composed(naoqi: Any = None, *, vision: bool = False) -> dict:
    config: dict[str, Any] = {
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "claude-haiku-5-5",
                "api_key_env": "WICA_ANTHROPIC_API_KEY",
                "system_prompt_file": "prompts/naoqi.md",
            }
        },
        "asr": {
            "engine": {
                "module": {
                    "type": "deepgram-v2",
                    "api_key_env": "DEEPGRAM_API_KEY",
                    "model": "flux-general-en",
                },
                "audio_source": {"type": "custom"},
            }
        },
        "vision": {"enabled": vision},
    }
    if naoqi is not None:
        config["naoqi"] = naoqi
    return config


def _write(tmp_path: Path, config: dict) -> str:
    path = tmp_path / "app.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def test_the_bridge_block_is_the_bridges_own_config(tmp_path: Path) -> None:
    naoqi = {
        "bridge": {
            "backend": "real",
            "robot": {"ip": "192.168.1.42"},
            "streams": {"audio": {"channel": "rear"}},
            "perception": {"people": {"enabled": True}},
            "awareness": {"engagement_mode": "SemiEngaged"},
        },
        "voice": {"language": "French"},
        "hearing": {"while_speaking": True, "resume_after_s": 1},
    }
    cfg = load_config(_write(tmp_path, _composed(naoqi)))

    assert cfg.app.wica.agent.model == "claude-haiku-5-5"
    assert cfg.bridge.backend == "real"
    assert cfg.bridge.robot.ip == "192.168.1.42"
    assert cfg.bridge.perception.people.enabled
    assert cfg.bridge.awareness.engagement_mode == "SemiEngaged"
    assert cfg.voice.language == "French"
    assert cfg.hearing.while_speaking
    assert cfg.hearing.resume_after_s == 1.0


def test_an_absent_section_is_the_offline_fake_with_the_apps_defaults(
    tmp_path: Path,
) -> None:
    cfg = load_config(_write(tmp_path, _composed()))

    assert cfg.bridge.backend == "fake"
    assert cfg.voice.language is None
    assert not cfg.hearing.while_speaking
    assert cfg.hearing.resume_after_s == 0.5


def test_the_microphone_is_switched_on_whatever_the_file_says(tmp_path: Path) -> None:
    naoqi = {"bridge": {"streams": {"audio": {"enabled": False, "channel": "left"}}}}
    cfg = load_config(_write(tmp_path, _composed(naoqi)))

    assert cfg.bridge.streams.audio.enabled
    assert cfg.bridge.streams.audio.channel == "left"  # its other fields are kept


def test_the_top_camera_follows_vision(tmp_path: Path) -> None:
    naoqi = {"bridge": {"streams": {"cameras": {"top": {"resolution": "vga"}}}}}

    with_vision = load_config(_write(tmp_path, _composed(naoqi, vision=True)))
    assert with_vision.bridge.streams.cameras.top.enabled
    assert with_vision.bridge.streams.cameras.top.resolution == "vga"
    assert not with_vision.bridge.streams.cameras.bottom.enabled

    without = load_config(_write(tmp_path, _composed(naoqi, vision=False)))
    assert not without.bridge.streams.cameras.top.enabled


@pytest.mark.parametrize(
    ("naoqi", "named"),
    [
        ({"bridge": {"backend": "real"}}, "robot.ip"),  # the bridge's own rule
        ({"bridge": {"nope": 1}}, "nope"),
        ({"tts": {}}, "'tts'"),
        ({"voice": {"speed": 2}}, "'speed'"),
        ({"voice": {"language": 3}}, "naoqi.voice.language"),
        ({"hearing": {"while_speaking": "no"}}, "naoqi.hearing.while_speaking"),
        ({"hearing": {"resume_after_s": -1}}, "naoqi.hearing.resume_after_s"),
        ({"hearing": {"resume_after_s": True}}, "naoqi.hearing.resume_after_s"),
        ("sim", "'naoqi' must be an object"),
    ],
)
def test_a_malformed_section_is_a_value_error_naming_the_field(
    tmp_path: Path, naoqi: Any, named: str
) -> None:
    with pytest.raises(ValueError, match=named):
        load_config(_write(tmp_path, _composed(naoqi)))


@pytest.mark.parametrize("section", ["reachy", "tts", "camera", "audio_processing"])
def test_another_bodys_section_is_rejected(tmp_path: Path, section: str) -> None:
    config = _composed()
    config[section] = {}
    with pytest.raises(ValueError, match=section):
        load_config(_write(tmp_path, config))


def test_the_committed_template_loads() -> None:
    cfg = load_config(str(REPO / "config.naoqi.example.json"))

    assert cfg.bridge.backend == "real"
    assert cfg.bridge.streams.audio.enabled
    assert cfg.bridge.streams.cameras.top.enabled  # the template has vision on
    assert cfg.bridge.perception.people.enabled
    prompt = cfg.app.wica.agent.system_prompt_file
    assert prompt is not None
    # As POSIX: the loader resolves the path with the platform's separators.
    assert Path(prompt).as_posix().endswith("prompts/naoqi.md")
