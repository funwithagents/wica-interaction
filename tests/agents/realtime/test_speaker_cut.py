"""A cut of the realtime agent's audio replies on a speaker that queues (specs/device.md, "A speaker
plays a stream"; specs/realtime-agent.md, "Audio replies"): what plays after it, through the echo
canceller's player over a fake output stream running in real time."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterable, AsyncIterator, Iterator
from typing import Any

import numpy as np
import pytest

from wica_interaction.agents.realtime.playback import SpeakerPlayer
from wica_interaction.embodiments.computer.audio_processing import (
    AudioProcessingCoordinator,
)
from wica_interaction.embodiments.computer.speaker import ContinuousPlayer
from wica_interaction.speaker_device import SpeakerDevice

_RATE = 24000
_BLOCK = 480


class _Stream:
    """An output stream that asks for a 20 ms block every 20 ms and keeps what it was given."""

    def __init__(self, callback: Any) -> None:
        self._callback = callback
        self.active = False
        self.out: list[np.ndarray] = []

    def start(self) -> None:
        self.active = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        due = time.monotonic()
        while self.active:
            block = np.zeros((_BLOCK, 1), np.int16)
            self._callback(block, _BLOCK, None, None)
            self.out.append(block[:, 0].copy())
            due += _BLOCK / _RATE
            time.sleep(max(0.0, due - time.monotonic()))

    def stop(self) -> None:
        self.active = False

    def close(self) -> None:
        self.active = False


class _Processor:
    def process(self, near: Any, far: Any) -> Any:
        return near


class _Speaker(SpeakerDevice):
    """A speaker through the echo canceller's player, over fake streams."""

    def __init__(self) -> None:
        self.streams: list[_Stream] = []

        def stream(_device: Any, _rate: int, callback: Any) -> _Stream:
            self.streams.append(_Stream(callback))
            return self.streams[-1]

        self.coordinator = AudioProcessingCoordinator(
            _Processor(),
            asr_device=None,
            tts_device=None,
            player_factory=lambda device, rate, played: ContinuousPlayer(
                device, rate, played, stream_factory=stream
            ),
        )

    @property
    def sink(self) -> Any:
        return self.coordinator.sink

    def bind_rate(self, sample_rate: int) -> None:
        self.coordinator.bind_far_rate(sample_rate)

    def heard(self, after: int = 0) -> np.ndarray:
        """What went out, from the block numbered *after*."""
        return np.concatenate(self.streams[0].out[after:])


@pytest.fixture
def speaker() -> Iterator[_Speaker]:
    built = _Speaker()
    yield built
    built.coordinator.close()


def _reply(ms: int) -> np.ndarray:
    """A reply whose sample's value is its place in it, in ms, from 1."""
    return (np.arange(_RATE * ms // 1000) // 24 + 1).astype(np.int16)


# What may still go out at a cut, on a busy machine: the block going out and the next few.
_AT_A_CUT = 4 * _BLOCK
# How far back a kept reply may start again, in ms: where it was is read from the clock, and the
# speaker takes whole blocks of 20 ms.
_BACK_MS = 40


@pytest.mark.parametrize("chunk_ms", [40, 400])
@pytest.mark.parametrize("keep", [False, True])
def test_a_cut_is_heard_at_once_and_a_kept_reply_goes_on_without_repeating(
    speaker: _Speaker, chunk_ms: int, keep: bool
) -> None:
    async def play() -> int:
        player = SpeakerPlayer(speaker.play_stream)
        reply, size = _reply(800), chunk_ms * 24
        for start in range(0, len(reply), size):
            player.push("kept", reply[start : start + size].tobytes())
        player.push("dropped", np.full(4800, -5, np.int16).tobytes())
        await asyncio.sleep(0.3)
        before = len(speaker.streams[0].out)
        player.flush({"kept"} if keep else ())
        await asyncio.sleep(1.0)
        await player.close()
        return before

    before = asyncio.run(play())
    out = speaker.heard()
    assert not (out < 0).any()  # the dropped reply is never heard
    if keep:
        heard = out[out > 0]
        assert (
            np.diff(heard).min() >= -_BACK_MS
        )  # nothing twice, but for a block or two
        # To its end, a few milliseconds at most lost at the cut.
        assert heard[-1] == 800 and len(np.unique(heard)) >= 700
    else:
        assert np.count_nonzero(speaker.heard(before)) <= _AT_A_CUT


def test_two_cuts_in_a_row_lose_nothing_of_the_reply_kept(speaker: _Speaker) -> None:
    """Two replies cancelled one after the other, the third kept: it is heard from its start."""

    async def play() -> None:
        player = SpeakerPlayer(speaker.play_stream)
        player.push("first", np.full(_RATE, -1, np.int16).tobytes())
        player.push("second", np.full(4800, -2, np.int16).tobytes())
        player.push("kept", _reply(300).tobytes())
        await asyncio.sleep(0.1)
        player.flush({"second", "kept"})
        player.flush({"kept"})
        await asyncio.sleep(0.6)
        await player.close()

    asyncio.run(play())
    out = speaker.heard()
    assert np.array_equal(np.unique(out[out > 0]), np.arange(1, 301))


def test_a_cancel_once_all_is_fed_cuts_the_sound_too(speaker: _Speaker) -> None:
    async def play() -> int:
        async def chunks() -> AsyncIterator[bytes]:
            yield _reply(
                90
            ).tobytes()  # queued whole, the call waiting for it to be heard

        call = asyncio.create_task(speaker.play_stream(chunks(), _RATE))
        while not (speaker.streams and np.any(speaker.streams[0].out)):
            await asyncio.sleep(0.001)
        before = len(speaker.streams[0].out)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        await asyncio.sleep(0.15)
        return before

    before = asyncio.run(play())
    assert 90 not in speaker.heard(before)


def test_a_failure_is_shown_until_the_speaker_plays_again() -> None:
    calls = 0

    async def play_stream(chunks: AsyncIterable[bytes], _rate: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("no such device")
        async for _ in chunks:
            pass

    async def play() -> list[str | None]:
        player = SpeakerPlayer(play_stream)
        seen: list[str | None] = []
        for item in ("a", "b"):
            player.push(item, bytes(4800))
            await asyncio.sleep(0.05)
            seen.append(player.error)
        await player.close()
        return seen

    failed, after = asyncio.run(play())
    assert failed is not None and "no such device" in failed
    assert after is None
