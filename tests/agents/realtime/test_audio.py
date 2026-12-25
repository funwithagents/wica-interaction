"""The microphone as the server wants it (`audio.py`, specs/realtime-agent.md, "Hearing")."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from tests.fakes import FakeAudioSource
from wica_interaction.agents.realtime.audio import AudioClock, Microphone, Resampler
from wica_interaction.microphone_device import AudioFormat


def _pcm(samples: np.ndarray) -> bytes:
    return np.asarray(samples, dtype="<i2").tobytes()


def _samples(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2")


def _sine(
    rate: int, seconds: float, hz: float = 440.0, channels: int = 1
) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    wave = (8000 * np.sin(2 * np.pi * hz * t)).astype(np.int16)
    return np.repeat(wave, channels) if channels > 1 else wave


@pytest.mark.parametrize("target", [24000, 16000])
@pytest.mark.parametrize("rate", [16000, 48000, 44100, 24000, 8000])
def test_any_rate_comes_out_at_the_sessions_with_its_length_and_its_pitch(
    rate: int, target: int
) -> None:
    resample = Resampler(AudioFormat(sample_rate=rate, channels=1), target)
    source = _sine(rate, 1.0)
    # Fed in uneven chunks, as a device delivers them.
    out = b"".join(resample(_pcm(chunk)) for chunk in np.array_split(source, 37))
    samples = _samples(out)
    # What is still pending, the last input sample's span, waits for the next chunk.
    assert abs(len(samples) - target) <= max(2, -(-target // rate))
    # The tone is still at 440 Hz: its strongest frequency.
    spectrum = np.abs(np.fft.rfft(samples.astype(np.float64)))
    peak = np.argmax(spectrum) * target / len(samples)
    assert abs(peak - 440.0) < 5.0


def test_channels_are_averaged() -> None:
    resample = Resampler(AudioFormat(sample_rate=16000, channels=2), 16000)
    stereo = np.array([1000, 3000, -2000, 0], dtype=np.int16)
    assert list(_samples(resample(_pcm(stereo)))) == [2000, -1000]


def test_another_encoding_is_refused() -> None:
    with pytest.raises(ValueError, match="16-bit PCM"):
        Resampler(AudioFormat(sample_rate=8000, channels=1, encoding="mulaw"))


def test_the_microphone_sends_converted_audio_and_silence_while_muted() -> None:
    async def scenario() -> None:
        source = FakeAudioSource(AudioFormat(sample_rate=48000, channels=1))
        sent: list[bytes] = []
        muted = [False]
        mic = Microphone(source, sent.append, silent=lambda: muted[0])
        mic.start()
        loud = _pcm(_sine(48000, 0.03))
        source.feed(loud)
        await asyncio.sleep(0.05)
        muted[0] = True
        source.feed(loud)
        await asyncio.sleep(0.05)
        await mic.stop()
        # 30 ms at the protocol's 24 kHz, 16-bit.
        assert len(sent) == 2 and len(sent[0]) == len(sent[1]) == 1440
        assert any(_samples(sent[0])) and not any(_samples(sent[1]))
        assert source.stops == 1

    asyncio.run(scenario())


# --- The clock of what was sent ---------------------------------------------------------------------


def test_a_position_in_the_audio_sent_is_when_it_was_captured() -> None:
    clock = AudioClock()
    # Three 100 ms chunks read in real time: each one's last sample captured as it is read.
    for i in range(3):
        clock.add(100.0, 1_000_000_000 + (i + 1) * 100_000_000)
    assert clock.at(0) == 1_000_000_000
    assert clock.at(150) == 1_150_000_000
    assert clock.at(300) == 1_300_000_000
    assert clock.at(301) is None  # not sent yet


def test_a_burst_of_audio_is_never_captured_faster_than_it_lasts() -> None:
    clock = AudioClock()
    # 0.3 s then 1 s read at the same moment, as a source that delivers what it buffered at once.
    clock.add(300.0, 5_000_000_000)
    clock.add(1000.0, 5_000_000_000)
    assert clock.at(0) == 4_700_000_000
    assert clock.at(300) == 5_000_000_000
    assert clock.at(1300) == 6_000_000_000


def test_what_is_no_longer_kept_has_no_time() -> None:
    clock = AudioClock(keep=2)
    for i in range(5):
        clock.add(10.0, (i + 1) * 10_000_000)
    assert clock.at(0) is None
    assert clock.at(50) == 50_000_000


def test_the_microphone_clocks_what_it_sends() -> None:
    async def main() -> None:
        source = FakeAudioSource(AudioFormat(sample_rate=24000, channels=1))
        sent: list[bytes] = []
        mic = Microphone(source, sent.append, rate=24000)
        mic.start()
        source.feed(bytes(24000 * 2 // 10))  # 100 ms
        while not sent:
            await asyncio.sleep(0.01)
        await mic.stop()
        assert mic.clock.at(100) is not None and mic.clock.at(101) is None

    asyncio.run(main())
