"""``RealtimeAgent`` in a session (`agent.py`): built from a config, wired by the session, its
microphone sent to a fake server over a real websocket, its reply said by the session's voice."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import pytest
from wica import WicaConfig

from tests.agents.realtime.harness import until
from tests.fakes import (
    FakeAudioSource,
    FakeEmbodiment,
    FakeMicrophoneDevice,
    FakeSpeakerDevice,
    app_config,
)
from wica_interaction.agents.realtime import RealtimeAgent
from wica_interaction.agents.realtime.fake_server import FakeServer, serve, tone
from wica_interaction.config import AgentDefinition
from wica_interaction.microphone_device import AudioFormat
from wica_interaction.session import Session
from wica_interaction.speech_input import SPEECH_INPUT


class _ServerThread:
    """The fake websocket server on a loop of its own, as a real server would be."""

    def __init__(self, script: dict[str, Any]) -> None:
        self.servers: list[FakeServer] = []
        self.loop = asyncio.new_event_loop()
        self._server = self.loop.run_until_complete(
            serve("127.0.0.1", 0, script, on_server=self.servers.append)
        )
        self.url = (
            f"ws://127.0.0.1:{next(iter(self._server.sockets)).getsockname()[1]}"
            "/v1/realtime"
        )
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        async def closed() -> None:
            self._server.close()
            await self._server.wait_closed()

        asyncio.run_coroutine_threadsafe(closed(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(5)


def test_a_spoken_question_is_heard_answered_and_said_through_the_sessions_voice() -> (
    None
):
    server = _ServerThread(
        {"transcripts": ["What time is it?"], "responses": [{"text": "It is noon."}]}
    )
    source = FakeAudioSource(AudioFormat(sample_rate=48000, channels=1))
    try:
        settings = RealtimeAgent.parse({"server": {"url": server.url}}, None)  # type: ignore[arg-type]
        # The body's own voice speaks the replies: text replies.
        body = FakeEmbodiment(mic=source)
        config = app_config(
            WicaConfig(),
            body=body,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
            persona="You are a clock.",
        )
        session = Session.from_config(config, embodiment=body)
        try:
            assert isinstance(session.external_agent, RealtimeAgent)
            assert session.missing == []
            session.start()
            assert session.missing == []
            # The person speaks at the device's own rate, then stops.
            loud = tone(0.4, 48000)
            for chunk in (loud, bytes(48000 * 2)):
                session.loop.call_soon_threadsafe(source.feed, chunk)

            async def said() -> None:
                await until(lambda: body.said == ["It is noon."], timeout=5.0)

            asyncio.run_coroutine_threadsafe(said(), session.loop).result(10)
            assert session.wica is not None
            assert session.wica.world.get(SPEECH_INPUT) == "What time is it?"
            # Resampled to the protocol's 24 kHz: half the bytes the device gave.
            assert len(server.servers[0].heard) == (len(loud) + 48000 * 2) // 2
            assert "You are a clock." in server.servers[0].instructions
            # The body's Command is the session's tool.
            assert "wave" in [tool["name"] for tool in server.servers[0].tools]
        finally:
            session.close()
    finally:
        server.close()


def _agent(mode: str, *, speaker: bool) -> RealtimeAgent:
    settings = RealtimeAgent.parse(
        {"server": {"url": "ws://x"}, "reply_mode": mode},
        None,  # type: ignore[arg-type]
    )
    return RealtimeAgent(
        settings,
        wica=None,
        microphone=FakeMicrophoneDevice(),
        speaker=FakeSpeakerDevice() if speaker else None,
    )


async def _say(text: str) -> str:
    return text


def test_forced_to_audio_it_refuses_an_output_command() -> None:
    agent = _agent("audio", speaker=True)
    with pytest.raises(ValueError, match="'reply_mode' is \"audio\""):
        agent.set_output_command(_say)
    assert agent.current_reply_mode == "audio"
    assert agent.output_command_name == "say"


def test_forced_to_text_it_stays_in_text_whatever_the_body_has() -> None:
    agent = _agent("text", speaker=True)
    assert agent.current_reply_mode == "text"
    assert agent.output_command_name is None
    agent.set_output_command(_say)
    assert agent.current_reply_mode == "text"
    assert agent.output_command_name == "_say"


def test_in_auto_an_output_command_means_text_and_a_speaker_alone_means_audio() -> None:
    with_speaker = _agent("auto", speaker=True)
    assert with_speaker.current_reply_mode == "audio"  # nothing else speaks
    with_speaker.set_output_command(_say)
    assert with_speaker.current_reply_mode == "text"  # something else does
    with_speaker.set_output_command(None)
    assert with_speaker.current_reply_mode == "audio"
    # Neither an output Command nor a speaker: text, which nobody will hear.
    assert _agent("auto", speaker=False).current_reply_mode == "text"


class _Sink:
    """A speaker's sink recording the audio played through it."""

    def __init__(self) -> None:
        self.fed: list[bytes] = []

    def feed(self, chunk: bytes) -> None:
        self.fed.append(chunk)

    def drain(self) -> None:
        return None


def test_forced_to_audio_the_servers_audio_is_played_on_the_speaker() -> None:
    server = _ServerThread(
        {"transcripts": ["Sing"], "responses": [{"text": "La la la.", "audio_s": 0.4}]}
    )
    source = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    sink = _Sink()
    try:
        settings = RealtimeAgent.parse(
            {"server": {"url": server.url}, "reply_mode": "audio"},
            None,  # type: ignore[arg-type]
        )
        # No voice of the body's own: the server's speaks.
        body = FakeEmbodiment(mic=source, voice=False)
        body.speaker = FakeSpeakerDevice(sink=sink)
        body.remove_device("speaker")
        body.add_device("speaker", body.speaker)
        config = app_config(
            WicaConfig(),
            body=body,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=body)
        try:
            session.start()
            assert session.missing == []
            for chunk in (tone(0.4), bytes(16000 * 2)):
                session.loop.call_soon_threadsafe(source.feed, chunk)
            # The server speaks at the session's rate, the protocol's 24 kHz.
            reply = tone(0.4, 24000)

            async def played() -> None:
                await until(lambda: sum(map(len, sink.fed)) >= len(reply), 5.0)

            asyncio.run_coroutine_threadsafe(played(), session.loop).result(10)
            assert b"".join(sink.fed)[: len(reply)] == reply
            assert body.speaker.bound == [24000]
            assert session.output_command_name == "say"
            # Nobody else teaches the model where it is heard, so the agent does.
            assert "through the fake speaker" in server.servers[0].instructions
        finally:
            session.close()
    finally:
        server.close()


def test_the_latency_view_reads_a_reply_to_speech_from_the_agents_spans() -> None:
    from wica_interaction.latency import LatencyCollector, install_tracing

    collector = LatencyCollector()
    assert install_tracing(collector, environ={}) == []
    server = _ServerThread({"transcripts": ["Hello"], "responses": [{"text": "Hi!"}]})
    source = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    try:
        settings = RealtimeAgent.parse({"server": {"url": server.url}}, None)  # type: ignore[arg-type]
        body = FakeEmbodiment(mic=source)
        config = app_config(
            WicaConfig(),
            body=body,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=body, latency=collector)
        try:
            session.start()
            session.loop.call_soon_threadsafe(source.feed, tone(0.3))
            # The silence comes later, as a person's does: fed at once, the turn could end on the
            # same tick of the wall clock as the speech (15.6 ms on Windows), with no wait to show.
            time.sleep(0.1)
            session.loop.call_soon_threadsafe(source.feed, bytes(16000 * 2))

            async def recorded() -> None:
                await until(lambda: collector.snapshot().records, 5.0)

            asyncio.run_coroutine_threadsafe(recorded(), session.loop).result(10)
            (record,) = collector.snapshot().records
            # The person's speech is the origin: where the server placed its end in the audio sent,
            # turned back into when that audio was captured.
            assert record.trigger == "speech" and record.origin_measured
            assert record.effect_command == "say"
            head = {s.name: s for s in record.steps}
            speaking = head["you speaking"]
            waiting = head["the server confirming the end of your turn"]
            assert (speaking.lane, speaking.kind) == ("You", "work")
            assert (waiting.lane, waiting.kind) == ("Hearing", "wait")
            # The tone lasted 0.3 s; the speech ends at the origin, where the wait begins.
            assert speaking.ended_at == record.origin_at == waiting.started_at
            assert speaking.ended_at is not None
            spoke = (speaking.ended_at - speaking.started_at).total_seconds()
            assert spoke == pytest.approx(0.3, abs=0.02)
            assert head["the server transcribing"].lane == "Hearing"
        finally:
            session.close()
    finally:
        server.close()
        install_tracing(LatencyCollector(), environ={})


def test_in_auto_the_agent_takes_the_bodys_output_command_or_speaks_by_its_speaker() -> (
    None
):
    """The same file, two bodies: one whose `speech` gives an output Command (text replies, said
    by it), one with a speaker and nothing that speaks (the server's audio)."""
    for own_voice, expected in ((True, "text"), (False, "audio")):
        server = _ServerThread(
            {"transcripts": ["Hello"], "responses": [{"text": "Hi.", "audio_s": 0.3}]}
        )
        source = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
        try:
            settings = RealtimeAgent.parse({"server": {"url": server.url}}, None)  # type: ignore[arg-type]
            assert settings.reply_mode == "auto"
            body = FakeEmbodiment(mic=source, voice=own_voice)
            config = app_config(
                WicaConfig(),
                body=body,
                agent=AgentDefinition("realtime", RealtimeAgent, settings),
            )
            session = Session.from_config(config, embodiment=body)
            try:
                agent = session.external_agent
                assert isinstance(agent, RealtimeAgent)
                assert agent.current_reply_mode == expected
                session.start()
                assert session.missing == []
                update = server.servers[0].sent("session.update")[0]["session"]
                detection = update["audio"]["input"]["turn_detection"]
                # In audio the server answers the person itself; in text the agent does.
                assert detection["create_response"] is (expected == "audio")
            finally:
                session.close()
        finally:
            server.close()


def test_text_replies_with_no_output_command_are_a_line_not_a_failure() -> None:
    server = _ServerThread({})
    source = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    try:
        settings = RealtimeAgent.parse(
            {"server": {"url": server.url}, "reply_mode": "text"},
            None,  # type: ignore[arg-type]
        )
        body = FakeEmbodiment(mic=source, voice=False)
        config = app_config(
            WicaConfig(),
            body=body,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=body)
        try:
            session.start()
            line = (
                "Agent: replies are text and no capability gives an output Command: "
                "nobody will hear them"
            )
            assert session.missing == [line]
            assert session.wica is not None and session.wica.is_running
        finally:
            session.close()
    finally:
        server.close()


def test_a_judge_whose_key_is_unset_fails_the_start_with_a_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WICA_TEST_JUDGE_KEY", raising=False)
    server = _ServerThread({})
    try:
        settings = RealtimeAgent.parse(
            {
                "server": {"url": server.url},
                "interrupt_judge": {
                    "provider": "openai-chat-completions-compatible",
                    "model": "default",
                    "base_url": "http://127.0.0.1:1/v1",
                    "api_key_env": "WICA_TEST_JUDGE_KEY",
                },
            },
            None,  # type: ignore[arg-type]
        )
        body = FakeEmbodiment(mic=FakeAudioSource(AudioFormat(16000, 1)))
        config = app_config(
            WicaConfig(),
            body=body,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=body)
        try:
            session.start()
            # WICA's providers read the key, and say which variable is missing.
            (line,) = session.missing
            assert line.startswith("Agent: interrupt judge:")
            assert "WICA_TEST_JUDGE_KEY" in line
        finally:
            session.close()
    finally:
        server.close()


def _wait_for(predicate: Any, timeout: float = 5.0) -> bool:
    """Whether *predicate* held within *timeout*, polled from the test's thread."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def test_at_a_switch_it_reads_the_new_microphone_and_settles_its_reply_mode_again() -> (
    None
):
    """In "auto", one server session over two bodies (specs/embodiment-switch.md, "With an
    external agent"): audio on a body with a speaker and no voice, text on a body whose own voice
    is on, the server told once each time, the microphone followed, the history kept."""
    server = _ServerThread(
        {"transcripts": ["Hello", "Still there?"], "responses": [{"text": "Hi."}]}
    )
    laptop_mic = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    robot_mic = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    try:
        settings = RealtimeAgent.parse({"server": {"url": server.url}}, None)  # type: ignore[arg-type]
        laptop = FakeEmbodiment(mic=laptop_mic, voice=False, display_name="laptop")
        robot = FakeEmbodiment(
            mic=robot_mic, devices=("microphone", "camera"), display_name="robot"
        )
        config = app_config(
            WicaConfig(),
            body=laptop,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=laptop)
        session.add_embodiment("robot", robot)
        try:
            agent = session.external_agent
            assert isinstance(agent, RealtimeAgent)
            session.start()
            assert agent.current_reply_mode == "audio"
            assert agent.engine is not None and "agent.speech" in agent.engine.sections
            fake = server.servers[0]
            before = len(fake.sent("session.update"))

            outcome = session.switch_embodiment("robot")
            assert outcome.done, outcome.message
            assert agent.current_reply_mode == "text"
            assert agent.output_command_name == "say"
            assert "agent.speech" not in agent.engine.sections
            assert robot_mic.starts == 1 and laptop_mic.stops >= 1

            def modes() -> list[bool]:
                return [
                    u["session"]["audio"]["input"]["turn_detection"]["create_response"]
                    for u in fake.sent("session.update")[before:]
                    if "audio" in u["session"]
                ]

            # The update reaches the server's thread a moment after the switch returns.
            assert _wait_for(
                lambda: modes() == [False] and fake.creates_response is False
            )
            assert modes() == [False]
            # The person speaks into the robot: the reply is said by the robot's own voice.
            loud = tone(0.4, 16000)
            for chunk in (loud, bytes(16000 * 2)):
                session.loop.call_soon_threadsafe(robot_mic.feed, chunk)

            async def said() -> None:
                await until(lambda: robot.said == ["Hi."], timeout=5.0)

            asyncio.run_coroutine_threadsafe(said(), session.loop).result(10)

            # The starting body is named after its config.
            assert session.switch_embodiment("fake").done
            assert agent.current_reply_mode == "audio"
            assert _wait_for(lambda: fake.creates_response is True)
            assert "agent.speech" in agent.engine.sections
            # One server session throughout.
            assert len(server.servers) == 1
        finally:
            session.close()
    finally:
        server.close()


def test_forced_to_audio_a_switch_refuses_a_body_without_a_speaker_and_waits_for_its_reply() -> (
    None
):
    """In "audio" the server's voice is the agent's own, on the body's speaker
    (specs/embodiment-switch.md, "With an external agent"): a body with no speaker is refused,
    and a switch to one with a speaker waits for the reply being said."""
    server = _ServerThread({})
    try:
        settings = RealtimeAgent.parse(
            {"server": {"url": server.url}, "reply_mode": "audio"},
            None,  # type: ignore[arg-type]
        )
        laptop = FakeEmbodiment(
            mic=FakeAudioSource(AudioFormat(16000, 1)),
            voice=False,
            display_name="laptop",
        )
        robot = FakeEmbodiment(
            mic=FakeAudioSource(AudioFormat(16000, 1)),
            devices=("microphone", "camera"),
            display_name="robot",
        )
        desk = FakeEmbodiment(
            mic=FakeAudioSource(AudioFormat(16000, 1)), voice=False, display_name="desk"
        )
        config = app_config(
            WicaConfig(),
            body=laptop,
            agent=AgentDefinition("realtime", RealtimeAgent, settings),
        )
        session = Session.from_config(config, embodiment=laptop)
        session.add_embodiment("robot", robot)
        session.add_embodiment("desk", desk)
        try:
            session.start()
            outcome = session.switch_embodiment("robot")
            assert outcome.message == (
                "cannot switch to robot: the agent needs a speaker; robot has none activated"
            )
            assert session.prepare_embodiment("desk").done
            assert "say" in session.plan_embodiment_switch("desk").commands
        finally:
            session.close()
    finally:
        server.close()
