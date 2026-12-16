"""The end-to-end tier on the Reachy Mini embodiment (specs/e2e.md): the real app over the MuJoCo
sim the bridge's harness runs — the cable as the robot's mic, hand photos and the bridge's portraits
as props of its scene, and no echo (the real robot cancels it in hardware). The scenarios are
`scenarios.py`'s, shared with the computer; the people are the robot's alone."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import scenarios
from conftest import FakeRealtime, Realtime, realtime_config, run_realtime
from person import Person, SceneStage
from support import E2E, missing

from wica_interaction.app.system import build_system
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.reachy.config import ReachyConfig
from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment

# The sim must render its camera (the viewer on macOS, EGL on Linux), hold the hand props, and
# have audio; otherwise these skip, or fail under `REACHY_MINI_E2E_REQUIRED_CAPS`.
pytestmark = pytest.mark.requires("audio", "camera", "props:hand")


def test_startup(reachy: E2E) -> None:
    scenarios.startup(reachy)


def test_a_spoken_turn_is_heard_and_answered(reachy: E2E) -> None:
    scenarios.question(reachy)


def test_each_hand_sign_reaches_the_agent(reachy: E2E) -> None:
    scenarios.hand_signs(reachy)


def test_nothing_is_heard_while_muted(reachy: E2E) -> None:
    scenarios.muted(reachy)


@pytest.mark.requires("audio", "camera", "props:face")
def test_people_arriving_coming_close_and_leaving_reach_the_agent(reachy: E2E) -> None:
    scenarios.people(reachy)


@pytest.mark.requires("audio", "camera", "props:face")
def test_an_emotion_does_not_lose_the_person(reachy: E2E) -> None:
    scenarios.a_move_keeps_the_person(reachy)


class TestConversation:
    """One conversation on one running app, a step per test, in order (specs/e2e.md, "The
    conversation")."""

    def test_1_ready(self, reachy_conversation: E2E) -> None:
        scenarios.startup(reachy_conversation)

    def test_2_a_question_is_answered(self, reachy_conversation: E2E) -> None:
        scenarios.question(reachy_conversation)

    def test_3_a_sign_reaches_the_agent(self, reachy_conversation: E2E) -> None:
        scenarios.sign(reachy_conversation)

    def test_4_an_emotion_is_played(self, reachy_conversation: E2E) -> None:
        scenarios.emotion(reachy_conversation)

    def test_5_a_spoken_stop_interrupts(self, reachy_conversation: E2E) -> None:
        scenarios.spoken_stop(reachy_conversation)

    def test_6_a_shown_stop_interrupts(self, reachy_conversation: E2E) -> None:
        scenarios.shown_stop(reachy_conversation)

    def test_7_a_note_is_dictated(self, reachy_conversation: E2E) -> None:
        scenarios.note(reachy_conversation)

    def test_8_the_app_never_heard_itself(self, reachy_conversation: E2E) -> None:
        scenarios.never_heard_itself(reachy_conversation)


# --- The realtime agent (specs/realtime-agent.md, "Testing") ----------------------------------------
#
# On the fake realtime server: the robot's microphone, in its own format, resampled by the agent;
# its reply said by the robot's own voice (text replies) or played on its speaker (on).

REALTIME_QUESTION = "Hello robot, are your motors on?"
REALTIME_WITHIN_S = 30.0


def _realtime(
    devices: Any,
    live_daemon: tuple[str, int],
    sim_scene: Any,
    out: Path,
    *,
    audio_replies: bool,
    script: dict[str, Any],
) -> Iterator[Realtime]:
    from reachy_mini_bridge.testing import robot_options

    if sim_scene is None:
        missing("the sim has no scene")
    sim_scene.clear()
    host, port = live_daemon
    fake = FakeRealtime(script)
    try:
        config_path = realtime_config(
            "reachy.json",
            url=fake.url,
            audio_replies=audio_replies,
            values={"embodiments.reachy.config.robot": robot_options(host, port)},
            out=out / "config.json",
        )
        config = WicaInteractionConfig.from_json_file(str(config_path))
        assert isinstance(config.body, ReachyConfig)
        system = build_system(config, ReachyEmbodiment(config.body))
        person = Person(devices.person_voice, SceneStage(sim_scene))
        yield from run_realtime(system, person, fake)
    finally:
        fake.close()
        sim_scene.clear()


def test_realtime_voice_off_the_robot_says_the_reply_after_running_its_command(
    devices: Any,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path: Path,
) -> None:
    script = {
        "transcripts": [REALTIME_QUESTION],
        "responses": [
            {"tool": {"name": "get_motors_state", "arguments": {}}},
            {"text": "Yes, my motors are on."},
        ],
    }
    for app in _realtime(
        devices, live_daemon, sim_scene, tmp_path, audio_replies=False, script=script
    ):
        since = app.begin("a question, a robot Command")
        t = time.monotonic()
        app.person.say(REALTIME_QUESTION)
        heard = app.inputs.wait_for(
            "speech_input", lambda value: bool(value), within=REALTIME_WITHIN_S, after=t
        )
        assert heard is not None, app.inputs.delivered("speech_input")
        ran = app.run.expect_action(
            "get_motors_state", state="complete", within=REALTIME_WITHIN_S
        )
        assert ran.ok, ran.detail
        app.said(REALTIME_WITHIN_S)
        app.checks(since)


def test_realtime_voice_on_the_servers_reply_plays_on_the_robots_speaker(
    devices: Any,
    live_daemon: tuple[str, int],
    sim_audio: None,
    sim_scene: Any,
    tmp_path: Path,
) -> None:
    script = {
        "transcripts": [REALTIME_QUESTION],
        "responses": [{"text": "Yes.", "audio_s": 1.0}],
    }
    for app in _realtime(
        devices, live_daemon, sim_scene, tmp_path, audio_replies=True, script=script
    ):
        since = app.begin("a question, the server's voice")
        t = time.monotonic()
        app.person.say(REALTIME_QUESTION)
        heard = app.inputs.wait_for(
            "speech_input", lambda value: bool(value), within=REALTIME_WITHIN_S, after=t
        )
        assert heard is not None, app.inputs.delivered("speech_input")
        app.said(REALTIME_WITHIN_S)
        app.checks(since)
        session = app.system.session
        assert session is not None and session.external_agent is not None
        assert session.external_agent.error() is None
