"""Functional tests for activation at runtime (specs/activation.md, "Testing"): a session built in
code over a `FakeEmbodiment` and WICA's scripted `fake` provider; capabilities held ready, turned
on and off while the agent runs, and refused with a sentence."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from wica import Content, TextPart

from tests.fakes import (
    FakeEmbodiment,
    FakeExternalAgent,
    ScriptedInput,
    agent_of,
    allow_late_commands,
    app_config,
    fake_agent,
    scripted_wica_config,
)
from wica_interaction.capabilities.page.capability import (
    TEXT_ONLY_SECTION,
    PageCapability,
)
from wica_interaction.capability import Capability, InputEntry
from wica_interaction.session import Change, Session


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _text(value: Any, previous: Any) -> Content:
    return [] if value is None else [TextPart(f"Shown: {value}")]


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


class Recorder:
    """A running agent's prompts, one per reaction, and the Commands it ran."""

    def __init__(self, session: Session) -> None:
        wica = session.wica
        assert wica is not None
        self.prompts: list[str] = []
        wica.on_agent_reaction_ended.subscribe(
            lambda _reaction: self.prompts.append(agent_of(wica).system_prompt)
        )


def _running(
    session: Session, script: list[dict], body: FakeEmbodiment | None = None
) -> tuple[FakeEmbodiment, PageCapability]:
    """*session* with a body, an agent over *script* and the page, the body's own capabilities
    activated; not started."""
    body = body if body is not None else FakeEmbodiment()
    assert session.enter(body)
    assert session.init_agent(scripted_wica_config(script), persona="You are a test.")
    assert session.wica is not None
    allow_late_commands(session.wica)
    for capability in body.capabilities():
        assert session.add(capability, section=f"fake.{capability.name}")
    page = PageCapability()
    assert session.add(page)
    return body, page


def _pinger(log: list[str]) -> Capability:
    async def ping() -> str:
        """Ping."""
        log.append("ping")
        return "pong"

    return Capability(
        "pinger",
        "Answer pings",
        commands=(ping,),
        instructions="## Pinging\n\nYou ping.",
    )


def test_a_ready_capability_registers_nothing(session: Session) -> None:
    _running(session, [])
    seen = ScriptedInput(entries=(InputEntry("seen", str, serialize_fn=_text),))
    capability = Capability(
        "eyes",
        "See",
        entries=seen.entries,
        producer=seen,
        commands=_pinger([]).commands,
        instructions="## Eyes\n\nYou see.",
    )
    assert session.add(capability, activated=False)
    session.start()
    wica = session.wica
    assert wica is not None
    assert "ping" not in agent_of(wica).commands
    assert "eyes" not in wica.prompt_sections
    assert not wica.world.is_registered("seen")
    assert seen.started == 0
    (held,) = [h for h in session.held if h.name == "eyes"]
    assert not held.activated
    assert session.find(Capability) is not None


def test_activated_while_running_then_deactivated(session: Session) -> None:
    """Turned on, its Command is called at the next step, its section is in the prompt and its
    producer delivers; turned off, all three are gone and history keeps what it observed."""
    ran: list[str] = []
    script = [
        {"text": "<noop/>"},
        {"tool_calls": [{"name": "ping", "args": {}}]},
        {"text": "<noop/>"},
        {"text": "<noop/>"},
        {"text": "<noop/>"},
    ]
    _, page = _running(session, script)
    seen = ScriptedInput()
    pinger = _pinger(ran)
    capability = Capability(
        "pinger",
        "Answer pings, see things",
        entries=seen.entries,
        producer=seen,
        commands=pinger.commands,
        instructions=pinger.instructions,
    )
    assert session.add(capability, activated=False)
    recorder = Recorder(session)
    session.start()
    page.submit("first")
    assert _wait_until(lambda: len(recorder.prompts) == 1)
    assert "You ping." not in recorder.prompts[0]

    outcome = session.activate("pinger")
    assert outcome.done, outcome.message
    assert seen.started == 1 and seen.deliver is not None
    seen.deliver("seen", "a cat")  # wakes a step, which pings
    assert _wait_until(lambda: ran == ["ping"])
    assert _wait_until(lambda: len(recorder.prompts) >= 2)
    assert "You ping." in recorder.prompts[1]

    outcome = session.deactivate("pinger")
    assert outcome.done, outcome.message
    wica = session.wica
    assert wica is not None
    assert "ping" not in agent_of(wica).commands
    assert "pinger" not in wica.prompt_sections
    assert not wica.world.is_registered("seen")
    assert seen.stopped == 1
    count = len(recorder.prompts)
    page.submit("after")
    assert _wait_until(lambda: len(recorder.prompts) > count)
    assert "You ping." not in recorder.prompts[-1]


def test_turned_on_and_off_again_its_producer_restarts(session: Session) -> None:
    _running(session, [])
    seen = ScriptedInput()
    assert session.add(
        Capability("eyes", "See", entries=seen.entries, producer=seen), activated=False
    )
    session.start()
    for _ in range(2):
        assert session.activate("eyes").done
        assert session.deactivate("eyes").done
    assert (seen.started, seen.stopped) == (2, 2)


def test_a_running_command_of_a_deactivated_capability_is_cancelled(
    session: Session,
) -> None:
    cancelled = threading.Event()
    started = threading.Event()

    async def wait_long() -> str:
        """Wait a long time."""
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "done"

    _, page = _running(
        session,
        [{"tool_calls": [{"name": "wait_long", "args": {}}]}, {"text": "<noop/>"}],
    )
    assert session.add(Capability("slow", "Wait", commands=(wait_long,)))
    session.start()
    page.submit("go")
    assert started.wait(3)
    assert session.deactivate("slow").done
    assert cancelled.wait(3)


class _Busy(Capability):
    """A capability that refuses to be turned off while busy."""

    busy = True

    def refuses_deactivation(self) -> str | None:
        return "it is busy; wait for it" if self.busy else None


@pytest.mark.parametrize(
    ("ask", "expected"),
    [
        (lambda s: s.activate("nothing"), "there is no capability named nothing"),
        (lambda s: s.activate("gone"), "gone is not available: no key set"),
        (
            lambda s: s.activate("follower"),
            "follower needs leader; turn leader on first",
        ),
        (
            lambda s: s.activate("second_voice"),
            "fake.speech is on and is a speech too; turn it off first",
        ),
        (lambda s: s.deactivate("page"), "page cannot be turned off"),
        (lambda s: s.deactivate("busy"), "it is busy; wait for it"),
    ],
)
def test_each_refusal_says_why(session: Session, ask: Any, expected: str) -> None:
    _running(session, [])
    session.unavailable["gone"] = "no key set"

    async def say(text: Any) -> str:
        """Speak."""
        return "OK"

    assert session.add(Capability("leader", "Lead"), activated=False)
    assert session.add(
        Capability("follower", "Follow", requires=("leader",)), activated=False
    )
    assert session.add(
        Capability("speech", "Another voice", output=say),
        section="second_voice",
        activated=False,
    )
    assert session.add(_Busy("busy", "Busy"))
    before = [(h.name, h.activated) for h in session.held]

    outcome = ask(session)

    assert not outcome.done
    assert outcome.message == expected
    assert [(h.name, h.activated) for h in session.held] == before


def test_a_capability_another_requires_is_not_turned_off(session: Session) -> None:
    _running(session, [])
    assert session.add(Capability("leader", "Lead"))
    assert session.add(Capability("follower", "Follow", requires=("leader",)))
    outcome = session.deactivate("leader")
    assert not outcome.done
    assert outcome.message == "follower needs leader; turn follower off first"
    assert session.deactivate("follower").done
    assert session.deactivate("leader").done


def test_force_passes_the_capabilitys_own_refusal_only(session: Session) -> None:
    _running(session, [])
    assert session.add(_Busy("busy", "Busy"))
    assert session.deactivate("busy", force=True).done
    assert not session.deactivate("page", force=True).done


def test_an_activation_the_world_refuses_leaves_it_ready(session: Session) -> None:
    _running(session, [])
    entries = (InputEntry("seen", str, serialize_fn=_text),)
    assert session.add(Capability("first", "1", entries=entries))
    assert session.add(
        Capability(
            "clash",
            "2",
            entries=entries,
            commands=_pinger([]).commands,
            instructions="X",
        ),
        activated=False,
    )
    outcome = session.activate("clash")
    assert not outcome.done
    assert "seen" in outcome.message
    wica = session.wica
    assert wica is not None
    assert "ping" not in agent_of(wica).commands
    assert "clash" not in wica.prompt_sections
    assert [h.activated for h in session.held if h.name == "clash"] == [False]


def test_the_fallback_follows_the_voice(session: Session) -> None:
    """With the voice off, the page's text-only `say` is the output and its section is in the
    prompt; with the voice on again, neither."""
    body, _ = _running(session, [])
    wica = session.wica
    assert wica is not None
    assert session.output == body.say
    assert "page.fallback" not in wica.prompt_sections

    assert session.deactivate("fake.speech").done
    assert session.output is not None and session.output != body.say
    assert session.output_holder == "page"
    assert wica.prompt_sections["page.fallback"] == TEXT_ONLY_SECTION

    assert session.activate("fake.speech").done
    assert session.output == body.say
    assert "page.fallback" not in wica.prompt_sections


def test_without_a_voice_the_page_is_the_output_from_the_start(
    session: Session,
) -> None:
    _running(session, [], FakeEmbodiment(voice=False))
    wica = session.wica
    assert wica is not None
    assert session.output_holder == "page"
    assert "page.fallback" in wica.prompt_sections


def test_from_the_loops_own_thread_the_call_raises_and_the_coroutine_works(
    session: Session,
) -> None:
    _running(session, [])
    assert session.add(Capability("eyes", "See"), activated=False)

    async def on_the_loop() -> tuple[str, bool]:
        try:
            session.activate("eyes")
        except RuntimeError as exc:
            raised = str(exc)
        else:
            raised = ""
        return raised, (await session.aactivate("eyes")).done

    raised, done = asyncio.run_coroutine_threadsafe(
        on_the_loop(), session.loop
    ).result()
    assert "await session.aactivate" in raised
    assert done


def test_two_changes_asked_at_once_run_one_after_the_other(session: Session) -> None:
    _running(session, [])
    order: list[str] = []

    class Slow:
        async def start(self, deliver: Any) -> None:
            order.append("start")
            await asyncio.sleep(0.1)
            order.append("started")

        async def stop(self) -> None:
            order.append("stop")

    assert session.add(Capability("slow", "Slow", producer=Slow()), activated=False)
    session.start()

    async def both() -> None:
        await asyncio.gather(session.aactivate("slow"), session.adeactivate("slow"))

    asyncio.run_coroutine_threadsafe(both(), session.loop).result()
    assert order == ["start", "started", "stop"]


def test_on_change_is_told_who_asked_and_remove_forgets(session: Session) -> None:
    _running(session, [])
    changes: list[Change] = []
    unsubscribe = session.on_change(changes.append)
    assert session.add(Capability("eyes", "See"), activated=False)
    assert session.activate("eyes", by="person").done
    assert session.activate("eyes").done  # already on: no change
    assert session.deactivate("eyes", by="agent").done
    assert changes == [Change("eyes", True, "person"), Change("eyes", False, "agent")]
    unsubscribe()
    assert session.remove("page")  # pinned, but the app's own decision
    assert "page" not in [h.name for h in session.held]
    assert not session.remove("page")
    assert len(changes) == 2


def test_a_name_held_twice_is_refused(session: Session) -> None:
    _running(session, [])
    assert not session.add(Capability("page", "Another page"), activated=False)
    assert session.missing[-1] == "page: a capability named 'page' is already held"


@pytest.fixture
def external() -> Iterator[Any]:
    """Builds a session from a config naming the fake external agent with the settings given;
    closes it after the test."""
    built: list[Session] = []

    def build(**settings: Any) -> tuple[Session, FakeExternalAgent]:
        body = FakeEmbodiment(voice=False)
        config = app_config(
            scripted_wica_config([]), body=body, agent=fake_agent(**settings)
        )
        session = Session.from_config(config, embodiment=body)
        built.append(session)
        agent = session.external_agent
        assert isinstance(agent, FakeExternalAgent)
        return session, agent

    yield build
    for session in built:
        session.close()


def test_with_an_external_agent_its_commands_and_sections_follow(external: Any) -> None:
    session, agent = external()
    assert session.add(_pinger([]), activated=False)
    session.start()
    assert session.activate("pinger").done
    assert "ping" in agent.commands and "pinger" in agent.sections
    assert session.deactivate("pinger").done
    assert "ping" not in agent.commands and "pinger" not in agent.sections
    assert [h.pinned for h in session.held if h.name == "agent.heard"] == [True]


def test_a_call_the_external_agent_refuses_once_started_refuses_the_activation(
    external: Any,
) -> None:
    session, agent = external()
    agent.refuse_once_started.add("register_command")
    assert session.add(_pinger([]), activated=False)
    session.start()
    outcome = session.activate("pinger")
    assert not outcome.done
    assert (
        outcome.message
        == "pinger: the fake agent takes no register_command once started"
    )
    assert "pinger" not in agent.sections


def test_a_kind_the_external_agent_stands_for_is_refused(external: Any) -> None:
    session, _ = external(stands_for=("hearing",))
    assert session.add(Capability("hearing", "Hear"), activated=False)
    outcome = session.activate("hearing")
    assert not outcome.done
    assert outcome.message == (
        "the agent does the job of hearing itself; hearing cannot be turned on with it"
    )
