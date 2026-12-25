"""Functional tests for the speaker kind and playing a stream (specs/device.md)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from tests.fakes import (
    FakeSpeakerDevice,
)
from wica_interaction.speaker_device import SpeakerDevice


def test_a_speaker_without_a_sink_plays_through_a_voices_own_player() -> None:
    speaker = SpeakerDevice()
    assert speaker.sink is None and speaker.output_device is None
    speaker.bind_rate(44100)  # nothing to bind without a sink
    assert speaker.output_latency is None


class _Sink:
    """A sink recording what it is fed, and whether it was drained."""

    def __init__(self) -> None:
        self.fed: list[bytes] = []
        self.drained = False

    def feed(self, chunk: bytes) -> None:
        self.fed.append(chunk)

    def drain(self) -> None:
        self.drained = True


def test_a_speaker_with_a_sink_plays_a_stream_through_it_at_its_rate() -> None:
    sink = _Sink()
    speaker = FakeSpeakerDevice(sink=sink)

    async def chunks() -> AsyncIterator[bytes]:
        yield b"\x01\x00\x02\x00"
        yield b""
        yield b"\x03\x00"

    asyncio.run(speaker.play_stream(chunks(), 16000))
    assert sink.fed == [b"\x01\x00\x02\x00", b"\x03\x00"]
    assert sink.drained and speaker.bound == [16000]


def test_a_speaker_that_can_play_no_stream_says_so() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"\x01\x00"

    with pytest.raises(NotImplementedError):
        asyncio.run(SpeakerDevice().play_stream(chunks(), 16000))
