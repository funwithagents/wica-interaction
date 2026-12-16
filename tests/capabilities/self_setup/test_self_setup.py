"""Functional tests for the `self_setup` capability (specs/activation.md, "``self_setup``"): a
session built in code over a `FakeEmbodiment` and WICA's scripted `fake` provider, the agent turning
its capabilities on and off, the catalog in its prompt, and what it is told of a change it did not
make."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from typing import Any

import pytest

from tests.fakes import (
    FakeEmbodiment,
    agent_of,
    allow_late_commands,
    scripted_wica_config,
)
from wica_interaction.capabilities.page.capability import PageCapability
from wica_interaction.capabilities.self_setup.capability import (
    CAPABILITY_CHANGE,
    SelfSetupCapability,
)
from wica_interaction.capability import Capability
from wica_interaction.session import Session


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class Built:
    def __init__(
        self, session: Session, setup: SelfSetupCapability, page: PageCapability
    ):
        self.session = session
        self.setup = setup
        self.page = page
        self.pings: list[str] = []
        self.prompts: list[str] = []
        wica = session.wica
        assert wica is not None
        wica.on_agent_reaction_ended.subscribe(
            lambda _reaction: self.prompts.append(agent_of(wica).system_prompt)
        )

    def call(self, command: int, name: str) -> str:
        fn = self.setup.commands[command]
        assert callable(fn)
        return asyncio.run_coroutine_threadsafe(fn(name), self.session.loop).result()

    def section(self) -> str:
        wica = self.session.wica
        assert wica is not None
        return wica.prompt_sections["self_setup"]


@pytest.fixture
def build() -> Iterator[Any]:
    sessions: list[Session] = []

    def make(script: list[dict], *, locked: tuple[str, ...] = ()) -> Built:
        session = Session()
        sessions.append(session)
        body = FakeEmbodiment()
        assert session.enter(body)
        assert session.init_agent(scripted_wica_config(script), persona="A test.")
        assert session.wica is not None
        allow_late_commands(session.wica)
        setup = SelfSetupCapability(session, locked=locked)
        assert session.add(setup)
        for capability in body.capabilities():
            assert session.add(capability, section=f"fake.{capability.name}")
        built = Built(session, setup, PageCapability())

        async def ping() -> str:
            """Ping."""
            built.pings.append("ping")
            return "pong"

        assert session.add(
            Capability("pinger", "Answer pings", commands=(ping,)), activated=False
        )
        assert session.add(Capability("eyes", "See things"), activated=False)
        session.unavailable["ears"] = "no key set"
        assert session.add(built.page)
        session.start()
        return built

    yield make
    for session in sessions:
        session.close()


def test_the_catalog_lists_what_is_on_and_what_is_ready(build: Any) -> None:
    built = build([], locked=("eyes",))
    section = built.section()
    assert section.startswith("## What you can turn on and off")
    on, off = section.split("On, and you can turn them off:\n")[1].split(
        "\n\nOff, ready to turn on:\n"
    )
    assert on.splitlines() == ["- fake.speech: Speak", "- fake.actions: Act"]
    assert off.splitlines() == ["- pinger: Answer pings"]
    # Pinned (the page, itself), locked (eyes) and unavailable (ears) are not listed.
    for absent in ("- page", "- self_setup", "- eyes", "- ears"):
        assert absent not in section


def test_the_catalog_is_rewritten_after_a_change(build: Any) -> None:
    built = build([{"text": "<noop/>"}, {"text": "<noop/>"}])
    built.page.submit("first")
    assert _wait_until(lambda: len(built.prompts) == 1)
    assert (
        "- pinger: Answer pings" in built.prompts[0].split("Off, ready to turn on:")[1]
    )

    assert built.session.activate("pinger").done
    assert "- pinger" in built.section().split("Off, ready")[0]
    built.page.submit("second")
    assert _wait_until(lambda: len(built.prompts) == 2)
    assert (
        "- pinger"
        in built.prompts[1]
        .split("On, and you can turn them off:")[1]
        .split("Off, ready")[0]
    )


def test_the_agent_turns_one_on_and_then_uses_it(build: Any) -> None:
    built = build(
        [
            {
                "tool_calls": [
                    {"name": "activate_capability", "args": {"name": "pinger"}}
                ]
            },
            {"tool_calls": [{"name": "ping", "args": {}}]},
            {"text": "<noop/>"},
        ]
    )
    built.page.submit("can you ping?")
    assert _wait_until(lambda: built.pings == ["ping"])
    assert [h.activated for h in built.session.held if h.name == "pinger"] == [True]


def test_the_commands_answer_with_a_sentence(build: Any) -> None:
    built = build([], locked=("eyes",))
    assert built.call(0, "pinger") == "pinger is on: Answer pings."
    assert built.call(0, "pinger") == "pinger is already on"
    assert built.call(1, "pinger") == "pinger is off"
    assert built.call(0, "eyes") == (
        "eyes is not yours to turn on or off; the person does it on the page"
    )
    assert built.call(1, "self_setup").startswith("self_setup is not yours")
    assert built.call(0, "ears") == "ears is not available: no key set"
    assert built.call(0, "nothing") == "there is no capability named nothing"
    assert built.call(1, "page") == "page cannot be turned off"


def test_a_change_the_agent_did_not_make_wakes_it(build: Any) -> None:
    built = build([{"text": "<noop/>"}, {"text": "<noop/>"}])
    wica = built.session.wica
    assert wica is not None
    seen: list[Any] = []

    async def listen(entry: Any) -> None:
        seen.append(entry.current.value)

    wica.world.add_listener(CAPABILITY_CHANGE, listen)
    assert built.session.activate("eyes", by="person").done
    assert _wait_until(lambda: "The person turned eyes on." in seen)
    assert _wait_until(lambda: len(built.prompts) == 1)  # it woke the agent

    # One the agent made itself is not told back.
    seen.clear()
    assert built.call(1, "eyes") == "eyes is off"
    time.sleep(0.2)
    assert [v for v in seen if v is not None] == []


def test_a_locked_name_that_is_not_here_is_a_banner_line(build: Any) -> None:
    built = build([], locked=("nowhere",))
    assert (
        "self_setup: 'locked' names 'nowhere', which is not a capability here"
        in built.session.missing
    )
