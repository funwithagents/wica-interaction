"""Functional tests for the entry point (specs/app.md, "Wiring and lifecycle"): one command, the
body its config describes. The lifecycle behind it is tested in ``tests/test_system.py``; what is
pinned here is the step from a config file to the config plus the right embodiment, constructed and
not entered."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.fakes import agent_config_of
from wica_interaction.app import main as app
from wica_interaction.embodiments.computer.embodiment import ComputerEmbodiment
from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment

_AGENT = {
    "agent": {
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "api_key_env": "WICA_ANTHROPIC_API_KEY",
    }
}


def _file(body: dict, name: str = "body") -> dict:
    return {
        "wica": _AGENT,
        "embodiments": {name: body},
        "capabilities": {
            "hearing": {
                "type": "hearing",
                "config": {"module": {"type": "deepgram-v2"}},
            }
        },
        "activated": {
            "embodiment": {"name": name, "devices": ["microphone"]},
            "capabilities": ["hearing"],
        },
    }


def _write(tmp_path: Path, config: dict) -> str:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def test_a_computer_definition_runs_in_the_computer(tmp_path: Path) -> None:
    config, embodiment = app.load(_write(tmp_path, _file({"type": "computer"})))
    assert isinstance(embodiment, ComputerEmbodiment)
    assert agent_config_of(config.wica).provider == "anthropic"
    assert embodiment.display_name == "computer"


def test_wica_alone_runs_in_the_computer(tmp_path: Path) -> None:
    _, embodiment = app.load(_write(tmp_path, {"wica": _AGENT}))
    assert isinstance(embodiment, ComputerEmbodiment)


def test_a_reachy_definition_runs_in_the_robot(tmp_path: Path) -> None:
    config, embodiment = app.load(
        _write(tmp_path, _file({"type": "reachy", "config": {"backend": "fake"}}))
    )
    assert isinstance(embodiment, ReachyEmbodiment)
    assert [d.name for d in config.capabilities] == ["hearing"]
    assert embodiment.display_name == "Reachy Mini"


def test_a_file_in_the_old_shape_is_refused_before_any_body_is_built(
    tmp_path: Path,
) -> None:
    path = _write(tmp_path, {"wica": _AGENT, "reachy": {}, "tts": {"engine": {}}})
    with pytest.raises(ValueError, match="old shape"):
        app.load(path)


def test_the_command_opens_the_page_on_a_bad_file_instead_of_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`wica-interaction --config FILE` on a file it cannot load serves the degraded page, the
    reason on its banner."""
    from wica_interaction.app import system

    served: list[system.AppSystem] = []
    monkeypatch.setattr(system, "_serve", served.append)
    path = _write(tmp_path, {"wica": _AGENT, "naoqi_typo": {}})
    monkeypatch.setattr(sys, "argv", ["wica-interaction", "--config", path])

    app.main()

    assert len(served) == 1
    assert served[0].embodiment is None
    assert "unknown key(s): 'naoqi_typo'" in served[0].missing[0]
