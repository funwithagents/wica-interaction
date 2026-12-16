"""The front-door example (`examples/front_door/embodiment.py`) with a real model (specs/e2e.md,
"The front-door example"): the door's own embodiment, its bell pressed and the person's lines typed,
so it needs the model's key and no device. `tests/examples/` proves the wiring on a scripted agent;
this proves that the example's instructions are enough for a model to keep the door."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support import failed_checks, require_env, settled, wait_until
from wica import WicaConfig
from wica.testing import TestRun

from wica_interaction.capabilities.page.capability import PageCapability
from wica_interaction.session import Session

FOLDER = Path(__file__).parent.parent / "examples" / "front_door"

# The tier's model (specs/e2e.md, "The providers").
AGENT = {
    "provider": "anthropic",
    "model": "claude-haiku-5-5",
    "api_key_env": "WICA_ANTHROPIC_API_KEY",
}

STATE_KNOWN_WITHIN_S = 5.0
ANSWERED_WITHIN_S = 30.0


def _example() -> Any:
    """`embodiment.py`, loaded as it is when run: its folder first on the path."""
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location(
            "front_door_embodiment_example", FOLDER / "embodiment.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))
        sys.modules.pop("front_door", None)


@dataclass
class Door:
    """The example running: its session, what observes it, and what a person at home can do."""

    session: Session
    run: TestRun
    bell: Any
    page: PageCapability
    shown: list[str]
    issued: list[str]

    def state(self) -> Any:
        assert self.session.wica is not None
        return self.session.wica.world.get("door_state")

    def settle(self) -> None:
        assert wait_until(lambda: settled(self.run), ANSWERED_WITHIN_S), (
            "the agent did not come to rest"
        )


@pytest.fixture
def door(monkeypatch: pytest.MonkeyPatch) -> Iterator[Door]:
    """The session `embodiment.py`'s `main` assembles, on the tier's model."""
    require_env(AGENT["api_key_env"])
    example = _example()
    body = example.DoorEmbodiment()
    shown: list[str] = []
    monkeypatch.setattr(
        body.device("screen", example.ScreenDevice), "show", shown.append
    )
    session = Session()
    try:
        assert session.enter(body)
        assert session.init_agent(
            WicaConfig.from_dict({"agent": AGENT}), persona=example.PERSONA
        )
        for capability in body.capabilities():
            assert session.add(capability)
        bell = body.device("bell", example.ButtonDevice)
        assert session.add(example.FrontDoorCapability(wait_for_ring=bell.wait))
        page = PageCapability(has_output=True)
        assert session.add(page)
        assert session.missing == []
        assert session.wica is not None
        run = TestRun(session.wica, scenario="front door")
        issued: list[str] = []
        session.wica.on_agent_command_started.subscribe(
            lambda event: issued.append(event.name)
        )
        session.start()
        yield Door(session, run, bell, page, shown, issued)
        bell.press()  # releases the capability's watching thread
    finally:
        session.close()


def test_a_model_keeps_the_door(door: Door) -> None:
    """A ring, a yes, then a request to close: the model tells the person and asks, opens only on
    the yes, and closes when asked. The door's state is asserted, never the model's words."""
    assert wait_until(lambda: door.state() == "closed", STATE_KNOWN_WITHIN_S)

    door.bell.press()  # someone rings: nobody asked the agent anything

    assert wait_until(lambda: bool(door.shown), ANSWERED_WITHIN_S), (
        "the agent said nothing of the ring"
    )
    door.settle()
    assert door.state() == "closed", f"opened before a yes: {door.issued}"

    door.page.submit("Yes, please open the door.")

    assert wait_until(lambda: door.state() == "open", ANSWERED_WITHIN_S), (
        f"not opened on a yes: {door.issued}, screen {door.shown}"
    )
    door.settle()

    door.page.submit("They are in. Close the door now, please.")

    assert wait_until(lambda: door.state() == "closed", ANSWERED_WITHIN_S), (
        f"not closed when asked: {door.issued}, screen {door.shown}"
    )
    door.settle()
    assert door.issued.count("open_door") == 1, door.issued
    assert door.issued.count("close_door") == 1, door.issued
    failed = failed_checks(door.run, ("no_failed_reactions", "no_colliding_cancel"))
    assert not failed, [finding.detail for finding in failed]
