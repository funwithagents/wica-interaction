"""`extends`: a definition's `config` merged over a preset its type ships or a file of its own
(specs/configuration.md, "`extends`: presets and shared files", "Testing").

The presets of a made-up type live in a package laid out in `tmp_path`, whose `__init__.py` raises
if anything imports it: the registry finds them without importing the type."""

from __future__ import annotations

import json
import sys
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest

from tests.fakes import agent_config_of
from wica_interaction.config import WicaInteractionConfig, config_report
from wica_interaction.embodiments.computer.config import ComputerConfig
from wica_interaction.extends import merge, resolve_extends
from wica_interaction.registry import EMBODIMENTS_GROUP, Registry

_AGENT = {
    "agent": {
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "api_key_env": "WICA_ANTHROPIC_API_KEY",
    }
}


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    """A registry declaring the body type `acme`, its module a package that raises on import,
    with two presets: `base`, and `wide` extending it."""
    package = tmp_path / "pkgs" / "acme_body"
    (package / "presets").mkdir(parents=True)
    (package / "__init__.py").write_text(
        "raise ImportError('acme_body must not be imported')\n"
    )
    _write(package / "presets" / "base.json", {"size": 1, "mode": {"a": 1, "b": 2}})
    _write(package / "presets" / "wide.json", {"extends": "acme:base", "size": 2})
    monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
    entry = EntryPoint(name="acme", value="acme_body:Body", group=EMBODIMENTS_GROUP)
    return Registry(embodiments=[entry])


def _write(path: Path, document: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _doc(config: dict[str, Any], type_name: str = "acme") -> dict[str, Any]:
    return {
        "wica": _AGENT,
        "embodiments": {"body": {"type": type_name, "config": config}},
    }


def _body(resolved: Any) -> Any:
    return resolved.data["embodiments"]["body"]["config"]


# --- The merge ------------------------------------------------------------------------------------


def test_objects_merge_key_by_key_and_everything_else_replaces() -> None:
    base = {
        "a": {"x": 1, "y": {"deep": 1, "kept": True}},
        "list": [1, 2, 3],
        "value": "base",
        "gone": {"was": "an object"},
        "becomes": 3,
        "nulled": "something",
    }
    over = {
        "a": {"y": {"deep": 2}, "z": 3},
        "list": [9],
        "gone": 0,
        "becomes": {"now": "an object"},
        "nulled": None,
    }

    merged = merge(base, over)

    assert merged == {
        "a": {"x": 1, "y": {"deep": 2, "kept": True}, "z": 3},
        "list": [9],
        "value": "base",
        "gone": 0,
        "becomes": {"now": "an object"},
        # null is a value, not a deletion: naoqi-bridge reads it as "leave as found".
        "nulled": None,
    }
    assert base["a"]["y"] == {"deep": 1, "kept": True}  # the inputs are left untouched


# --- Where a document comes from ------------------------------------------------------------------


def test_a_preset_is_found_by_type_and_name_without_importing_the_type(
    registry: Registry, tmp_path: Path
) -> None:
    resolved = resolve_extends(
        _doc({"extends": "acme:base", "mode": {"b": 20}}),
        base_dir=str(tmp_path),
        registry=registry,
    )

    assert _body(resolved) == {"size": 1, "mode": {"a": 1, "b": 20}}
    assert resolved.chains == {"embodiments.body": ("acme:base",)}
    assert resolved.problems == {}
    assert "acme_body" not in sys.modules


def test_a_file_relative_to_the_config_and_one_relative_to_the_file_that_extends_it(
    registry: Registry, tmp_path: Path
) -> None:
    # presets/mine.json extends shared/common.json, written relative to presets/.
    _write(
        tmp_path / "shared" / "common.json", {"extends": "acme:wide", "colour": "red"}
    )
    _write(
        tmp_path / "presets" / "mine.json",
        {"extends": "../shared/common.json", "colour": "blue", "mode": {"a": 10}},
    )

    resolved = resolve_extends(
        _doc({"extends": "presets/mine.json", "size": 3}),
        base_dir=str(tmp_path),
        registry=registry,
    )

    # Each document wins over the one it extends; the block itself last.
    assert _body(resolved) == {"size": 3, "mode": {"a": 10, "b": 2}, "colour": "blue"}
    assert resolved.chains["embodiments.body"] == (
        "presets/mine.json",
        "../shared/common.json",
        "acme:wide",
        "acme:base",
    )


def test_an_absolute_path(registry: Registry, tmp_path: Path) -> None:
    path = _write(tmp_path / "elsewhere" / "machine.json", {"size": 7})
    resolved = resolve_extends(
        _doc({"extends": str(path)}), base_dir="/nowhere", registry=registry
    )
    assert _body(resolved) == {"size": 7}


@pytest.mark.parametrize(
    ("ref", "files", "why"),
    [
        (3, {}, "must be a preset"),
        (None, {}, "must be a preset"),
        # `null` inside a file is refused as at the definition, naming the file.
        ("null.json", {"null.json": {"extends": None}}, "null.json: extends must be"),
        ("acme-base", {}, "is neither a preset"),
        ("missing.json", {}, "missing.json"),
        ("list.json", {"list.json": [1, 2]}, "list.json"),
        ("broken.json", {"broken.json": "{not json"}, "broken.json"),
        ("other:base", {}, "is for type 'other', not 'acme'"),
        ("acme:tall", {}, "unknown preset 'acme:tall'; 'acme' has base, wide"),
        (
            "loop-a.json",
            {
                "loop-a.json": {"extends": "loop-b.json"},
                "loop-b.json": {"extends": "loop-a.json"},
            },
            "the chain loops: loop-a.json, which extends loop-b.json, which extends loop-a.json",
        ),
    ],
)
def test_an_extends_that_cannot_be_resolved_is_a_problem_at_its_place(
    registry: Registry, tmp_path: Path, ref: Any, files: dict[str, Any], why: str
) -> None:
    for name, content in files.items():
        path = tmp_path / name
        path.write_text(content if isinstance(content, str) else json.dumps(content))

    resolved = resolve_extends(
        _doc({"extends": ref, "size": 5}), base_dir=str(tmp_path), registry=registry
    )

    assert list(resolved.problems) == ["embodiments.body.config.extends"]
    assert why in resolved.problems["embodiments.body.config.extends"]
    # The block is kept as written, without `extends`, for its other problems to be read.
    assert _body(resolved) == {"size": 5}


def test_a_preset_cannot_extend_a_file_and_a_type_without_presets_says_so(
    registry: Registry, tmp_path: Path
) -> None:
    folder = tmp_path / "pkgs" / "acme_body" / "presets"
    _write(folder / "leaky.json", {"extends": "machine.json"})
    leaky = resolve_extends(
        _doc({"extends": "acme:leaky"}), base_dir=str(tmp_path), registry=registry
    )
    assert (
        "a preset cannot extend a file"
        in leaky.problems["embodiments.body.config.extends"]
    )

    none = resolve_extends(
        _doc({"extends": "computer:laptop"}, type_name="computer"),
        base_dir=str(tmp_path),
        registry=Registry(),  # knows no type, so no presets
    )
    assert none.problems == {
        "embodiments.body.config.extends": "type 'computer' ships no presets"
    }


# --- Which definitions extend -----------------------------------------------------------------------


def test_a_body_a_capability_and_the_agent_extend_and_wica_and_the_top_level_do_not(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "hearing.json", {"module": {"type": "deepgram-v2"}})
    _write(tmp_path / "agent.json", {"server": {"url": "ws://127.0.0.1:1/v1/realtime"}})
    document = {
        "wica": {**_AGENT, "extends": "x.json"},
        "embodiments": {
            "laptop": {"type": "computer", "config": {"extends": "computer:laptop"}}
        },
        "capabilities": {
            "hearing": {"type": "hearing", "config": {"extends": "hearing.json"}}
        },
        "agent": {"type": "realtime", "config": {"extends": "agent.json"}},
    }

    resolved = resolve_extends(document, base_dir=str(tmp_path))

    assert set(resolved.chains) == {
        "embodiments.laptop",
        "capabilities.hearing",
        "agent",
    }
    assert resolved.data["capabilities"]["hearing"]["config"] == {
        "module": {"type": "deepgram-v2"}
    }
    assert resolved.data["agent"]["config"]["server"]["url"].startswith("ws://")
    # `wica` is WICA's own document: its `extends` is left for WICA's loader to refuse.
    assert resolved.data["wica"]["extends"] == "x.json"


# --- The loaders and the check -----------------------------------------------------------------------


def _computer_file(tmp_path: Path, config: dict[str, Any]) -> Path:
    return _write(
        tmp_path / "app.json",
        {
            "wica": _AGENT,
            "embodiments": {"laptop": {"type": "computer", "config": config}},
            "activated": {
                "embodiment": {"name": "laptop", "devices": ["microphone", "speaker"]}
            },
        },
    )


def test_the_loader_reads_the_resolved_document_and_keeps_the_chains(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path / "presets" / "desk.json",
        {"extends": "computer:laptop", "camera": {"device": 2}},
    )
    path = _computer_file(tmp_path, {"extends": "presets/desk.json"})

    config = WicaInteractionConfig.from_json_file(str(path))

    assert isinstance(config.body, ComputerConfig)
    assert (
        config.body.audio_processing.echo_cancellation.enabled is True
    )  # the preset's
    assert config.body.camera.device == 2  # the machine's file over it
    assert config.extends == {
        "embodiments.laptop": ("presets/desk.json", "computer:laptop")
    }
    assert agent_config_of(config.wica).provider == "anthropic"


def test_the_loader_raises_the_first_extends_problem_at_its_place(
    tmp_path: Path,
) -> None:
    path = _computer_file(tmp_path, {"extends": "presets/absent.json"})
    with pytest.raises(
        ValueError, match=r"embodiments\.laptop\.config\.extends: .*absent\.json"
    ):
        WicaInteractionConfig.from_json_file(str(path))


def test_a_problem_in_a_resolved_block_names_its_chain(tmp_path: Path) -> None:
    path = _computer_file(tmp_path, {"extends": "computer:laptop", "camra": {}})

    with pytest.raises(
        ValueError, match=r"'camra'.*\(the config extends computer:laptop\)"
    ):
        WicaInteractionConfig.from_json_file(str(path))

    report = config_report(json.loads(path.read_text()), base_dir=str(tmp_path))
    assert [p.where for p in report.problems] == ["embodiments.laptop"]
    assert report.problems[0].message.endswith("(the config extends computer:laptop)")
    assert report.extends == {"embodiments.laptop": ("computer:laptop",)}


def test_the_check_lists_an_unresolved_extends_and_reads_on(tmp_path: Path) -> None:
    document = {
        "wica": _AGENT,
        "embodiments": {
            "laptop": {"type": "computer", "config": {"extends": "nope.json"}}
        },
        "capabilities": {"typo": {"type": "no_such_type"}},
        "activated": {"embodiment": {"name": "laptop"}},
    }

    report = config_report(document, base_dir=str(tmp_path))

    wheres = [p.where for p in report.problems]
    assert wheres[0] == "embodiments.laptop.config.extends"
    assert len(wheres) > 1  # the definition's other problems are still listed
