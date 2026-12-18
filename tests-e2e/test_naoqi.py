"""The end-to-end tier on the NAOqi embodiment (specs/e2e.md, "The NAOqi embodiment"): the real app
over a naoqi-sim the bridge's harness starts — Aldebaran's own NAOqi in Docker
(`NAOQI_E2E_SIM_VERSION`): a Nao on 2.1 or 2.8, a Pepper on 2.5. The person's voice is played into
the sim's fake microphone, which also hears the robot's own voice as the robot's does; a person is
a face prop NAOqi's perception detects. The sim has no prop to show a hand photo with, so the hand
scenarios are the other bodies'. The same scenarios run on both robots; what differs is read from
the target (`naoqi_target.robot`): where a face stands, and that a Pepper sees nobody until it is
awake."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

import pytest
import scenarios
from conftest import FakeRealtime, realtime_config, run_realtime
from person import NAOQI_PERSON, Person, SimStage, SimVoice
from support import E2E, agent_of

from wica_interaction.app.system import build_system
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.naoqi.config import NaoqiConfig
from wica_interaction.embodiments.naoqi.embodiment import NaoqiEmbodiment


def test_startup(naoqi: E2E, naoqi_target: Any) -> None:
    scenarios.startup(naoqi)
    # The body is the robot the sim runs, as the robot itself reports it.
    robot = naoqi_target.robot
    assert naoqi.system.wica is not None
    names = set(agent_of(naoqi.system.wica).commands)
    assert naoqi.system.display_name == {"nao": "Nao", "pepper": "Pepper"}[robot]
    assert ("sit_down" in names) == (robot == "nao"), sorted(names)


def test_a_spoken_turn_is_heard_and_answered(naoqi: E2E) -> None:
    scenarios.question(naoqi)


def test_the_robot_does_not_hear_its_own_voice(naoqi: E2E) -> None:
    scenarios.heard_only_the_person(naoqi)


def test_nothing_is_heard_while_muted(naoqi: E2E) -> None:
    scenarios.muted(naoqi)


def test_a_person_arriving_and_leaving_reaches_the_agent(
    naoqi: E2E, naoqi_target: Any
) -> None:
    if naoqi_target.robot == "pepper":
        # A Pepper at rest looks at the floor: it sees nobody until it is asked to wake up.
        scenarios.nao_wake(naoqi)
    scenarios.nao_people(naoqi, NAOQI_PERSON[naoqi_target.robot])


def test_a_reaction_is_played_once_the_motors_are_on(naoqi: E2E) -> None:
    scenarios.nao_reaction(naoqi)


def test_a_touch_on_the_head_reaches_the_agent(naoqi: E2E, naoqi_target: Any) -> None:
    touch = getattr(naoqi_target.sim, "touch", None)
    if touch is None:
        pytest.skip("this naoqi-sim has no touch input")
    scenarios.nao_touch(naoqi, lambda: asyncio.run(touch.tap("Head")))


# --- The realtime agent (specs/realtime-agent.md, "Testing") ----------------------------------------
#
# On the fake realtime server, text replies: the Nao's microphone (silent while it speaks)
# heard by the agent, the reply said by NAOqi's own voice. One NAOqi version is enough: the path is
# the same on the others.

REALTIME_VERSION = "2.8"
REALTIME_QUESTION = "Hello robot, what is your name?"
REALTIME_WITHIN_S = 45.0


def test_realtime_voice_off_the_robot_says_the_reply(
    naoqi_target: Any, tmp_path: Path
) -> None:
    if os.environ.get("NAOQI_E2E_SIM_VERSION", REALTIME_VERSION) != REALTIME_VERSION:
        pytest.skip(
            f"the realtime agent's path is checked on NAOqi {REALTIME_VERSION} only"
        )
    from naoqi_bridge.testing import live_bridge_dict, requires_caps

    requires_caps(naoqi_target, "sim", "audio_inject")
    sim = naoqi_target.sim
    assert sim is not None
    bridge = live_bridge_dict(
        {"audio": {"enabled": True}, "cameras": {"top": {"enabled": True}}}
    )
    bridge["perception"] = {"people": {"enabled": True}}
    # As the template: stop() within the session's teardown bound (specs/naoqi-embodiment.md).
    bridge["state"] = {"restore_at_stop": False}
    fake = FakeRealtime(
        {
            "transcripts": [REALTIME_QUESTION],
            "responses": [{"text": "I am a robot."}],
        }
    )
    try:
        config_path = realtime_config(
            "naoqi.json",
            url=fake.url,
            audio_replies=False,
            values={"embodiments.naoqi.config.bridge": bridge},
            out=tmp_path / "config.json",
        )
        config = WicaInteractionConfig.from_json_file(str(config_path))
        assert isinstance(config.body, NaoqiConfig)
        system = build_system(config, NaoqiEmbodiment(config.body))
        stage = SimStage(sim.props)
        person = Person(None, stage, speak=SimVoice(sim.fake_audio))
        for app in run_realtime(system, person, fake):
            since = app.begin("a question")
            t = time.monotonic()
            app.person.say(REALTIME_QUESTION)
            heard = app.inputs.wait_for(
                "speech_input",
                lambda value: bool(value),
                within=REALTIME_WITHIN_S,
                after=t,
            )
            assert heard is not None, app.inputs.delivered("speech_input")
            app.said(REALTIME_WITHIN_S)
            app.checks(since)
    finally:
        fake.close()
