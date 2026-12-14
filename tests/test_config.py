"""Functional tests for the one config file (specs/configuration.md).

Drives the loader the way the entry point does — ``WicaInteractionConfig.from_json_file`` — plus the pieces it is made of:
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

from wica_interaction.capabilities.hand_signs.capability import HandSignsConfig
from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.config import (
    WicaInteractionConfig,
    config_problems,
    read_config_file,
)
from wica_interaction.embodiments.computer.config import ComputerConfig
from wica_interaction.embodiments.reachy.config import ReachyConfig

REPO = Path(__file__).resolve().parents[1]


def _agent() -> dict:
    return {
        "agent": {
            "provider": "anthropic",
            "model": "claude-sonnet-5",
            "api_key_env": "WICA_ANTHROPIC_API_KEY",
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
                "config": {
                    "mic": {"type": "input-device", "device": None},
                    "tts": {"module": {"type": "elevenlabs"}},
                },
            }
        },
        "capabilities": {
            "hearing": {"type": "hearing", "config": _hearing()},
            "hand_signs": {"type": "hand_signs", "config": {"fps": 20}},
        },
        "activated": {
            "embodiment": {"name": "laptop", "capabilities": ["speech"]},
            "capabilities": ["hearing", "hand_signs"],
        },
    }


def _robot_file() -> dict:
    return {
        "wica": _agent(),
        "embodiments": {
            "reachy": {
                "type": "reachy",
                "config": {"backend": "fake", "tts": {"module": {"type": "phonon"}}},
            }
        },
        "capabilities": {"hearing": {"type": "hearing", "config": _hearing()}},
        "activated": {
            "embodiment": {"name": "reachy", "capabilities": ["speech"]},
            "capabilities": ["hearing"],
        },
    }


def _write(tmp_path: Path, config: dict, name: str = "app.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(config), encoding="utf-8")
    return str(path)


def _load(tmp_path: Path, config: dict, **kwargs: Any) -> WicaInteractionConfig:
    return WicaInteractionConfig.from_json_file(_write(tmp_path, config), **kwargs)


# --- The three loaders -------------------------------------------------------------------------


def test_the_three_loaders_build_the_same_config(tmp_path: Path) -> None:
    """From a file, from its text and from its parsed document, the same config, relative paths
    resolved against the file's directory or the given ``base_dir`` (specs/configuration.md,
    "Loading")."""
    document = {**_computer_file(), "persona_file": "prompts/host.md"}
    path = _write(tmp_path, document)
    from_file = WicaInteractionConfig.from_json_file(path)
    from_text = WicaInteractionConfig.from_json(
        json.dumps(document), base_dir=str(tmp_path)
    )
    from_data = WicaInteractionConfig.from_dict(document, base_dir=str(tmp_path))
    for loaded in (from_text, from_data):
        assert loaded.persona_file == from_file.persona_file
        assert loaded.body == from_file.body
        assert loaded.wica == from_file.wica
        assert [d.name for d in loaded.capabilities] == [
            d.name for d in from_file.capabilities
        ]
    assert from_file.persona_file == str(tmp_path / "prompts" / "host.md")


def test_a_section_of_a_hosts_file_names_its_source(tmp_path: Path) -> None:
    """A host holding this config under a section of its own loads that section with
    ``from_dict``; a problem names the source it gives."""
    document = {
        "game": {"rounds": 3},
        "wica_interaction": {"wica": _agent(), "extra": 1},
    }
    with pytest.raises(ValueError, match=r"'host\.json: wica_interaction'.*extra"):
        WicaInteractionConfig.from_dict(
            document["wica_interaction"], source="host.json: wica_interaction"
        )


def test_from_json_refuses_a_key_written_twice() -> None:
    with pytest.raises(ValueError, match="'<config>'"):
        WicaInteractionConfig.from_json('{"wica": {}, "wica": {}}')


# --- The file -------------------------------------------------------------------------------------


def test_missing_file_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="could not read config file"):
        read_config_file(str(tmp_path / "does-not-exist.json"))


def test_invalid_json_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "app.json"
    path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        read_config_file(str(path))


def test_a_key_written_twice_raises_value_error(tmp_path: Path) -> None:
    """`json` would keep the last of two `hearing` definitions silently: the file is refused."""
    path = tmp_path / "app.json"
    path.write_text(
        '{"wica": {}, "capabilities": {"hearing": {}, "hearing": {}}}', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="'hearing' appears twice"):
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
    # `speech` is the body's, from its catalogue; the definitions are the app's.
    assert cfg.body.capabilities == ("speech",)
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
    assert cfg.body.capabilities == () and cfg.capabilities == ()


def test_persona_file_is_located_against_config_dir(tmp_path: Path) -> None:
    # A relative persona_file resolves against the config file's own directory, and is not read
    # at load (the agent's build reads it). Compare *resolved* paths (macOS /var symlinks).
    cfg = _load(tmp_path, {"persona_file": "prompts/reachy.md", "wica": _agent()})
    assert cfg.persona_file is not None
    expected = (tmp_path / "prompts" / "reachy.md").resolve()
    assert Path(cfg.persona_file).resolve() == expected
    assert not expected.exists()  # located, not read
    assert _load(tmp_path, {"wica": _agent()}).persona_file is None


@pytest.mark.parametrize("key", ["system_prompt", "system_prompt_file"])
def test_a_persona_in_wicas_block_is_refused_with_where_it_went(
    tmp_path: Path, key: str
) -> None:
    agent = _agent()
    agent["agent"][key] = "prompts/computer.md"
    with pytest.raises(ValueError, match=rf"'wica.agent.{key}' moved.*'persona_file'"):
        _load(tmp_path, {"wica": agent})


@pytest.mark.parametrize("value", ["", "  ", 3])
def test_persona_file_must_be_a_path(tmp_path: Path, value: object) -> None:
    with pytest.raises(ValueError, match="'persona_file' must be a non-empty string"):
        _load(tmp_path, {"persona_file": value, "wica": _agent()})


def test_loads_with_credentials_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("WICA_ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    cfg = _load(tmp_path, _computer_file())
    assert cfg.wica.agent.api_key_env == "WICA_ANTHROPIC_API_KEY"


def test_a_librarys_field_error_propagates_unchanged(tmp_path: Path) -> None:
    config = _computer_file()
    config["capabilities"]["hearing"]["config"][
        "dictation_default_segmentation_mode"
    ] = "nonsense"
    with pytest.raises(ValueError, match="dictation_default_segmentation_mode"):
        _load(tmp_path, config)


def test_hearing_takes_no_audio_source_of_its_own(tmp_path: Path) -> None:
    config = _computer_file()
    config["capabilities"]["hearing"]["config"]["audio_source"] = {"type": "custom"}
    with pytest.raises(ValueError, match="microphone is the body's.*'laptop'"):
        _load(tmp_path, config)


@pytest.mark.parametrize(
    "template", ["config.computer.example.json", "config.reachy.example.json"]
)
def test_each_committed_template_loads(template: str) -> None:
    cfg = WicaInteractionConfig.from_json_file(str(REPO / template))
    # Each template activates every capability of its body, and the app's two.
    assert cfg.body.capabilities and len(cfg.capabilities) == 2


def test_several_definitions_of_one_type_may_wait_unactivated(tmp_path: Path) -> None:
    """A definition not activated is kept in the file and not loaded: switching from one recognizer
    to another is editing `activated` alone."""
    config = _computer_file()
    config["capabilities"]["hearing_cloud"] = {
        "type": "hearing",
        "config": {"module": "not even valid"},
    }
    cfg = _load(tmp_path, config)
    assert [d.name for d in cfg.capabilities] == ["hearing", "hand_signs"]

    config["capabilities"]["hearing_cloud"]["config"] = _hearing()
    config["activated"]["capabilities"] = ["hearing_cloud"]
    (cloud,) = _load(tmp_path, config).capabilities
    assert cloud.name == "hearing_cloud" and cloud.type.type_name == "hearing"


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
    assert "'asr' is now a 'hearing' definition" in problem
    assert "'vision' is now a 'hand_signs' definition" in problem
    with pytest.raises(ValueError, match="old shape"):
        _load(tmp_path, old)


def _broken(change: Any) -> list[str]:
    config = _computer_file()
    change(config)
    return config_problems(config)


def _body(config: dict) -> dict:
    return config["activated"]["embodiment"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda c: c["embodiments"].update(robot={"type": "reachy"}),
            "exactly one definition",
        ),
        (lambda c: c.pop("activated"), "'activated' is required"),
        (
            lambda c: c["activated"].update(embodiment="laptop"),
            "'activated.embodiment' must be an object",
        ),
        (
            lambda c: _body(c).update(name="robot"),
            "must name the embodiment, 'laptop'",
        ),
        (
            lambda c: _body(c).update(speech=True),
            "'activated.embodiment' has unknown key(s): 'speech'",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("dictation"),
            "names 'dictation', which 'capabilities' does not define",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("hearing"),
            "names 'hearing' twice",
        ),
        (
            lambda c: _body(c)["capabilities"].append("speech"),
            "'activated.embodiment.capabilities' names 'speech' twice",
        ),
        (
            lambda c: _body(c)["capabilities"].append("people"),
            "provides no 'people' capability",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("speech"),
            "names 'speech', which 'capabilities' does not define",
        ),
        (
            lambda c: c["capabilities"].update(page={"type": "page"}),
            "'page' cannot be defined",
        ),
        (
            lambda c: c["capabilities"].update(notes={"config": {}}),
            "capability 'notes' needs a 'type'",
        ),
        (
            lambda c: c["capabilities"]["hand_signs"].update(fps=20),
            "capability 'hand_signs' has unknown key(s): 'fps'",
        ),
        (
            lambda c: c["capabilities"]["hand_signs"].update(config=[]),
            "'config' of capability 'hand_signs' must be an object",
        ),
        (
            lambda c: c["embodiments"]["laptop"].update(type="toaster"),
            "unknown type 'toaster'",
        ),
        (
            lambda c: c["embodiments"]["laptop"].update(mic={}),
            "embodiment 'laptop' has unknown key(s): 'mic'",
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


def test_one_definition_of_a_type_is_activated_at_a_time() -> None:
    def change(config: dict) -> None:
        config["capabilities"]["hearing_cloud"] = {
            "type": "hearing",
            "config": _hearing(),
        }
        config["activated"]["capabilities"].append("hearing_cloud")

    assert any(
        "'hearing' and 'hearing_cloud' are both of type 'hearing'" in p
        for p in _broken(change)
    )


def test_a_body_capability_and_a_definition_may_share_a_name(tmp_path: Path) -> None:
    """The body's `speech` and a definition named `speech` never meet: `activated` says whose
    each is."""
    config = _computer_file()
    config["capabilities"]["speech"] = config["capabilities"].pop("hearing")
    config["activated"]["capabilities"] = ["speech", "hand_signs"]
    cfg = _load(tmp_path, config)
    assert cfg.body.capabilities == ("speech",)
    first = cfg.capabilities[0]
    assert (first.name, first.type.type_name) == ("speech", "hearing")


def test_audio_processing_needs_hearing_activated() -> None:
    def change(config: dict) -> None:
        config["embodiments"]["laptop"]["config"]["audio_processing"] = {
            "noise_suppression": {"enabled": True}
        }
        config["activated"]["capabilities"].remove("hearing")

    assert any("needs a 'hearing' capability activated" in p for p in _broken(change))


def test_tracking_needs_people_activated() -> None:
    config = _robot_file()
    _body(config)["capabilities"].append("tracking")
    assert "'tracking' needs 'people' activated" in config_problems(config)


def test_a_valid_file_has_no_problem() -> None:
    assert config_problems(_computer_file()) == []
    assert config_problems(_robot_file()) == []
    assert config_problems({"wica": _agent()}) == []


def test_config_problems_names_every_broken_rule() -> None:
    def change(config: dict) -> None:
        config["activated"]["capabilities"] = ["dictation", "notes"]
        _body(config)["capabilities"] = ["people"]

    problems = _broken(change)
    assert any(
        "'dictation', which 'capabilities' does not define" in p for p in problems
    )
    assert any("'notes', which 'capabilities' does not define" in p for p in problems)
    assert any("provides no 'people'" in p for p in problems)


# --- Capability types --------------------------------------------------------------------------------


def _recorder(
    raise_with: Exception | None = None,
) -> tuple[type[Capability], list[tuple[Mapping[str, Any], ParseContext]]]:
    """A capability type that records what its `parse` saw, and the list it records into."""
    seen: list[tuple[Mapping[str, Any], ParseContext]] = []

    class _Recorder(Capability):
        type_name = "recorder"

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: ParseContext) -> Any:
            seen.append((settings, context))
            if raise_with is not None:
                raise raise_with
            return dict(settings)

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> _Recorder:
            return cls(name, "records")

    return _Recorder, seen


def _with_recorder(name: str = "notes", definition: dict | None = None) -> dict:
    config = _computer_file()
    config["capabilities"][name] = definition or {
        "type": "recorder",
        "config": {"level": 2},
    }
    config["activated"]["capabilities"].append(name)
    return config


def test_a_type_parses_its_settings_and_sees_the_body(tmp_path: Path) -> None:
    from wica_interaction.capability import load_types

    recorder, seen = _recorder()
    cfg = _load(
        tmp_path, _with_recorder(), types={**load_types(), "recorder": recorder}
    )
    ((settings, context),) = seen
    assert settings == {"level": 2}  # the definition's `config`, nothing else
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

    types = {**load_types(), "recorder": _recorder(KeyError("level"))[0]}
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
    monkeypatch.setitem(sys.modules, "wica_interaction.embodiments.reachy.config", None)
    with pytest.raises(ValueError, match=r"install wica-interaction\[reachy\]"):
        _load(tmp_path, _robot_file())
    # A computer file never touches it.
    assert isinstance(_load(tmp_path, _computer_file()).body, ComputerConfig)
