"""The realtime agent end to end on the computer (specs/realtime-agent.md, "Testing"): the real app
with the cable as its microphone and the realtime agent in place of WICA's own. By default against
the fake realtime server the package ships, with no model: it proves the wiring. With
`WICA_E2E_REALTIME_URL` set, against that server (a local speech-to-speech server)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    REALTIME_URL_ENV,
    Devices,
    FakeRealtime,
    Realtime,
    realtime_config,
    run_realtime,
)
from person import FileCamera, Person
from support import wait_until
from wica import Content, TextPart

from wica_interaction.app.system import build_system
from wica_interaction.capability import Capability, InputEntry
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.computer.config import ComputerConfig
from wica_interaction.embodiments.computer.embodiment import ComputerEmbodiment
from wica_interaction.speech_input import SPEECH_INPUT

QUESTION = "Hello, what is your name?"
HEARD_WITHIN_S = 20.0
SPOKEN_WITHIN_S = 30.0

# What the fake server answers, in order: the question, the doorbell, then a tool call and the
# reply that follows its completion.
SCRIPT: dict[str, Any] = {
    "transcripts": [QUESTION],
    "responses": [
        {"text": "I am a test agent."},
        {"text": "Someone is at the door."},
        {"tool": {"name": "wave", "arguments": {}}},
        {"text": "I waved."},
    ],
}


def _text(value: Any, previous: Any) -> Content:
    return [TextPart(str(value))] if value else []


class _Room:
    """The test's own capability: a standing entry, a triggering one, and a Command."""

    def __init__(self) -> None:
        self.waved = 0

    async def wave(self) -> str:
        """Wave at the person."""
        self.waved += 1
        return "waved"

    def capability(self) -> Capability:
        return Capability(
            "room",
            "The test's room",
            entries=[
                InputEntry("weather", str, _text),
                InputEntry("doorbell", str, _text, triggers_llm_call=True),
            ],
            commands=[self.wave],
        )


def _computer(
    devices: Devices,
    out: Path,
    *,
    voice_output: bool,
    script: dict[str, Any],
    room: _Room | None = None,
) -> Iterator[Realtime]:
    url = os.environ.get(REALTIME_URL_ENV)
    fake = None if url else FakeRealtime(script)
    try:
        config_path = realtime_config(
            "computer.json",
            url=url or (fake.url if fake is not None else ""),
            voice_output=voice_output,
            values={
                "embodiments.computer.config.microphone.device": devices.mic,
                "embodiments.computer.config.speaker.device": devices.speaker,
                "embodiments.computer.config.audio_processing.echo_cancellation.enabled": (
                    devices.echo is not None
                ),
            },
            out=out / "config.json",
        )
        config = WicaInteractionConfig.from_json_file(str(config_path))
        assert isinstance(config.body, ComputerConfig)
        system = build_system(config, ComputerEmbodiment(config.body))
        person = Person(
            devices.person_voice,
            FileCamera(out / "camera.jpg"),
            devices.echo,
            room_log=out / "room.npz" if devices.echo is not None else None,
        )
        yield from run_realtime(
            system,
            person,
            fake,
            extra=room.capability() if room is not None else None,
        )
    finally:
        if fake is not None:
            fake.close()


ROOM = _Room()


@pytest.fixture(scope="class")
def conversation(
    devices: Devices, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Realtime]:
    out = tmp_path_factory.mktemp("realtime-conversation")
    yield from _computer(devices, out, voice_output=False, script=SCRIPT, room=ROOM)


def _fake(app: Realtime) -> Any:
    """The fake server's session, or a skip against a real server."""
    if app.server is None:
        pytest.skip("reads the fake server's session")
    return app.server.last


def _asked(app: Realtime) -> int:
    session = _fake(app)
    return len(session.sent("response.create"))


class TestTextMode:
    """Voice output off: the replies said by the app's `speech` capability (phonon), one app for
    the four points, in order, observed through WICA's tester."""

    def test_1_a_spoken_question_is_heard_and_answered(
        self, conversation: Realtime
    ) -> None:
        since = conversation.begin("a question")
        t = time.monotonic()
        conversation.person.say(QUESTION)
        heard = conversation.inputs.wait_for(
            SPEECH_INPUT,
            lambda value: isinstance(value, str) and "name" in value.lower(),
            within=HEARD_WITHIN_S,
            after=t,
        )
        assert heard is not None, conversation.inputs.delivered(SPEECH_INPUT)
        conversation.said(SPOKEN_WITHIN_S)
        conversation.checks(since)

    def test_2_a_standing_entry_is_in_the_instructions_and_asks_for_nothing(
        self, conversation: Realtime
    ) -> None:
        session = _fake(conversation)
        since = conversation.begin("a standing entry")
        asked = _asked(conversation)
        assert conversation.system.wica is not None
        conversation.system.wica.world.update("weather", "It is sunny.")
        assert wait_until(lambda: "It is sunny." in session.instructions, 5.0)
        time.sleep(1.0)
        assert _asked(conversation) == asked
        conversation.checks(since)

    def test_3_a_world_event_is_answered(self, conversation: Realtime) -> None:
        since = conversation.begin("a world event")
        assert conversation.system.wica is not None
        conversation.system.wica.world.update("doorbell", "The doorbell rang.")
        conversation.said(SPOKEN_WITHIN_S)
        conversation.checks(since)

    def test_4_a_tool_call_runs_the_command_and_a_reply_follows(
        self, conversation: Realtime
    ) -> None:
        since = conversation.begin("a tool call")
        assert conversation.system.wica is not None
        conversation.system.wica.world.update("doorbell", "The doorbell rang again.")
        waved = conversation.run.expect_action(
            "wave", state="complete", within=SPOKEN_WITHIN_S
        )
        assert waved.ok, waved.detail
        assert ROOM.waved == 1
        conversation.said(SPOKEN_WITHIN_S)
        conversation.checks(since)


def test_voice_output_on_plays_the_servers_reply_on_the_speaker(
    devices: Devices, tmp_path: Path
) -> None:
    script = {
        "transcripts": [QUESTION],
        "responses": [{"text": "I am a test agent.", "audio_s": 1.5}],
    }
    for app in _computer(devices, tmp_path, voice_output=True, script=script):
        since = app.begin("a question, the server's voice")
        t = time.monotonic()
        app.person.say(QUESTION)
        heard = app.inputs.wait_for(
            SPEECH_INPUT, lambda value: bool(value), within=HEARD_WITHIN_S, after=t
        )
        assert heard is not None, app.inputs.delivered(SPEECH_INPUT)
        # Played to its end on the speaker, with no error from the player.
        app.said(SPOKEN_WITHIN_S)
        app.checks(since)
        session = app.system.session
        assert session is not None and session.external_agent is not None
        assert session.external_agent.error() is None
