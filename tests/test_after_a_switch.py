"""Functional tests for what is on after a switch (specs/embodiment-switch.md): the page's mute and
panels on the recognizer in use, one of two definitions of a type, the fallback while an external
agent speaks, an agent leaving a body its `self_setup` is for."""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from collections.abc import Iterator, Mapping
from typing import Any, ClassVar, cast

import pytest
from asr_engine.audio import DEFAULT_AUDIO_FORMAT
from asr_engine.config import ASREngineConfig
from asr_engine.engine import ASREngine

from tests.fakes import (
    FakeASREngine,
    FakeAudioSource,
    FakeEmbodiment,
    FakeMicrophoneDevice,
    agent_of,
    allow_late_commands,
    fake_agent,
    scripted_wica_config,
)
from tests.test_embodiment_switch import (
    CHARACTER,
    Setup,
    _held,
    _laptop,
    _robot,
    _tone_type,
    _wait_until,
)
from wica_interaction.app.system import AppSystem
from wica_interaction.app.ui import entry_display, mute_label, tick_asr, toggle_mute
from wica_interaction.capabilities.hearing.capability import HearingCapability
from wica_interaction.capabilities.page.capability import (
    TEXT_ONLY_SECTION,
    PageCapability,
)
from wica_interaction.capabilities.self_setup.capability import SelfSetupCapability
from wica_interaction.capability import Capability
from wica_interaction.device import MicrophoneDevice
from wica_interaction.embodiment_switch import (
    BodyRecord,
    CapabilityRecord,
    plan_switch,
)
from wica_interaction.session import Session


@pytest.fixture
def session() -> Iterator[Session]:
    built = Session()
    yield built
    built.close()


# --- The mute and the page -----------------------------------------------------------------------


class _Hearings:
    """A laptop and a robot, each heard by a recognizer of its own, and the page over them."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.sources = {"laptop": FakeAudioSource(), "robot": FakeAudioSource()}
        self.bodies = {
            name: FakeEmbodiment(
                display_name=name, mic=source, voice=False, commands=()
            )
            for name, source in self.sources.items()
        }
        for name, body in self.bodies.items():
            session.add_embodiment(name, body)
        assert session.enter(self.bodies["laptop"])
        assert session.init_agent(scripted_wica_config([]), persona=CHARACTER)
        assert session.wica is not None
        allow_late_commands(session.wica)
        self.engines: dict[str, FakeASREngine] = {}
        for name in self.bodies:
            assert session.add(
                self._hearing(name),
                section="hearing" if name == "laptop" else "robot_hearing",
                embodiments=[name],
            )
        assert session.add(PageCapability())
        self.system = AppSystem(
            loop=session.loop,
            display_name="laptop",
            embodiment=self.bodies["laptop"],
            wica=session.wica,
            missing=session.missing,
            session=session,
        )

    def _hearing(self, name: str) -> HearingCapability:
        def engine(config: ASREngineConfig, mic: Any) -> ASREngine:
            built = FakeASREngine()
            built.audio_source = mic
            self.engines[name] = built
            return cast(ASREngine, built)

        return HearingCapability(
            ASREngineConfig.from_dict({"module": {"type": "deepgram"}}),
            microphone=self.bodies[name].microphone,
            engine_factory=engine,
        )

    def heard(self, name: str, chunk: bytes) -> bytes:
        """What *name*'s recognizer reads when *chunk* comes from its microphone."""
        mic = cast(Any, self.engines[name].audio_source)

        async def through() -> bytes:
            queue = mic.start()
            self.sources[name].feed(chunk)
            try:
                return await asyncio.wait_for(queue.get(), 1.0)
            finally:
                mic.stop()

        return asyncio.run_coroutine_threadsafe(through(), self.session.loop).result(2)


def test_the_mute_acts_on_the_recognizer_in_use_after_a_switch(
    session: Session,
) -> None:
    page = _Hearings(session)
    session.start()
    assert session.switch_embodiment("robot").done
    assert _held(session, "robot_hearing").activated

    label, status = toggle_mute(page.system)
    assert label == "Unmute microphone" and "Muted" in status
    assert page.heard("robot", b"\x01\x02") == b"\x00\x00"
    toggle_mute(page.system)
    assert mute_label(page.system) == "Mute microphone"
    assert page.heard("robot", b"\x01\x02") == b"\x01\x02"
    assert page.system.bridge is _held(session, "robot_hearing").capability.bridge


def test_what_comes_on_at_a_switch_is_muted_before_it_starts(session: Session) -> None:
    page = _Hearings(session)
    session.start()
    toggle_mute(page.system)
    # Added once muted: the state is the microphone's, set by the session.
    assert session.remove("robot_hearing")
    late = page._hearing("robot")
    muted_at_start: list[bool] = []
    start = page.engines["robot"].start

    async def watched() -> None:
        muted_at_start.append(page.bodies["robot"].microphone.muted)
        await start()

    page.engines["robot"].start = watched  # type: ignore[method-assign]
    assert session.add(late, section="robot_hearing", embodiments=["robot"])
    assert session.switch_embodiment("robot").done
    assert muted_at_start == [True]
    assert "Muted" in tick_asr(page.system)[1]
    # Back on the laptop, still muted; unmuted there, the robot's is too.
    assert session.switch_embodiment("laptop").done
    assert page.heard("laptop", b"\x05\x06") == b"\x00\x00"
    toggle_mute(page.system)
    assert not page.bodies["robot"].microphone.muted


def test_the_button_is_there_while_the_body_in_use_has_a_microphone(
    session: Session,
) -> None:
    laptop = FakeEmbodiment(display_name="laptop", voice=False, commands=())
    deaf = FakeEmbodiment(
        display_name="deaf", devices=("camera",), voice=False, commands=()
    )
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("deaf", deaf)
    assert not session.can_mute  # no body yet
    assert session.enter(laptop)
    assert session.init_agent(scripted_wica_config([]), persona=CHARACTER)
    session.start()
    assert session.can_mute
    assert session.switch_embodiment("deaf").done
    assert not session.can_mute
    assert session.switch_embodiment("laptop").done
    assert session.can_mute


def test_the_transcript_labels_the_entries_of_a_capability_added_later(
    session: Session,
) -> None:
    from tests.app.test_app_ui import _entry
    from wica_interaction.capability import InputEntry

    page = _Hearings(session)
    display = entry_display(page.system)
    assert display(_entry("wind", "strong")) is None
    entry = InputEntry(
        "wind",
        str,
        serialize_fn=lambda value, previous: [],
        display_fn=lambda value: f"wind: {value}",
    )
    assert session.add(Capability("weather", "Feel the wind", entries=(entry,)))
    shown = display(_entry("wind", "strong"))
    assert shown is not None and shown.label == "wind: strong"


# --- Two definitions of a type -------------------------------------------------------------------


def _voices(
    first: tuple[str, ...] | None, second: tuple[str, ...] | None, *, on: str
) -> list[CapabilityRecord]:
    return [
        CapabilityRecord(
            name,
            name,
            "tone",
            activated=name == on,
            suspended=None if name == on else "is for robot",
            voice=True,
            embodiments=bodies,
        )
        for name, bodies in (("voice", first), ("robot_voice", second))
    ]


@pytest.mark.parametrize(
    ("first", "second", "on", "kept", "why"),
    [
        (None, ("robot",), "voice", "robot_voice", "robot_voice is for robot"),
        (("robot", "a"), ("robot",), "voice", "voice", "voice is on"),
        (("robot", "a"), ("robot",), "robot_voice", "robot_voice", "robot_voice is on"),
    ],
    ids=["the-one-naming-the-body", "both-name-it", "both-name-it-the-other-on"],
)
def test_of_two_definitions_of_a_type_a_switch_keeps_one(
    first: Any, second: Any, on: str, kept: str, why: str
) -> None:
    plan = plan_switch(
        "laptop",
        BodyRecord("robot", "ready"),
        _voices(first, second, on=on),
        output_holder=on,
    )
    other = "voice" if kept == "robot_voice" else "robot_voice"
    assert plan.ok and plan.output == kept
    assert {**plan.suspended, **plan.still_suspended} == {other: why}
    assert kept in (*plan.kept, *plan.resumed)


def test_one_that_lacks_what_it_requires_takes_no_others_place() -> None:
    """The robot's own voice cannot be on without its amplifier: the agent keeps the other."""
    voice, robot_voice = _voices(None, ("robot",), on="voice")
    needy = dataclasses.replace(robot_voice, requires=("amp",))
    plan = plan_switch(
        "laptop", BodyRecord("robot", "ready"), [voice, needy], output_holder="voice"
    )
    assert plan.output == "voice" and "voice" in plan.kept
    assert plan.still_suspended == {"robot_voice": "needs amp"}

    # Also when what it requires goes only once the two are compared.
    amp = CapabilityRecord("amp", "amp", "amp", activated=True, requires=("voice",))
    plan = plan_switch(
        "laptop",
        BodyRecord("robot", "ready"),
        [voice, needy, amp],
        output_holder="voice",
    )
    assert set(plan.kept) == {"voice", "amp"}
    assert set(plan.still_suspended) == {"robot_voice"}


def test_a_listener_that_knows_nothing_of_the_mute_is_muted(session: Session) -> None:
    """A capability of another package reads the body's microphone, and has nothing to do."""
    page = _Hearings(session)
    session.start()
    microphone = page.bodies["laptop"].device("microphone", MicrophoneDevice)
    heard: list[bytes] = []

    class Listening:
        async def start(self, deliver: Any) -> None:
            self.source = microphone.source(DEFAULT_AUDIO_FORMAT)
            queue = self.source.start()

            async def read() -> None:
                while True:
                    heard.append(await queue.get())

            self.task = asyncio.create_task(read())

        async def stop(self) -> None:
            self.task.cancel()
            self.source.stop()

    toggle_mute(page.system)
    assert session.add(Capability("listener", "Listen", producer=Listening()))
    feed = page.sources["laptop"].feed
    session.loop.call_soon_threadsafe(feed, b"\x01\x02")
    assert _wait_until(lambda: heard == [b"\x00\x00"])
    toggle_mute(page.system)
    session.loop.call_soon_threadsafe(feed, b"\x03\x04")
    assert _wait_until(lambda: heard[1:] == [b"\x03\x04"])


@pytest.mark.parametrize("first", [True, False], ids=["the-first-body", "at-a-switch"])
def test_a_microphone_found_as_the_body_connects_is_muted(
    session: Session, first: bool
) -> None:
    class Found(FakeEmbodiment):
        async def connect(self) -> None:
            await super().connect()
            self.found = FakeMicrophoneDevice()
            self.add_device("second_microphone", self.found)

    laptop = FakeEmbodiment(display_name="laptop", voice=False, commands=())
    robot = Found(display_name="robot", voice=False, commands=())
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    session.mute(True)
    if first:
        assert session.enter(robot)
    else:
        assert session.enter(laptop)
        assert session.init_agent(scripted_wica_config([]), persona=CHARACTER)
        session.start()
        assert session.switch_embodiment("robot").done
    assert robot.found.muted and robot.microphone.muted


def test_the_voice_for_the_robot_wins_there_and_the_other_comes_back(
    session: Session,
) -> None:
    laptop = _laptop()
    robot = _robot(voice=False)
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    assert session.enter(laptop)
    assert session.init_agent(scripted_wica_config([]), persona=CHARACTER)
    tone = cast(Any, _tone_type())
    assert session.add(tone("voice"))
    assert session.add(tone("robot_voice"), embodiments=["robot"])

    assert session.switch_embodiment("robot").done
    assert session.output_holder == "robot_voice"
    assert _held(session, "voice").suspended == "robot_voice is for robot"
    assert session.missing == []
    assert session.switch_embodiment("laptop").done
    assert session.output_holder == "voice"
    assert _held(session, "robot_voice").suspended == "is for robot"


# --- The fallback while an external agent speaks -------------------------------------------------


def test_the_fallback_goes_while_the_external_agent_speaks_and_comes_back(
    session: Session,
) -> None:
    laptop, robot = _laptop(), _robot(voice=False, commands=())
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot)
    assert session.enter(laptop)
    assert session.init_external_agent(fake_agent(), persona=CHARACTER)
    agent = cast(Any, session.external_agent)
    modes = {"laptop": "text", "robot": "audio"}
    mode = {"now": "text"}

    async def change(context: Any) -> None:
        mode["now"] = modes[context.embodiment.display_name]

    agent.__class__ = type(
        "Speaking",
        (type(agent),),
        {
            "current_reply_mode": property(lambda self: mode["now"]),
            "change_embodiment": lambda self, context: change(context),
        },
    )
    assert session.add(PageCapability())
    session.start()
    assert agent.sections["page.fallback"] == TEXT_ONLY_SECTION

    assert session.switch_embodiment("robot").done
    assert "page.fallback" not in agent.sections and agent.output is None
    assert session.switch_embodiment("laptop").done
    assert agent.sections["page.fallback"] == TEXT_ONLY_SECTION
    assert agent.output is not None


# --- The Command that asks -----------------------------------------------------------------------


def _switches(session: Session, script: list[dict], **kwargs: Any) -> Setup:
    setup = Setup(session, script, **kwargs)
    owned = SelfSetupCapability(session)
    assert session.add(owned, embodiments=["laptop"])
    return setup


def test_the_agent_leaves_a_body_its_self_setup_is_for(session: Session) -> None:
    setup = _switches(
        session,
        [
            {"tool_calls": [{"name": "switch_embodiment", "args": {"name": "robot"}}]},
            *[{"text": "<noop/>"}] * 4,
        ],
    )
    ended: list[Any] = []
    assert session.wica is not None
    session.wica.on_agent_command_ended.subscribe(ended.append)
    session.start()
    setup.page.submit("go to the robot")
    assert _wait_until(lambda: bool(ended), timeout=5)
    assert session.embodiment is setup.robot
    assert _held(session, "self_setup").suspended == "is for laptop"
    assert "switch_embodiment" not in agent_of(session.wica).commands
    # Its Command was not cut: the agent reads what became of it.
    (result,) = [
        entry.result
        for key in session.wica.world.keys()  # noqa: SIM118
        if key.startswith("agent:command:")
        and (entry := session.wica.world.get(key)).name == "switch_embodiment"
    ]
    assert result.startswith("Your body is now robot.")


def test_the_agent_is_told_of_a_switch_it_cancelled_too_late(session: Session) -> None:
    setup = Setup(session)
    owned = SelfSetupCapability(session)
    assert session.add(owned)
    reached, go = threading.Event(), threading.Event()

    async def hold() -> None:
        reached.set()
        await asyncio.to_thread(go.wait, 5)

    setup.laptop.on_deactivation = hold  # type: ignore[method-assign]
    session.start()
    assert session.wica is not None
    asked = asyncio.run_coroutine_threadsafe(owned._switch("robot"), session.loop)
    assert reached.wait(3)
    asked.cancel()
    go.set()
    world = session.wica.world
    assert _wait_until(lambda: world.get("embodiment_change") is not None)
    said = world.get("embodiment_change")
    assert said.startswith("The switch you cancelled was already being made. Your body")


# --- `before_enter` ------------------------------------------------------------------------------


def test_the_agent_is_told_even_when_it_asks_to_go_back_meanwhile(
    session: Session,
) -> None:
    setup = Setup(session)
    owner = SelfSetupCapability(session)
    assert session.add(owner)
    applying, go = threading.Event(), threading.Event()

    async def hold() -> None:
        applying.set()
        await asyncio.to_thread(go.wait, 5)

    setup.laptop.on_deactivation = hold  # type: ignore[method-assign]
    session.start()
    wica = session.wica
    assert wica is not None
    asked = asyncio.run_coroutine_threadsafe(owner._switch("robot"), session.loop)
    assert applying.wait(3)
    asked.cancel()
    back = asyncio.run_coroutine_threadsafe(owner._switch("laptop"), session.loop)
    assert back.result(3) == "another switch is in progress"
    go.set()
    assert _wait_until(lambda: wica.world.get("embodiment_change") is not None)
    assert "Your body is now robot" in wica.world.get("embodiment_change")


def test_before_enter_runs_only_for_the_bodies_a_definition_is_for() -> None:
    from tests.fakes import FakeBodyConfig, persona_file
    from wica_interaction.config import (
        BodyDefinition,
        CapabilityDefinition,
        WicaInteractionConfig,
    )

    asked: list[str] = []

    class Probe(Capability):
        type_name: ClassVar[str | None] = "probe"

        @classmethod
        def parse(cls, settings: Mapping[str, Any], context: Any) -> Any:
            return dict(settings)

        @classmethod
        async def before_enter(cls, settings: Any, embodiment: Any) -> None:
            asked.append(embodiment.display_name)
            if embodiment.display_name != "robot":
                raise RuntimeError("no robot software on this body")

        @classmethod
        def from_definition(cls, name: str, settings: Any, context: Any) -> Any:
            return cls(name, "Probe")

    probe = CapabilityDefinition("probe", Probe, {}, ("robot",))
    configs = {name: FakeBodyConfig(name=name) for name in ("laptop", "robot")}
    config = WicaInteractionConfig(
        wica=scripted_wica_config([]),
        body=configs["laptop"],
        capabilities=(),
        base_dir=".",
        persona_file=persona_file(CHARACTER),
        unavailable={},
        bodies={
            "laptop": BodyDefinition(
                "laptop", None, configs["laptop"], suspended={"probe": "is for robot"}
            ),
            "robot": BodyDefinition(
                "robot", None, configs["robot"], capabilities=(probe,)
            ),
        },
        start="laptop",
        definitions={"probe": probe},
        activated_names=("probe",),
    )
    session = Session.from_config(
        config, embodiments={"laptop": _laptop(), "robot": _robot()}
    )
    try:
        assert session.missing == []
        assert session.switch_embodiment("robot").done
        assert asked == ["robot"]
        assert _held(session, "probe").activated
    finally:
        session.close()
