"""One rule, whichever step finds the problem (specs/setup.md, "Decided"): a problem turns off the
smallest named part that cannot work without the thing at fault, and the rest runs.

Each row is a file with one problem. It goes through ``wica-interaction check``, then the launch
(check, load, build, start), then a switch to the other body, on the robot's ``fake`` backend and
a scripted recognizer: no device, no key, no network.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.fakes import FakeExternalAgent
from wica_interaction.app.check import check
from wica_interaction.app.system import (
    AppSystem,
    _shutdown,
    _start,
    build_system,
    loaded_line,
    run_machine_check,
)
from wica_interaction.app.ui import (
    apply_ticks,
    banner,
    body_rows,
    capability_rows,
    changeable,
    heading,
    not_on,
    several_bodies,
    switchable,
    turned_on,
)
from wica_interaction.capabilities.hearing.asr_bridge import AsrBridge
from wica_interaction.capabilities.hearing.capability import HearingCapability
from wica_interaction.capabilities.self_setup.capability import (
    CAPABILITY_CHANGE,
    SelfSetupCapability,
)
from wica_interaction.capability import Capability
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment
from wica_interaction.registry import Registry

REPO = Path(__file__).resolve().parents[2]
# A key that is set, and one that is not.
KEY, UNSET = "WICA_TEST_KEY", "WICA_TEST_UNSET_KEY"

Change = Callable[[dict[str, Any]], None]


def _file() -> dict[str, Any]:
    """A robot with a recognizer, and a computer to switch to."""
    return {
        "persona_file": "character.md",
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "a-model",
                "api_key_env": KEY,
            }
        },
        "embodiments": {
            "robot": {"type": "reachy", "config": {"backend": "fake"}},
            "laptop": {"type": "computer"},
        },
        "capabilities": {
            "hearing": {"type": "hearing", "config": {"module": {"type": "fake"}}},
            "self_setup": {"type": "self_setup"},
        },
        "activated": {
            "embodiment": "robot",
            "embodiments": {
                "robot": {
                    "devices": ["microphone"],
                    "capabilities": ["robot_control"],
                },
                "laptop": {"devices": [], "capabilities": []},
            },
            "capabilities": ["hearing", "self_setup"],
        },
    }


def _set(*path: str, to: Any) -> Change:
    def change(file: dict[str, Any]) -> None:
        *parents, last = path
        place = file
        for key in parents:
            place = place.setdefault(key, {})
        place[last] = to

    return change


ROBOT = ("embodiments", "robot", "config")
HEARING = ("capabilities", "hearing", "config")


def _voice(tts: Any, *, on: bool = True) -> Change:
    def change(file: dict[str, Any]) -> None:
        file["embodiments"]["robot"]["config"]["tts"] = tts
        if on:
            file["activated"]["embodiments"]["robot"]["capabilities"].append("speech")

    return change


UNSET_VOICE = {"module": {"type": "elevenlabs", "voice_id": "v", "api_key_env": UNSET}}

# The problem, the part it turns off, and words its reason holds.
ROWS: dict[str, tuple[Change, str, str]] = {
    "a body's unknown field": (_set(*ROBOT, "typo", to=1), "robot", "typo"),
    "a body's wrong value": (_set(*ROBOT, "backend", to="nope"), "robot", "'nope'"),
    "a body's config that is no object": (
        _set(*ROBOT, to="x"),
        "robot",
        "'config' must be an object",
    ),
    "a voice's key unset": (_voice(UNSET_VOICE), "robot.speech", UNSET),
    "a voice's unknown provider": (
        _voice({"module": {"type": "nope"}}),
        "robot.speech",
        "Unknown TTS module type: 'nope'",
    ),
    "a voice with no module": (_voice({}), "robot.speech", "must be an object"),
    "a voice that is no object": (
        _voice("x"),
        "robot.speech",
        "'tts' must be an object",
    ),
    "a capability's unknown field": (_set(*HEARING, "typo", to=1), "hearing", "typo"),
    "a capability's unknown provider": (
        _set(*HEARING, "module", to={"type": "nope"}),
        "hearing",
        "Unknown ASR type 'nope'",
    ),
    "a capability's key unset": (
        _set(*HEARING, "module", to={"type": "deepgram-v2", "api_key_env": UNSET}),
        "hearing",
        UNSET,
    ),
    "a capability's config that is no object": (
        _set(*HEARING, to="x"),
        "hearing",
        "'config' must be an object",
    ),
    "the agent's unknown field": (_set("wica", "agent", "typo", to=1), "agent", "typo"),
    "the agent's key unset": (
        _set("wica", "agent", "api_key_env", to=UNSET),
        "agent",
        UNSET,
    ),
    "the agent's character missing": (
        _set("persona_file", to="nowhere.md"),
        "agent",
        "nowhere.md",
    ),
}
# The rows whose fault a start finds by itself when no check ran: a key rejected, a provider that
# fails to build. The same part is off.
FOUND_AT_START = (
    "a voice's key unset",
    "a voice's unknown provider",
    "a capability's unknown provider",
    "a capability's key unset",
    "the agent's key unset",
    "the agent's character missing",
)


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY, "not-a-key")
    monkeypatch.delenv(UNSET, raising=False)


@pytest.fixture
def launch(tmp_path: Path) -> Iterator[Callable[..., AppSystem]]:
    """Launch a file as the app does; with ``checked=False``, as if the check saw nothing."""
    systems: list[AppSystem] = []

    def run(file: dict[str, Any], *, checked: bool = True) -> AppSystem:
        path = _write(tmp_path, file)
        blocked = run_machine_check(path) if checked else {}
        config = WicaInteractionConfig.from_json_file(path, blocked=blocked)
        system = build_system(config, config.embodiment(), blocked=blocked)
        systems.append(system)
        _start(system)
        return system

    yield run
    for system in systems:
        _shutdown(system)


def _write(folder: Path, file: dict[str, Any]) -> str:
    (folder / "character.md").write_text("You are kind.")
    path = folder / "app.json"
    path.write_text(json.dumps(file))
    return str(path)


def _changed(change: Change) -> dict[str, Any]:
    file = copy.deepcopy(_file())
    change(file)
    return file


def _on(system: AppSystem) -> set[str]:
    assert system.session is not None
    return {h.name for h in system.session.held if h.activated}


def _off(system: AppSystem) -> dict[str, str]:
    """Every part that is off, with why."""
    session = system.session
    assert session is not None
    found = {**session.unavailable, **session.unavailable_bodies}
    if system.wica is None:
        found["agent"] = next(m for m in system.missing if m.startswith("Agent: "))
    return found


def _can_talk(system: AppSystem) -> None:
    """The page can always send text, and the agent, when there is one, can always reply."""
    assert "page" in _on(system)
    assert system.session is not None and system.session.output is not None


def test_the_file_the_rows_break_has_no_problem(
    tmp_path: Path, launch: Callable[..., AppSystem]
) -> None:
    text, code = check(_write(tmp_path, _file()))
    assert code == 0, text
    system = launch(_file())
    assert _on(system) == {"robot.robot_control", "hearing", "self_setup", "page"}
    assert not system.missing and banner(system) == ""


@pytest.mark.parametrize("row", ROWS)
def test_the_check_names_the_part_and_the_reason(row: str, tmp_path: Path) -> None:
    change, part, words = ROWS[row]
    text, code = check(_write(tmp_path, _changed(change)))
    assert code == 1
    problems = text.partition("\nProblems (")[2].splitlines()[1:]
    assert len(problems) == 1, problems  # once, not once per step that would trip on it
    assert problems[0].startswith(f"  machine.{part}: ") and words in problems[0]


@pytest.mark.parametrize("row", ROWS)
def test_the_launch_turns_off_that_part_only_and_a_switch_still_works(
    row: str, launch: Callable[..., AppSystem]
) -> None:
    change, part, words = ROWS[row]
    system = launch(_changed(change))
    session = system.session
    assert session is not None

    off = _off(system)
    assert words in off[part]
    assert sum(words in line for line in system.missing) == 1
    expected = {"robot.robot_control", "hearing", "self_setup", "page"} - {part}
    if part == "robot":
        # What needs the body waits for one, with the body's reason; nothing is lost.
        expected -= {"robot.robot_control", "hearing"}
        assert words in off["hearing"]
    assert _on(system) == expected
    assert (system.embodiment is None) == (part == "robot")
    assert (system.wica is None) == (part == "agent")
    _can_talk(system)

    # A body that cannot start is offered nowhere; the other one works.
    assert switchable(system) == ["laptop"]
    if part == "robot":
        refused = session.switch_embodiment("robot")
        assert not refused.done and words in refused.message
    assert session.switch_embodiment("laptop").done
    assert "self_setup" in _on(system)
    _can_talk(system)


@pytest.mark.parametrize("row", FOUND_AT_START)
def test_the_same_fault_found_at_start_turns_off_the_same_part(
    row: str, launch: Callable[..., AppSystem]
) -> None:
    change, part, _ = ROWS[row]
    checked, unchecked = (
        launch(_changed(change)),
        launch(_changed(change), checked=False),
    )
    assert part in _off(checked) and part in _off(unchecked)
    assert _on(checked) == _on(unchecked)
    assert len(checked.missing) == len(unchecked.missing) == 1
    _can_talk(unchecked)


def _groups(system: AppSystem) -> dict[str, list[str]]:
    """The banner as the page shows it: each group's title, and its lines."""
    found: dict[str, list[str]] = {}
    title = ""
    for line in banner(system).splitlines():
        text = line.removeprefix(">").strip()
        if text.startswith("- "):
            found[title].append(text[2:])
        elif text:
            title = text
            found[title] = []
    return found


NO_AGENT = "⛔ **There is no agent: nothing will answer**"
NOT_WORKING = "⚠️ **Capabilities turned on, but not working**"


def test_the_banner_groups_what_fails_by_kind_of_part_the_agent_first(
    launch: Callable[..., AppSystem],
) -> None:
    file = _changed(_set("wica", "agent", "api_key_env", to=UNSET))
    _set(*HEARING, "typo", to=1)(file)
    _voice(UNSET_VOICE)(file)
    # Not turned on, and wrong all the same: another body, and a capability.
    _set("embodiments", "laptop", "config", to={"typo": 1})(file)
    file["capabilities"]["other_ears"] = {"type": "hearing", "config": {"typo": 1}}
    system = launch(file)

    groups = _groups(system)
    assert list(groups) == [NO_AGENT, NOT_WORKING]
    assert len(groups[NO_AGENT]) == 1 and UNSET in groups[NO_AGENT][0]
    assert groups[NO_AGENT][0].endswith("*Fix it, then restart.*")
    named = {line.split("`")[1] for line in groups[NOT_WORKING]}
    assert named == {"hearing", "robot.speech"}

    title, lines = not_on(system)
    assert title == "Not turned on, with a problem (2)"
    first, second = lines.splitlines()
    assert first.startswith("- Body `laptop`: ")
    assert second.startswith("- Capability `other_ears`: ")


def test_a_problem_of_a_part_that_is_not_on_is_folded_with_no_banner(
    launch: Callable[..., AppSystem],
) -> None:
    system = launch(_changed(_voice(UNSET_VOICE, on=False)))
    assert banner(system) == ""
    title, lines = not_on(system)
    assert title.endswith("(1)") and "`robot.speech`" in lines and UNSET in lines
    assert not_on(launch(_file())) == ("", "")


def test_a_body_that_did_not_start_says_what_waits_and_is_folded_once_another_is_used(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unreachable(self: ReachyEmbodiment) -> None:
        raise RuntimeError("nobody answers")

    monkeypatch.setattr(ReachyEmbodiment, "connect", unreachable)
    system = launch(_file())
    session = system.session
    assert session is not None
    groups = _groups(system)
    assert list(groups) == ["⚠️ **The body, robot, could not start**"]
    why, waiting = groups["⚠️ **The body, robot, could not start**"]
    assert "nobody answers" in why and "try again under" in why
    assert waiting == "Waiting for a body: `robot_control`, `hearing`"

    assert session.switch_embodiment("laptop", by="person").done
    assert banner(system) == ""
    title, lines = not_on(system)
    assert title.endswith("(1)")
    assert "Body `robot`" in lines and "nobody answers" in lines


def test_what_the_body_in_use_lacks_is_under_the_body(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = ReachyEmbodiment.connect

    async def lacking(self: ReachyEmbodiment) -> None:
        await connect(self)
        self.missing.append("Robot: emotions unavailable: no network")

    monkeypatch.setattr(ReachyEmbodiment, "connect", lacking)
    system = launch(_file())
    title = "⚠️ **The body in use, robot, runs with something missing**"
    groups = _groups(system)
    assert list(groups) == [title]
    assert "emotions unavailable: no network" in groups[title][0]
    session = system.session
    assert session is not None and session.switch_embodiment("laptop").done
    assert banner(system) == "" and "emotions unavailable" in not_on(system)[1]


def test_a_recognizer_that_cannot_start_shows_as_off_and_can_be_turned_on_again(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    start = AsrBridge.start

    async def refused(self: AsrBridge) -> None:
        raise RuntimeError("no such model")

    monkeypatch.setattr(AsrBridge, "start", refused)
    system = launch(_file())
    session = system.session
    assert session is not None and session.wica is not None
    assert _on(system) == {"robot.robot_control", "self_setup", "page"}
    (line,) = _groups(system)[NOT_WORKING]
    assert line.startswith("`hearing`: no such model.") and "tick it again" in line
    assert "| off, could not start: no such model |" in capability_rows(system)
    assert "hearing" in [name for _, name in changeable(system)]
    # The agent reads it in its catalog, and is not woken for it.
    catalog = session.find(SelfSetupCapability)
    assert catalog is not None and "no such model" in catalog.catalog()
    assert session.wica.world.get(CAPABILITY_CHANGE) is None

    monkeypatch.setattr(AsrBridge, "start", start)
    apply_ticks(system, [*turned_on(system), "hearing"])
    assert "hearing" in _on(system) and banner(system) == ""


def test_an_agent_provider_nothing_knows_costs_the_agent_only(
    launch: Callable[..., AppSystem],
) -> None:
    system = launch(_changed(_set("wica", "agent", "provider", to="nope")))
    assert system.wica is None and system.embodiment is not None
    assert [m for m in system.missing if "nope" in m and "\n" not in m]


def test_a_voice_the_file_does_not_turn_on_is_no_banner_line(
    tmp_path: Path, launch: Callable[..., AppSystem]
) -> None:
    file = _changed(_voice(UNSET_VOICE, on=False))
    assert check(_write(tmp_path, file))[1] == 1  # not everything written here works
    system = launch(file)
    assert not system.missing
    assert UNSET in _off(system)["robot.speech"]
    assert "robot.robot_control" in _on(system)


def test_a_body_unreachable_at_launch_is_tried_again_from_the_page(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = ReachyEmbodiment.connect
    tries: list[int] = []

    async def unreachable_once(self: ReachyEmbodiment) -> None:
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("nobody answers")
        await connect(self)

    monkeypatch.setattr(ReachyEmbodiment, "connect", unreachable_once)
    file = _file()
    # The only body of the file: its section shows all the same.
    del file["embodiments"]["laptop"], file["activated"]["embodiments"]["laptop"]
    system = launch(file)
    session = system.session
    assert session is not None
    assert system.embodiment is None and several_bodies(system)
    assert switchable(system) == ["robot"]
    assert "nobody answers" in session.unavailable["hearing"]
    assert _on(system) == {"self_setup", "page"}
    assert "nobody answers" in banner(system) and "try again under" in banner(system)
    _can_talk(system)

    refused = session.switch_embodiment("robot", by="person")
    assert not refused.done and "nobody answers" in refused.message
    assert "nobody answers" in banner(system)
    _can_talk(system)

    assert session.switch_embodiment("robot", by="person").done
    # Everything the file turns on is back, and nothing says it failed.
    assert _on(system) == {"robot.robot_control", "hearing", "self_setup", "page"}
    assert banner(system) == "" and "hearing" not in session.unavailable
    _can_talk(system)


@pytest.mark.parametrize(
    "template", sorted(p.name for p in (REPO / "examples/configs").glob("*.json"))
)
def test_no_blocked_part_of_a_template_refuses_its_file(template: str) -> None:
    path = str(REPO / "examples/configs" / template)
    file = json.loads(Path(path).read_text())
    names = [*file.get("embodiments", {}), *file.get("capabilities", {}), "agent"]
    names += [
        f"{name}.speech"
        for name, body in file.get("embodiments", {}).items()
        if body["type"] == "reachy"
    ]
    for name in names:
        config = WicaInteractionConfig.from_json_file(path, blocked={name: "broken"})
        assert config.blocked[name] == "broken"
        if name in file.get("capabilities", {}):
            assert config.unavailable[name] == "broken"


def test_a_capability_whose_only_body_is_blocked_waits_with_the_reason() -> None:
    path = str(REPO / "examples/configs/computer-and-reachy.json")
    config = WicaInteractionConfig.from_json_file(path, blocked={"reachy": "broken"})
    assert config.unavailable_bodies == {"reachy": "broken"}
    assert "camera" in config.unavailable["hand_signs"]
    assert "reachy cannot start" in config.unavailable["hand_signs"]


# --- What the banner keeps saying --------------------------------------------------------------


def test_a_body_that_connects_and_fails_to_start_twice_stays_in_the_banner(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    start = ReachyEmbodiment.start
    faults = ["motor fault", "still a motor fault"]

    async def faulty(self: ReachyEmbodiment) -> None:
        if faults:
            raise RuntimeError(faults.pop(0))
        await start(self)

    monkeypatch.setattr(ReachyEmbodiment, "start", faulty)
    system = launch(_file())
    session = system.session
    assert session is not None
    could_not = "⚠️ **The body, robot, could not start**"
    assert _groups(system)[could_not][0].startswith("motor fault.")

    assert not session.switch_embodiment("robot").done
    said = _groups(system)[could_not]
    assert said[0].startswith("still a motor fault.")
    assert "`hearing`" in said[1] and "`robot_control`" in said[1]
    assert "could not start: still a motor fault" in body_rows(system)

    assert session.switch_embodiment("robot").done
    assert banner(system) == "" and not system.missing
    assert {"hearing", "robot.robot_control"} <= _on(system)


def test_a_body_made_ready_and_not_used_says_so_until_a_body_is_used(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = ReachyEmbodiment.connect
    faults = ["nobody answers"]

    async def once(self: ReachyEmbodiment) -> None:
        if faults:
            raise RuntimeError(faults.pop())
        await connect(self)

    monkeypatch.setattr(ReachyEmbodiment, "connect", once)
    system = launch(_file())
    session = system.session
    assert session is not None and session.prepare_embodiment("robot").done
    ready, waiting = _groups(system)["⚠️ **The body, robot, is not in use**"]
    assert "nobody answers" not in ready and "Use it under" in ready
    assert "`hearing`" in waiting and "`robot_control`" in waiting

    # Stopped again: the launch's reason is an old one.
    assert session.release_embodiment("robot").done
    stopped = _groups(system)["⚠️ **The body, robot, is not in use**"][0]
    assert "nobody answers" not in stopped and "Use it under" in stopped

    assert session.prepare_embodiment("robot").done
    assert session.switch_embodiment("laptop").done
    assert banner(system) == "" and not_on(system) == ("", "")


def test_a_reason_with_no_text_or_several_lines_stays_one_line(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    faults: list[Exception] = [
        TimeoutError(),
        RuntimeError("# cannot | connect\n\n# Hint\n- a <b>"),
    ]

    async def faulty(self: ReachyEmbodiment) -> None:
        raise faults.pop(0)

    monkeypatch.setattr(ReachyEmbodiment, "connect", faulty)
    system = launch(_file())
    session = system.session
    assert session is not None
    assert "> - TimeoutError. *Fix it" in banner(system)
    assert "could not start: TimeoutError |" in body_rows(system)

    assert not session.switch_embodiment("robot").done
    text = banner(system)
    assert all(line.startswith(">") for line in text.splitlines())
    assert "> - \\# cannot \\| connect # Hint - a &lt;b&gt;." in text
    assert len(body_rows(system).splitlines()) == 2 + 2  # the head, then a row per body


def test_a_body_made_ready_with_something_missing_has_one_title(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = ReachyEmbodiment.connect
    faults = ["nobody answers"]

    async def once(self: ReachyEmbodiment) -> None:
        if faults:
            raise RuntimeError(faults.pop())
        await connect(self)

    monkeypatch.setattr(ReachyEmbodiment, "connect", once)
    file = _file()
    file["embodiments"]["robot"]["persona_file"] = "absent.md"
    system = launch(file)
    session = system.session
    assert session is not None and session.prepare_embodiment("robot").done
    ((title, lines),) = _groups(system).items()
    assert title == "⚠️ **The body, robot, is not in use**"
    assert any("absent.md" in line for line in lines)
    assert any("it is ready now" in line for line in lines)


@pytest.mark.parametrize(
    ("reason", "shown"),
    [
        ("__init__() got *args", r"\_\_init\_\_() got \*args"),
        ("see [here](http://a.b) or `x|y`", r"see \[here\](http://a.b) or \`x\|y\`"),
        ("- set WICA_KEY <now>", r"\- set WICA_KEY &lt;now&gt;"),
    ],
)
def test_a_reason_reads_as_it_was_written(
    reason: str,
    shown: str,
    launch: Callable[..., AppSystem],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def faulty(self: ReachyEmbodiment) -> None:
        raise RuntimeError(reason)

    monkeypatch.setattr(ReachyEmbodiment, "connect", faulty)
    system = launch(_file())
    assert f"> - {shown}. *Fix it" in banner(system)
    assert f"could not start: {shown} |" in body_rows(system)


def test_what_a_caller_blocks_beside_the_config_is_blocked_too(tmp_path: Path) -> None:
    path = _write(tmp_path, _file())
    config = WicaInteractionConfig.from_json_file(path, blocked={"laptop": "broken"})
    system = build_system(
        config, config.embodiment(), blocked={"laptop": "x", "hearing": "no key"}
    )
    try:
        assert _off(system)["hearing"] == "no key"
        assert _off(system)["laptop"] == "broken"
        assert "hearing" not in _on(system)
    finally:
        _shutdown(system)


def test_a_body_blocked_with_its_voice_is_one_problem(
    launch: Callable[..., AppSystem],
) -> None:
    file = _changed(_voice(UNSET_VOICE, on=False))
    _set(*ROBOT, "typo", to=1)(file)
    system = launch(file)
    assert list(_groups(system)) == ["⚠️ **The body, robot, could not start**"]
    assert len(system.missing) == 1 and not_on(system) == ("", "")


def test_a_blocked_body_that_is_not_the_starting_one_is_folded_with_no_line(
    launch: Callable[..., AppSystem],
) -> None:
    system = launch(_changed(_set("embodiments", "laptop", "config", to={"typo": 1})))
    assert not system.missing and banner(system) == ""
    assert "Body `laptop`" in not_on(system)[1]
    assert "typo" in _off(system)["laptop"]


@pytest.mark.parametrize("built_again", [False, True])
def test_a_recognizer_that_fails_at_a_switch_is_off_and_not_paused(
    built_again: bool,
    launch: Callable[..., AppSystem],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if built_again:  # a class without `rebind`
        monkeypatch.setattr(HearingCapability, "rebind", Capability.rebind)
    file = _file()
    for place in (file["embodiments"], file["activated"]["embodiments"]):
        place["other"] = copy.deepcopy(place["robot"])
    system = launch(file)
    session = system.session
    assert session is not None and "hearing" in _on(system)

    start = AsrBridge.start

    async def refused(self: AsrBridge) -> None:
        raise RuntimeError("no microphone")

    monkeypatch.setattr(AsrBridge, "start", refused)
    outcome = session.switch_embodiment("other")
    assert outcome.done and "hearing could not start: no microphone" in outcome.message
    assert "tick it again" in _groups(system)[NOT_WORKING][0]
    assert "| off, could not start: no microphone |" in capability_rows(system)
    assert "hearing" not in turned_on(system)  # its box is there to tick

    monkeypatch.setattr(AsrBridge, "start", start)
    apply_ticks(system, [*turned_on(system), "hearing"])
    assert "hearing" in _on(system) and banner(system) == ""


# --- What a capability requires, with a part blocked -------------------------------------------


class _Wake(Capability):
    """A capability that needs one of type ``hearing``."""

    type_name = "wake"
    description = "Wake word"
    requires = ("hearing",)

    @classmethod
    def parse(cls, settings: Any, context: Any) -> None:
        return None

    @classmethod
    def from_definition(cls, name: str, settings: Any, context: Any) -> _Wake:
        return cls("wake", "Wake word")


def _wake_file() -> dict[str, Any]:
    file = _file()
    file["capabilities"]["wake"] = {"type": "wake"}
    file["activated"]["capabilities"].append("wake")
    return file


def _load(
    tmp_path: Path, file: dict[str, Any], blocked: dict[str, str]
) -> WicaInteractionConfig:
    registry = Registry.installed()
    registry.add_capability(_Wake)
    registry.add_agent(FakeExternalAgent)
    return WicaInteractionConfig.from_json_file(
        _write(tmp_path, file), registry=registry, blocked=blocked
    )


@pytest.mark.parametrize("bodies", [1, 2])
def test_a_blocked_definition_nobody_uses_leaves_what_the_working_one_provides(
    bodies: int, tmp_path: Path
) -> None:
    file = _wake_file()
    file["capabilities"]["other_ears"] = {"type": "hearing", "config": {"typo": 1}}
    if bodies == 1:
        del file["embodiments"]["laptop"], file["activated"]["embodiments"]["laptop"]
    config = _load(tmp_path, file, {"other_ears": "typo"})
    assert {"hearing", "wake"} <= {d.name for d in config.capabilities}
    # The one that is used, blocked, takes it along.
    config = _load(tmp_path, file, {"hearing": "typo", "other_ears": "typo"})
    assert "wake" not in {d.name for d in config.capabilities}


@pytest.mark.parametrize("blocked", ["agent", "robot"])
@pytest.mark.parametrize("bodies", [1, 2])
def test_a_blocked_agent_never_refuses_the_file_for_the_job_it_did(
    bodies: int, blocked: str, tmp_path: Path
) -> None:
    file = _wake_file()
    del file["wica"], file["capabilities"]["hearing"]
    file["agent"] = {"type": "fake_agent", "config": {"stands_for": ["hearing"]}}
    file["activated"]["capabilities"].remove("hearing")
    if bodies == 1:
        del file["embodiments"]["laptop"], file["activated"]["embodiments"]["laptop"]
    assert "wake" in {d.name for d in _load(tmp_path, file, {}).capabilities}

    config = _load(tmp_path, file, {blocked: "broken"})
    assert "wake" not in {d.name for d in config.capabilities}
    why = {**config.unavailable, **config.bodies["robot"].suspended}["wake"]
    assert "needs hearing" in why


def test_a_reason_does_not_blame_a_body_that_was_only_not_checked(
    tmp_path: Path,
) -> None:
    file = _file()
    file["activated"]["embodiments"]["robot"]["devices"] = []
    with pytest.raises(ValueError, match="no defined embodiment"):
        _load(tmp_path, file, {})
    why = _load(tmp_path, file, {"laptop": "typo"}).unavailable["hearing"]
    assert why.startswith("needs a microphone") and "was not checked for it" in why


def test_a_capability_built_with_another_body_has_no_problem_any_more(
    launch: Callable[..., AppSystem], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recognizer cannot be built with the robot, then is with the laptop: it is on, so the
    banner stops saying that it is not working."""
    build = HearingCapability.from_definition.__func__  # type: ignore[attr-defined]

    def on_the_laptop_only(
        cls: type[HearingCapability], name: str, settings: Any, context: Any
    ) -> Any:
        if isinstance(context.embodiment, ReachyEmbodiment):
            raise RuntimeError("no input device")  # noqa: TRY004 - a fault, not a wrong type
        return build(cls, name, settings, context)

    monkeypatch.setattr(
        HearingCapability, "from_definition", classmethod(on_the_laptop_only)
    )
    file = _file()
    file["activated"]["embodiments"]["laptop"]["devices"] = ["microphone"]
    system = launch(file)
    session = system.session
    assert session is not None and "hearing" not in _on(system)
    (line,) = _groups(system)[NOT_WORKING]
    assert line.startswith("`hearing`: no input device")

    assert session.switch_embodiment("laptop").done
    assert "hearing" in _on(system)
    assert banner(system) == "" and not system.missing


LATIN_1 = "Tu es une amie étonnante.".encode("latin-1")


@pytest.mark.parametrize("checked", [True, False])
def test_a_character_that_is_not_utf_8_costs_the_agent_only(
    checked: bool, tmp_path: Path, launch: Callable[..., AppSystem]
) -> None:
    # The byte that is no UTF-8 comes late: the whole file is read.
    (tmp_path / "latin.md").write_bytes(b"a" * 100_000 + LATIN_1)
    file = _changed(_set("persona_file", to="latin.md"))
    text, code = check(_write(tmp_path, file))
    assert code == 1 and "machine.agent: " in text and "UTF-8" in text

    system = launch(file, checked=checked)
    assert system.wica is None
    assert _on(system) == {"robot.robot_control", "hearing", "self_setup", "page"}
    ((line,),) = _groups(system).values()
    assert "UTF-8" in line and "latin.md" in line


def test_a_body_s_part_of_the_persona_that_is_not_utf_8_costs_that_part_only(
    tmp_path: Path, launch: Callable[..., AppSystem]
) -> None:
    (tmp_path / "part.md").write_bytes(LATIN_1)
    file = _changed(_set("embodiments", "robot", "persona_file", to="part.md"))
    text, code = check(_write(tmp_path, file))
    assert code == 0 and "UTF-8" in text

    system = launch(file)
    assert system.wica is not None
    assert _on(system) == {"robot.robot_control", "hearing", "self_setup", "page"}
    (line,) = system.missing
    assert "UTF-8" in line and "part.md" in line


def test_a_blocked_starting_body_keeps_its_own_name(
    launch: Callable[..., AppSystem], tmp_path: Path
) -> None:
    file = _changed(_set(*ROBOT, "typo", to=1))
    system = launch(file)
    assert heading(system) == "# Talk to a WICA agent embodied in a robot"
    path = str(tmp_path / "app.json")
    config = WicaInteractionConfig.from_json_file(path, blocked={"robot": "a typo"})
    assert loaded_line("app.json", config).startswith(
        "Loaded app.json: body robot (reachy), which cannot start, "
    )
    # The computer that stands in for it is named only once it is really the body.
    session = system.session
    assert session is not None and session.switch_embodiment("laptop").done
    assert heading(system) == "# Talk to a WICA agent embodied in a computer"
