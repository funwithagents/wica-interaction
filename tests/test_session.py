"""Functional tests for the session (`session.py`), driven from code as another app would: no config,
no Gradio. The agent runs against WICA's scripted `fake` provider, the body is a `FakeEmbodiment`,
the ASR engine a `FakeASREngine` (specs/session.md, "Testing")."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Iterator
from typing import Any, ClassVar

import pytest
from asr_engine.config import ASREngineConfig
from asr_engine.segmenter import SpeechSegment
from wica import Content, OutputStream, TextPart
from wica.contrib.gradio import ReactionLog

from tests.fakes import (
    FakeASREngine,
    FakeBodyConfig,
    FakeEmbodiment,
    FakeMicrophoneDevice,
    ScriptedInput,
    agent_of,
    app_config,
    asr_factory,
    scripted_wica_config,
)
from wica_interaction.capabilities.hearing.capability import HearingCapability
from wica_interaction.capabilities.page.capability import PageCapability
from wica_interaction.capability import Capability, InputEntry
from wica_interaction.device import MicrophoneDevice
from wica_interaction.log_context import owners_of
from wica_interaction.session import Change, Session


def _wait_until(predicate: Any, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _asr_config() -> ASREngineConfig:
    return ASREngineConfig.from_dict(
        {"module": {"type": "deepgram-v2", "api_key_env": "WICA_TEST_UNSET_ASR_KEY"}}
    )


def _text(value: Any, previous: Any) -> Content:
    return [] if value is None else [TextPart(f"Shown: {value}")]


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


def _with_body(
    session: Session, script: list[dict], embodiment: FakeEmbodiment | None = None
) -> FakeEmbodiment:
    """*session* with *embodiment* entered, an agent over *script*, and the body's capabilities
    added — what an app does first."""
    body = embodiment if embodiment is not None else FakeEmbodiment()
    assert session.enter(body)
    assert session.init_agent(scripted_wica_config(script), persona="You are a test.")
    for capability in body.capabilities():
        assert session.add(capability, section=f"fake.{capability.name}")
    return body


def test_a_session_built_in_code_answers_what_it_hears(session: Session) -> None:
    """A body, its capabilities, `hearing` built by its constructor and the page: a closed speech segment
    reaches the agent, and its reply reaches the body's voice."""
    body = _with_body(session, [{"text": "<say>I heard you</say>"}])
    engine = FakeASREngine()
    assert session.add(
        HearingCapability(
            _asr_config(),
            microphone=body.device("microphone", MicrophoneDevice),
            engine_factory=asr_factory(engine),
        )
    )
    assert session.add(PageCapability())
    assert session.missing == []
    hearing = session.find(HearingCapability)
    assert hearing is not None and hearing.bridge is not None
    session.start()

    segment = SpeechSegment(
        transcript="hello", is_final=True, end_reason="utterance", utterances=[]
    )
    assert engine.on_speech_segment is not None
    asyncio.run_coroutine_threadsafe(
        engine.on_speech_segment(segment), session.loop
    ).result(2.0)
    assert _wait_until(lambda: body.said == ["I heard you"])


def test_an_entry_out_of_the_prompt_is_in_the_world_only(session: Session) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    producer = ScriptedInput(
        entries=(
            InputEntry("shown", str, serialize_fn=_text, triggers_llm_call=True),
            InputEntry("hidden", str, serialize_fn=_text, include_in_prompt=False),
        )
    )
    assert session.add(
        Capability("game", "A game", entries=producer.entries, producer=producer)
    )
    assert session.wica is not None
    reactions = ReactionLog(session.wica, None)
    session.start()
    assert producer.deliver is not None
    producer.deliver("hidden", "the secret drawing")
    producer.deliver("shown", "the round")
    assert _wait_until(lambda: reactions.snapshot().count > 0)

    assert session.wica.world.get("hidden") == "the secret drawing"
    prompt = reactions.prompt_text(0)
    assert prompt is not None
    assert "Shown: the round" in prompt
    assert "the secret drawing" not in prompt


def test_a_command_name_taken_refuses_that_capability_and_undoes_it(
    session: Session,
) -> None:
    """The second capability declares an entry, a section and a Command whose name the body
    already holds: it is refused with one line, its entry and section undone, while the body's
    Command still works."""
    body = _with_body(
        session,
        [{"tool_calls": [{"name": "wave", "args": {}}]}, {"text": "<noop/>"}],
    )

    async def wave() -> str:
        """Another wave."""
        return "OK"

    clashing = Capability(
        "clashing",
        "Clashes",
        entries=(InputEntry("clash_state", str, serialize_fn=_text),),
        commands=(wave,),
        instructions="## Clashing\n\nNever seen.",
    )
    assert not session.add(clashing)
    assert any(m.startswith("clashing:") for m in session.missing)
    wica = session.wica
    assert wica is not None
    assert not wica.world.is_registered("clash_state")
    assert "clashing" not in wica.prompt_sections
    assert "Never seen" not in agent_of(wica).system_prompt
    assert [a.capability.name for a in session.capabilities] == ["speech", "actions"]

    page = PageCapability()
    assert session.add(page)
    session.start()
    typed = session.find(PageCapability)
    assert typed is not None
    typed.submit("wave please")
    assert _wait_until(lambda: body.waved == 1)


def test_a_capability_added_before_what_it_requires_is_refused(
    session: Session,
) -> None:
    _with_body(session, [])
    assert not session.add(Capability("tracking", "Follow", requires=("people",)))
    assert session.missing == ["tracking: needs people"]
    assert session.add(Capability("people", "See people"))
    assert session.add(Capability("tracking", "Follow", requires=("people",)))


def test_a_second_output_is_refused_and_the_rest_added(session: Session) -> None:
    body = _with_body(session, [])

    async def say(text: Any) -> str:
        """A second voice."""
        return "OK"

    assert session.add(
        Capability(
            "loud", "Another voice", output=say, instructions="## Loud\n\nSo loud."
        )
    )
    assert session.output == body.say
    assert session.missing == [
        "loud: a second output; 'fake.speech' is the voice, 'loud''s output is not used"
    ]
    assert session.wica is not None
    assert "loud" in session.wica.prompt_sections


def test_without_an_agent_a_capability_is_held_and_nothing_runs() -> None:
    session = Session()
    try:
        body = FakeEmbodiment()
        assert session.enter(body)
        producer = ScriptedInput()
        typed_page = PageCapability()
        assert session.add(
            Capability(
                "senses", "Perceive", entries=producer.entries, producer=producer
            )
        )
        assert session.add(typed_page)
        assert session.wica is None
        assert session.find(PageCapability) is typed_page
        assert all(a.deliver is None for a in session.capabilities)
        session.start()
        assert producer.started == 0
    finally:
        session.close()
    assert body.exited


def test_a_capability_added_to_a_running_session_reaches_the_next_step(
    session: Session,
) -> None:
    """Added while the agent runs, a capability's Command is bound and its section is in the prompt
    of the next step. (The scripted model checks its script against the tools bound at its first
    call, so the late Command is checked registered rather than called.)"""
    _with_body(session, [{"text": "<noop/>"}, {"text": "<noop/>"}])
    assert session.add(PageCapability())
    wica = session.wica
    assert wica is not None
    prompts: list[str] = []
    wica.on_agent_reaction_ended.subscribe(
        lambda _reaction: prompts.append(agent_of(wica).system_prompt)
    )
    session.start()
    typed = session.find(PageCapability)
    assert typed is not None
    typed.submit("first")
    assert _wait_until(lambda: len(prompts) == 1)
    assert "Arrived." not in prompts[0]

    async def ping() -> str:
        """Ping."""
        return "pong"

    assert session.add(
        Capability(
            "late", "Added late", commands=(ping,), instructions="## Late\n\nArrived."
        )
    )
    assert "ping" in agent_of(wica).commands
    typed.submit("second")
    assert _wait_until(lambda: len(prompts) == 2)
    assert "Arrived." in prompts[1]


def test_the_starting_body_is_started_and_one_that_cannot_start_is_no_body() -> None:
    session = Session()
    try:
        body = FakeEmbodiment()
        assert session.enter(body)
        assert body.running and body.hooks == ["start"]
    finally:
        session.close()
    assert body.hooks == ["start", "stop", "exit"]

    session = Session()
    try:
        broken = FakeEmbodiment(display_name="robot")
        broken.start_fault = "motors jammed"
        assert not session.enter(broken)
        assert session.embodiment is None
        assert session.missing == ["robot: motors jammed"]
        # Connected, then let go again: not left connected with nothing using it.
        assert broken.hooks == ["start", "exit"] and broken.exited
    finally:
        session.close()


def test_close_stops_producers_in_reverse_before_the_body_exits() -> None:
    log: list[str] = []
    first = ScriptedInput(
        entries=(InputEntry("one", str, serialize_fn=_text),), log=log
    )
    second = ScriptedInput(
        entries=(InputEntry("two", str, serialize_fn=_text),), log=log
    )
    session = Session()
    body = FakeEmbodiment(log=log)
    _with_body(session, [], body)
    session.add(Capability("first", "1", entries=first.entries, producer=first))
    session.add(Capability("second", "2", entries=second.entries, producer=second))
    session.start()

    session.close()
    session.close()  # a second call does nothing

    assert log == [
        "input.stop",
        "input.stop",
        "embodiment.stop",
        "embodiment.exit",
    ]
    assert (second.stopped, first.stopped) == (1, 1)
    assert _wait_until(lambda: not session.loop.is_running())


# --- A session from a config (specs/session.md, "A session from a config") -----------------------


def test_from_config_builds_what_the_config_names_and_does_not_start_it() -> None:
    """The body entered, its capabilities first, then the definitions, the agent with the
    config's persona; nothing the config does not name (no page), and nothing started."""
    body = FakeEmbodiment()
    asr = FakeASREngine()
    config = app_config(
        scripted_wica_config([]),
        body=body,
        hearing=_asr_config(),
        asr=asr,
        persona="You are a careful host.",
    )
    session = Session.from_config(config, embodiment=body)
    try:
        assert session.embodiment is body and body.entered
        assert [a.capability.name for a in session.capabilities] == [
            "speech",
            "actions",
            "hearing",
        ]
        assert session.missing == []
        assert session.wica is not None
        assert "You are a careful host." in agent_of(session.wica).system_prompt
        # The body's sections are named after it, a definition's after the definition.
        assert list(dict(session.wica.prompt_sections)) == ["hearing"]
        assert session.find(PageCapability) is None
        assert not asr.started
    finally:
        session.close()


def test_from_config_constructs_the_body_the_config_describes() -> None:
    """Without a body handed over, the one the config names, through its class."""

    built: list[Any] = []

    class _Rig(FakeEmbodiment):
        type_name = "rig"

        @classmethod
        def parse(
            cls, name: str, config: Any, *, devices: Any, capabilities: Any, path: str
        ) -> Any:
            return config

        @classmethod
        def from_config(cls, config: Any) -> _Rig:
            built.append(config)
            return cls(voice=False, commands=())

    config = app_config(scripted_wica_config([]))
    config.body_type = _Rig
    session = Session.from_config(config)
    try:
        assert built == [config.body]
        assert isinstance(session.embodiment, _Rig) and session.embodiment.entered
    finally:
        session.close()


def test_from_config_gives_a_device_added_from_code_to_the_capability_that_needs_it() -> (
    None
):
    """A body the app changed first is the one entered: `hearing` reads the microphone the app
    put in its slot."""
    body = FakeEmbodiment(devices=("camera", "speaker"))
    mine = FakeMicrophoneDevice()
    body.add_device("microphone", mine)
    asr = FakeASREngine()
    config = app_config(
        scripted_wica_config([]), body=body, hearing=_asr_config(), asr=asr
    )
    session = Session.from_config(config, embodiment=body)
    try:
        assert session.find(HearingCapability) is not None
        assert len(mine.asked) == 1  # its source is the one the recognizer reads
    finally:
        session.close()


def test_from_config_degrades_one_part_at_a_time(tmp_path: Any) -> None:
    """A definition that fails to build, a persona file that cannot be read: one line each, the
    rest up."""
    body = FakeEmbodiment()
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("hearing", HearingCapability, _asr_config()),),  # the real recognizer
        persona_path=str(tmp_path / "no-such-persona.md"),
    )
    session = Session.from_config(config, embodiment=body)
    try:
        assert any(line.startswith("hearing:") for line in session.missing)
        assert any(line.startswith("Agent:") for line in session.missing)
        assert session.wica is None
        # The body and its own capabilities are there all the same.
        assert [a.capability.name for a in session.capabilities] == [
            "speech",
            "actions",
        ]
    finally:
        session.close()


def test_each_degraded_part_is_logged_as_it_degrades(
    tmp_path: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Every `missing` line is also a WARNING, once, when it is added (specs/session.md, "What the
    session logs"), the body's own lines included, said once it is entered, before it starts."""
    caplog.set_level(logging.INFO, logger="wica_interaction.session")
    body = FakeEmbodiment(missing=["TTS: no voice"])
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("hearing", HearingCapability, _asr_config()),),  # the real recognizer
        persona_path=str(tmp_path / "no-such-persona.md"),
    )
    session = Session.from_config(config, embodiment=body)
    try:
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert warnings == session.missing
        assert "TTS: no voice" in warnings
        said = [r.getMessage() for r in caplog.records]
        started = f"{session.embodiment_name} started"
        assert said.index("TTS: no voice") < next(
            i for i, line in enumerate(said) if line.startswith(started)
        )
        assert any(line.startswith("hearing:") for line in warnings)
        assert any(line.startswith("Agent:") for line in warnings)
    finally:
        session.close()


def test_from_config_says_each_step_as_it_goes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The build's steps at INFO, in order: the body entered, connected and started with their
    times, each capability added, the agent built; then start and close."""
    caplog.set_level(logging.INFO, logger="wica_interaction.session")
    body = FakeEmbodiment()
    config = app_config(
        scripted_wica_config([]), body=body, hearing=_asr_config(), asr=FakeASREngine()
    )
    session = Session.from_config(config, embodiment=body)
    session.start()
    session.close()

    lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == "wica_interaction.session" and r.levelno == logging.INFO
    ]
    timed = re.compile(r" \(\d+\.\d s\)$")
    steps = [timed.sub("", line) for line in lines]
    name = session.embodiment_name
    assert steps[:3] == [f"Entering {name}", f"{name} connected", f"{name} started"]
    assert all(timed.search(line) for line in lines[1:3])
    assert steps.index("Building the agent (fake, scripted)") < steps.index(
        "Added hearing, activated"
    )
    assert steps.index("Added hearing, activated") < steps.index(
        "Starting the agent and the capabilities"
    )
    # Close: each step with its time, the body's last.
    closing = lines[steps.index("Closing") :]
    assert closing[0] == "Closing" and steps[-1] == "Closed"
    assert all(
        line.startswith("Closing: ") and timed.search(line) for line in closing[1:-1]
    )
    assert f"Closing: {name}.exit" in steps


def test_a_prepare_of_any_kind_is_said_when_it_begins_and_ends(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A type's own ``prepare``, a staticmethod as well as a classmethod, is one line before and
    one after with its time; a type that has none, nothing."""
    caplog.set_level(logging.INFO, logger="wica_interaction.session")
    prepared: list[Any] = []

    class Plain(Capability):
        type_name = "plain"

        @classmethod
        def parse(cls, settings: Any, context: Any) -> Any:
            return settings

        @classmethod
        def from_definition(cls, name: str, settings: Any, context: Any) -> Capability:
            return cls(name, "plain")

    class Static(Plain):
        type_name = "static"

        # A third party's, written as a staticmethod: what the session must not trip on.
        @staticmethod
        def prepare(settings: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
            prepared.append(settings)

    body = FakeEmbodiment()
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("loud", Static, {"n": 1}), ("quiet", Plain, {})),
    )
    session = Session.from_config(config, embodiment=body)
    session.close()

    assert prepared == [{"n": 1}]
    lines = [r.getMessage() for r in caplog.records]
    assert lines.index("Preparing loud") < next(
        i
        for i, line in enumerate(lines)
        if re.fullmatch(r"Prepared loud \(\d+\.\d s\)", line)
    )
    assert not any("quiet" in line for line in lines if line.startswith("Prepar"))
    assert lines.index("Building loud (static)") < lines.index("Added loud, activated")


# --- Capabilities bound to a body (specs/capability.md, "Capabilities bound to a body") ----------


class _Workbench(FakeEmbodiment):
    """A fake body of a type a capability can be written for."""

    type_name = "workbench"

    @classmethod
    def parse(
        cls, name: str, config: Any, *, devices: Any, capabilities: Any, path: str
    ) -> Any:
        return config

    @classmethod
    def from_config(cls, config: Any) -> _Workbench:
        return cls()


def _for_the_workbench(
    log: list[str], *, fail_before: str | None = None
) -> type[Capability]:
    """A capability class written for the workbench, from another package: its `before_enter` records
    whether the body was connected yet, and may raise."""

    class _Wave(Capability):
        type_name = "acme_wave"
        embodiment = "workbench"

        @classmethod
        def parse(cls, settings: Any, context: Any) -> Any:
            return settings

        @classmethod
        async def before_enter(cls, settings: Any, embodiment: Any) -> None:
            if fail_before is not None:
                raise RuntimeError(fail_before)
            log.append(f"before_enter, connected={embodiment.entered}")

        @classmethod
        def from_definition(cls, name: str, settings: Any, context: Any) -> _Wave:
            body = context.embodiment_of(_Workbench)
            log.append(f"built over {body.display_name}")
            return cls(name, "Wave", instructions="## Waving\n\nYou can wave.")

    return _Wave


def test_from_config_adds_a_capability_written_for_the_body_to_the_body() -> None:
    """Given the body before it connects, built over it once entered, held by the body after its
    own, and added to the agent with a section named after the body."""
    log: list[str] = []
    body = _Workbench(commands=())
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("wave", _for_the_workbench(log), {}),),
    )
    session = Session.from_config(config, embodiment=body)
    try:
        assert log == ["before_enter, connected=False", "built over fake body"]
        assert [c.name for c in body.capabilities()] == ["speech", "wave"]
        assert [a.capability.name for a in session.capabilities] == ["speech", "wave"]
        assert session.wica is not None
        assert list(dict(session.wica.prompt_sections)) == ["fake.wave"]
        assert session.missing == []
        # Its lines follow its definition's `logs`, else the body's.
        assert owners_of("fake.wave") == ("wave", "fake")
    finally:
        session.close()


def test_from_config_drops_a_bound_capability_whose_before_enter_or_name_fails() -> (
    None
):
    """A `before_enter` that raises, a name the body already holds: one line each, not added, the
    body entered all the same."""
    log: list[str] = []
    body = _Workbench(commands=())
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(
            ("wave", _for_the_workbench(log, fail_before="no arm"), {}),
            ("speech", _for_the_workbench(log), {}),
        ),
    )
    session = Session.from_config(config, embodiment=body)
    try:
        assert body.entered
        assert "wave: no arm" in session.missing
        assert any(
            line.startswith("speech:") and "already holds" in line
            for line in session.missing
        )
        assert [a.capability.name for a in session.capabilities] == ["speech"]
        assert [c.name for c in body.capabilities()] == ["speech"]
    finally:
        session.close()


def test_a_body_entered_again_holds_the_same_capabilities_its_own_and_others() -> None:
    body = FakeEmbodiment(commands=())
    asyncio.run(body.enter())
    body.add_capability(Capability("mine", "Added by an app"))
    held = body.capabilities()
    asyncio.run(body.exit())
    asyncio.run(body.enter())

    assert [c.name for c in held] == ["speech", "mine"]
    assert (
        body.capabilities() == held
    )  # the same objects: nothing rebuilt, nothing doubled


def test_a_capability_added_to_a_started_session_has_its_producer_started(
    session: Session,
) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    session.start()
    late = ScriptedInput(entries=(InputEntry("late", str, serialize_fn=_text),))
    broken = ScriptedInput(
        entries=(InputEntry("broken", str, serialize_fn=_text),),
        raise_on_start="no",
    )

    assert session.add(Capability("late", "Late", entries=late.entries, producer=late))
    assert session.add(
        Capability("broken", "Broken", entries=broken.entries, producer=broken)
    )

    assert (late.started, broken.started) == (1, 1)
    deliver, loop = late.deliver, late.loop
    assert deliver is not None and loop is not None
    loop.call_soon_threadsafe(deliver, "late", "hello")
    wica = session.wica
    assert wica is not None
    assert _wait_until(lambda: wica.world.get("late") == "hello")
    # The one that could not start is held, off, and says why.
    held = {h.name: h for h in session.held}
    assert held["late"].activated and not held["late"].error
    assert not held["broken"].activated and held["broken"].error == "no"
    assert session.missing == ["broken: could not start: no"]


def test_a_capability_that_cannot_start_is_off_with_what_needs_it_until_turned_on_again(
    session: Session,
) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    camera = ScriptedInput(
        entries=(InputEntry("camera", str, serialize_fn=_text),),
        raise_on_start="unplugged\nand a long trace",
    )
    watcher = ScriptedInput(entries=(InputEntry("watcher", str, serialize_fn=_text),))
    fine = ScriptedInput(entries=(InputEntry("fine", str, serialize_fn=_text),))
    # The one that needs it is started first: it is taken back off.
    session.add(Capability("camera", "Sees", entries=camera.entries, producer=camera))
    session.add(
        Capability(
            "watcher",
            "Watches",
            entries=watcher.entries,
            producer=watcher,
            instructions="Watch well.",
            requires=("camera",),
        )
    )
    session.add(Capability("fine", "Fine", entries=fine.entries, producer=fine))
    changes: list[Change] = []
    session.on_change(changes.append)

    session.start()

    held = {h.name: h for h in session.held}
    assert held["fine"].activated and fine.started == 1
    assert not held["camera"].activated and held["camera"].error == "unplugged"
    assert not held["watcher"].activated
    assert held["watcher"].error == "needs camera, which could not start"
    assert camera.stopped == 1  # what a half-done start opened is released
    assert session.missing == ["camera: could not start: unplugged"]  # one problem
    assert {(c.name, c.activated, c.at_start) for c in changes} == {
        ("camera", False, True),
        ("watcher", False, True),
    }

    again = session.activate("camera", by="person")
    assert not again.done and "unplugged" in again.message
    assert session.missing == ["camera: could not start: unplugged"]  # not twice

    camera._raise_on_start = None
    assert session.activate("camera", by="person").done
    assert session.activate("watcher", by="person").done
    assert not session.missing
    assert all(h.activated and not h.error for h in session.held if h.name != "speech")


# --- What a config holds ready (specs/activation.md, "A session from a config") ------------------


def _definition_type(fail: bool = False) -> type[Capability]:
    from wica_interaction.capability import BuildContext, ParseContext

    class _Defined(Capability):
        type_name = "defined"
        description = "A defined capability"

        @classmethod
        def parse(cls, settings: Any, context: ParseContext) -> Any:
            return settings

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Capability:
            if fail:
                raise RuntimeError("no key set")
            assert context.session is not None  # what `self_setup` is built over
            return cls(name, instructions=f"## {name}\n\nDefined.")

    return _Defined


def test_from_a_config_what_is_not_activated_is_held_ready() -> None:
    """The body's catalogue not activated and the definitions not activated are built and held
    ready, off the agent; a ready one that fails to build is unavailable, with its line; the
    activated ones are wired as before."""
    body = FakeEmbodiment()
    config = app_config(
        scripted_wica_config([]),
        body=body,
        extra=(("on", _definition_type(), {}),),
        ready=(("off", _definition_type(), {}), ("broken", _definition_type(True), {})),
    )
    config.body = FakeBodyConfig(capabilities=("speech",))
    session = Session.from_config(config, embodiment=body)
    try:
        held = {h.name: h.activated for h in session.held}
        assert held == {
            "fake.speech": True,
            "on": True,
            "fake.actions": False,
            "off": False,
        }
        assert session.unavailable == {"broken": "no key set"}
        assert "broken: no key set" in session.missing
        wica = session.wica
        assert wica is not None
        assert list(wica.prompt_sections) == ["on"]
        assert "wave" not in agent_of(wica).commands
        assert session.activate("fake.actions").done
        assert "wave" in agent_of(wica).commands
        assert (
            session.activate("broken").message == "broken is not available: no key set"
        )
    finally:
        session.close()


# --- Several bodies (specs/embodiment-switch.md, "A session from a config") ----------------------


def test_a_config_with_two_bodies_holds_both_and_switches_without_building_twice() -> (
    None
):
    from asr_engine.config import ASREngineConfig

    from tests.fakes import (
        FakeASREngine,
        FakeBodyConfig,
        fake_hand_signs,
        fake_hearing,
        persona_file,
        scripted_wica_config,
    )
    from wica_interaction.capabilities.hand_signs.capability import HandSignsConfig
    from wica_interaction.config import (
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )
    from wica_interaction.device import MicrophoneDevice, SpeakerDevice

    calls: list[Any] = []
    hearing = CapabilityDefinition(
        "hearing",
        fake_hearing(FakeASREngine(), calls),
        ASREngineConfig.from_dict({"module": {"type": "deepgram-v2"}}),
    )
    hand_signs = CapabilityDefinition(
        "hand_signs", fake_hand_signs(), HandSignsConfig()
    )
    laptop_config = FakeBodyConfig(
        name="laptop",
        slots={"microphone": MicrophoneDevice, "speaker": SpeakerDevice},
    )
    robot_config = FakeBodyConfig(name="robot", capabilities=("speech", "actions"))
    laptop = FakeEmbodiment(
        display_name="laptop",
        voice=False,
        commands=(),
        devices=("microphone", "speaker"),
    )
    robot = FakeEmbodiment(display_name="robot")
    config = WicaInteractionConfig(
        wica=scripted_wica_config([]),
        body=laptop_config,
        capabilities=(hearing,),
        base_dir=".",
        persona_file=persona_file("You are Wica."),
        bodies={
            "laptop": BodyDefinition(
                "laptop",
                None,
                laptop_config,
                persona_file=persona_file("Your body is a laptop."),
                capabilities=(hearing,),
                suspended={"hand_signs": "needs a camera; laptop has none"},
            ),
            "robot": BodyDefinition(
                "robot",
                None,
                robot_config,
                persona_file=persona_file("Your body is a robot."),
                capabilities=(hearing, hand_signs),
            ),
        },
        start="laptop",
        definitions={"hearing": hearing, "hand_signs": hand_signs},
        activated_names=("hearing", "hand_signs"),
    )
    session = Session.from_config(
        config, embodiments={"laptop": laptop, "robot": robot}
    )
    try:
        assert session.missing == []
        assert [(b.name, b.state) for b in session.bodies] == [
            ("laptop", "activated"),
            ("robot", "defined"),
        ]
        assert robot.connects == 0
        assert session.wica is not None
        prompt = agent_of(session.wica).system_prompt
        assert prompt.startswith("You are Wica.\n\nYour body is a laptop.")
        assert "hand_signs" not in {h.name for h in session.held}
        assert session.unavailable["hand_signs"] == "needs a camera; laptop has none"

        outcome = session.switch_embodiment("robot")
        assert outcome.done, outcome.message
        held = {h.name: h for h in session.held}
        assert held["hand_signs"].activated
        assert held["hearing"].activated
        assert held["robot.speech"].activated and held["robot.actions"].activated
        assert len(calls) == 1  # hearing was rebound, not built again
        prompt = agent_of(session.wica).system_prompt
        assert prompt.startswith("You are Wica.\n\nYour body is a robot.")
        assert "hand_signs" not in session.unavailable
    finally:
        session.close()


# --- A start that fails, and what goes with it -------------------------------------------------


def _producing(name: str, **more: Any) -> tuple[ScriptedInput, Capability]:
    """A capability with one entry and a producer that can be told to fail."""
    source = ScriptedInput(entries=(InputEntry(name, str, serialize_fn=_text),))
    capability = Capability(name, name, entries=source.entries, producer=source, **more)
    return source, capability


def _errors(session: Session) -> dict[str, tuple[bool, str]]:
    return {h.name: (h.activated, h.error) for h in session.held}


def test_a_pinned_capability_that_fails_asks_for_a_restart_it_has_no_box(
    session: Session,
) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    for name, pinned in (("fixed", True), ("free", False)):
        source, capability = _producing(name)
        source._raise_on_start = "no"
        assert session.add(capability, pinned=pinned)
    session.start()
    assert {p.part: p.retry for p in session.problems()} == {
        "fixed": False,
        "free": True,
    }


def test_a_failed_capability_that_is_removed_takes_its_line_along(
    session: Session,
) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    source, capability = _producing("eyes")
    source._raise_on_start = "no camera"
    session.add(capability)
    session.start()
    assert session.missing
    assert session.remove("eyes")
    assert not session.missing and not session.problems()


def test_what_went_off_with_a_failed_one_says_so_until_it_is_back(
    session: Session,
) -> None:
    _with_body(session, [{"text": "<noop/>"}])
    source, eyes = _producing("eyes")
    source._raise_on_start = "no camera"
    session.add(eyes)
    session.add(_producing("watcher", requires=("eyes",))[1])
    session.start()
    assert _errors(session)["watcher"] == (
        False,
        "needs eyes, which could not start",
    )
    source._raise_on_start = None
    assert session.activate("eyes").done
    assert _errors(session)["watcher"] == (False, "")
    assert session.activate("watcher").done


def test_a_page_whose_start_failed_can_be_turned_on_again_while_running(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert session.enter(FakeEmbodiment())
    assert session.init_agent(scripted_wica_config([{"text": "<noop/>"}]))
    session.start()
    page = PageCapability()
    assert page.fallback is not None and page.fallback.instructions.strip()
    start = page.typed.start

    async def refused(deliver: Any) -> None:
        raise RuntimeError("no page")

    monkeypatch.setattr(page.typed, "start", refused)
    session.add(page, section="page")
    assert session.output is None and _errors(session)["page"] == (False, "no page")

    monkeypatch.setattr(page.typed, "start", start)
    outcome = session.activate("page")
    assert outcome.done, outcome.message
    assert session.output_holder == "page" and not session.missing


def test_a_failure_at_a_switch_turns_off_only_what_needs_it(session: Session) -> None:
    """`ear` changes body and fails before the new body's own `people` comes on: `greeter`, which
    needs `people`, stays on; `parrot`, which needs `ear`, goes off with it."""

    class Ear(Capability):
        needs: ClassVar = {"microphone": MicrophoneDevice}

        async def rebind(self, context: Any) -> None:
            pass

    first, second = FakeEmbodiment(), FakeEmbodiment()
    session.add_embodiment("one", first)
    second.add_capability(Capability("people", "People"))
    session.add_embodiment("two", second)
    first.add_capability(Capability("people", "People"))
    assert session.enter(first)
    assert session.init_agent(scripted_wica_config([{"text": "<noop/>"}]))
    for capability in first.capabilities():
        session.add(capability, section=f"one.{capability.name}", body="one")
    source = ScriptedInput(entries=(InputEntry("ear", str, serialize_fn=_text),))
    session.add(Ear("ear", "Ear", entries=source.entries, producer=source))
    session.add(Capability("greeter", "Greets", requires=("people",)))
    session.add(Capability("parrot", "Repeats", requires=("ear",)))
    session.start()

    source._raise_on_start = "no microphone"
    outcome = session.switch_embodiment("two")
    assert outcome.done
    assert "ear could not start: no microphone (off with it: parrot)" in outcome.message
    errors = _errors(session)
    assert errors["greeter"] == (True, "") and errors["two.people"] == (True, "")
    assert errors["ear"] == (False, "no microphone") and not errors["parrot"][0]


def test_a_second_voice_the_agent_refuses_leaves_no_line(session: Session) -> None:
    async def say(stream: OutputStream) -> str:
        """Say it on the radio."""
        return "OK"

    async def nod() -> None:
        """Nod."""

    _with_body(session, [{"text": "<noop/>"}])  # its own voice is on
    session.add(Capability("arm", "Arm", commands=(nod,)))
    session.add(
        Capability("radio", "Radio", output=say, commands=(nod,)), activated=False
    )
    session.start()
    for _ in range(2):
        refused = session.activate("radio")
        assert not refused.done and "nod" in refused.message
        assert not session.missing and not session.problems()

    # Taken, it says once that its voice is not used, until it is off.
    assert session.deactivate("arm").done and session.activate("radio").done
    assert [p.part for p in session.problems()] == ["radio"]
    assert "a second output" in session.missing[0] and len(session.missing) == 1
    assert session.deactivate("radio").done and not session.missing


def test_a_paused_capability_whose_start_fails_is_off_not_paused(
    session: Session,
) -> None:
    class Ear(Capability):
        needs: ClassVar = {"microphone": MicrophoneDevice}
        broken = True

        async def rebind(self, context: Any) -> None:
            if self.broken:
                raise RuntimeError("format refused")

    first, second = FakeEmbodiment(), FakeEmbodiment()
    session.add_embodiment("one", first)
    session.add_embodiment("two", second)
    assert session.enter(first)
    assert session.init_agent(scripted_wica_config([{"text": "<noop/>"}]))
    source = ScriptedInput(entries=(InputEntry("ear", str, serialize_fn=_text),))
    ear = Ear("ear", "Ear", entries=source.entries, producer=source)
    session.add(ear)
    session.start()
    assert session.switch_embodiment("two").done
    held = next(h for h in session.held if h.name == "ear")
    assert held.suspended is not None and "format refused" in held.suspended

    ear.broken = False
    source._raise_on_start = "no microphone"
    assert not session.activate("ear").done
    held = next(h for h in session.held if h.name == "ear")
    assert held.suspended is None and held.error == "no microphone"


def test_what_a_body_could_not_give_goes_once_it_can(session: Session) -> None:
    first, second = FakeEmbodiment(), FakeEmbodiment()
    session.add_embodiment("one", first)
    session.add_embodiment("two", second)
    connect, tries = first.connect, []

    async def lacking_once() -> None:
        await connect()
        tries.append(1)
        if len(tries) == 1:
            first.missing.append("microphone unavailable")

    first.connect = lacking_once  # type: ignore[method-assign]
    assert session.enter(first)
    assert session.init_agent(scripted_wica_config([{"text": "<noop/>"}]))
    session.start()
    assert [p.reason for p in session.problems()] == ["microphone unavailable"]
    assert session.switch_embodiment("two").done
    assert session.switch_embodiment("one").done
    assert len(tries) == 2 and not session.problems()
