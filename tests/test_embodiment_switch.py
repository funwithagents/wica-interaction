"""Functional tests for the embodiment switch (specs/embodiment-switch.md, "Testing"): a session
built in code over two `FakeEmbodiment`s with different slots and catalogues, and WICA's scripted
`fake` provider; a body made ready, a switch planned, refused and applied."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Iterator, Mapping
from typing import Any, ClassVar, Literal

import pytest
from wica import CommandExecution, Content, OutputStream, TextPart

from tests.fakes import (
    FakeEmbodiment,
    FakeExternalAgent,
    agent_of,
    allow_late_commands,
    fake_agent,
    scripted_wica_config,
)
from wica_interaction.capabilities.page.capability import (
    TEXT_ONLY_SECTION,
    PageCapability,
)
from wica_interaction.capability import BuildContext, Capability, InputEntry
from wica_interaction.config import AgentDefinition
from wica_interaction.device import Device, MicrophoneDevice, SpeakerDevice
from wica_interaction.embodiment_switch import (
    BodyRecord,
    CapabilityRecord,
    plan_switch,
)
from wica_interaction.external_agent import ExternalAgent
from wica_interaction.session import Change, EmbodimentSwitch, Session

CHARACTER = "You are Wica."
LAPTOP_PART = "Your body is a laptop."
ROBOT_PART = "Your body is a small robot."


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _text(value: Any, previous: Any) -> Content:
    return [] if value is None else [TextPart(f"Heard: {value}")]


class Ears(Capability):
    """A capability over a microphone that records which device it reads each time its producer
    starts, and each body it was rebound to."""

    needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}

    def __init__(
        self, microphone: MicrophoneDevice, *, fail_rebind: str | None = None
    ) -> None:
        self.microphone = microphone
        self.reads: list[MicrophoneDevice] = []
        self.rebinds: list[str] = []
        self.stops = 0
        self.fail_rebind = fail_rebind
        self.deliver: Any = None
        outer = self

        class _Producer:
            async def start(self, deliver: Any) -> None:
                outer.deliver = deliver
                outer.reads.append(outer.microphone)

            async def stop(self) -> None:
                outer.deliver = None
                outer.stops += 1

        async def listen_harder() -> str:
            """Listen harder."""
            return "listening"

        super().__init__(
            "hearing",
            "Hear",
            entries=(InputEntry("heard", str, serialize_fn=_text),),
            commands=(listen_harder,),
            instructions="## Hearing\n\nYou hear.",
            producer=_Producer(),
        )

    async def rebind(self, context: BuildContext) -> None:
        if self.fail_rebind is not None:
            raise RuntimeError(self.fail_rebind)
        self.microphone = context.device("microphone", MicrophoneDevice)
        self.rebinds.append(context.embodiment.display_name)
        self.instructions = (
            f"## Hearing\n\nYou hear through {context.embodiment.display_name}."
        )


class Mouth(Capability):
    """A voice over a speaker, of kind `speech`, saying where it plays."""

    needs: ClassVar[Mapping[str, type[Device]]] = {"speaker": SpeakerDevice}

    def __init__(self, speaker: SpeakerDevice) -> None:
        self.speaker = speaker
        self.said: list[str] = []

        async def say(text: OutputStream) -> str:
            """Speak aloud."""
            self.said.append(await text.read())
            return "OK"

        super().__init__("speech", "Speak aloud", output=say)

    async def rebind(self, context: BuildContext) -> None:
        self.speaker = context.device("speaker", SpeakerDevice)


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


def _laptop() -> FakeEmbodiment:
    """A body with every device and no catalogue of its own."""
    return FakeEmbodiment(display_name="laptop", voice=False, commands=())


def _robot(**kwargs: Any) -> FakeEmbodiment:
    """A body with a microphone and no speaker, a voice of its own and `wave`."""
    return FakeEmbodiment(
        display_name="robot", devices=("microphone", "camera"), **kwargs
    )


class Setup:
    """A session with two bodies, the laptop activated, an agent, the page, `hearing` over the
    laptop's microphone and a `speech` over its speaker."""

    def __init__(
        self,
        session: Session,
        script: list[dict] | None = None,
        *,
        robot: FakeEmbodiment | None = None,
        agent: FakeExternalAgent | None = None,
        keep_ready: bool = False,
    ) -> None:
        self.session = session
        self.laptop = _laptop()
        self.robot = robot if robot is not None else _robot()
        session.add_embodiment("laptop", self.laptop, persona=LAPTOP_PART)
        session.add_embodiment(
            "robot", self.robot, persona=ROBOT_PART, keep_ready=keep_ready
        )
        assert session.enter(self.laptop)
        assert session.init_agent(scripted_wica_config(script or []), persona=CHARACTER)
        assert session.wica is not None
        allow_late_commands(session.wica)
        self.page = PageCapability()
        assert session.add(self.page)
        self.ears = Ears(self.laptop.microphone)
        assert session.add(self.ears)
        self.mouth = Mouth(self.laptop.speaker)
        assert session.add(self.mouth)

    @property
    def agent(self) -> Any:
        wica = self.session.wica
        assert wica is not None
        return agent_of(wica)

    def prompt(self) -> str:
        return self.agent.system_prompt


def _held(session: Session, name: str) -> Any:
    (found,) = [h for h in session.held if h.name == name]
    return found


# --- Making a body ready -----------------------------------------------------------------------


def test_a_body_added_is_defined_and_prepared_is_entered_with_nothing_on_the_agent(
    session: Session,
) -> None:
    setup = Setup(session)
    assert [(b.name, b.state) for b in session.bodies] == [
        ("laptop", "activated"),
        ("robot", "defined"),
    ]
    assert setup.robot.connects == 0

    outcome = session.prepare_embodiment("robot")
    assert outcome.done, outcome.message
    assert setup.robot.connects == 1
    assert {b.name: b.state for b in session.bodies}["robot"] == "ready"
    assert {"robot.speech", "robot.actions"} <= {h.name for h in session.held}
    assert not _held(session, "robot.actions").activated
    assert "wave" not in setup.agent.commands
    assert session.embodiment is setup.laptop
    # Prepared again: nothing more.
    assert session.prepare_embodiment("robot").done
    assert setup.robot.connects == 1


def test_a_prepare_that_fails_leaves_the_body_defined_and_can_be_tried_again(
    session: Session,
) -> None:
    robot = _robot(raise_on_enter="robot unplugged")
    Setup(session, robot=robot)
    outcome = session.prepare_embodiment("robot")
    assert not outcome.done
    assert outcome.message == "could not start robot: robot unplugged"
    (held,) = [b for b in session.bodies if b.name == "robot"]
    assert held.state == "defined" and held.error == "robot unplugged"
    assert session.embodiment_name == "laptop"
    robot._raise_on_enter = None
    assert session.prepare_embodiment("robot").done


def test_a_ready_body_is_not_started_and_the_switch_starts_it_before_anything_reads_it(
    session: Session,
) -> None:
    setup = Setup(session)
    running_at_rebind: list[bool] = []
    rebind = setup.ears.rebind

    async def watched(context: BuildContext) -> None:
        running_at_rebind.append(setup.robot.running)
        await rebind(context)

    setup.ears.rebind = watched  # type: ignore[method-assign]
    assert session.prepare_embodiment("robot").done
    assert "start" not in setup.robot.hooks and not setup.robot.running

    assert session.switch_embodiment("robot").done
    assert running_at_rebind == [True]
    # Before the session starts a switch runs no hook; `start` runs the activated body's, once.
    assert setup.robot.hooks == ["start"]
    session.start()
    assert setup.robot.hooks == ["start", "on_activation"]
    assert "on_deactivation" not in setup.laptop.hooks


def test_a_body_that_fails_to_start_refuses_the_switch_and_is_released(
    session: Session,
) -> None:
    robot = _robot()
    robot.start_fault = "motors jammed"
    setup = Setup(session, robot=robot)

    outcome = session.switch_embodiment("robot")
    assert not outcome.done
    assert outcome.message == "could not start robot: motors jammed"
    assert session.embodiment is setup.laptop
    assert setup.ears.rebinds == [] and _held(session, "speech").activated
    assert {b.name: b.state for b in session.bodies}["robot"] == "defined"
    # What the start brought up before it raised is stopped, then the body released.
    assert robot.hooks == ["start", "stop", "exit"]

    # Fixed, the next switch goes through.
    robot.start_fault = None
    assert session.switch_embodiment("robot").done
    assert session.embodiment is robot


def test_a_start_that_hangs_refuses_the_switch_at_its_bound(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("wica_interaction.session._START_TIMEOUT_S", 0.2)
    robot = _robot()
    robot.start_hang = True
    setup = Setup(session, robot=robot)

    outcome = session.switch_embodiment("robot")
    assert not outcome.done
    assert outcome.message == "could not start robot: it did not start within 0.2 s"
    assert session.embodiment is setup.laptop
    # What the cut start brought up is stopped, then the body released.
    assert robot.hooks == ["start", "stop", "exit"]


# --- A body kept ready -------------------------------------------------------------------------


def _body(session: Session, name: str) -> Any:
    (found,) = [b for b in session.bodies if b.name == name]
    return found


def test_a_body_kept_ready_is_made_ready_when_the_session_starts(
    session: Session,
) -> None:
    setup = Setup(session, keep_ready=True)
    assert _body(session, "robot").state == "defined"
    assert setup.robot.connects == 0

    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "ready")
    assert _body(session, "robot").keep_ready
    # Connected, not started, and nothing of it on the agent.
    assert setup.robot.connects == 1 and not setup.robot.running
    assert session.embodiment is setup.laptop
    assert "wave" not in setup.agent.commands


def test_the_session_runs_while_a_body_kept_ready_is_still_getting_ready(
    session: Session,
) -> None:
    robot = _robot()
    robot.connect_hang = True
    setup = Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "preparing")
    # The agent's body is turned on and off as ever meanwhile.
    assert session.deactivate("speech").done
    assert session.activate("speech").done
    assert session.embodiment is setup.laptop


def test_closing_cancels_a_body_kept_ready_still_getting_ready_at_once() -> None:
    """Nobody waits for it: close cancels it without the wait a switch in progress gets, and
    what its connection brought up is taken down."""
    session = Session()
    robot = _robot()
    robot.connect_hang = True
    Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "preparing")
    started = time.monotonic()
    session.close()
    assert time.monotonic() - started < 5  # not the 30 s a switch in progress is given
    assert "exit" in robot.hooks


@pytest.mark.parametrize(
    "failing_agent", [False, True], ids=["no-agent", "agent-fails"]
)
def test_a_body_kept_ready_is_made_ready_without_an_agent_or_when_it_fails_to_start(
    failing_agent: bool,
) -> None:
    """The session still runs, and can switch: its bodies kept ready come up all the same."""
    session = Session()
    try:
        laptop, robot = _laptop(), _robot()
        session.add_embodiment("laptop", laptop)
        session.add_embodiment("robot", robot, keep_ready=True)
        assert session.enter(laptop)
        if failing_agent:
            assert session.init_external_agent(
                fake_agent(needs=["microphone"], fail_start=True)
            )
        session.start()
        assert _wait_until(lambda: _body(session, "robot").state == "ready")
        assert robot.connects == 1
    finally:
        session.close()


def _gated_robot(gate: threading.Event, *, fault: str | None = None) -> FakeEmbodiment:
    """A robot whose connection waits for *gate*, then fails with *fault* when given one; how
    many connections were tried is in ``tries``."""
    robot = _robot()
    original = robot.connect
    tries: list[int] = []

    async def gated_connect() -> None:
        tries.append(1)
        await asyncio.to_thread(gate.wait, 5)
        if fault is not None:
            raise RuntimeError(fault)
        await original()

    robot.connect = gated_connect  # type: ignore[method-assign]
    robot.tries = tries  # type: ignore[attr-defined]
    return robot


@pytest.mark.parametrize("fault", [None, "the robot is off"], ids=["ready", "fails"])
def test_a_switch_asked_while_a_body_kept_ready_gets_ready_takes_its_outcome(
    session: Session, fault: str | None
) -> None:
    """Waited for, not connected twice: ready, the switch goes on; failed, it says why at once."""
    gate = threading.Event()
    robot = _gated_robot(gate, fault=fault)
    Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "preparing")
    switching, outcome = _in_thread(lambda: session.switch_embodiment("robot"))
    time.sleep(0.1)
    gate.set()
    switching.join(5)
    assert robot.tries == [1]  # type: ignore[attr-defined]
    if fault is None:
        assert outcome[0].done, outcome[0].message
        assert session.embodiment is robot
    else:
        assert outcome[0].message == f"could not start robot: {fault}"
        assert _body(session, "robot").state == "defined"


def test_closing_gives_a_cancelled_body_kept_ready_its_whole_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its exit is bounded as in a switch, not by the few seconds of a teardown step."""
    monkeypatch.setattr("wica_interaction.session._SHUTDOWN_TIMEOUT_S", 0.1)
    session = Session()
    robot = _robot()
    robot.connect_hang = True
    original = robot.disconnect

    async def slow_disconnect() -> None:
        await asyncio.sleep(0.5)  # a simulator taking its time to come down
        await original()

    robot.disconnect = slow_disconnect  # type: ignore[method-assign]
    Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "preparing")
    session.close()
    assert "exit" in robot.hooks


def test_a_body_kept_ready_is_only_stopped_when_switched_away_from(
    session: Session,
) -> None:
    setup = Setup(session, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "ready")

    assert session.switch_embodiment("robot").done
    assert session.switch_embodiment("laptop").done
    assert _body(session, "robot").state == "ready"
    assert setup.robot.hooks == ["start", "on_activation", "on_deactivation", "stop"]
    assert not setup.robot.running and not setup.robot.exited

    # Back to it with no new connection: only started again.
    assert session.switch_embodiment("robot").done
    assert setup.robot.connects == 1 and setup.robot.running
    # The laptop, not kept ready, was exited when switched away from.
    assert setup.laptop.exited


def test_a_body_kept_ready_that_cannot_connect_stays_defined_and_says_why(
    session: Session,
) -> None:
    robot = _robot(raise_on_enter="the simulator did not come up")
    setup = Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").error != "")
    assert _body(session, "robot").state == "defined"
    assert _body(session, "robot").error == "the simulator did not come up"
    assert session.embodiment is setup.laptop

    # Fixed, a switch prepares it on demand.
    robot._raise_on_enter = None
    assert session.switch_embodiment("robot").done


def test_a_refused_switch_leaves_a_body_kept_ready_ready(session: Session) -> None:
    setup = Setup(session, keep_ready=True)
    setup.ears.refuses_deactivation = lambda: "a dictation is in progress"  # type: ignore[method-assign]

    outcome = session.switch_embodiment("robot")
    assert outcome.message == (
        "cannot switch to robot: hearing: a dictation is in progress"
    )
    # The switch made it ready itself, and it stays ready: it is kept ready.
    assert _body(session, "robot").state == "ready"
    assert "exit" not in setup.robot.hooks


def test_a_body_kept_ready_that_does_not_start_is_not_left_ready(
    session: Session,
) -> None:
    robot = _robot()
    robot.start_fault = "motors jammed"
    Setup(session, robot=robot, keep_ready=True)

    outcome = session.switch_embodiment("robot")
    assert outcome.message == "could not start robot: motors jammed"
    held = _body(session, "robot")
    assert (held.state, held.error) == ("defined", "motors jammed")


def test_close_cancels_a_body_still_getting_ready_and_takes_it_down(
    session: Session,
) -> None:
    robot = _robot()
    robot.connect_hang = True
    Setup(session, robot=robot, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "preparing")

    session.close()
    assert robot.hooks == ["exit"]
    assert _body(session, "robot").state == "defined"


def test_a_body_kept_ready_can_be_released_and_made_ready_again(
    session: Session,
) -> None:
    setup = Setup(session, keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "ready")
    assert session.release_embodiment("robot").done
    assert _body(session, "robot").state == "defined" and setup.robot.exited
    assert session.prepare_embodiment("robot").done
    assert setup.robot.connects == 2


def test_a_body_kept_ready_says_what_it_could_not_give_once_it_is_ready(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    """Its own lines are the session's, named after it, logged when it is entered: not only when
    the agent switches to it (specs/session.md, "What the session logs")."""
    caplog.set_level(logging.WARNING, logger="wica_interaction.session")
    Setup(session, robot=_robot(missing=["People: no camera"]), keep_ready=True)
    session.start()
    assert _wait_until(lambda: _body(session, "robot").state == "ready")

    assert "robot: People: no camera" in session.missing
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings.count("robot: People: no camera") == 1
    # A switch to it says nothing more; entered again, it is logged again, and shown once.
    assert session.switch_embodiment("robot").done
    assert session.missing.count("robot: People: no camera") == 1
    assert session.switch_embodiment("laptop").done
    assert session.release_embodiment("robot").done
    assert session.prepare_embodiment("robot").done
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings.count("robot: People: no camera") == 2
    assert session.missing.count("robot: People: no camera") == 1


def test_a_switch_says_each_of_its_phases_in_order(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="wica_interaction.session")
    Setup(session)
    session.start()
    caplog.clear()

    assert session.switch_embodiment("robot", by="person").done

    lines = [r.getMessage() for r in caplog.records]
    phases = [
        "Switching to robot (asked by the person)",
        "Getting robot ready",
        "Switch plan:",
        "robot started",
        "Deactivating laptop",
        "Activating robot",
        "Your body is now robot.",
    ]
    found = [
        next(i for i, line in enumerate(lines) if line.startswith(phase))
        for phase in phases
    ]
    assert found == sorted(found)


# --- The plan ----------------------------------------------------------------------------------


def test_the_plan_says_what_would_change_and_changes_nothing(session: Session) -> None:
    setup = Setup(session)
    assert session.prepare_embodiment("robot").done
    plan = session.plan_embodiment_switch("robot")
    assert plan.ok, plan.problems
    assert plan.source == "laptop" and plan.target == "robot"
    assert plan.activated == ("robot.speech", "robot.actions")
    assert plan.suspended == {
        "speech": "needs a speaker; robot has none",
    }
    assert plan.rebound == ("hearing",)
    assert plan.kept == ("page",)
    assert plan.output == "robot.speech"
    assert set(plan.commands) == {"listen_harder", "say"}
    # Nothing changed.
    assert session.embodiment_name == "laptop"
    assert _held(session, "speech").activated
    assert setup.ears.rebinds == []


def test_each_problem_of_a_plan_is_a_sentence(session: Session) -> None:
    Setup(session)
    assert session.plan_embodiment_switch("robot").problems == ("robot is not ready",)
    assert session.plan_embodiment_switch("nao").problems == (
        "there is no body named nao",
    )
    plan = session.plan_embodiment_switch("laptop")
    assert plan.done and not plan.ok


def test_the_rules_of_a_plan_over_plain_records() -> None:
    """The kind rule (the body's own wins), a requirement that goes, a capability that cannot
    change body, a refusal, and the output kept when its holder stays."""
    records = [
        CapabilityRecord("laptop.lamp", "lamp", "lamp", body="laptop", activated=True),
        CapabilityRecord("speech", "speech", "speech", activated=True, voice=True),
        CapabilityRecord("notes", "notes", "notes", activated=True, requires=("lamp",)),
        CapabilityRecord(
            "ears", "ears", "ears", activated=True, rebind=True, refusal="dictating"
        ),
        CapabilityRecord("robot.speech", "speech", "speech", body="robot", voice=True),
    ]
    plan = plan_switch(
        "laptop",
        BodyRecord("robot", "ready", ("robot.speech",)),
        records,
        output_holder="speech",
        output_command="say",
    )
    assert plan.deactivated == ("laptop.lamp",)
    assert plan.suspended == {
        "speech": "robot's own speech is on",
        "notes": "needs lamp",
    }
    assert plan.output == "robot.speech"
    assert "say" in plan.commands
    assert plan.problems == ("ears: dictating",)
    assert plan_switch(
        "laptop",
        BodyRecord("robot", "ready", ("robot.speech",)),
        records,
        force=True,
    ).ok

    kept = plan_switch(
        "laptop",
        BodyRecord("robot", "ready", ()),
        [CapabilityRecord("speech", "speech", "speech", activated=True, voice=True)],
        output_holder="speech",
        output_command="say",
    )
    assert kept.kept == ("speech",) and kept.output == "speech"
    assert kept.commands == ()


# --- A switch applied --------------------------------------------------------------------------


def test_a_switch_puts_the_new_body_on_the_agent_and_takes_the_old_one_off(
    session: Session,
) -> None:
    setup = Setup(session)
    session.start()
    assert setup.ears.reads == [setup.laptop.microphone]
    switched: list[EmbodimentSwitch] = []
    changes: list[Change] = []
    session.on_embodiment_switch(switched.append)
    session.on_change(changes.append)

    outcome = session.switch_embodiment("robot", by="person")
    assert outcome.done, outcome.message
    assert outcome.message.startswith("Your body is now robot.")
    assert "Suspended: speech (needs a speaker; robot has none)" in outcome.message
    assert session.embodiment is setup.robot and session.embodiment_name == "robot"
    prompt = setup.prompt()
    assert prompt.startswith(f"{CHARACTER}\n\n{ROBOT_PART}")
    assert LAPTOP_PART not in prompt
    assert "You hear through robot." in prompt
    assert "wave" in setup.agent.commands
    assert setup.agent.output_command_name == "say"
    assert session.output_holder == "robot.speech"
    # The rebound capability is the same object, reading the robot's microphone now, its
    # Command never unregistered.
    assert session.find(Ears) is setup.ears
    assert setup.ears.rebinds == ["robot"]
    assert setup.ears.reads == [setup.laptop.microphone, setup.robot.microphone]
    assert "listen_harder" in setup.agent.commands
    assert _held(session, "speech").suspended == "needs a speaker; robot has none"
    assert not _held(session, "speech").activated
    # The old body exited after its hook; the new one's hook ran.
    assert _wait_until(lambda: setup.laptop.exited)
    assert setup.laptop.hooks[-3:] == ["on_deactivation", "stop", "exit"]
    assert setup.robot.hooks[-2:] == ["start", "on_activation"]
    (event,) = switched
    assert (event.source, event.target, event.by) == ("laptop", "robot", "person")
    assert changes == []
    assert [(b.name, b.state) for b in session.bodies] == [
        ("laptop", "defined"),
        ("robot", "activated"),
    ]


def test_switching_back_resumes_what_was_suspended_and_restores_the_bodys_own(
    session: Session,
) -> None:
    setup = Setup(session)
    session.start()
    assert session.switch_embodiment("robot").done
    assert session.deactivate("robot.actions").done
    outcome = session.switch_embodiment("laptop")
    assert outcome.done, outcome.message
    assert _held(session, "speech").activated
    assert session.output_holder == "speech"
    assert "wave" not in setup.agent.commands
    assert setup.ears.rebinds == ["robot", "laptop"]
    # The laptop was entered again: its devices are read again.
    assert setup.laptop.connects == 2
    # The robot's own actions were off when it was left, and stay off when it comes back.
    assert session.switch_embodiment("robot").done
    assert _held(session, "robot.speech").activated
    assert not _held(session, "robot.actions").activated


def test_a_capability_turned_off_while_suspended_does_not_come_back(
    session: Session,
) -> None:
    Setup(session)
    assert session.switch_embodiment("robot").done
    assert session.deactivate("speech").done
    held = _held(session, "speech")
    assert held.suspended is None and not held.activated
    assert session.switch_embodiment("laptop").done
    assert not _held(session, "speech").activated


def test_activation_refuses_what_cannot_run_with_the_activated_body(
    session: Session,
) -> None:
    Setup(session)
    assert session.prepare_embodiment("robot").done
    outcome = session.activate("robot.actions")
    assert (
        outcome.message
        == "robot.actions is not available: robot is not the activated body"
    )
    assert _held(session, "robot.actions").suspended is None
    assert session.switch_embodiment("robot").done
    assert session.deactivate("speech").done
    outcome = session.activate("speech")
    assert not outcome.done
    assert outcome.message == (
        "speech cannot be turned on with robot: needs a speaker; robot has none"
    )


def test_a_rebind_that_fails_suspends_that_capability_and_the_switch_is_done(
    session: Session,
) -> None:
    setup = Setup(session)
    setup.ears.fail_rebind = "the robot's microphone is busy"
    outcome = session.switch_embodiment("robot")
    assert outcome.done
    assert (
        "hearing: could not change body: the robot's microphone is busy"
        in outcome.message
    )
    held = _held(session, "hearing")
    assert not held.activated
    assert held.suspended == "could not change body: the robot's microphone is busy"
    assert "listen_harder" not in setup.agent.commands
    setup.ears.fail_rebind = None
    assert session.switch_embodiment("laptop").done
    assert _held(session, "hearing").activated
    assert setup.ears.rebinds == ["laptop"]


def _plain_type(broken: list[str] | None = None) -> type[Capability]:
    """A capability type a config can define, over a microphone, with no ``rebind``: built again
    at a switch. Each object it builds is kept in its ``built``; while *broken* holds a reason, a
    build raises it."""

    class Plain(Capability):
        type_name: ClassVar[str | None] = "plain"
        needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}
        built: ClassVar[list[Any]] = []

        def __init__(self, name: str, microphone: MicrophoneDevice) -> None:
            self.microphone = microphone
            self.started = 0
            self.stops = 0
            outer = self

            class _Producer:
                async def start(self, deliver: Any) -> None:
                    outer.started += 1

                async def stop(self) -> None:
                    outer.stops += 1

            async def jot() -> str:
                """Jot down what is heard."""
                return "jotted"

            super().__init__(
                name,
                "Jot",
                entries=(InputEntry("jotted", str, serialize_fn=_text),),
                commands=(jot,),
                instructions="## Jotting\n\nYou jot.",
                producer=_Producer(),
            )

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: Any) -> Any:
            return dict(settings)

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Any:
            if broken:
                raise RuntimeError(broken[0])
            made = cls(name, context.device("microphone", MicrophoneDevice))
            cls.built.append(made)
            return made

    return Plain


def _config_session(
    plain: type[Capability],
) -> tuple[Session, FakeEmbodiment, FakeEmbodiment]:
    """A session from a config of two bodies, the laptop starting, with the definition `plain`
    of *plain* activated: it runs with both, each having a microphone."""
    from tests.fakes import FakeBodyConfig, persona_file
    from wica_interaction.config import (
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )

    definition = CapabilityDefinition("plain", plain, {})
    laptop_config = FakeBodyConfig(
        name="laptop", slots={"microphone": MicrophoneDevice, "speaker": SpeakerDevice}
    )
    robot_config = FakeBodyConfig(name="robot", capabilities=("speech",))
    laptop = FakeEmbodiment(
        display_name="laptop",
        voice=False,
        commands=(),
        devices=("microphone", "speaker"),
    )
    robot = _robot()
    config = WicaInteractionConfig(
        wica=scripted_wica_config([]),
        body=laptop_config,
        capabilities=(definition,),
        base_dir=".",
        persona_file=persona_file(CHARACTER),
        bodies={
            "laptop": BodyDefinition(
                "laptop", None, laptop_config, capabilities=(definition,)
            ),
            "robot": BodyDefinition(
                "robot", None, robot_config, capabilities=(definition,)
            ),
        },
        start="laptop",
        definitions={"plain": definition},
        activated_names=("plain",),
    )
    session = Session.from_config(
        config, embodiments={"laptop": laptop, "robot": robot}
    )
    assert session.wica is not None
    allow_late_commands(session.wica)
    return session, laptop, robot


def test_a_capability_without_rebind_is_built_again_over_the_new_body() -> None:
    plain = _plain_type()
    session, laptop, robot = _config_session(plain)
    try:
        assert session.missing == []
        session.start()
        (first,) = plain.built  # type: ignore[attr-defined]
        assert first.microphone is laptop.microphone
        assert first.started == 1

        assert session.switch_embodiment("robot").done
        old, second = plain.built  # type: ignore[attr-defined]
        assert old is first
        assert first.stops == 1
        assert second.microphone is robot.microphone
        assert second.started == 1
        held = _held(session, "plain")
        assert held.activated
        assert held.capability is second
        assert session.find(plain) is second
        wica = session.wica
        assert wica is not None
        assert "jot" in agent_of(wica).commands
        assert wica.prompt_sections["plain"] == "## Jotting\n\nYou jot."

        # Back to the laptop, entered anew: built a third time, over its microphone.
        assert session.switch_embodiment("laptop").done
        third = plain.built[-1]  # type: ignore[attr-defined]
        assert len(plain.built) == 3  # type: ignore[attr-defined]
        assert third.microphone is laptop.microphone
        assert _held(session, "plain").activated
    finally:
        session.close()


def test_a_capability_whose_build_fails_at_a_switch_is_suspended_and_the_switch_is_done() -> (
    None
):
    broken: list[str] = []
    plain = _plain_type(broken)
    session, _, _ = _config_session(plain)
    try:
        broken.append("the microphone is busy")
        outcome = session.switch_embodiment("robot")
        assert outcome.done
        assert "plain: could not change body: the microphone is busy" in outcome.message
        held = _held(session, "plain")
        assert not held.activated
        assert held.suspended == "could not change body: the microphone is busy"
        wica = session.wica
        assert wica is not None
        assert "jot" not in agent_of(wica).commands
    finally:
        session.close()


def test_a_capability_with_neither_rebind_nor_definition_is_suspended_when_its_body_goes(
    session: Session,
) -> None:
    setup = Setup(session)

    class Stuck(Capability):
        needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}

    assert session.add(Stuck("stuck", "Added in code"))
    reason = "cannot change body: it has no rebind and no definition to build it from"
    assert session.prepare_embodiment("robot").done
    plan = session.plan_embodiment_switch("robot")
    assert plan.ok
    assert plan.suspended["stuck"] == reason
    assert session.switch_embodiment("robot").done
    assert _held(session, "stuck").suspended == reason
    assert session.deactivate("stuck").done
    assert session.activate("stuck").message == (
        f"stuck cannot be turned on with robot: {reason}"
    )
    assert setup.ears.rebinds == ["robot"]


class PlainAgent(FakeExternalAgent):
    """The fake agent without ``change_embodiment``: built again at a switch. While ``broken``
    holds a reason, building one raises it."""

    change_embodiment = ExternalAgent.change_embodiment  # type: ignore[assignment]
    broken: ClassVar[str | None] = None

    @classmethod
    def from_definition(cls, settings: Any, context: Any) -> FakeExternalAgent:
        if cls.broken is not None:
            raise RuntimeError(cls.broken)
        return cls(settings, context)


def _plain_agent_session(session: Session, **settings: Any) -> FakeEmbodiment:
    """*session* over the laptop and the robot, `PlainAgent` with *settings*, a capability with a
    Command and a section, the agent's own capability, started. Returns the robot."""
    from wica_interaction.config import AgentDefinition

    laptop, robot = _laptop(), _robot()
    session.add_embodiment("laptop", laptop, persona=LAPTOP_PART)
    session.add_embodiment("robot", robot, persona=ROBOT_PART)
    assert session.enter(laptop)
    definition = AgentDefinition(
        "fake_agent", PlainAgent, PlainAgent.parse(settings, None)
    )
    assert session.init_external_agent(definition, persona=CHARACTER)
    agent = session.external_agent
    assert agent is not None

    async def note() -> str:
        """Take a note."""
        return "noted"

    assert session.add(
        Capability(
            "notes", "Notes", commands=(note,), instructions="## Notes\n\nYou note."
        )
    )
    for capability in agent.capabilities():
        assert session.add(capability, section=f"agent.{capability.name}", pinned=True)
    session.start()
    return robot


def test_an_external_agent_without_change_embodiment_is_built_again_over_the_new_body(
    session: Session,
) -> None:
    robot = _plain_agent_session(session, needs=["microphone"])
    old = session.external_agent
    assert isinstance(old, PlainAgent)
    assert old.log == ["start"]

    assert session.switch_embodiment("robot").done
    new = session.external_agent
    assert isinstance(new, PlainAgent)
    assert new is not old
    assert old.log == ["start", "stop"]
    assert new.log == ["start"]
    assert new.devices["microphone"] is robot.microphone
    assert new.persona == f"{CHARACTER}\n\n{ROBOT_PART}"
    assert "note" in new.commands
    assert new.sections["notes"] == "## Notes\n\nYou note."
    held = _held(session, "agent.heard")
    assert held.activated
    wica = session.wica
    assert wica is not None
    assert "agent_heard" in wica.world.keys()  # noqa: SIM118 - a list, not a dict


def test_an_external_agent_that_cannot_be_built_again_is_one_line_and_the_switch_is_done(
    session: Session,
) -> None:
    _plain_agent_session(session, needs=["microphone"])
    old = session.external_agent
    PlainAgent.broken = "no server to reach"
    try:
        assert session.switch_embodiment("robot").done
    finally:
        PlainAgent.broken = None
    assert session.external_agent is old
    assert "Agent: could not change body: no server to reach" in session.missing
    assert session.embodiment_name == "robot"


def test_an_external_agent_that_reads_no_device_is_kept_as_it_is(
    session: Session,
) -> None:
    _plain_agent_session(session)
    old = session.external_agent
    assert session.switch_embodiment("robot").done
    assert session.external_agent is old
    assert isinstance(old, PlainAgent)
    assert old.log == ["start"]


def test_a_capability_that_refuses_to_be_turned_off_refuses_the_switch(
    session: Session,
) -> None:
    setup = Setup(session)

    class Busy(Capability):
        needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}

        def refuses_deactivation(self) -> str | None:
            return "a dictation is in progress; stop it first"

        async def rebind(self, context: BuildContext) -> None:
            pass

    assert session.add(Busy("dictation", "Dictate"))
    outcome = session.switch_embodiment("robot")
    assert not outcome.done
    assert outcome.message == (
        "cannot switch to robot: dictation: a dictation is in progress; stop it first"
    )
    assert session.embodiment is setup.laptop
    assert _held(session, "speech").activated
    # The robot it prepared for nothing is released: not left connected.
    assert {b.name: b.state for b in session.bodies}["robot"] == "defined"
    assert setup.robot.connects == 1
    assert setup.robot.exited

    # One prepared beforehand, on purpose, stays ready after a refusal.
    assert session.prepare_embodiment("robot").done
    assert not session.switch_embodiment("robot").done
    assert {b.name: b.state for b in session.bodies}["robot"] == "ready"
    assert setup.robot.entered


def test_a_body_with_no_voice_gets_the_fallback(session: Session) -> None:
    setup = Setup(session, robot=_robot(voice=False))
    assert session.switch_embodiment("robot").done
    assert session.output_holder == "page"
    prompt = setup.prompt()
    assert prompt.count(TEXT_ONLY_SECTION.strip().splitlines()[0]) == 1


def test_a_switch_waits_for_the_commands_it_would_disturb(session: Session) -> None:
    started = threading.Event()
    release = threading.Event()

    async def listen_long() -> str:
        """Listen for a long time."""
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return "done"

    script = [
        {"tool_calls": [{"name": "listen_long", "args": {}}]},
        {"text": "<noop/>"},
        {"text": "<noop/>"},
    ]
    setup = Setup(session, script)
    setup.ears.commands = (*setup.ears.commands, listen_long)
    assert session.remove("hearing")
    assert session.add(setup.ears)
    session.start()
    setup.page.submit("go")
    assert started.wait(3)

    # Past the wait, refused, nothing changed.
    outcome = session.switch_embodiment("robot", wait_s=0.2)
    assert not outcome.done
    assert outcome.message == "cannot switch to robot now: still running: listen_long"
    assert session.embodiment is setup.laptop
    assert {b.name: b.state for b in session.bodies}["robot"] == "defined"
    # Started before the wait, then stopped and released by the refusal.
    assert setup.robot.hooks == ["start", "stop", "exit"]

    # Applied once it has ended.
    done: list[Any] = []
    thread = threading.Thread(
        target=lambda: done.append(session.switch_embodiment("robot", wait_s=5))
    )
    thread.start()
    time.sleep(0.3)
    assert session.embodiment is setup.laptop
    release.set()
    thread.join(5)
    assert done and done[0].done
    assert session.embodiment is setup.robot


def test_force_cancels_what_the_switch_would_wait_for(session: Session) -> None:
    started = threading.Event()
    cancelled = threading.Event()

    async def listen_long() -> str:
        """Listen for a long time."""
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "done"

    setup = Setup(
        session,
        [{"tool_calls": [{"name": "listen_long", "args": {}}]}, {"text": "<noop/>"}],
    )
    setup.ears.commands = (*setup.ears.commands, listen_long)
    assert session.remove("hearing")
    assert session.add(setup.ears)
    session.start()
    setup.page.submit("go")
    assert started.wait(3)
    assert session.switch_embodiment("robot", force=True).done
    assert cancelled.wait(3)


def test_a_command_of_a_kept_capability_is_not_waited_for(session: Session) -> None:
    started = threading.Event()

    async def think() -> str:
        """Think for a long time."""
        started.set()
        await asyncio.sleep(30)
        return "done"

    setup = Setup(
        session,
        [{"tool_calls": [{"name": "think", "args": {}}]}, {"text": "<noop/>"}],
    )
    assert session.add(Capability("thinking", "Think", commands=(think,)))
    session.start()
    setup.page.submit("go")
    assert started.wait(3)
    assert session.switch_embodiment("robot", wait_s=0.2).done


def test_the_hooks_run_in_order_and_one_that_fails_does_not_undo_the_switch(
    session: Session,
) -> None:
    setup = Setup(session)
    session.start()
    assert setup.laptop.hooks == ["start", "on_activation"]
    setup.laptop.hook_fault = "the lamp is broken"
    assert session.switch_embodiment("robot").done
    assert _wait_until(lambda: "exit" in setup.laptop.hooks)
    assert setup.laptop.hooks == [
        "start",
        "on_activation",
        "on_deactivation",
        "stop",
        "exit",
    ]
    assert session.embodiment is setup.robot


def test_close_exits_every_entered_body(session: Session) -> None:
    setup = Setup(session)
    session.start()
    assert session.prepare_embodiment("robot").done
    session.close()
    assert setup.robot.exited and setup.laptop.exited
    assert setup.laptop.hooks[-3:] == ["on_deactivation", "stop", "exit"]


def test_a_second_switch_asked_during_one_is_refused(session: Session) -> None:
    gate = threading.Event()
    robot = _robot()
    original = robot.connect

    async def slow_connect() -> None:
        await asyncio.to_thread(gate.wait, 5)
        await original()

    robot.connect = slow_connect  # type: ignore[method-assign]
    Setup(session, robot=robot)
    first: list[Any] = []
    thread = threading.Thread(
        target=lambda: first.append(session.switch_embodiment("robot"))
    )
    thread.start()
    assert _wait_until(
        lambda: any(b.state == "preparing" for b in session.bodies), timeout=2
    )
    second = session.switch_embodiment("robot")
    assert second.message == "another switch is in progress"
    # Activation still works while the body gets ready.
    assert session.deactivate("speech").done
    gate.set()
    thread.join(5)
    assert first and first[0].done


@pytest.mark.parametrize(
    ("name", "done", "expected"),
    [
        ("laptop", True, "laptop is already your body"),
        ("nao", False, "there is no body named nao"),
    ],
)
def test_each_refused_switch_says_why(
    session: Session, name: str, done: bool, expected: str
) -> None:
    Setup(session)
    outcome = session.switch_embodiment(name)
    assert (outcome.done, outcome.message) == (done, expected)


def test_an_unavailable_body_says_why(session: Session) -> None:
    Setup(session)
    session.unavailable_bodies["nao"] = "the naoqi extra is not installed"
    outcome = session.switch_embodiment("nao")
    assert outcome.message == "nao is not available: the naoqi extra is not installed"


# --- With an external agent --------------------------------------------------------------------


def test_an_external_agent_is_asked_and_changes_body(session: Session) -> None:
    laptop, robot = _laptop(), _robot()
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    assert session.enter(laptop)
    assert session.init_external_agent(fake_agent(needs=["microphone"]))
    agent = session.external_agent
    assert isinstance(agent, FakeExternalAgent)
    agent.refused_bodies["robot"] = "the server cannot hear a robot"
    outcome = session.switch_embodiment("robot")
    assert outcome.message == "cannot switch to robot: the server cannot hear a robot"
    agent.refused_bodies.clear()
    assert session.switch_embodiment("robot").done
    assert agent.moved == [("robot", True)]
    assert agent.devices["microphone"] is robot.microphone


def test_an_external_agent_that_needs_a_slot_refuses_a_body_without_it(
    session: Session,
) -> None:
    laptop, robot = _laptop(), _robot()
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    assert session.enter(laptop)
    assert session.init_external_agent(fake_agent(needs=["speaker"]))
    outcome = session.switch_embodiment("robot")
    assert outcome.message == (
        "cannot switch to robot: the agent needs a speaker; robot has none activated"
    )


# --- A reply the external agent says itself -----------------------------------------------------


class SpeakingAgent(FakeExternalAgent):
    """An external agent that says its replies itself, on the body's speaker, as the realtime
    agent does in audio: no capability holds the voice, its replies run as `say`."""

    @property
    def current_reply_mode(self) -> Literal["audio", "text"]:
        return "audio"

    @property
    def output_command_name(self) -> str | None:
        return "say"


def test_the_plan_waits_for_the_agents_own_voice_whenever_it_says_the_replies() -> None:
    records = [CapabilityRecord("thinking", "thinking", "thinking", activated=True)]
    target = BodyRecord("robot", "ready")
    said_by_agent = plan_switch(
        "laptop", target, records, output_command="say", agent_voice=True
    )
    assert said_by_agent.commands == ("say",)
    # Handed to the output Command of a capability that stays, it is not waited for.
    assert plan_switch("laptop", target, records, output_command="say").commands == ()


def test_a_switch_waits_for_a_reply_the_external_agent_is_saying(
    session: Session,
) -> None:
    laptop, robot = _laptop(), _robot()
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    assert session.enter(laptop)
    settings = FakeExternalAgent.parse({"needs": ["microphone"]}, None)
    assert session.init_external_agent(
        AgentDefinition("fake_agent", SpeakingAgent, settings)
    )
    session.start()
    wica = session.wica
    assert wica is not None
    key = "agent:command:reply1"

    def reply(state: Literal["running", "complete"]) -> None:
        async def write() -> None:
            if not wica.world.is_registered(key):
                wica.world.register(
                    key, CommandExecution, serialize_fn=lambda value, previous: []
                )
            wica.world.update(key, CommandExecution("say", {"text": ""}, state))

        asyncio.run_coroutine_threadsafe(write(), session.loop).result(3)

    # "I am switching to the robot" is being said on the laptop's speaker.
    reply("running")
    assert session.prepare_embodiment("robot").done
    assert session.plan_embodiment_switch("robot").commands == ("say",)
    outcome = session.switch_embodiment("robot", wait_s=0.2)
    assert outcome.message == "cannot switch to robot now: still running: say"
    assert session.embodiment is laptop

    # Said whole, the switch goes through.
    reply("complete")
    assert session.switch_embodiment("robot").done
    assert session.embodiment is robot


# --- Closing during a preparation or a switch ---------------------------------------------------


def _slow_robot(gate: threading.Event) -> FakeEmbodiment:
    """A robot whose connection waits for *gate*."""
    robot = _robot()
    original = robot.connect

    async def slow_connect() -> None:
        await asyncio.to_thread(gate.wait, 5)
        await original()

    robot.connect = slow_connect  # type: ignore[method-assign]
    return robot


def _in_thread(call: Any) -> tuple[threading.Thread, list[Any]]:
    result: list[Any] = []
    # A daemon: a call that never returns fails its test instead of holding the run open.
    thread = threading.Thread(target=lambda: result.append(call()), daemon=True)
    thread.start()
    return thread, result


def test_close_during_a_preparation_waits_for_it_and_leaves_the_body_exited() -> None:
    session = Session()
    gate = threading.Event()
    robot = _slow_robot(gate)
    Setup(session, robot=robot)
    switching, outcome = _in_thread(lambda: session.switch_embodiment("robot"))
    assert _wait_until(lambda: any(b.state == "preparing" for b in session.bodies))

    closing, _ = _in_thread(session.close)
    time.sleep(0.2)
    assert closing.is_alive()  # waiting for the preparation, nothing torn down yet
    gate.set()
    closing.join(10)
    switching.join(10)
    assert not closing.is_alive()
    assert outcome[0].message == "the session is closed"
    # Entered behind close's back, it was exited again: no robot left connected.
    assert robot.connects == 1 and robot.exited and not robot.entered


def test_close_cancels_a_preparation_that_does_not_end_and_exits_the_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("wica_interaction.session._SETTLE_TIMEOUT_S", 0.2)
    session = Session()
    robot = _robot()

    async def hung_connect() -> None:
        await asyncio.sleep(3600)

    robot.connect = hung_connect  # type: ignore[method-assign]
    Setup(session, robot=robot)
    preparing, outcome = _in_thread(lambda: session.prepare_embodiment("robot"))
    assert _wait_until(lambda: any(b.state == "preparing" for b in session.bodies))

    started = time.monotonic()
    session.close()
    preparing.join(5)
    assert time.monotonic() - started < 5
    assert outcome[0].message == "the session is closed"
    # What a cut connection may have opened is closed.
    assert robot.hooks == ["exit"]


def test_close_during_a_switch_lets_it_end_before_tearing_down() -> None:
    session = Session()
    gate = threading.Event()
    robot = _robot()
    original = robot.start

    async def slow_start() -> None:
        await asyncio.to_thread(gate.wait, 5)
        await original()

    robot.start = slow_start  # type: ignore[method-assign]
    setup = Setup(session, robot=robot)
    session.start()
    switching, outcome = _in_thread(lambda: session.switch_embodiment("robot"))
    assert _wait_until(
        lambda: {b.name: b.state for b in session.bodies}["robot"] == "ready"
    )

    closing, _ = _in_thread(session.close)
    time.sleep(0.2)
    gate.set()
    switching.join(10)
    closing.join(10)
    assert outcome[0].done, outcome[0].message
    # The switch ended whole, then close tore down the body it left: never one in the middle.
    assert setup.laptop.hooks[-3:] == ["on_deactivation", "stop", "exit"]
    assert robot.hooks[-3:] == ["on_deactivation", "stop", "exit"]
    assert robot.exited and setup.laptop.exited


def test_a_switch_or_a_preparation_asked_once_closed_is_refused() -> None:
    session = Session()
    setup = Setup(session)
    session.close()
    assert session.switch_embodiment("robot").message == "the session is closed"
    assert session.prepare_embodiment("robot").message == "the session is closed"
    assert setup.robot.connects == 0


# --- Releasing a body -----------------------------------------------------------------------------


def test_a_body_is_not_released_during_a_switch_nor_while_it_gets_ready(
    session: Session,
) -> None:
    gate = threading.Event()
    robot = _slow_robot(gate)
    Setup(session, robot=robot)

    preparing, _ = _in_thread(lambda: session.prepare_embodiment("robot"))
    assert _wait_until(lambda: any(b.state == "preparing" for b in session.bodies))
    outcome = session.release_embodiment("robot")
    assert outcome.message == "cannot release robot: it is getting ready"
    gate.set()
    preparing.join(5)
    assert session.release_embodiment("robot").message == "robot is stopped"

    gate.clear()
    switching, switched = _in_thread(lambda: session.switch_embodiment("robot"))
    assert _wait_until(lambda: any(b.state == "preparing" for b in session.bodies))
    outcome = session.release_embodiment("robot")
    assert outcome.message == "cannot release robot: a switch is in progress"
    gate.set()
    switching.join(5)
    assert switched[0].done
    assert session.embodiment is robot and not robot.exited


# --- Definitions for some bodies only (specs/embodiment-switch.md) -----------------------------


def _tone_type() -> type[Capability]:
    """A voice a config can define, of kind `tone`, reading no device; what each object said is
    kept on it."""

    class Tone(Capability):
        type_name: ClassVar[str | None] = "tone"

        def __init__(self, name: str) -> None:
            self.said: list[str] = []

            async def say(text: OutputStream) -> str:
                """Speak aloud."""
                self.said.append(await text.read())
                return "OK"

            super().__init__(name, "A voice", output=say)

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: Any) -> Any:
            return dict(settings)

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Any:
            return cls(name)

    return Tone


def _note_type() -> type[Capability]:
    """A capability a config can define, reading no device, with a Command."""

    class Note(Capability):
        type_name: ClassVar[str | None] = "note"

        def __init__(self, name: str) -> None:
            async def note() -> str:
                """Take a note."""
                return "noted"

            super().__init__(name, "Notes", commands=(note,))

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: Any) -> Any:
            return dict(settings)

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Any:
            return cls(name)

    return Note


def _a_voice_per_body(*, robot_voice_on: bool = True) -> Session:
    """A session from a config of two bodies, the laptop starting, every definition activated
    (`robot_voice` only when *robot_voice_on*): `laptop_voice` is for the laptop, `robot_voice`
    for the robot, `notes` for both."""
    from tests.fakes import FakeBodyConfig, persona_file
    from wica_interaction.config import (
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )

    tone, note = _tone_type(), _note_type()
    laptop_voice = CapabilityDefinition("laptop_voice", tone, {}, ("laptop",))
    robot_voice = CapabilityDefinition("robot_voice", tone, {}, ("robot",))
    notes = CapabilityDefinition("notes", note, {})
    laptop_config = FakeBodyConfig(name="laptop")
    robot_config = FakeBodyConfig(name="robot")
    config = WicaInteractionConfig(
        wica=scripted_wica_config([]),
        body=laptop_config,
        capabilities=(laptop_voice, notes),
        unavailable={} if robot_voice_on else {"robot_voice": "is for robot"},
        base_dir=".",
        persona_file=persona_file(CHARACTER),
        bodies={
            "laptop": BodyDefinition(
                "laptop",
                None,
                laptop_config,
                capabilities=(laptop_voice, notes),
                suspended={"robot_voice": "is for robot"} if robot_voice_on else {},
                unavailable={} if robot_voice_on else {"robot_voice": "is for robot"},
            ),
            "robot": BodyDefinition(
                "robot",
                None,
                robot_config,
                capabilities=(robot_voice, notes) if robot_voice_on else (notes,),
                ready=() if robot_voice_on else (robot_voice,),
                suspended={"laptop_voice": "is for laptop"},
            ),
        },
        start="laptop",
        definitions={
            "laptop_voice": laptop_voice,
            "robot_voice": robot_voice,
            "notes": notes,
        },
        activated_names=("laptop_voice", "robot_voice", "notes")
        if robot_voice_on
        else ("laptop_voice", "notes"),
    )
    robot = FakeEmbodiment(
        display_name="robot", devices=("microphone",), voice=False, commands=()
    )
    session = Session.from_config(
        config, embodiments={"laptop": _laptop(), "robot": robot}
    )
    assert session.wica is not None
    allow_late_commands(session.wica)
    return session


def test_each_body_has_its_own_voice_and_a_definition_for_both_stays() -> None:
    session = _a_voice_per_body()
    try:
        assert session.missing == []
        wica = session.wica
        assert wica is not None
        assert _held(session, "laptop_voice").activated
        assert _held(session, "laptop_voice").embodiments == ("laptop",)
        assert session.output_command_name == "say"
        # Not built with a body it is not for: it waits for the robot.
        assert "robot_voice" not in [h.name for h in session.held]
        assert session.activate("robot_voice").message == (
            "robot_voice is not available: is for robot"
        )
        notes = _held(session, "notes").capability

        assert session.prepare_embodiment("robot").done
        assert _held(session, "robot_voice").suspended == "is for robot"
        plan = session.plan_embodiment_switch("robot")
        assert plan.suspended == {"laptop_voice": "is for laptop"}
        assert plan.resumed == ("robot_voice",)
        assert "notes" in plan.kept
        assert plan.output == "robot_voice"

        assert session.switch_embodiment("robot").done
        assert _held(session, "laptop_voice").suspended == "is for laptop"
        assert _held(session, "robot_voice").activated
        assert _held(session, "notes").capability is notes
        assert _held(session, "notes").activated
        assert "note" in agent_of(wica).commands
        assert session.activate("laptop_voice").message == (
            "laptop_voice cannot be turned on with robot: is for laptop"
        )

        assert session.switch_embodiment("laptop").done
        assert _held(session, "laptop_voice").activated
        assert _held(session, "robot_voice").suspended == "is for robot"
        assert _held(session, "notes").activated
    finally:
        session.close()


def test_a_capability_added_for_some_bodies_is_suspended_with_the_others(
    session: Session,
) -> None:
    setup = Setup(session)

    async def greet() -> str:
        """Greet the person."""
        return "greeted"

    assert session.add(
        Capability("greeting", "Greet", commands=(greet,)), embodiments=["robot"]
    )
    assert _held(session, "greeting").suspended == "is for robot"
    assert "greet" not in setup.agent.commands
    assert session.prepare_embodiment("robot").done
    assert session.switch_embodiment("robot").done
    assert _held(session, "greeting").activated
    assert "greet" in setup.agent.commands
    assert session.switch_embodiment("laptop").done
    assert _held(session, "greeting").suspended == "is for robot"
    assert "greet" not in setup.agent.commands


def test_a_definition_for_another_body_that_is_off_cannot_be_turned_on_until_that_body_is_used() -> (
    None
):
    """Off and for the robot, `robot_voice` is unavailable with the laptop, also once the robot is
    ready and it is built: not in the catalog, refused with its reason. With the robot activated
    it is ready to turn on."""
    from wica_interaction.capabilities.self_setup.capability import (
        SelfSetupCapability,
    )

    session = _a_voice_per_body(robot_voice_on=False)
    try:
        setup = SelfSetupCapability(session)
        assert session.add(setup)
        assert session.unavailable["robot_voice"] == "is for robot"
        assert session.prepare_embodiment("robot").done
        held = _held(session, "robot_voice")
        assert not held.activated and held.suspended is None
        assert held.unavailable == "is for robot"
        assert "robot_voice" not in setup.catalog()
        assert session.activate("robot_voice").message == (
            "robot_voice cannot be turned on with laptop: is for robot"
        )

        assert session.switch_embodiment("robot").done
        assert _held(session, "robot_voice").unavailable is None
        off = setup.catalog().split("Off, ready to turn on:")[1]
        assert "- robot_voice:" in off
        # Off and for the laptop, the laptop's voice is now the unavailable one.
        assert session.deactivate("laptop_voice").done
        assert _held(session, "laptop_voice").unavailable == "is for laptop"
    finally:
        session.close()


@pytest.mark.parametrize(
    ("embodiments", "line"),
    [
        (["robto"], "greeting: there is no body named 'robto'"),
        ([], "greeting: 'embodiments' names no body; leave it out for every body"),
    ],
    ids=["unknown-body", "empty"],
)
def test_the_bodies_a_capability_is_added_for_are_checked(
    session: Session, embodiments: list[str], line: str
) -> None:
    Setup(session)
    assert not session.add(Capability("greeting", "Greet"), embodiments=embodiments)
    assert session.missing[-1] == line
    assert "greeting" not in [h.name for h in session.held]
