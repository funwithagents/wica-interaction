"""Functional tests for a switch that fails or is cut short (specs/embodiment-switch.md,
"Cancelling a switch", "Applying it", "Closing during a switch"): what is left is one body or the
other, whole, and the next switch goes through."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Iterator, Mapping
from typing import Any, ClassVar

import pytest

from tests.fakes import FakeEmbodiment
from tests.test_embodiment_switch import (
    Setup,
    _held,
    _laptop,
    _robot,
    _wait_until,
)
from wica_interaction.capability import BuildContext, Capability
from wica_interaction.session import EmbodimentSwitch, Session


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


def _state(session: Session, name: str) -> str:
    return next(b.state for b in session.bodies if b.name == name)


def _ask(session: Session, name: str = "robot", **kwargs: Any) -> Any:
    """A switch asked from a task on the loop, as a Command asks it: what it returns cancels it."""
    return asyncio.run_coroutine_threadsafe(
        session.aswitch_embodiment(name, by="agent", **kwargs), session.loop
    )


def _cancel(asked: Any) -> None:
    asked.cancel()
    with pytest.raises(concurrent.futures.CancelledError):
        asked.result(1)


def _assert_untouched(session: Session, setup: Setup) -> None:
    """The laptop is the agent's body, everything of it on, and the robot runs nothing."""
    assert session.embodiment is setup.laptop
    assert _state(session, "laptop") == "activated"
    assert _held(session, "hearing").activated and _held(session, "speech").activated
    assert setup.ears.rebinds == []
    assert session.output_holder == "speech"
    assert "wave" not in setup.agent.commands
    assert not setup.robot.running


# --- Cancelled before anything changed -----------------------------------------------------------


def test_cancelled_while_the_body_gets_ready_the_preparation_is_cut_and_the_body_exited(
    session: Session,
) -> None:
    robot = _robot()
    robot.connect_hang = True
    setup = Setup(session, robot=robot)
    session.start()
    asked = _ask(session)
    assert _wait_until(lambda: _state(session, "robot") == "preparing")
    _cancel(asked)
    assert _wait_until(lambda: robot.hooks == ["exit"])
    _assert_untouched(session, setup)
    assert _state(session, "robot") == "defined"

    robot.connect_hang = False
    assert _wait_until(lambda: session.switch_embodiment("robot").done)
    assert session.embodiment is robot


def test_cancelled_while_the_target_starts_it_is_stopped_and_released(
    session: Session,
) -> None:
    robot = _robot()
    robot.start_hang = True
    setup = Setup(session, robot=robot)
    session.start()
    asked = _ask(session)
    assert _wait_until(lambda: robot.hooks == ["start"])
    _cancel(asked)
    assert _wait_until(lambda: robot.hooks == ["start", "stop", "exit"])
    _assert_untouched(session, setup)
    assert _state(session, "robot") == "defined"

    robot.start_hang = False
    assert _wait_until(lambda: session.switch_embodiment("robot").done)


@pytest.mark.parametrize("ready_before", [False, True])
def test_cancelled_while_it_waits_for_a_command_the_target_is_put_back_as_it_was(
    session: Session, ready_before: bool
) -> None:
    started, release = threading.Event(), threading.Event()

    async def listen_long() -> str:
        """Listen for a long time."""
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return "done"

    setup = Setup(
        session,
        [
            {"tool_calls": [{"name": "listen_long", "args": {}}]},
            *[{"text": "<noop/>"}] * 4,
        ],
    )
    setup.ears.commands = (*setup.ears.commands, listen_long)
    assert session.remove("hearing") and session.add(setup.ears)
    session.start()
    if ready_before:
        assert session.prepare_embodiment("robot").done
    setup.page.submit("go")
    assert started.wait(3)
    told: list[EmbodimentSwitch] = []
    session.on_embodiment_switch(told.append)

    asked = _ask(session)
    assert _wait_until(lambda: setup.robot.running)
    _cancel(asked)
    expected = ["start", "stop"] if ready_before else ["start", "stop", "exit"]
    assert _wait_until(lambda: setup.robot.hooks == expected)
    _assert_untouched(session, setup)
    assert _state(session, "robot") == ("ready" if ready_before else "defined")

    release.set()
    assert _wait_until(lambda: session.switch_embodiment("robot").done)
    assert [s.by for s in told] == ["app"]


# --- Cancelled too late --------------------------------------------------------------------------


def test_cancelled_while_a_refused_switch_is_undone_the_target_still_stops(
    session: Session,
) -> None:
    """The stop the cancel cut is asked again: a body said to be ready runs nothing."""
    started, release = threading.Event(), threading.Event()

    async def listen_long() -> str:
        """Listen for a long time."""
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return "done"

    setup = Setup(
        session,
        [
            {"tool_calls": [{"name": "listen_long", "args": {}}]},
            *[{"text": "<noop/>"}] * 4,
        ],
    )
    setup.ears.commands = (*setup.ears.commands, listen_long)
    assert session.remove("hearing") and session.add(setup.ears)
    session.start()
    assert session.prepare_embodiment("robot").done
    stop, stopping = setup.robot.stop, threading.Event()

    async def slow_stop() -> None:
        stopping.set()
        await asyncio.sleep(0.2)
        await stop()

    setup.robot.stop = slow_stop  # type: ignore[method-assign]
    setup.page.submit("go")
    assert started.wait(3)
    try:
        asked = _ask(session, wait_s=0.05)
        assert stopping.wait(3)
        _cancel(asked)
        assert _wait_until(lambda: setup.robot.hooks == ["start", "stop"])
        _assert_untouched(session, setup)
        assert _state(session, "robot") == "ready"
    finally:
        release.set()


@pytest.mark.parametrize("where", ["rebind", "ends"])
def test_cancelled_once_it_is_being_applied_the_switch_ends_whole(
    session: Session, where: str
) -> None:
    setup = Setup(session)
    reached, go = threading.Event(), threading.Event()

    async def hold() -> None:
        reached.set()
        await asyncio.to_thread(go.wait, 5)

    if where == "rebind":
        rebind = setup.ears.rebind

        async def slow_rebind(context: BuildContext) -> None:
            await hold()
            await rebind(context)

        setup.ears.rebind = slow_rebind  # type: ignore[method-assign]
    else:
        setup.laptop.on_deactivation = hold  # type: ignore[method-assign]
    told: list[EmbodimentSwitch] = []
    session.on_embodiment_switch(told.append)
    session.start()

    asked = _ask(session)
    assert reached.wait(3)
    _cancel(asked)
    go.set()
    assert _wait_until(lambda: len(told) == 1)
    assert session.embodiment is setup.robot and setup.robot.running
    assert setup.robot.hooks == ["start", "on_activation"]
    assert setup.laptop.exited and not setup.laptop.running
    assert _held(session, "robot.speech").activated
    assert _held(session, "robot.actions").activated
    assert session.output_holder == "robot.speech"
    assert setup.ears.reads[-1] is setup.robot.microphone
    assert session.switch_embodiment("laptop").done


# --- A ready body whose link dropped -------------------------------------------------------------


def _drops(robot: Any) -> dict[str, bool]:
    """Make *robot* start only over the connection it has: *link*'s "up" goes false when it drops,
    and true again at the next `connect`, unless "gone"."""
    link = {"up": True, "gone": False}
    connect, start = robot.connect, robot.start

    async def connects() -> None:
        if link["gone"]:
            raise RuntimeError("no route to the robot")
        await connect()
        link["up"] = True

    async def starts() -> None:
        if not link["up"]:
            robot.hooks.append("start")
            raise RuntimeError("lost connection")
        await start()

    robot.connect, robot.start = connects, starts
    return link


def test_a_ready_body_whose_link_dropped_is_connected_again_by_the_switch(
    session: Session,
) -> None:
    setup = Setup(session, keep_ready=True)
    link = _drops(setup.robot)
    session.start()
    assert _wait_until(lambda: _state(session, "robot") == "ready")
    link["up"] = False

    outcome = session.switch_embodiment("robot")
    assert outcome.done, outcome.message
    assert setup.robot.connects == 2
    assert setup.robot.hooks[:4] == ["start", "stop", "exit", "start"]
    # What reads the body reads its new entry.
    assert setup.ears.rebinds == ["robot"]
    assert next(b.error for b in session.bodies if b.name == "robot") == ""


def test_a_ready_body_that_cannot_be_reached_again_is_defined_and_tried_anew(
    session: Session,
) -> None:
    setup = Setup(session, keep_ready=True)
    link = _drops(setup.robot)
    session.start()
    assert _wait_until(lambda: _state(session, "robot") == "ready")
    link.update(up=False, gone=True)

    outcome = session.switch_embodiment("robot")
    assert outcome.message == "could not start robot: no route to the robot"
    _assert_untouched(session, setup)
    assert _state(session, "robot") == "defined"
    # "Get ready" does not answer from what it remembers: it connects.
    assert not session.prepare_embodiment("robot").done
    link["gone"] = False
    assert session.prepare_embodiment("robot").done
    assert session.switch_embodiment("robot").done


# --- A device that failed to open ----------------------------------------------------------------


def test_a_device_that_failed_to_open_is_tried_again_at_the_next_entry(
    session: Session,
) -> None:
    setup = Setup(session)
    opens = setup.robot.microphone.open
    busy = {"now": True}

    async def opened() -> None:
        if busy["now"]:
            raise RuntimeError("the microphone is busy")
        await opens()

    setup.robot.microphone.open = opened  # type: ignore[method-assign]
    assert session.prepare_embodiment("robot").done
    line = "robot: microphone: the microphone is busy"
    assert line in session.missing
    assert "hearing" in session.plan_embodiment_switch("robot").suspended

    assert session.release_embodiment("robot").done
    busy["now"] = False
    assert session.prepare_embodiment("robot").done
    assert list(setup.robot.devices) == ["microphone", "camera"]
    assert line not in session.missing
    assert session.switch_embodiment("robot").done
    assert _held(session, "hearing").activated
    assert setup.ears.microphone is setup.robot.microphone


@pytest.mark.parametrize("own_type", [False, True], ids=["any-body", "own-type"])
def test_a_definition_waiting_for_that_device_is_built_at_the_next_entry(
    own_type: bool,
) -> None:
    from tests.fakes import FakeBodyConfig, persona_file, scripted_wica_config
    from wica_interaction.config import (
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )
    from wica_interaction.device import Device
    from wica_interaction.microphone_device import MicrophoneDevice

    class Robo(FakeEmbodiment):
        """A body of a type of its own."""

    Robo.type_name = "robo"  # after the class: built here, never from a config

    class Listener(Capability):
        type_name: ClassVar[str | None] = "listener"
        embodiment: ClassVar[str | None] = "robo" if own_type else None
        needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: Any) -> Any:
            return dict(settings)

        @classmethod
        def from_definition(cls, name: str, settings: Any, context: Any) -> Any:
            context.device("microphone", MicrophoneDevice)
            return cls(name, "Listen")

    listener = CapabilityDefinition("robot_ears", Listener, {}, ("robot",))
    configs = {name: FakeBodyConfig(name=name) for name in ("laptop", "robot")}
    config = WicaInteractionConfig(
        wica=scripted_wica_config([]),
        body=configs["laptop"],
        capabilities=(),
        base_dir=".",
        persona_file=persona_file("A test."),
        unavailable={},
        bodies={
            "laptop": BodyDefinition(
                "laptop",
                None,
                configs["laptop"],
                suspended={"robot_ears": "is for robot"},
            ),
            "robot": BodyDefinition(
                "robot", None, configs["robot"], capabilities=(listener,)
            ),
        },
        start="laptop",
        definitions={"robot_ears": listener},
        activated_names=("robot_ears",),
    )
    robot = Robo(display_name="robot", devices=("microphone", "camera"))
    opens = robot.microphone.open
    busy = {"now": True}

    async def opened() -> None:
        if busy["now"]:
            raise RuntimeError("the microphone is busy")
        await opens()

    robot.microphone.open = opened  # type: ignore[method-assign]
    session = Session.from_config(
        config, embodiments={"laptop": _laptop(), "robot": robot}
    )
    try:
        assert session.prepare_embodiment("robot").done
        name = "robot.robot_ears" if own_type else "robot_ears"
        assert name not in [h.name for h in session.held]
        assert session.release_embodiment("robot").done
        busy["now"] = False
        assert session.switch_embodiment("robot").done
        assert _held(session, name).activated
        # What said it could not be built is over.
        assert name not in session.unavailable
        assert not [line for line in session.missing if "robot_ears" in line]
        assert robot.capabilities_built == 1
        assert [h.name for h in session.held].count("robot.speech") == 1
    finally:
        session.close()


# --- A release cut short -------------------------------------------------------------------------


def test_a_body_whose_release_was_cut_is_exited_before_it_is_entered_again(
    session: Session,
) -> None:
    setup = Setup(session)
    connect, disconnect = setup.robot.connect, setup.robot.disconnect
    steps: list[str] = []
    leaving = threading.Event()

    async def connects() -> None:
        steps.append("connect")
        await connect()

    async def disconnects() -> None:
        leaving.set()
        await asyncio.sleep(0.2)
        await disconnect()
        steps.append("disconnected")

    setup.robot.connect = connects  # type: ignore[method-assign]
    setup.robot.disconnect = disconnects  # type: ignore[method-assign]
    assert session.prepare_embodiment("robot").done
    asked = asyncio.run_coroutine_threadsafe(
        session.arelease_embodiment("robot"), session.loop
    )
    assert leaving.wait(3)
    _cancel(asked)
    assert session.prepare_embodiment("robot").done
    assert steps == ["connect", "disconnected", "connect"]


# --- Closing during a release --------------------------------------------------------------------


def test_close_waits_for_a_release_in_progress() -> None:
    session = Session()
    setup = Setup(session)
    disconnect = setup.robot.disconnect
    leaving = threading.Event()

    async def slow_disconnect() -> None:
        leaving.set()
        await asyncio.sleep(0.5)
        await disconnect()

    setup.robot.disconnect = slow_disconnect  # type: ignore[method-assign]
    assert session.prepare_embodiment("robot").done
    released: list[Any] = []
    asking = threading.Thread(
        target=lambda: released.append(session.release_embodiment("robot"))
    )
    asking.start()
    assert leaving.wait(3)
    session.close()
    asking.join(3)
    assert not asking.is_alive() and released[0].done
    # Once: `close` did not exit it a second time.
    assert setup.robot.hooks == ["exit"]
