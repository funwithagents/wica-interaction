"""Functional tests for the one config file (specs/configuration.md).

Drives the loader the way the entry point does — ``load_config`` — plus the pieces it is made of:
``read_config_file`` (the file rules) and ``config_problems`` (the shape and the rules across its
parts). A body's own definition is tested with that body (``tests/computer/test_config.py``,
``tests/reachy/test_config.py``); each capability type's settings with the type.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from asr_engine.config import ASREngineConfig

from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.computer.config import ComputerConfig
from wica_interaction.config import (
    AppConfig,
    config_problems,
    load_config,
    read_config_file,
)
from wica_interaction.hand_signs import HandSignsConfig
from wica_interaction.reachy.config import ReachyConfig

REPO = Path(__file__).resolve().parents[1]


def _agent(system_prompt_file: str = "prompts/computer.md") -> dict:
    return {
        "agent": {
            "provider": "anthropic",
            "model": "claude-sonnet-5",
            "api_key_env": "WICA_ANTHROPIC_API_KEY",
            "system_prompt_file": system_prompt_file,
        }
    }


def _hearing() -> dict:
    return {
        "module": {
            "type": "deepgram-v2",
            "api_key_env": "DEEPGRAM_API_KEY",
            "model": "nova-3",
        },
        "dictation_default_segmentation_mode": "timeout",
    }


def _computer_file() -> dict:
    """A full, valid computer file using env-reference keys (no literals, no env reads at load)."""
    return {
        "wica": _agent(),
        "embodiments": {
            "laptop": {
                "type": "computer",
                "mic": {"type": "input-device", "device": None},
                "capabilities": {"speech": {"module": {"type": "elevenlabs"}}},
            }
        },
        "capabilities": {"hearing": _hearing(), "hand_signs": {"fps": 20}},
        "activated": {
            "embodiment": "laptop",
            "capabilities": ["hearing", "speech", "hand_signs"],
        },
    }


def _robot_file() -> dict:
    return {
        "wica": _agent("prompts/reachy.md"),
        "embodiments": {
            "reachy": {
                "reachy": {"backend": "fake"},
                "capabilities": {"speech": {"module": {"type": "phonon"}}},
            }
        },
        "capabilities": {"hearing": _hearing()},
        "activated": {"embodiment": "reachy", "capabilities": ["speech", "hearing"]},
    }


def _write(tmp_path: Path, config: dict, name: str = "app.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def _load(tmp_path: Path, config: dict, **kwargs: Any) -> AppConfig:
    return load_config(_write(tmp_path, config), **kwargs)


# --- The file -------------------------------------------------------------------------------------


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


# --- What loads -------------------------------------------------------------------------------------


def test_a_computer_file_loads_its_body_and_capabilities_in_activated_order(
    tmp_path: Path,
) -> None:
    cfg = _load(tmp_path, _computer_file())

    assert cfg.wica.agent.provider == "anthropic"
    assert isinstance(cfg.body, ComputerConfig) and cfg.body.name == "laptop"
    assert cfg.body.tts_engine is not None
    assert cfg.activated == ("hearing", "speech", "hand_signs")
    # Only the top-level ones are definitions; `speech` is the body's.
    assert [(d.name, d.type.type_name) for d in cfg.capabilities] == [
        ("hearing", "hearing"),
        ("hand_signs", "hand_signs"),
    ]
    hearing, hand_signs = (d.settings for d in cfg.capabilities)
    assert isinstance(hearing, ASREngineConfig)
    assert hearing.dictation_default_segmentation_mode == "timeout"
    # The recognizer's microphone is the body's, added from its `mic`.
    assert hearing.audio_source.type == "input-device"
    assert hand_signs == HandSignsConfig(fps=20.0)


def test_a_robot_file_gives_the_recognizer_the_robots_own_mic(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _robot_file())
    assert isinstance(cfg.body, ReachyConfig)
    assert cfg.body.reachy.backend == "fake"
    (hearing,) = cfg.capabilities
    assert hearing.settings.audio_source.type == "custom"


def test_wica_alone_is_the_computer_with_nothing_activated(tmp_path: Path) -> None:
    cfg = _load(tmp_path, {"wica": _agent()})
    assert isinstance(cfg.body, ComputerConfig)
    assert cfg.body.tts_engine is None  # no voice: the page shows the replies
    assert cfg.activated == () and cfg.capabilities == ()


def test_system_prompt_file_is_located_against_config_dir(tmp_path: Path) -> None:
    # A relative system_prompt_file resolves against the config file's own directory. Compare
    # *resolved* paths: WICA calls Path.resolve(), which canonicalizes symlinks (macOS /var).
    cfg = _load(tmp_path, {"wica": _agent("prompts/reachy.md")})
    located = cfg.wica.agent.system_prompt_file
    assert located is not None
    expected = (tmp_path / "prompts" / "reachy.md").resolve()
    assert Path(located).resolve() == expected
    assert not expected.exists()  # located, not read


def test_loads_with_credentials_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("WICA_ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    cfg = _load(tmp_path, _computer_file())
    assert cfg.wica.agent.api_key_env == "WICA_ANTHROPIC_API_KEY"


def test_a_librarys_field_error_propagates_unchanged(tmp_path: Path) -> None:
    config = _computer_file()
    config["capabilities"]["hearing"]["dictation_default_segmentation_mode"] = (
        "nonsense"
    )
    with pytest.raises(ValueError, match="dictation_default_segmentation_mode"):
        _load(tmp_path, config)


def test_hearing_takes_no_audio_source_of_its_own(tmp_path: Path) -> None:
    config = _computer_file()
    config["capabilities"]["hearing"]["audio_source"] = {"type": "custom"}
    with pytest.raises(ValueError, match="microphone is the body's.*'laptop'"):
        _load(tmp_path, config)


@pytest.mark.parametrize(
    "template", ["config.computer.example.json", "config.reachy.example.json"]
)
def test_each_committed_template_loads(template: str) -> None:
    cfg = load_config(str(REPO / template))
    assert cfg.activated  # each template activates what it lists


# --- The shape and the rules (specs/configuration.md, "Rules") ------------------------------------


@pytest.mark.parametrize("wica", ["absent", None])
def test_wica_is_required(tmp_path: Path, wica: object) -> None:
    config = _computer_file()
    if wica == "absent":
        del config["wica"]
    else:
        config["wica"] = None
    with pytest.raises(ValueError, match="'wica' is required"):
        _load(tmp_path, config)


def test_an_unknown_key_is_named(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown key.*'capabilites'"):
        _load(tmp_path, {**_computer_file(), "capabilites": {}})


def test_a_file_in_the_old_shape_says_where_each_part_went(tmp_path: Path) -> None:
    old = {"wica": _agent(), "asr": {"engine": {}}, "vision": {"enabled": True}}
    (problem,) = config_problems(old)
    assert "old shape" in problem
    assert "'asr' is now the 'hearing' capability" in problem
    assert "'vision' is now the 'hand_signs' capability" in problem
    with pytest.raises(ValueError, match="old shape"):
        _load(tmp_path, old)


def _broken(change: Any) -> list[str]:
    config = _computer_file()
    change(config)
    return config_problems(config)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda c: c["embodiments"].update(robot={"type": "reachy"}),
            "exactly one definition",
        ),
        (lambda c: c.pop("activated"), "'activated' is required"),
        (
            lambda c: c["activated"].update(embodiment="robot"),
            "must name the embodiment, 'laptop'",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("dictation"),
            "names 'dictation', which is not listed",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("speech"),
            "names 'speech' twice",
        ),
        (
            lambda c: c["activated"]["capabilities"].remove("hand_signs"),
            "'hand_signs' is listed but not activated",
        ),
        (
            lambda c: c["capabilities"].update(speech={"type": "hearing"}),
            "'speech' is both a capability of embodiment 'laptop' and a top-level one",
        ),
        (
            lambda c: c["capabilities"].update(page={}),
            "'page' cannot be listed",
        ),
        (
            lambda c: c["embodiments"]["laptop"].update(type="toaster"),
            "unknown type 'toaster'",
        ),
        (
            lambda c: c["embodiments"]["laptop"]["capabilities"].update(people={}),
            "provides no 'people' capability",
        ),
        (
            lambda c: c.pop("embodiments"),
            "'capabilities' and 'activated' need 'embodiments'",
        ),
    ],
)
def test_a_broken_rule_is_named(change: Any, expected: str) -> None:
    problems = _broken(change)
    assert any(expected in p for p in problems), problems


def test_audio_processing_needs_hearing_activated() -> None:
    def change(config: dict) -> None:
        config["embodiments"]["laptop"]["audio_processing"] = {
            "noise_suppression": {"enabled": True}
        }
        del config["capabilities"]["hearing"]
        config["activated"]["capabilities"].remove("hearing")

    assert any("needs 'hearing' activated" in p for p in _broken(change))


def test_tracking_needs_people_activated() -> None:
    config = _robot_file()
    config["embodiments"]["reachy"]["capabilities"]["tracking"] = {}
    config["activated"]["capabilities"].append("tracking")
    assert "'tracking' needs 'people' activated" in config_problems(config)


def test_a_valid_file_has_no_problem() -> None:
    assert config_problems(_computer_file()) == []
    assert config_problems(_robot_file()) == []
    assert config_problems({"wica": _agent()}) == []


def test_config_problems_names_every_broken_rule() -> None:
    def change(config: dict) -> None:
        config["activated"]["capabilities"] = ["dictation"]

    problems = _broken(change)
    assert any("'dictation', which is not listed" in p for p in problems)
    assert sum("listed but not activated" in p for p in problems) == 3


# --- Capability types --------------------------------------------------------------------------------


class _Recorder:
    """A capability type that records what its `parse` saw."""

    type_name = "recorder"

    def __init__(self, raise_with: Exception | None = None) -> None:
        self.seen: list[tuple[Mapping[str, Any], ParseContext]] = []
        self._raise = raise_with

    def parse(self, settings: Mapping[str, Any], context: ParseContext) -> Any:
        self.seen.append((settings, context))
        if self._raise is not None:
            raise self._raise
        return dict(settings)

    def build(self, name: str, settings: Any, context: BuildContext) -> Capability:
        return Capability(name, "records")


def _with_recorder(name: str = "notes", definition: dict | None = None) -> dict:
    config = _computer_file()
    config["capabilities"][name] = definition or {"type": "recorder", "level": 2}
    config["activated"]["capabilities"].append(name)
    return config


def test_a_type_parses_its_settings_and_sees_the_body(tmp_path: Path) -> None:
    from wica_interaction.capability import load_types

    recorder = _Recorder()
    cfg = _load(
        tmp_path, _with_recorder(), types={**load_types(), "recorder": recorder}
    )
    ((settings, context),) = recorder.seen
    assert settings == {"level": 2}  # `type` is the definition's, not the settings'
    assert context.body.name == "laptop"
    assert [d.name for d in cfg.capabilities][-1] == "notes"


def test_an_unknown_type_names_the_installed_ones(tmp_path: Path) -> None:
    with pytest.raises(
        ValueError, match=r"unknown type 'recorder' \(installed: .*'hearing'"
    ):
        _load(tmp_path, _with_recorder())


def test_a_type_raising_something_else_is_a_value_error_naming_it(
    tmp_path: Path,
) -> None:
    from wica_interaction.capability import load_types

    types = {**load_types(), "recorder": _Recorder(KeyError("level"))}
    with pytest.raises(ValueError, match="capability 'notes'"):
        _load(tmp_path, _with_recorder(), types=types)


def test_the_apps_own_types_are_found_by_entry_point() -> None:
    from wica_interaction.capability import load_types

    types = load_types()
    assert {"hearing", "hand_signs"} <= set(types)
    assert types["hearing"].type_name == "hearing"


# --- A body's package is imported only for its own file ----------------------------------------------


def test_a_body_whose_extra_is_missing_is_a_value_error_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "wica_interaction.reachy.config", None)
    with pytest.raises(ValueError, match=r"install wica-interaction\[reachy\]"):
        _load(tmp_path, _robot_file())
    # A computer file never touches it.
    assert isinstance(_load(tmp_path, _computer_file()).body, ComputerConfig)
