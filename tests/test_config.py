"""Functional tests for the one config file (specs/configuration.md).

Drives the loader the way the entry point does — ``WicaInteractionConfig.from_json_file`` — plus the pieces it is made of:
``read_config_file`` (the file rules) and ``config_problems`` (the shape and the rules across its
parts). A body's own definition is tested with that body (``tests/computer/test_config.py``,
``tests/reachy/test_config.py``); each capability type's settings with the type.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from asr_engine.config import ASREngineConfig

from tests.fakes import agent_config_of
from wica_interaction.capabilities.hand_signs.capability import HandSignsConfig
from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.config import (
    WicaInteractionConfig,
    config_problems,
    config_report,
    read_config_file,
)
from wica_interaction.embodiments.computer.config import ComputerConfig
from wica_interaction.embodiments.reachy.config import ReachyConfig
from wica_interaction.embodiments.reachy.robot_control import TrackingCapability
from wica_interaction.registry import Registry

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
                    "microphone": {"type": "input-device", "device": None},
                },
            }
        },
        "capabilities": {
            "speech": {"type": "speech", "config": {"module": {"type": "elevenlabs"}}},
            "hearing": {"type": "hearing", "config": _hearing()},
            "hand_signs": {"type": "hand_signs", "config": {"fps": 20}},
        },
        "activated": {
            "embodiment": {
                "name": "laptop",
                "devices": ["microphone", "speaker", "camera"],
                "capabilities": [],
            },
            "capabilities": ["speech", "hearing", "hand_signs"],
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
            "embodiment": {
                "name": "reachy",
                "devices": ["microphone", "camera"],
                "capabilities": ["speech"],
            },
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

    assert agent_config_of(cfg.wica).provider == "anthropic"
    assert isinstance(cfg.body, ComputerConfig) and cfg.body.name == "laptop"
    # The computer provides devices only: every capability is a definition.
    assert cfg.body.capabilities == () and cfg.set_aside == ()
    assert list(cfg.body.slots) == ["microphone", "speaker", "camera"]
    assert [(d.name, d.type.type_name) for d in cfg.capabilities] == [
        ("speech", "speech"),
        ("hearing", "hearing"),
        ("hand_signs", "hand_signs"),
    ]
    speech, hearing, hand_signs = (d.settings for d in cfg.capabilities)
    assert speech.module["type"] == "elevenlabs"
    assert isinstance(hearing, ASREngineConfig)
    assert hearing.dictation_default_segmentation_mode == "timeout"
    assert hand_signs == HandSignsConfig(fps=20.0)


def test_a_robot_file_loads_its_body_and_its_slots(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _robot_file())
    assert isinstance(cfg.body, ReachyConfig)
    assert cfg.body.reachy.backend == "fake"
    # The robot's own microphone and camera, and no speaker: its bridge speaks by itself.
    assert list(cfg.body.slots) == ["microphone", "camera"]
    (hearing,) = cfg.capabilities
    assert hearing.name == "hearing"


def test_wica_alone_is_the_computer_with_nothing_activated(tmp_path: Path) -> None:
    cfg = _load(tmp_path, {"wica": _agent()})
    assert isinstance(cfg.body, ComputerConfig)
    # Nothing activated: no device, no capability. The page shows the replies of an agent you
    # type to.
    assert list(cfg.body.slots) == []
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
    assert agent_config_of(cfg.wica).api_key_env == "WICA_ANTHROPIC_API_KEY"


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
    ("template", "audio_replies", "body_capabilities"),
    [
        ("examples/configs/computer-realtime.json", True, ()),
        ("examples/configs/computer-realtime-openai.json", True, ()),
        (
            "examples/configs/reachy-realtime.json",
            True,
            ("robot_control", "people", "tracking"),
        ),
        (
            "examples/configs/reachy-realtime-hosted.json",
            True,
            ("robot_control", "people", "tracking"),
        ),
        (
            "examples/configs/naoqi-realtime.json",
            False,
            ("speech", "robot_control", "people", "tracking", "touch"),
        ),
    ],
)
def test_each_realtime_template_loads(
    template: str, audio_replies: bool, body_capabilities: tuple[str, ...]
) -> None:
    """The realtime agent's templates (specs/realtime-agent.md, "Testing"): its reply mode, the
    body's own `speech` only with text replies, no `hearing` (the agent hears), the speaker
    activated when the agent plays its replies."""
    cfg = WicaInteractionConfig.from_json_file(str(REPO / template))
    assert cfg.agent is not None and cfg.agent.name == "realtime"
    assert cfg.agent.settings.reply_mode == ("audio" if audio_replies else "text")
    assert cfg.wica.agent is None
    assert cfg.body.capabilities == body_capabilities
    assert "hearing" not in {d.name for d in cfg.capabilities}
    assert ("speaker" in cfg.body.slots) is audio_replies


def test_the_self_setup_template_starts_with_hearing_and_holds_the_rest_ready() -> None:
    cfg = WicaInteractionConfig.from_json_file(
        str(REPO / "examples/configs/computer-self-setup.json")
    )
    assert [d.name for d in cfg.capabilities] == ["self_setup", "hearing"]
    assert [d.name for d in cfg.ready] == ["speech", "hand_signs"]
    assert cfg.unavailable == {}


@pytest.mark.parametrize(
    "template", ["examples/configs/computer.json", "examples/configs/reachy.json"]
)
def test_each_committed_template_loads(template: str) -> None:
    cfg = WicaInteractionConfig.from_json_file(str(REPO / template))
    # Each template activates every capability of its body (the computer has none, and defines
    # its voice), and `hearing` and `hand_signs`.
    catalogue = {
        "examples/configs/computer.json": (),
        "examples/configs/reachy.json": (
            "speech",
            "robot_control",
            "people",
            "tracking",
        ),
    }
    assert cfg.body.capabilities == catalogue[template]
    assert {"hearing", "hand_signs"} <= {d.name for d in cfg.capabilities}
    assert cfg.body.capabilities or "speech" in {d.name for d in cfg.capabilities}


def test_several_definitions_of_one_type_may_wait_ready(tmp_path: Path) -> None:
    """A definition not activated is parsed and held ready: switching from one recognizer to
    another is editing `activated`, or turning one off and the other on while running
    (specs/activation.md, "The config")."""
    config = _computer_file()
    config["capabilities"]["hearing_cloud"] = {"type": "hearing", "config": _hearing()}
    cfg = _load(tmp_path, config)
    assert [d.name for d in cfg.capabilities] == ["speech", "hearing", "hand_signs"]
    assert [d.name for d in cfg.ready] == ["hearing_cloud"]
    assert cfg.unavailable == {}

    config["capabilities"]["hearing_cloud"]["config"] = {"module": "not even valid"}
    with pytest.raises(ValueError, match="module"):
        _load(tmp_path, config)  # parsed, activated or not

    config["capabilities"]["hearing_cloud"]["config"] = _hearing()
    config["activated"]["capabilities"] = ["hearing_cloud"]
    switched = _load(tmp_path, config)
    (cloud,) = switched.capabilities
    assert cloud.name == "hearing_cloud" and cloud.type.type_name == "hearing"
    assert [d.name for d in switched.ready] == ["speech", "hearing", "hand_signs"]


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
            lambda c: c.update(embodiments={}),
            "at least one definition",
        ),
        (lambda c: c.pop("activated"), "'activated' is required"),
        (
            lambda c: c["activated"].update(embodiment="robot"),
            "names 'robot', which 'embodiments' does not define",
        ),
        (
            lambda c: c["activated"].update(embodiment=["laptop"]),
            "'activated.embodiment' must name the embodiment activated at start",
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
            lambda c: _body(c)["capabilities"].append("people"),
            "provides no 'people' capability",
        ),
        (
            lambda c: c["activated"]["capabilities"].append("speech"),
            "names 'speech' twice",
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


def test_a_definition_of_a_body_capabilitys_type_is_set_aside(tmp_path: Path) -> None:
    """One capability of a type is active, and the body's own wins: a `speech` definition
    activated next to the robot's own `speech` is checked, not built, and not held against the
    robot for the speaker it lacks (specs/device.md, "What is active")."""
    config = _robot_file()
    config["capabilities"]["speech"] = {
        "type": "speech",
        "config": {"module": {"type": "phonon"}},
    }
    config["activated"]["capabilities"] = ["speech", "hearing"]
    cfg = _load(tmp_path, config)
    assert cfg.body.capabilities == ("speech",)
    assert cfg.set_aside == ("speech",)
    assert [d.name for d in cfg.capabilities] == ["hearing"]
    # Not on at start, it waits ready: it may be turned on once the robot's own is off
    # (specs/activation.md, "The config").
    assert [d.name for d in cfg.ready] == ["speech"]

    # Set aside, it is still checked.
    config["capabilities"]["speech"]["config"]["player"] = {"device": "x"}
    with pytest.raises(ValueError, match="the speaker is the body's"):
        _load(tmp_path, config)


def test_a_capability_needs_its_slot_filled(tmp_path: Path) -> None:
    """A capability cannot run without its hardware: a need the body does not fill refuses the
    file, a device turned off included (specs/device.md, "Needs")."""
    config = _computer_file()
    config["activated"]["embodiment"]["devices"] = ["microphone", "speaker"]
    with pytest.raises(
        ValueError,
        match="capability 'hand_signs' needs a camera; embodiment 'laptop' fills no such slot",
    ):
        _load(tmp_path, config)

    # The robot fills no speaker: a defined voice cannot run in it without the robot's own.
    robot = _robot_file()
    robot["capabilities"]["speech"] = {
        "type": "speech",
        "config": {"module": {"type": "phonon"}},
    }
    robot["activated"] = {
        "embodiment": {
            "name": "reachy",
            "devices": ["microphone", "camera"],
            "capabilities": [],
        },
        "capabilities": ["speech", "hearing"],
    }
    with pytest.raises(ValueError, match="capability 'speech' needs a speaker"):
        _load(tmp_path, robot)


def test_a_device_the_body_does_not_have_or_named_twice_is_refused() -> None:
    """The body's devices are activated like its capabilities: from what its type has, once."""
    config = _robot_file()
    config["activated"]["embodiment"]["devices"] = ["microphone", "plotter"]
    assert any(
        "embodiment 'reachy' has no 'plotter' device "
        "(a reachy has 'microphone', 'camera', 'speaker')" in p
        for p in config_problems(config)
    )
    config["activated"]["embodiment"]["devices"] = ["camera", "camera"]
    assert any(
        "'activated.embodiment.devices' names 'camera' twice" in p
        for p in config_problems(config)
    )


def test_a_device_not_activated_fills_no_slot(tmp_path: Path) -> None:
    """Absent means none, as for the capabilities."""
    config = _computer_file()
    del config["activated"]["embodiment"]["devices"]
    config["activated"]["capabilities"] = []
    cfg = _load(tmp_path, config)
    assert list(cfg.body.slots) == []
    assert cfg.embodiment().devices == {}


def test_a_body_capability_named_twice_is_refused() -> None:
    config = _robot_file()
    config["activated"]["embodiment"]["capabilities"].append("speech")
    assert any(
        "'activated.embodiment.capabilities' names 'speech' twice" in p
        for p in config_problems(config)
    )


def test_audio_processing_without_hearing_is_no_longer_refused() -> None:
    """A microphone nobody reads is never started: the rule that tied the processing to `hearing`
    is gone."""

    def change(config: dict) -> None:
        config["embodiments"]["laptop"]["config"]["audio_processing"] = {
            "noise_suppression": {"enabled": True}
        }
        config["activated"]["capabilities"].remove("hearing")

    assert _broken(change) == []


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


def _registry_with(recorder: type[Capability]) -> Registry:
    """What is installed, plus a scripted class added from code under the name `recorder`."""
    registry = Registry.installed()
    registry.add_capability(recorder, name="recorder")
    return registry


def test_a_type_parses_its_settings_and_sees_the_body(tmp_path: Path) -> None:
    recorder, seen = _recorder()
    cfg = _load(tmp_path, _with_recorder(), registry=_registry_with(recorder))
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
    registry = _registry_with(_recorder(KeyError("level"))[0])
    with pytest.raises(ValueError, match="capability 'notes'"):
        _load(tmp_path, _with_recorder(), registry=registry)


# --- A body's package is imported only for its own file ----------------------------------------------


def test_a_starting_body_whose_extra_is_missing_is_blocked_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its class cannot load: the body is blocked with the extra to install, stood in for by a
    computer with no device, and the rest of the file loads (specs/setup.md)."""
    monkeypatch.setitem(sys.modules, "wica_interaction.embodiments.reachy", None)
    config = _load(tmp_path, _robot_file())
    assert re.search(
        r"the reachy embodiment needs the 'reachy' extra \(install wica-interaction\[reachy\]\)",
        config.blocked["reachy"],
    )
    assert config.body.name == "reachy" and config.body.slots == {}
    assert "hearing" in config.unavailable
    # A computer file never touches it.
    assert isinstance(_load(tmp_path, _computer_file()).body, ComputerConfig)


# --- A capability written for a body type (specs/device.md, "What is active", rule 3) -----------


def _written_for(body_type: str) -> tuple[type[Capability], list[str]]:
    """A capability type written for *body_type*, recording each `parse` it ran."""
    parsed: list[str] = []

    class _Bound(Capability):
        type_name = "recorder"
        embodiment = body_type

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: ParseContext) -> Any:
            parsed.append(context.body.name)
            return dict(settings)

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Any:
            return cls(name, "bound")

    return _Bound, parsed


def test_a_definition_written_for_another_body_type_refuses_the_file_before_its_parse(
    tmp_path: Path,
) -> None:
    bound, parsed = _written_for("reachy")
    with pytest.raises(
        ValueError,
        match="capability 'notes' is for a reachy embodiment; embodiment 'laptop' is a computer",
    ):
        _load(tmp_path, _with_recorder(), registry=_registry_with(bound))
    assert parsed == []


def test_a_definition_written_for_the_activated_body_type_loads(tmp_path: Path) -> None:
    bound, parsed = _written_for("computer")
    cfg = _load(tmp_path, _with_recorder(), registry=_registry_with(bound))
    assert parsed == ["laptop"]
    assert [d.name for d in cfg.capabilities][-1] == "notes"


# --- What is not activated, the activation file, the check (specs/activation.md) ------------------


def _not_activated(config: dict, name: str) -> dict:
    config["activated"]["capabilities"].remove(name)
    return config


def test_a_definition_that_cannot_run_here_is_unavailable_unless_activated(
    tmp_path: Path,
) -> None:
    """With the camera off, `hand_signs` activated refuses the file; not activated, it waits
    unavailable with the reason, and the rest loads."""
    config = _computer_file()
    config["activated"]["embodiment"]["devices"] = ["microphone", "speaker"]
    with pytest.raises(ValueError, match="'hand_signs' needs a camera"):
        _load(tmp_path, config)
    cfg = _load(tmp_path, _not_activated(config, "hand_signs"))
    assert cfg.unavailable == {
        "hand_signs": "needs a camera; embodiment 'laptop' fills no such slot"
    }
    assert [d.name for d in cfg.ready] == []


def test_a_definition_written_for_another_body_type_is_unavailable_unless_activated(
    tmp_path: Path,
) -> None:
    bound, parsed = _written_for("reachy")
    config = _not_activated(_with_recorder(), "notes")
    cfg = _load(tmp_path, config, registry=_registry_with(bound))
    assert cfg.unavailable["notes"] == (
        "is for a reachy embodiment; embodiment 'laptop' is a computer"
    )
    assert parsed == []  # its parse would read another body's config


def test_a_definition_of_a_job_the_agent_does_is_unavailable_unless_activated(
    tmp_path: Path,
) -> None:
    from tests.fakes import FakeExternalAgent

    registry = Registry.installed()
    registry.add_agent(FakeExternalAgent)
    config = _not_activated(_computer_file(), "hearing")
    del config["wica"]
    config["agent"] = {"type": "fake_agent", "config": {"stands_for": ["hearing"]}}
    cfg = _load(tmp_path, config, registry=registry)
    assert (
        cfg.unavailable["hearing"]
        == "agent 'fake_agent' does the job of 'hearing' itself"
    )


def test_an_activated_definition_whose_class_requires_one_not_activated_is_refused(
    tmp_path: Path,
) -> None:
    recorder, _ = _recorder()
    recorder.requires = ("hearing",)
    registry = _registry_with(recorder)
    assert _load(tmp_path, _with_recorder(), registry=registry).capabilities
    config = _not_activated(_with_recorder(), "hearing")
    with pytest.raises(
        ValueError, match="capability 'notes' needs 'hearing' activated"
    ):
        _load(tmp_path, config, registry=registry)


def test_an_activation_file_replaces_the_block_whole(tmp_path: Path) -> None:
    config = _computer_file()
    del config["activated"]
    on = {
        "embodiment": {"name": "laptop", "devices": ["microphone", "speaker"]},
        "capabilities": ["hearing"],
    }
    path = _write(tmp_path, config)
    activation = _write(tmp_path, on, "on.json")
    cfg = WicaInteractionConfig.from_json_file(path, activated=activation)
    assert [d.name for d in cfg.capabilities] == ["hearing"]
    assert [d.name for d in cfg.ready] == [
        "speech"
    ]  # no camera: hand_signs unavailable
    assert set(cfg.unavailable) == {"hand_signs"}

    # The main file's own block is ignored.
    config["activated"] = _computer_file()["activated"]
    cfg = WicaInteractionConfig.from_json_file(
        _write(tmp_path, config), activated=activation
    )
    assert [d.name for d in cfg.capabilities] == ["hearing"]

    # Its problems name it.
    on["capabilities"] = ["nothing"]
    _write(tmp_path, on, "on.json")
    with pytest.raises(ValueError, match="on.json"):
        WicaInteractionConfig.from_json_file(path, activated=activation)


def test_the_report_lists_every_capability_with_its_state() -> None:
    config = _robot_file()
    config["capabilities"]["hand_signs"] = {"type": "hand_signs", "config": {}}
    report = config_report(config)
    assert report.problems == ()
    assert report.body == "reachy (reachy)"
    assert report.devices == {"microphone": True, "camera": True, "speaker": False}
    states = {c.name: (c.state, c.reason) for c in report.capabilities}
    assert states["reachy.speech"] == ("activated", "")
    assert states["reachy.robot_control"] == ("ready", "")
    assert states["reachy.people"][0] == "unavailable"
    assert "face detection" in states["reachy.people"][1]
    assert states["hearing"] == ("activated", "")
    assert states["hand_signs"] == ("ready", "")
    (hand_signs,) = [c for c in report.capabilities if c.name == "hand_signs"]
    assert hand_signs.needs == ("camera",) and hand_signs.description
    # A body's own are read off the classes of its catalogue, without building them.
    (tracking,) = [c for c in report.capabilities if c.name == "reachy.tracking"]
    assert tracking.description == TrackingCapability.description
    assert tracking.requires == ("people",)


def test_the_report_gives_every_problem_each_with_its_place() -> None:
    config = _computer_file()
    config["capabilities"]["hearing"]["config"] = {"module": "not even valid"}
    config["capabilities"]["hand_signs"]["config"] = {"fps": "fast"}
    config["activated"]["embodiment"]["devices"] = [
        "microphone"
    ]  # no speaker for speech
    report = config_report(config)
    where = [p.where for p in report.problems]
    assert where == [
        "capabilities.hearing",
        "capabilities.hand_signs",
        "capabilities.speech",
    ]
    # The loader stops at the first of them.
    with pytest.raises(ValueError, match="module"):
        WicaInteractionConfig.from_dict(config)


def test_the_report_names_a_missing_extra_as_a_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "wica_interaction.embodiments.reachy", None)
    report = config_report(_robot_file())
    (problem,) = report.problems
    assert problem.where == "load.reachy"
    assert "'reachy' extra" in problem.message
    assert report.body is not None and "not started" in report.body


# --- Several bodies (specs/embodiment-switch.md, "The config") ---------------------------------


def _two_bodies() -> dict:
    """The laptop, with no camera, activated at start; a simulated Reachy Mini whose own voice is
    on. `speech` runs only with the laptop, `hand_signs` only with the robot."""
    config = _computer_file()
    config["persona_file"] = "prompts/character.md"
    config["embodiments"]["laptop"]["persona_file"] = "prompts/laptop.md"
    config["embodiments"]["reachy"] = {
        "type": "reachy",
        "persona_file": "prompts/reachy.md",
        "config": {"backend": "fake", "tts": {"module": {"type": "phonon"}}},
    }
    config["activated"] = {
        "embodiment": "laptop",
        "embodiments": {
            "laptop": {"devices": ["microphone", "speaker"], "capabilities": []},
            "reachy": {
                "devices": ["microphone", "speaker", "camera"],
                "capabilities": ["speech", "robot_control"],
            },
        },
        "capabilities": ["speech", "hearing", "hand_signs"],
    }
    return config


def test_several_bodies_are_loaded_each_with_its_own_lists(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _two_bodies())
    assert cfg.start == "laptop"
    assert list(cfg.bodies) == ["laptop", "reachy"]
    laptop, reachy = cfg.bodies["laptop"], cfg.bodies["reachy"]
    assert isinstance(laptop.config, ComputerConfig)
    assert isinstance(reachy.config, ReachyConfig)
    assert reachy.config.capabilities == ("speech", "robot_control")
    assert laptop.persona_file == str(tmp_path / "prompts" / "laptop.md")
    assert cfg.persona_file == str(tmp_path / "prompts" / "character.md")
    # With the laptop: speech and hearing on, hand_signs suspended for want of a camera.
    assert [d.name for d in laptop.capabilities] == ["speech", "hearing"]
    assert set(laptop.suspended) == {"hand_signs"}
    assert "camera" in laptop.suspended["hand_signs"]
    # With the robot: its own voice wins, hearing and hand_signs on.
    assert [d.name for d in reachy.capabilities] == ["hearing", "hand_signs"]
    assert reachy.suspended == {"speech": "reachy's own speech is on"}
    # The starting body's fields are what they were for one body.
    assert cfg.body is laptop.config
    assert [d.name for d in cfg.capabilities] == ["speech", "hearing"]
    assert set(cfg.definitions) == {"speech", "hearing", "hand_signs"}
    assert cfg.activated_names == ("speech", "hearing", "hand_signs")
    assert isinstance(
        cfg.embodiment("reachy"), Registry.installed().embodiment("reachy")
    )


def test_the_starting_body_may_be_given_as_todays_object(tmp_path: Path) -> None:
    config = _two_bodies()
    lists = config["activated"]["embodiments"].pop("laptop")
    config["activated"]["embodiment"] = {"name": "laptop", **lists}
    assert _load(tmp_path, config).start == "laptop"
    config["activated"]["embodiments"]["laptop"] = lists
    assert any("'laptop' is given twice" in p for p in config_problems(config))


def test_a_body_named_in_activated_must_be_defined() -> None:
    config = _two_bodies()
    config["activated"]["embodiments"]["nao"] = {"devices": []}
    assert any(
        "'activated.embodiments.nao' names a body 'embodiments' does not define" in p
        for p in config_problems(config)
    )


def test_each_bodys_lists_are_checked_against_its_own_type() -> None:
    config = _two_bodies()
    config["activated"]["embodiments"]["reachy"]["capabilities"].append("dancing")
    assert any("provides no 'dancing'" in p for p in config_problems(config))


def test_a_definition_that_runs_with_no_body_is_refused(tmp_path: Path) -> None:
    config = _two_bodies()
    config["activated"]["embodiments"]["reachy"]["devices"] = ["microphone", "speaker"]
    with pytest.raises(
        ValueError, match="'hand_signs' can run with no defined embodiment"
    ):
        _load(tmp_path, config)


def test_a_body_whose_class_cannot_be_loaded_is_unavailable_unless_it_starts(
    tmp_path: Path,
) -> None:
    from importlib.metadata import EntryPoint, entry_points

    broken = EntryPoint(
        name="nao", value="no_such_module:Nao", group="wica_interaction.embodiments"
    )
    registry = Registry(
        embodiments=[*entry_points(group="wica_interaction.embodiments"), broken],
        capabilities=entry_points(group="wica_interaction.capabilities"),
        agents=entry_points(group="wica_interaction.agents"),
    )
    config = _two_bodies()
    config["embodiments"]["nao"] = {"type": "nao"}
    cfg = _load(tmp_path, config, registry=registry)
    assert "nao" in cfg.unavailable_bodies and "nao" not in cfg.bodies
    # Starting in it: blocked, stood in for, the file loads all the same.
    config["activated"]["embodiment"] = "nao"
    cfg = _load(tmp_path, config, registry=registry)
    assert "no_such_module" in cfg.blocked["nao"]
    assert cfg.body.name == "nao" and cfg.body.slots == {}


def test_a_file_with_one_body_loads_as_before(tmp_path: Path) -> None:
    cfg = _load(tmp_path, _computer_file())
    assert list(cfg.bodies) == ["laptop"] and cfg.start == "laptop"
    assert cfg.bodies["laptop"].suspended == {}
    assert [d.name for d in cfg.capabilities] == ["speech", "hearing", "hand_signs"]


def test_the_report_lists_each_body() -> None:
    report = config_report(_two_bodies())
    assert report.problems == ()
    assert [(b.name, b.state) for b in report.bodies] == [
        ("laptop", "activated"),
        ("reachy", "defined"),
    ]
    reachy = {c.name: c for c in report.bodies[1].capabilities}
    assert reachy["speech"].state == "suspended"
    assert reachy["reachy.speech"].state == "activated"
    assert reachy["hand_signs"].state == "activated"
    laptop = {c.name: c for c in report.bodies[0].capabilities}
    assert laptop["hand_signs"].state == "suspended"


# --- Definitions for some bodies only (specs/embodiment-switch.md) -----------------------------


def _a_hearing_per_body() -> dict:
    """The two bodies, each hearing with its own definition: `hearing` is for the laptop,
    `robot_hearing`, a second definition of the same type, for the robot."""
    config = _two_bodies()
    config["capabilities"]["hearing"]["embodiments"] = ["laptop"]
    config["capabilities"]["robot_hearing"] = {
        "type": "hearing",
        "embodiments": ["reachy"],
        "config": _hearing(),
    }
    config["activated"]["capabilities"].append("robot_hearing")
    return config


def test_a_body_kept_ready_is_said_so_by_the_loader_and_the_report(
    tmp_path: Path,
) -> None:
    config = _two_bodies()
    config["embodiments"]["reachy"]["keep_ready"] = True
    cfg = _load(tmp_path, config)
    assert cfg.bodies["reachy"].keep_ready
    assert not cfg.bodies["laptop"].keep_ready
    report = config_report(config)
    assert [(b.name, b.keep_ready) for b in report.bodies] == [
        ("laptop", False),
        ("reachy", True),
    ]


def test_keep_ready_must_be_true_or_false() -> None:
    config = _two_bodies()
    config["embodiments"]["reachy"]["keep_ready"] = "yes"
    assert config_problems(config) == [
        (
            "'keep_ready' of embodiment 'reachy' must be true or false: whether the body is "
            "made ready at start and kept ready when switched away from"
        )
    ]


def test_a_definition_for_some_bodies_is_suspended_with_the_others(
    tmp_path: Path,
) -> None:
    cfg = _load(tmp_path, _a_hearing_per_body())
    laptop, reachy = cfg.bodies["laptop"], cfg.bodies["reachy"]
    assert cfg.definitions["hearing"].embodiments == ("laptop",)
    assert cfg.definitions["robot_hearing"].embodiments == ("reachy",)
    assert cfg.definitions["hand_signs"].embodiments is None
    assert [d.name for d in laptop.capabilities] == ["speech", "hearing"]
    assert laptop.suspended["robot_hearing"] == "is for reachy"
    assert [d.name for d in reachy.capabilities] == [
        "hand_signs",
        "robot_hearing",
    ]
    assert reachy.suspended["hearing"] == "is for laptop"
    # The starting body's fields: what is on with the laptop.
    assert [d.name for d in cfg.capabilities] == ["speech", "hearing"]
    assert "robot_hearing" in cfg.activated_names
    report = config_report(_a_hearing_per_body())
    on_laptop = {c.name: c for c in report.bodies[0].capabilities}
    assert on_laptop["robot_hearing"].state == "suspended"
    assert on_laptop["robot_hearing"].reason == "is for reachy"


def test_a_definition_for_some_bodies_not_activated_is_ready_only_with_them(
    tmp_path: Path,
) -> None:
    config = _a_hearing_per_body()
    config["activated"]["capabilities"].remove("robot_hearing")
    cfg = _load(tmp_path, config)
    assert "robot_hearing" in [d.name for d in cfg.bodies["reachy"].ready]
    assert cfg.bodies["laptop"].unavailable["robot_hearing"] == "is for reachy"
    assert cfg.unavailable["robot_hearing"] == "is for reachy"
    assert "robot_hearing" not in [d.name for d in cfg.ready]


@pytest.mark.parametrize(
    ("embodiments", "message"),
    [
        ("reachy", "'capabilities.robot_hearing.embodiments' must be a non-empty list"),
        ([], "'capabilities.robot_hearing.embodiments' must be a non-empty list"),
        (
            ["nao"],
            (
                "'capabilities.robot_hearing.embodiments' names 'nao', which "
                "'embodiments' does not define"
            ),
        ),
        (
            ["reachy", "reachy"],
            "'capabilities.robot_hearing.embodiments' names 'reachy' twice",
        ),
    ],
    ids=["not-a-list", "empty", "unknown-body", "twice"],
)
def test_the_bodies_a_definition_is_for_are_checked(
    embodiments: Any, message: str
) -> None:
    config = _a_hearing_per_body()
    config["capabilities"]["robot_hearing"]["embodiments"] = embodiments
    problems = [p.message for p in config_report(config).problems]
    assert any(message in p for p in problems), problems


def test_two_definitions_of_a_type_are_refused_only_when_a_body_has_both() -> None:
    config = _a_hearing_per_body()
    assert config_report(config).problems == ()
    del config["capabilities"]["robot_hearing"]["embodiments"]
    problems = [p.message for p in config_report(config).problems]
    assert any(
        "'hearing' and 'robot_hearing' are both of type 'hearing' and both for 'laptop'"
        in p
        for p in problems
    ), problems


def test_a_definition_for_no_body_that_can_run_it_refuses_the_file() -> None:
    config = _a_hearing_per_body()
    # The laptop has no camera: hand_signs for the laptop alone can run nowhere.
    config["capabilities"]["hand_signs"]["embodiments"] = ["laptop"]
    problems = [p.message for p in config_report(config).problems]
    assert any(
        "capability 'hand_signs' can run with no defined embodiment" in p
        for p in problems
    ), problems


def test_only_a_capability_definition_may_name_its_bodies() -> None:
    config = _a_hearing_per_body()
    config["embodiments"]["laptop"]["embodiments"] = ["laptop"]
    problems = [p.message for p in config_report(config).problems]
    assert any(
        "embodiment 'laptop' has unknown key(s): 'embodiments'" in p for p in problems
    )


def test_null_embodiments_is_every_body(tmp_path: Path) -> None:
    config = _a_hearing_per_body()
    config["capabilities"]["hand_signs"]["embodiments"] = None
    assert config_report(config).problems == ()
    assert _load(tmp_path, config).definitions["hand_signs"].embodiments is None


def test_a_definition_for_other_bodies_gives_that_reason_with_the_starting_one(
    tmp_path: Path,
) -> None:
    """One reason for one state, whichever body the run starts with: `speech` for the laptop is
    suspended with the robot as "is for laptop", at start as at a switch, not as "the robot's own
    speech is on"."""
    config = _two_bodies()
    config["capabilities"]["speech"]["embodiments"] = ["laptop"]
    config["activated"]["embodiment"] = "reachy"
    cfg = _load(tmp_path, config)
    assert cfg.bodies["reachy"].suspended["speech"] == "is for laptop"
    assert "speech" not in cfg.set_aside


def test_a_definition_of_a_job_the_agent_does_is_refused_whatever_body_it_is_for(
    tmp_path: Path,
) -> None:
    """Activated for the robot only, it would be suspended with every body ("the agent does the
    job of hearing itself") and never run: the file is refused, as with the starting body."""
    from tests.fakes import FakeExternalAgent

    registry = Registry.installed()
    registry.add_agent(FakeExternalAgent)
    config = _a_hearing_per_body()
    config["activated"]["capabilities"].remove("hearing")
    del config["wica"]
    config["agent"] = {"type": "fake_agent", "config": {"stands_for": ["hearing"]}}
    with pytest.raises(
        ValueError,
        match="does the job of 'hearing' itself; 'robot_hearing' cannot be activated",
    ):
        _load(tmp_path, config, registry=registry)


# --- Where the logs go (specs/logging.md, "The config") --------------------------------------------


def test_logs_and_logging_are_read_by_component(tmp_path: Path) -> None:
    config = _computer_file()
    config["embodiments"]["laptop"]["logs"] = {"to": ["file"], "level": "debug"}
    config["capabilities"]["hearing"]["logs"] = {"to": ["main", "file"]}
    config["logging"] = {
        "directory": "runs",
        "keep_runs": 3,
        "native": True,
        "main_file": True,
    }

    logging_settings = _load(tmp_path, config).logging

    assert logging_settings.directory == str(tmp_path / "runs")
    assert (logging_settings.keep_runs, logging_settings.native) == (3, True)
    assert logging_settings.main_file
    # The default level of each logger the file's types drive, as each type says.
    assert logging_settings.type_levels["asr_engine"] == logging.INFO
    assert logging_settings.destinations("laptop") == ("file",)
    assert logging_settings.level("laptop") == 10
    # Its type's loggers come with it, its own package found, for the level to reach them.
    assert "wica_interaction.embodiments.computer" in (
        logging_settings.components["laptop"].loggers
    )
    assert logging_settings.destinations("hearing") == ("main", "file")
    assert "asr_engine" in logging_settings.components["hearing"].loggers
    # Everything else goes where `logging.to` says: the main log by default.
    assert logging_settings.destinations("speech") == ("main",)
    assert logging_settings.writes_files


def test_two_types_that_disagree_on_a_logger_get_the_more_detailed_level() -> None:
    from wica_interaction.config import logging_settings

    info, warning = {"acme": logging.INFO}, {"acme": logging.WARNING}
    for loggers in ({"a": info, "b": warning}, {"a": warning, "b": info}):
        settings = logging_settings({}, base_dir=".", loggers=loggers)
        assert settings.type_levels == {"acme": logging.INFO}


def test_a_file_without_logging_writes_no_file(tmp_path: Path) -> None:
    settings = _load(tmp_path, _computer_file()).logging
    assert settings.directory == str(tmp_path / "logs")
    assert not settings.writes_files


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda c: c["embodiments"]["laptop"].update(logs={"to": ["screen"]}),
            "'to' must be a non-empty list of 'main' and 'file'",
        ),
        (
            lambda c: c["capabilities"]["hearing"].update(logs={"to": []}),
            "'to' must be a non-empty list",
        ),
        (
            lambda c: c["capabilities"]["hearing"].update(
                logs={"to": ["file", "file"]}
            ),
            "each once",
        ),
        (
            lambda c: c["capabilities"]["hearing"].update(logs={"level": "LOUD"}),
            "'level' must be one of DEBUG, INFO, WARNING, ERROR",
        ),
        (
            lambda c: c["capabilities"]["hearing"].update(logs={"file": True}),
            "unknown key(s): 'file'",
        ),
        (
            lambda c: c["capabilities"]["hearing"].update(logs="file"),
            "must be an object",
        ),
        (
            lambda c: c.update(logging={"keep_runs": 0}),
            "'keep_runs' must be an integer",
        ),
        (
            lambda c: c.update(logging={"keep_runs": True}),
            "'keep_runs' must be an integer",
        ),
        (
            lambda c: c.update(logging={"native": "yes"}),
            "'native' must be true or false",
        ),
        (
            lambda c: c.update(logging={"main_file": "yes"}),
            "'main_file' must be true or false",
        ),
        (
            lambda c: c.update(logging={"directory": ""}),
            "'directory' must be a non-empty",
        ),
        (lambda c: c.update(logging={"folder": "x"}), "unknown key(s): 'folder'"),
    ],
)
def test_a_wrong_logs_or_logging_is_refused(change: Any, expected: str) -> None:
    problems = _broken(change)
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda c: c["capabilities"].update(laptop={"type": "self_setup"}),
            "capability 'laptop' has the name of a body",
        ),
        (
            lambda c: c["capabilities"].update(agent={"type": "self_setup"}),
            "capability 'agent': the name is the agent's",
        ),
        (
            lambda c: c["embodiments"].update(agent={"type": "computer"}),
            "embodiment 'agent': the name is the agent's",
        ),
    ],
)
def test_a_parts_name_is_its_own(change: Any, expected: str) -> None:
    """The check at launch, the logs and the page name parts by it (specs/setup.md)."""
    problems = _broken(change)
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize("section", ["embodiments", "capabilities"])
def test_no_part_is_named_like_the_main_log(section: str) -> None:
    """Its own file would be `main.log`, the terminal's copy."""
    kind = {"embodiments": "computer", "capabilities": "self_setup"}[section]
    problems = config_problems({section: {"main": {"type": kind}}})
    assert any("'main': the name is the main log's" in p for p in problems)
