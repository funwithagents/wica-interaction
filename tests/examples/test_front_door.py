"""The front-door example (`examples/front_door/`) run as a user would run it: its capability added
to a session, then its own embodiment with the capability over its bell; the bell rung, the agent
scripted (WICA's `fake` provider)."""

from __future__ import annotations

import importlib.util
import queue
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from wica import Wica

from tests.fakes import FakeEmbodiment, agent_of, scripted_wica_config
from wica_interaction.capabilities.page.capability import PageCapability
from wica_interaction.session import Session

FOLDER = Path(__file__).parents[2] / "examples" / "front_door"


def _example(name: str = "capability") -> Any:
    """One file of the example, loaded as it is when run: its folder first on the path."""
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location(
            f"{name}_example", FOLDER / f"{name}.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))
        sys.modules.pop("capability", None)


def _wait_until(predicate: Any, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


@pytest.fixture
def bell() -> Iterator[queue.Queue[None]]:
    rings: queue.Queue[None] = queue.Queue()
    yield rings
    rings.put(None)  # releases the capability's watching thread


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


def _wica(session: Session) -> Wica:
    assert session.wica is not None
    return session.wica


def _door(
    session: Session, bell: queue.Queue[None], script: list[dict]
) -> tuple[Any, list[str]]:
    """*session* running with the example's capability and the page; the Commands issued."""
    assert session.enter(FakeEmbodiment())
    assert session.init_agent(
        scripted_wica_config(script), persona="You keep the house."
    )
    assert session.add(_example().FrontDoorCapability(wait_for_ring=bell.get))
    page = PageCapability(has_output=False)
    assert session.add(page)
    issued: list[str] = []
    _wica(session).on_agent_command_started.subscribe(
        lambda event: issued.append(event.name)
    )
    session.start()
    return page, issued


def test_the_agent_knows_the_door_is_closed_before_anything_happens(
    session: Session, bell: queue.Queue[None]
) -> None:
    _door(session, bell, [])
    world = _wica(session).world

    assert _wait_until(lambda: world.get("door_state") == "closed")
    assert "The front door" in agent_of(_wica(session)).system_prompt


def test_a_ring_wakes_the_agent_and_a_yes_opens_the_door(
    session: Session, bell: queue.Queue[None]
) -> None:
    page, issued = _door(
        session,
        bell,
        [
            {"text": "<say>Someone is at the door. Shall I open?</say>"},
            {"tool_calls": [{"name": "open_door", "args": {}}]},
            {"text": "<say>It is open.</say>"},
            {"tool_calls": [{"name": "close_door", "args": {}}]},
            {"text": "<say>It is closed.</say>"},
        ],
    )
    world = _wica(session).world
    assert _wait_until(lambda: world.get("door_state") == "closed")

    bell.put(None)  # someone rings: nobody asked the agent anything

    assert _wait_until(lambda: issued == ["say"])
    assert world.get("door_event") == "Someone is ringing the doorbell."
    assert world.get("door_state") == "closed"

    page.submit("yes, open")

    assert _wait_until(lambda: world.get("door_state") == "open")
    assert _wait_until(lambda: issued == ["say", "open_door", "say"])

    page.submit("close it")

    assert _wait_until(lambda: world.get("door_state") == "closed")
    assert _wait_until(
        lambda: issued == ["say", "open_door", "say", "close_door", "say"]
    )


def test_the_door_embodiment_brings_the_capability_over_its_own_bell(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    """The example's own body: it brings the front-door capability itself, its bell device wakes
    the agent, and the replies are printed as the example prints them."""
    example = _example("embodiment")
    body = example.DoorEmbodiment()
    assert session.enter(body)
    assert session.init_agent(
        scripted_wica_config(
            [
                {"text": "<say>Someone is at the door.</say>"},
                {"tool_calls": [{"name": "open_door", "args": {}}]},
                {"text": "<say>It is open.</say>"},
            ]
        ),
        persona=(FOLDER / "persona.md").read_text(),
    )
    assert [capability.name for capability in body.capabilities()] == ["front_door"]
    for capability in body.capabilities():
        assert session.add(capability)
    page = PageCapability(has_output=False)
    assert session.add(page)
    _wica(session).on_agent_command.subscribe(example.show)
    session.start()
    world = _wica(session).world
    assert _wait_until(lambda: world.get("door_state") == "closed")

    body.device("bell", example.BellDevice).press()

    assert _wait_until(
        lambda: "agent: Someone is at the door." in capsys.readouterr().out
    )

    page.submit("yes, open")

    assert _wait_until(lambda: world.get("door_state") == "open")
    assert _wait_until(lambda: "agent: It is open." in capsys.readouterr().out)
    assert session.missing == []
    body.device("bell", example.BellDevice).press()  # releases the watching thread


def test_the_example_s_own_config_is_one_the_app_accepts() -> None:
    """`config.json`: the computer with its microphone and speakers, hearing and a voice, and the
    example's persona, found next to it."""
    from wica_interaction.config import WicaInteractionConfig

    config = WicaInteractionConfig.from_json_file(str(FOLDER / "config.json"))

    assert config.persona_file == str(FOLDER / "persona.md")
    assert sorted(config.embodiment().devices) == ["microphone", "speaker"]
    assert [definition.name for definition in config.capabilities] == [
        "speech",
        "hearing",
    ]
