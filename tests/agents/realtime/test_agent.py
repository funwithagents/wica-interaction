"""``RealtimeAgent`` in a session (`agent.py`): built from a config, wired by the session, its
microphone sent to a fake server over a real websocket, its reply said by the session's voice."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from asr_engine.audio import AudioFormat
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
        # The body's own voice speaks the replies: voice output off.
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


def test_with_voice_output_on_an_output_command_is_refused() -> None:
    settings = RealtimeAgent.parse(
        {"server": {"url": "ws://x"}, "voice_output": True},
        None,  # type: ignore[arg-type]
    )
    agent = RealtimeAgent(
        settings, wica=None, microphone=FakeMicrophoneDevice(), speaker=None
    )

    async def say(text: str) -> str:
        return text

    try:
        agent.set_output_command(say)
    except ValueError as exc:
        assert "voice output is on" in str(exc)
    else:  # pragma: no cover - the assertion above is the test
        raise AssertionError("an output Command was taken with voice output on")
    assert agent.output_command_name == "say"


class _Sink:
    """A speaker's sink recording the audio played through it."""

    def __init__(self) -> None:
        self.fed: list[bytes] = []

    def feed(self, chunk: bytes) -> None:
        self.fed.append(chunk)

    def drain(self) -> None:
        return None


def test_with_voice_output_on_the_servers_audio_is_played_on_the_speaker() -> None:
    server = _ServerThread(
        {"transcripts": ["Sing"], "responses": [{"text": "La la la.", "audio_s": 0.4}]}
    )
    source = FakeAudioSource(AudioFormat(sample_rate=16000, channels=1))
    sink = _Sink()
    try:
        settings = RealtimeAgent.parse(
            {"server": {"url": server.url}, "voice_output": True},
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
            for chunk in (tone(0.3), bytes(16000 * 2)):
                session.loop.call_soon_threadsafe(source.feed, chunk)

            async def recorded() -> None:
                await until(lambda: collector.snapshot().records, 5.0)

            asyncio.run_coroutine_threadsafe(recorded(), session.loop).result(10)
            (record,) = collector.snapshot().records
            # The person's speech is the origin: measured from when they stopped speaking.
            assert record.trigger == "speech" and record.origin_measured
            assert record.effect_command == "say"
            assert next(s.name for s in record.steps) == "the server transcribing"
        finally:
            session.close()
    finally:
        server.close()
        install_tracing(LatencyCollector(), environ={})
