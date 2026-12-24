"""Setup per type, and the check at launch (specs/setup.md, "Testing")."""

from __future__ import annotations

import subprocess
import sys
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from app_setup.contract import CONTRACT_VERSION as APP_SETUP_CONTRACT_VERSION
from app_setup.contract import SetupContract, check_contract, parse_description

from wica_interaction import setup as core_setup
from wica_interaction.config import (
    WicaInteractionConfig,
    config_report,
    read_config_file,
)
from wica_interaction.extends import resolve_extends
from wica_interaction.registry import (
    CAPABILITIES_GROUP,
    EMBODIMENTS_GROUP,
    SETUP_GROUP,
    Registry,
)
from wica_interaction.setup import (
    CONTRACT_VERSION,
    ComponentCheck,
    TypeSetup,
    check_machine,
    item,
    parts,
    prepare_hint,
)

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = sorted((REPO / "examples" / "configs").glob("*.json"))


def _resolved(path: Path) -> tuple[dict[str, Any], str]:
    """A config file's document with its `extends` resolved, and its folder."""
    base_dir = str(path.parent)
    return resolve_extends(
        read_config_file(str(path)), base_dir=base_dir
    ).data, base_dir


def _contract_item_problem(entry: dict[str, Any]) -> str | None:
    """What app-setup refuses in an item (specs/setup.md, "The contract")."""
    keys = {"id", "title", "status", "detail", "preparable", "required"}
    if set(entry) != keys:
        return f"keys {sorted(set(entry) ^ keys)}"
    if entry["status"] not in {"ready", "missing", "unknown"}:
        return f"status {entry['status']!r}"
    if not entry["required"] and not entry["preparable"]:
        return "neither required nor preparable"
    return None


def _own_types() -> set[str]:
    """Every body, capability and agent type this package declares, from its entry points."""
    from importlib.metadata import entry_points

    return {
        entry.name
        for group in (EMBODIMENTS_GROUP, CAPABILITIES_GROUP, "wica_interaction.agents")
        for entry in entry_points(group=group)
        if entry.dist is not None and entry.dist.name == "wica-interaction"
    }


def test_the_contract_version_is_app_setups() -> None:
    assert CONTRACT_VERSION == APP_SETUP_CONTRACT_VERSION


# --- Found by name, with defaults -------------------------------------------------------------------


@pytest.fixture
def acme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A package whose class module raises on import, next to a setup module with two functions."""
    package = tmp_path / "pkgs" / "acme_setup"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "body.py").write_text("raise ImportError('the class needs an extra')\n")
    (package / "setup.py").write_text(
        "def check_setup(config, *, base_dir=None):\n"
        "    return [{'id': 'x', 'title': 'X', 'status': 'ready', 'detail': '',\n"
        "             'preparable': False, 'required': True}]\n"
        "def required_extras(config):\n"
        "    return ['acme[x]']\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
    return package


def test_a_types_setup_is_found_by_name_without_its_class(acme: Path) -> None:
    registry = Registry(
        setups=[EntryPoint(name="acme", value="acme_setup.setup", group=SETUP_GROUP)]
    )

    found = registry.setup("acme")

    assert "acme_setup.body" not in sys.modules
    assert found.defined == ("required_extras", "check_setup")
    assert found.required_extras({}) == ["acme[x]"]
    assert [i["id"] for i in found.check_setup({})] == ["x"]
    # The functions the module lacks are the defaults, the schema a free-form block in
    # app-setup's description format.
    assert parse_description(found.config_schema()).schema.free_form
    assert found.check_config({}) == []
    assert found.options("anything", {}) == []
    assert found.probe({})["ok"] is True
    with pytest.raises(ValueError, match="not a preparable item"):
        found.prepare({}, "x")


def test_a_type_with_no_setup_gets_every_default() -> None:
    found = Registry().setup("nobody")
    assert found.defined == ()
    assert found.check_setup({}) == []
    assert found.required_extras({}) == []


def test_every_app_type_has_a_setup_that_answers_on_each_template() -> None:
    registry = Registry.installed()
    own = _own_types()
    assert {name for name in own if registry.setup(name).module is not None} == own
    for template in TEMPLATES:
        document, base_dir = _resolved(template)
        for part in parts(document, base_dir=base_dir, registry=registry):
            where = (template.name, part.component)
            assert isinstance(part.setup.config_schema(), dict), where
            assert isinstance(part.setup.required_extras(part.block), list), where
            assert part.setup.check_config(part.block) == [], where
            # Every item, of every setup, as app-setup's contract has it.
            for entry in part.setup.check_setup(part.block, base_dir=base_dir):
                assert _contract_item_problem(entry) is None, (*where, entry)
            assert isinstance(part.setup.options("anything", part.block), list)


# One example per voice and recognizer whose required fields have no default: what
# `check_contract` cannot build by itself.
_VOICES = [
    {"module": {"type": "phonon", "voice": "Miles"}},
    {"module": {"type": "elevenlabs", "voice_id": "voice"}},
    {"module": {"type": "gradium", "voice_id": "voice"}},
    {"module": {"type": "mistral", "voice_id": "voice"}},
    {"module": {"type": "cartesia", "voice_id": "voice"}},
    {"module": {"type": "openai-speech-compatible", "voice": "alloy"}},
    {"module": {"type": "audiofile", "default_file": "hello.wav"}},
]
_RECOGNIZERS = [
    {"module": {"type": "deepgram-v2", "api_key_env": "DEEPGRAM_API_KEY"}},
    {"module": {"type": "openai-realtime-compatible", "api_key_env": "OPENAI_API_KEY"}},
    {
        "module": {
            "type": "openai-transcriptions-compatible",
            "api_key_env": "OPENAI_API_KEY",
        },
        "vad": {"type": "silero"},
    },
    {
        "module": {"type": "mlx-audio", "model": "mlx-community/parakeet-tdt-0.6b-v3"},
        "vad": {"type": "silero"},
    },
]
_MORE_EXAMPLES: dict[str, list[dict[str, Any]]] = {
    "speech": _VOICES,
    "hearing": _RECOGNIZERS,
    "reachy": [{"backend": "sim", "tts": voice} for voice in _VOICES],
}


def test_every_app_setup_honours_app_setups_contract() -> None:
    """`check_contract`, as the libraries run it on theirs: the seven functions, the schema in
    app-setup's description format, every example accepted, every branch buildable."""
    registry = Registry.installed()
    examples: dict[str, list[dict[str, Any]]] = {}
    for template in TEMPLATES:
        document, base_dir = _resolved(template)
        for part in parts(document, base_dir=base_dir, registry=registry):
            if part.type != "wica" and part.block not in examples.setdefault(
                part.type, []
            ):
                examples[part.type].append(part.block)
    for name in sorted(_own_types()):
        module = registry.setup(name).module
        check_contract(
            cast("SetupContract", module),
            [*examples.get(name, [{}]), *_MORE_EXAMPLES.get(name, [])],
        )


@pytest.mark.parametrize(
    ("package", "libraries"),
    [
        ("embodiments.naoqi", ["naoqi_bridge"]),
        ("embodiments.reachy", ["reachy_mini_bridge", "reachy_mini"]),
        ("capabilities.speech", ["tts_engine"]),
        ("capabilities.hand_signs", ["cv2", "onnxruntime", "PIL"]),
        ("agents.realtime", ["websockets"]),
    ],
)
def test_a_package_and_its_setup_import_none_of_its_libraries(
    package: str, libraries: list[str]
) -> None:
    code = (
        f"import sys, wica_interaction.{package}.setup as s\n"
        f"print([m for m in {libraries!r} if m in sys.modules])\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"


# --- The app's types --------------------------------------------------------------------------------


def _setup(name: str) -> TypeSetup:
    return Registry.installed().setup(name)


def test_naoqis_problems_sit_under_bridge_and_the_extra_comes_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    naoqi = _setup("naoqi")
    problems = naoqi.check_config({"bridge": {"backend": "underwater"}})
    assert problems and problems[0]["path"].startswith("/bridge")

    # Without the extra: its item alone, and the bridge's setup never imported.
    from wica_interaction.embodiments.naoqi import setup as naoqi_setup

    def without_naoqi(extra: str, modules: Any) -> dict[str, Any]:
        status = "missing" if extra == "naoqi" else "ready"
        return item(f"extra:{extra}", f"the {extra} extra", status, "Blocked here.")

    monkeypatch.setattr(core_setup, "extra_item", without_naoqi)
    monkeypatch.setattr(naoqi_setup, "extra_item", without_naoqi)
    monkeypatch.setattr(
        core_setup, "library_setup", lambda module: pytest.fail(f"imported {module}")
    )
    items = naoqi.check_setup({"bridge": {"backend": "sim"}})
    assert [(i["title"], i["status"], i["required"]) for i in items] == [
        ("the naoqi extra", "missing", True)
    ]
    assert naoqi.check_config({"bridge": {"backend": "underwater"}}) == []


def test_hand_signs_models_are_preparable_and_not_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wica_interaction.capabilities.hand_signs import setup as hand_setup

    fetched: list[str] = []
    monkeypatch.setattr(
        hand_setup,
        "MODELS",
        tuple(
            hand_setup.Model(
                m.id, m.title, m.what, lambda: False, lambda i=m.id: fetched.append(i)
            )
            for m in hand_setup.MODELS
        ),
    )
    items = _setup("hand_signs").check_setup({})
    assert [(i["status"], i["required"]) for i in items] == [
        ("ready", True),
        ("missing", False),
        ("missing", False),
    ]
    _setup("hand_signs").prepare({}, "model:gesture-classifier")
    assert fetched == ["model:gesture-classifier"]


def test_hand_signs_prepare_fetches_what_the_detector_and_the_classifier_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vision_modules import gesture_classifier, hand

    monkeypatch.setenv("VISION_MODULES_CACHE", str(tmp_path))
    asked: list[tuple[Path, str, str | None]] = []

    def ensure_model(path: Path, url: str, sha256: str | None = None) -> Path:
        asked.append((path, url, sha256))
        path.write_bytes(b"a model")
        return path

    monkeypatch.setattr(hand, "ensure_model", ensure_model)
    monkeypatch.setattr(gesture_classifier, "ensure_model", ensure_model)
    monkeypatch.setattr(hand, "open_session", lambda *_: None)
    monkeypatch.setattr(gesture_classifier, "open_session", lambda *_: None)
    setup = _setup("hand_signs")

    models = [i for i in setup.check_setup({}) if i["preparable"]]
    assert [i["status"] for i in models] == ["missing", "missing"]
    for model in models:
        setup.prepare({}, model["id"])
    prepared = list(asked)
    assert [i["status"] for i in setup.check_setup({})] == ["ready"] * 3

    asked.clear()
    hand.OnnxHandDetector()
    gesture_classifier.HaGRIDResNetClassifier()
    assert prepared == asked and len(asked) == 3


def test_realtimes_variables_are_required_only_when_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ACME_TOKEN", raising=False)
    realtime = _setup("realtime")
    assert [
        i["title"] for i in realtime.check_setup({"server": {"url": "ws://x"}})
    ] == ["the realtime extra"]
    items = realtime.check_setup(
        {
            "server": {"hosted": "x", "token_env": "ACME_TOKEN"},
            "interrupt_judge": {"api_key_env": "ACME_TOKEN"},
        }
    )
    assert [(i["title"], i["status"]) for i in items[1:]] == [("ACME_TOKEN", "missing")]


def test_the_computer_needs_nothing_to_start_and_its_parser_is_check_config() -> None:
    computer = _setup("computer")
    on = {"audio_processing": {"echo_cancellation": {"enabled": True}}}
    # Echo cancellation without its extra degrades at run time: no item, no extra.
    assert computer.check_setup(on) == []
    assert computer.required_extras(on) == []
    (problem,) = computer.check_config({"camra": {}})
    assert "'camra'" in problem["message"] and problem["path"] == ""


def test_the_schemas_defaults_are_the_parsers() -> None:
    """A schema written next to its parser: its defaults read the same as the parser's."""
    import dataclasses

    from wica_interaction.agents.realtime.config import RealtimeSettings
    from wica_interaction.capabilities.hand_signs.capability import HandSignsConfig

    for name, settings in (
        ("hand_signs", HandSignsConfig),
        ("realtime", RealtimeSettings),
    ):
        defaults = {
            f.name: (
                f.default_factory()
                if f.default_factory is not dataclasses.MISSING
                else f.default
            )
            for f in dataclasses.fields(settings)
            if f.default is not dataclasses.MISSING
            or f.default_factory is not dataclasses.MISSING
        }
        schema = _setup(name).config_schema()["schema"]["properties"]
        for key, node in schema.items():
            if "default" not in node or key not in defaults:
                continue
            value = defaults[key]
            value = list(value) if isinstance(value, tuple) else value
            assert node["default"] == value, (name, key)


class _Stub:
    """A registry whose setups are given by type name."""

    def __init__(self, setups: dict[str, Any]) -> None:
        self._setups = setups

    def setup(self, name: str) -> TypeSetup:
        return TypeSetup(self._setups.get(name), name)


def _registry(setups: dict[str, Any]) -> Registry:
    return cast("Registry", _Stub(setups))


def _items(*entries: dict[str, Any]) -> Any:
    return SimpleNamespace(check_setup=lambda config, base_dir=None: list(entries))


def _computer_document(tmp_path: Path, persona: bool = True) -> dict[str, Any]:
    import json

    template = json.loads((REPO / "examples/configs/computer.json").read_text())
    if persona:
        (tmp_path / "persona.md").write_text("You are a test.")
        template["persona_file"] = "persona.md"
    else:
        template["persona_file"] = "absent.md"
    return template


def test_a_required_missing_item_blocks_its_part_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WICA_HF_TOKEN", "set")  # the agent is not what this test blocks
    registry = _registry(
        {
            "hearing": _items(item("env:K", "K", "missing", "Not set.")),
            "hand_signs": _items(
                item(
                    "model:m",
                    "Model",
                    "missing",
                    "Not downloaded.",
                    preparable=True,
                    required=False,
                )
            ),
            "speech": _items(
                item("images", "Images", "missing", "Not built.", preparable=True)
            ),
        }
    )
    machine = check_machine(
        _computer_document(tmp_path),
        base_dir=str(tmp_path),
        registry=registry,
        source="my.json",
    )

    assert set(machine.blocked) == {"hearing", "speech"}
    assert machine.blocked["hearing"] == "K: Not set."
    # The hint names the file to prepare.
    assert prepare_hint("my.json") in machine.blocked["speech"]
    assert "--config my.json" in machine.blocked["speech"]
    hand_signs = machine.of("hand_signs")
    assert hand_signs is not None and hand_signs.blocker is None
    assert hand_signs.warnings == ("Model: Not downloaded.",)


def test_a_setup_that_raises_blocks_its_part_and_a_missing_persona_blocks_the_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WICA_HF_TOKEN", "set")

    def broken(config: Any, base_dir: Any = None) -> Any:
        raise RuntimeError("cannot look")

    registry = _registry({"hearing": SimpleNamespace(check_setup=broken)})
    machine = check_machine(
        _computer_document(tmp_path, persona=False),
        base_dir=str(tmp_path),
        registry=registry,
    )

    assert "its setup (hearing) failed: cannot look" in machine.blocked["hearing"]
    assert machine.blocked["agent"].startswith("the persona file: Cannot be read")
    assert "computer" not in machine.blocked


def test_a_problem_from_check_config_is_a_blocker() -> None:
    check = ComponentCheck("x", "x", ({"path": "/bridge/backend", "message": "bad"},))
    assert check.blocker == "/bridge/backend: bad"


# --- Checked before the classes load (specs/setup.md, "The check at launch") ------------------------


@pytest.fixture
def broken_types(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    """A body type and a capability type whose classes raise on import, as without their extra,
    each with a setup saying the extra is missing; the computer as installed."""
    package = tmp_path / "pkgs" / "acme_broken"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    for name in ("body", "cap"):
        (package / f"{name}.py").write_text("raise ImportError('needs its extra')\n")
    (package / "setups.py").write_text(
        "def check_setup(config, *, base_dir=None):\n"
        "    return [{'id': 'extra:acme[x]', 'title': 'the acme extra', 'status': 'missing',\n"
        "             'detail': 'install acme[x]', 'preparable': False, 'required': True}]\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
    monkeypatch.setenv(
        "K", "set"
    )  # the agent's key: the agent is not what these tests block
    return Registry(
        embodiments=[
            EntryPoint("acme_body", "acme_broken.body:Body", EMBODIMENTS_GROUP),
            EntryPoint(
                "computer",
                "wica_interaction.embodiments.computer:ComputerEmbodiment",
                EMBODIMENTS_GROUP,
            ),
        ],
        capabilities=[
            EntryPoint("acme_cap", "acme_broken.cap:Cap", CAPABILITIES_GROUP),
            EntryPoint(
                "hearing",
                "wica_interaction.capabilities.hearing:HearingCapability",
                CAPABILITIES_GROUP,
            ),
        ],
        agents=[
            EntryPoint("acme_agent", "acme_broken.cap:Agent", "wica_interaction.agents")
        ],
        setups=[
            EntryPoint("acme_body", "acme_broken.setups", SETUP_GROUP),
            EntryPoint("acme_cap", "acme_broken.setups", SETUP_GROUP),
        ],
    )


_AGENT = {"agent": {"provider": "anthropic", "model": "m", "api_key_env": "K"}}


def test_a_capability_whose_class_cannot_load_is_blocked_and_the_rest_loads(
    broken_types: Registry, tmp_path: Path
) -> None:
    document = {
        "wica": _AGENT,
        "embodiments": {"laptop": {"type": "computer"}},
        "capabilities": {
            "gadget": {"type": "acme_cap"},
            "hearing": {
                "type": "hearing",
                "config": {"module": {"type": "deepgram-v2"}},
            },
        },
        "activated": {
            "embodiment": {"name": "laptop", "devices": ["microphone"]},
            "capabilities": ["gadget", "hearing"],
        },
    }
    # Without the check, the class that cannot load still blocks its part only, its import
    # error the reason.
    unchecked = WicaInteractionConfig.from_dict(document, registry=broken_types)
    assert [d.name for d in unchecked.capabilities] == ["hearing"]
    assert "needs its extra" in unchecked.blocked["gadget"]

    machine = check_machine(document, base_dir=str(tmp_path), registry=broken_types)
    assert set(machine.blocked) == {"gadget"}
    config = WicaInteractionConfig.from_dict(
        document, registry=broken_types, blocked=machine.blocked
    )
    assert [d.name for d in config.capabilities] == ["hearing"]
    assert config.unavailable["gadget"].startswith("the acme extra")
    assert config.blocked == machine.blocked


def test_a_starting_body_whose_class_cannot_load_is_stood_in_for(
    broken_types: Registry, tmp_path: Path
) -> None:
    document = {
        "wica": _AGENT,
        "embodiments": {"robot": {"type": "acme_body"}},
        "capabilities": {
            "hearing": {
                "type": "hearing",
                "config": {"module": {"type": "deepgram-v2"}},
            }
        },
        "activated": {
            "embodiment": {"name": "robot", "devices": ["microphone"]},
            "capabilities": ["hearing"],
        },
    }
    machine = check_machine(document, base_dir=str(tmp_path), registry=broken_types)
    assert set(machine.blocked) == {"robot"}

    config = WicaInteractionConfig.from_dict(
        document, registry=broken_types, blocked=machine.blocked
    )
    # A computer with no device in its place, under its name: never entered, and what needs a
    # device of it no longer activated.
    assert config.body.name == "robot"
    assert config.body.slots == {}
    assert config.capabilities == ()
    assert "hearing" in config.unavailable

    report = config_report(document, registry=broken_types, blocked=machine.blocked)
    assert report.body is not None and "not started" in report.body
    assert report.problems == ()


def test_an_external_agent_whose_class_cannot_load_is_blocked_and_the_rest_loads(
    broken_types: Registry,
) -> None:
    document = {
        "agent": {"type": "acme_agent"},
        "embodiments": {"laptop": {"type": "computer"}},
        "activated": {"embodiment": {"name": "laptop"}},
    }
    config = WicaInteractionConfig.from_dict(document, registry=broken_types)
    assert config.agent is None
    assert "needs its extra" in config.blocked["agent"]
    assert config.body.name == "laptop"


def test_a_setup_that_cannot_load_blocks_its_part_and_the_check_goes_on(
    tmp_path: Path,
) -> None:
    registry = Registry(
        embodiments=[
            EntryPoint(
                "computer",
                "wica_interaction.embodiments.computer:ComputerEmbodiment",
                EMBODIMENTS_GROUP,
            )
        ],
        setups=[EntryPoint("computer", "no_such_setup_module", SETUP_GROUP)],
    )
    document = {"embodiments": {"laptop": {"type": "computer"}}}
    machine = check_machine(document, base_dir=str(tmp_path), registry=registry)
    assert "its setup (computer) could not be loaded" in machine.blocked["laptop"]
    failures = core_setup.prepare_machine(
        document, base_dir=str(tmp_path), registry=registry
    )
    assert failures == [f"laptop: not prepared: {machine.blocked['laptop']}"]


def test_a_missing_extra_is_the_reason_not_the_parser_that_needs_it(
    tmp_path: Path,
) -> None:
    def parser_needing_the_extra(config: Any) -> Any:
        raise ImportError("No module named 'onnxruntime'")

    setup = SimpleNamespace(
        check_setup=lambda config, base_dir=None: [
            item(
                "extra:wica-interaction[vision]",
                "the vision extra",
                "missing",
                "Install it.",
            )
        ],
        check_config=parser_needing_the_extra,
    )
    registry = _registry({"computer": setup})
    machine = check_machine(
        {"embodiments": {"laptop": {"type": "computer"}}},
        base_dir=str(tmp_path),
        registry=registry,
    )
    assert machine.blocked["laptop"] == "the vision extra: Install it."


@pytest.mark.parametrize(
    ("setup", "module"),
    [
        (
            "wica_interaction.capabilities.hand_signs.setup",
            "wica_interaction.capabilities.hand_signs.capability",
        ),
        (
            "wica_interaction.capabilities.self_setup.setup",
            "wica_interaction.capabilities.self_setup.capability",
        ),
    ],
)
def test_reading_a_block_never_imports_the_class(setup: str, module: str) -> None:
    code = (
        f"import sys, {setup} as s\n"
        "s.config_schema(); s.check_config({})\n"
        f"print({module!r} in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"


def test_a_blocked_starting_body_is_the_reason_of_what_needs_it() -> None:
    config = WicaInteractionConfig.from_json_file(
        str(REPO / "examples/configs/reachy.json"), blocked={"reachy": "Docker is down"}
    )
    assert config.unavailable["hand_signs"] == (
        "needs a device of reachy, which cannot start: Docker is down"
    )
