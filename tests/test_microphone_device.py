"""Functional tests for the microphone kind: its format and its mute (specs/device.md)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from tests.fakes import (
    FakeAudioSource,
    FakeMicrophoneDevice,
)
from wica_interaction.microphone_device import AudioFormat, MicrophoneDevice


def test_a_microphone_leaves_what_it_captures_to_its_devices() -> None:
    with pytest.raises(NotImplementedError):
        MicrophoneDevice().source(AudioFormat())


_LINEAR16 = AudioFormat(sample_rate=16000, channels=1, encoding="linear16")


_MULAW = AudioFormat(sample_rate=8000, channels=1, encoding="mulaw")


async def _read(queue: asyncio.Queue[bytes]) -> bytes:
    return await asyncio.wait_for(queue.get(), timeout=1)


def test_a_muted_microphone_gives_silence_of_the_same_length() -> None:
    async def scenario() -> None:
        captured = FakeAudioSource(_LINEAR16)
        microphone = FakeMicrophoneDevice(captured)
        source = microphone.source(AudioFormat())
        assert getattr(source, "audio_format", None) == _LINEAR16
        queue = source.start()

        captured.feed(b"\x01\x02\x03\x04")
        assert await _read(queue) == b"\x01\x02\x03\x04"
        microphone.muted = True
        captured.feed(b"\x05\x06\x07\x08\x09\x0a")
        assert await _read(queue) == b"\x00" * 6
        microphone.muted = False
        captured.feed(b"\x0b\x0c")
        assert await _read(queue) == b"\x0b\x0c"

        source.stop()
        assert captured.stops == 1
        # Read again, by the same source: it feeds again.
        queue = source.start()
        captured.feed(b"\x0d\x0e")
        assert await _read(queue) == b"\x0d\x0e"
        source.stop()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("declared", "preferred"),
    [(_MULAW, _LINEAR16), (None, _MULAW)],
    ids=["what-the-source-declares", "else-what-was-asked"],
)
def test_mulaw_silence_is_not_the_zero_byte(
    declared: AudioFormat | None, preferred: AudioFormat
) -> None:
    async def scenario() -> None:
        captured = FakeAudioSource(declared)
        microphone = FakeMicrophoneDevice(captured)
        microphone.muted = True
        source = microphone.source(preferred)
        queue = source.start()
        captured.feed(b"\x10\x20\x30")
        assert await _read(queue) == b"\xff\xff\xff"
        source.stop()

    asyncio.run(scenario())


def test_two_that_read_one_microphone_are_muted_together() -> None:
    class Shared(MicrophoneDevice):
        def __init__(self) -> None:
            self.captured: list[FakeAudioSource] = []

        def capture(self, preferred: AudioFormat) -> Any:
            self.captured.append(FakeAudioSource(preferred))
            return self.captured[-1]

    async def scenario() -> None:
        microphone = Shared()
        sources = [microphone.source(_LINEAR16) for _ in range(2)]
        queues = [source.start() for source in sources]
        microphone.muted = True
        for captured in microphone.captured:
            captured.feed(b"\x01\x02")
        assert [await _read(queue) for queue in queues] == [b"\x00\x00"] * 2
        for source in sources:
            source.stop()

    asyncio.run(scenario())


def test_a_microphone_that_would_go_around_the_mute_is_refused() -> None:
    with pytest.raises(TypeError, match="write 'capture' instead"):

        class Leaky(MicrophoneDevice):  # pyright: ignore[reportUnusedClass]
            def source(self, preferred: AudioFormat) -> Any:
                return FakeAudioSource()


@pytest.mark.parametrize(
    "wrong", [{"sample_rate": 0}, {"channels": 0}, {"encoding": "opus"}]
)
def test_an_audio_format_that_means_nothing_is_refused(wrong: Any) -> None:
    with pytest.raises(ValueError):
        AudioFormat(**wrong)
