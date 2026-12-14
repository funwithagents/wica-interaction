"""The mutable mic (specs/asr-bridge.md, "Muting the microphone"): driven over a fake source fed
chunk by chunk, on a real event loop, as the engine reads it."""

from __future__ import annotations

import asyncio

import pytest
from asr_engine.audio import AudioFormat

from tests.fakes import FakeAudioSource
from wica_interaction.capabilities.hearing.mic import MutableMic

_LINEAR16 = AudioFormat(sample_rate=16000, channels=1, encoding="linear16")
_MULAW = AudioFormat(sample_rate=8000, channels=1, encoding="mulaw")


async def _read(queue: asyncio.Queue[bytes]) -> bytes:
    return await asyncio.wait_for(queue.get(), timeout=1)


def test_chunks_pass_unchanged_and_come_out_silent_while_muted() -> None:
    async def scenario() -> None:
        source = FakeAudioSource(_LINEAR16)
        mic = MutableMic(source)
        queue = mic.start()

        source.feed(b"\x01\x02\x03\x04")
        assert await _read(queue) == b"\x01\x02\x03\x04"

        mic.muted = True
        source.feed(b"\x05\x06\x07\x08\x09\x0a")
        assert await _read(queue) == b"\x00" * 6  # same length, linear16 silence

        mic.muted = False
        source.feed(b"\x0b\x0c")
        assert await _read(queue) == b"\x0b\x0c"
        mic.stop()

    asyncio.run(scenario())


def test_mulaw_silence_is_not_the_zero_byte() -> None:
    async def scenario() -> None:
        source = FakeAudioSource(_MULAW)
        mic = MutableMic(source)
        queue = mic.start()
        mic.muted = True
        source.feed(b"\x10\x20\x30")
        assert await _read(queue) == b"\xff\xff\xff"
        mic.stop()

    asyncio.run(scenario())


def test_a_source_declaring_nothing_is_silenced_in_the_engines_encoding() -> None:
    async def scenario() -> None:
        source = FakeAudioSource()
        mic = MutableMic(source)
        mic.encoding = "mulaw"  # what the builder sets from the engine
        queue = mic.start()
        mic.muted = True
        source.feed(b"\x10\x20")
        assert await _read(queue) == b"\xff\xff"
        mic.stop()

    asyncio.run(scenario())


def test_stop_then_start_feeds_again() -> None:
    async def scenario() -> None:
        source = FakeAudioSource(_LINEAR16)
        mic = MutableMic(source)
        mic.start()
        mic.stop()
        assert source.stops == 1

        queue = mic.start()
        assert source.starts == 2
        source.feed(b"\x01\x02")
        assert await _read(queue) == b"\x01\x02"
        mic.stop()

    asyncio.run(scenario())


def test_the_declared_format_is_the_wrapped_sources() -> None:
    assert MutableMic(FakeAudioSource(_MULAW)).audio_format == _MULAW
    assert MutableMic(FakeAudioSource()).audio_format is None
    assert MutableMic().audio_format is None


def test_a_mic_built_empty_reads_the_source_it_is_given_before_it_starts() -> None:
    """The source is asked of the microphone device once the recognizer's format is known, so the
    mic is built first and given it after: it declares that source's format, and reads it."""

    async def scenario() -> None:
        mic = MutableMic()
        assert mic.audio_format is None  # nothing given yet
        source = FakeAudioSource(_LINEAR16)
        mic.wrap(source)
        assert mic.audio_format == _LINEAR16

        queue = mic.start()
        mic.muted = True
        source.feed(b"\x01\x02")
        assert await _read(queue) == b"\x00\x00"
        mic.stop()
        assert source.stops == 1

    asyncio.run(scenario())


def test_a_mic_with_nothing_to_open_refuses_to_start() -> None:
    async def scenario() -> None:
        with pytest.raises(ValueError, match="no source"):
            MutableMic().start()

    asyncio.run(scenario())
