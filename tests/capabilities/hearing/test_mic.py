"""The relay between the ASR engine and the body's microphone (specs/asr-bridge.md, "The source is
given after the engine"), driven over fake sources on a real event loop, as the engine reads it."""

from __future__ import annotations

import asyncio

import pytest
from asr_engine.audio import AudioFormat as EngineFormat

from tests.fakes import FakeAudioSource
from wica_interaction.capabilities.hearing.mic import MicRelay
from wica_interaction.microphone_device import AudioFormat

_LINEAR16 = AudioFormat(sample_rate=16000, channels=1, encoding="linear16")


def test_the_relay_reads_the_source_given_last_from_its_next_start() -> None:
    async def scenario() -> None:
        relay = MicRelay()
        assert relay.audio_format is None  # nothing given yet
        first, second = FakeAudioSource(_LINEAR16), FakeAudioSource()
        relay.wrap(first)
        # In the engine's own class, the only one it takes.
        assert relay.audio_format == EngineFormat(16000, 1, "linear16")
        queue = relay.start()
        first.feed(b"\x01\x02")
        assert await asyncio.wait_for(queue.get(), 1) == b"\x01\x02"

        # Given another while it runs: the one it started is the one it stops.
        relay.wrap(second)
        assert relay.audio_format is None
        relay.stop()
        assert (first.stops, second.stops) == (1, 0)
        queue = relay.start()
        second.feed(b"\x03\x04")
        assert await asyncio.wait_for(queue.get(), 1) == b"\x03\x04"
        relay.stop()
        assert (first.starts, second.starts, second.stops) == (1, 1, 1)

    asyncio.run(scenario())


def test_a_relay_given_nothing_refuses_to_start() -> None:
    with pytest.raises(ValueError, match="no source"):
        MicRelay().start()
