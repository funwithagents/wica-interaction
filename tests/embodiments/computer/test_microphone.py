"""Functional tests for the computer's microphone (specs/computer-embodiment.md, "Testing"): the input
device over a scripted stream, and a sound file read for real."""

from __future__ import annotations

import asyncio
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf

from wica_interaction.embodiments.computer.config import AskedFormat, MicrophoneConfig
from wica_interaction.embodiments.computer.microphone import (
    ComputerMicrophoneDevice,
    FileSource,
    InputDeviceSource,
    linear16_to_mulaw,
    read_file_format,
)
from wica_interaction.microphone_device import AudioFormat

_16K = AudioFormat(16000)


class _Input:
    """An input stream the test speaks into."""

    def __init__(self, callback: Callable[..., None], fails: bool = False) -> None:
        self.callback = callback
        self.fails = fails
        self.calls: list[str] = []

    def start(self) -> None:
        self.calls.append("start")
        if self.fails:
            raise OSError("device busy")

    def stop(self) -> None:
        self.calls.append("stop")

    def close(self) -> None:
        self.calls.append("close")

    def say(self, *samples: int) -> None:
        buffer = np.array(samples, dtype=np.int16)
        self.callback(memoryview(buffer), len(samples), None, None)
        buffer[:] = 0  # the audio library reuses its buffer


def _source(
    fmt: AudioFormat, *, fails: bool = False
) -> tuple[InputDeviceSource, list[_Input]]:
    opened: list[_Input] = []

    def factory(_device: Any, _fmt: AudioFormat, callback: Any) -> _Input:
        opened.append(_Input(callback, fails))
        return opened[-1]

    return InputDeviceSource("Mic", fmt, stream_factory=factory), opened


def test_what_the_device_captures_is_queued_and_a_start_opens_it_again() -> None:
    async def scenario() -> None:
        source, opened = _source(_16K)
        assert opened == [] and source.audio_format == _16K
        for turn in range(2):
            queue = source.start()
            await asyncio.to_thread(opened[turn].say, 1, -2)
            assert await asyncio.wait_for(queue.get(), 2) == b"\x01\x00\xfe\xff"
            source.stop()
            source.stop()  # already stopped
        assert [i.calls for i in opened] == [["start", "stop", "close"]] * 2

    asyncio.run(scenario())


def test_a_device_that_does_not_start_is_closed_and_said() -> None:
    async def scenario() -> None:
        source, opened = _source(_16K, fails=True)
        with pytest.raises(OSError, match="device busy"):
            source.start()
        assert opened[0].calls == ["start", "close"]

    asyncio.run(scenario())


def test_mulaw_is_encoded_from_the_capture() -> None:
    async def scenario() -> None:
        source, opened = _source(AudioFormat(8000, 1, "mulaw"))
        queue = source.start()
        opened[0].say(0, 32767, -32768)
        assert await asyncio.wait_for(queue.get(), 2) == b"\xff\x80\x00"
        source.stop()

    asyncio.run(scenario())


def test_the_mulaw_encoder_is_g711() -> None:
    """Decoded by the standard's formula, each sample comes back within its segment's step."""
    samples = np.arange(-32768, 32768, 7, dtype=np.int16)
    codes = np.frombuffer(linear16_to_mulaw(samples.tobytes()), dtype=np.uint8)
    inverted = ~codes & 0xFF
    exponent, mantissa = (inverted >> 4) & 7, inverted & 15
    magnitude = ((mantissa.astype(int) * 8 + 0x84) << exponent) - 0x84
    decoded = np.where(inverted & 0x80, -magnitude, magnitude)
    clipped = np.clip(samples.astype(int), -32635, 32635)
    assert (np.abs(decoded - clipped) <= (4 << exponent.astype(int))).all()


def test_a_named_device_that_is_absent_is_refused_with_those_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[dict[str, Any]] = []

    def stream(**kwargs: Any) -> _Input:
        opened.append(kwargs)
        return _Input(kwargs["callback"])

    devices = [
        {"name": "Desk Mic", "max_input_channels": 1},
        {"name": "Speakers", "max_input_channels": 0},
    ]
    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        types.SimpleNamespace(query_devices=lambda: devices, InputStream=stream),
    )

    async def scenario() -> None:
        with pytest.raises(ValueError, match="'Speakers' not found.*: Desk Mic$"):
            InputDeviceSource("Speakers", _16K).start()
        source = InputDeviceSource("Desk Mic", _16K)
        source.start()
        source.stop()

    asyncio.run(scenario())
    (asked,) = opened
    assert (asked["device"], asked["samplerate"], asked["blocksize"]) == (
        "Desk Mic",
        16000,
        1600,
    )


# --- A sound file --------------------------------------------------------------------------------


@pytest.fixture
def stereo(tmp_path: Path) -> tuple[Path, np.ndarray]:
    samples = np.arange(-1000, 1000, dtype=np.int16).reshape(-1, 2)
    path = tmp_path / "speech.wav"
    sf.write(str(path), samples, 8000, subtype="PCM_16")
    return path, samples


def test_a_file_is_read_whole_then_silence(stereo: tuple[Path, np.ndarray]) -> None:
    path, samples = stereo

    async def scenario() -> bytes:
        device = ComputerMicrophoneDevice(
            MicrophoneConfig(type="file", audio_file=str(path), trailing_silence_s=0.25)
        )
        source = device.capture(_16K)
        # Its own rate and channels, the listener's encoding.
        assert getattr(source, "audio_format", None) == AudioFormat(8000, 2, "linear16")
        queue = source.start()
        chunks = [await asyncio.wait_for(queue.get(), 2) for _ in range(4)]
        await asyncio.sleep(0.15)
        assert queue.empty()
        source.stop()
        return b"".join(chunks)

    heard = np.frombuffer(asyncio.run(scenario()), dtype="<i2").reshape(-1, 2)
    assert np.array_equal(heard[: len(samples)], samples)
    # Two whole chunks of 0.1 s fit in 0.25 s.
    assert len(heard) == len(samples) + 1600 and not heard[len(samples) :].any()


def test_a_stopped_file_queues_nothing_more(stereo: tuple[Path, np.ndarray]) -> None:
    async def scenario() -> None:
        source = FileSource(stereo[0], AudioFormat(8000, 2), trailing_silence_s=60)
        queue = source.start()
        await asyncio.wait_for(queue.get(), 2)
        source.stop()
        await asyncio.sleep(0.15)
        assert queue.empty()

    asyncio.run(scenario())


def test_the_silence_after_a_mulaw_file_is_mulaws(
    stereo: tuple[Path, np.ndarray],
) -> None:
    async def scenario() -> None:
        source = FileSource(
            stereo[0], AudioFormat(8000, 2, "mulaw"), trailing_silence_s=0.1
        )
        queue = source.start()
        chunks = [await asyncio.wait_for(queue.get(), 2) for _ in range(3)]
        source.stop()
        assert set(chunks[-1]) == {0xFF}

    asyncio.run(scenario())


def test_a_file_that_cannot_be_read_says_which(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="absent.wav"):
        read_file_format(tmp_path / "absent.wav")
    (tmp_path / "text.wav").write_text("not a sound")
    with pytest.raises(ValueError, match="text.wav: not a readable sound file"):
        read_file_format(tmp_path / "text.wav")


def test_the_device_is_opened_at_what_the_config_asks_over_the_listeners() -> None:
    config = MicrophoneConfig(audio_format=AskedFormat(sample_rate=48000))
    source = ComputerMicrophoneDevice(config).capture(AudioFormat(16000, 1, "mulaw"))
    assert getattr(source, "audio_format", None) == AudioFormat(48000, 1, "mulaw")
