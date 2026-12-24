"""A cut of the realtime agent's audio replies on a speaker that queues (specs/device.md, "A speaker
plays a stream"; specs/realtime-agent.md, "Audio replies"): what plays after it, through the echo
canceller's player over a fake output stream running in real time."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import numpy as np
import pytest

from wica_interaction.agents.realtime.playback import SpeakerPlayer
from wica_interaction.device import SpeakerDevice
from wica_interaction.embodiments.computer.audio_processing import (
    AudioProcessingCoordinator,
    ContinuousPlayer,
)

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


@pytest.mark.parametrize("chunk_ms", [40, 400])
@pytest.mark.parametrize("keep", [False, True])
def test_a_cut_is_heard_at_once_and_a_kept_reply_goes_on_without_repeating(
    chunk_ms: int, keep: bool
) -> None:
    streams: list[_Stream] = []

    def stream(_device: Any, _rate: int, callback: Any) -> _Stream:
        streams.append(_Stream(callback))
        return streams[-1]

    coordinator = AudioProcessingCoordinator(
        _Processor(),
        asr_device=None,
        tts_device=None,
        player_factory=lambda device, rate, played: ContinuousPlayer(
            device, rate, played, stream_factory=stream
        ),
    )

    class _Speaker(SpeakerDevice):
        @property
        def sink(self) -> Any:
            return coordinator.sink

        def bind_rate(self, sample_rate: int) -> None:
            coordinator.bind_far_rate(sample_rate)

    async def play() -> int:
        player = SpeakerPlayer(_Speaker().play_stream)
        # A sample's value is its place in the reply, in ms, from 1.
        reply = (np.arange(_RATE * 8 // 10) // 24 + 1).astype(np.int16)
        size = chunk_ms * 24
        for start in range(0, len(reply), size):
            player.push("kept", reply[start : start + size].tobytes())
        player.push("dropped", np.full(4800, -5, np.int16).tobytes())
        await asyncio.sleep(0.3)
        before = len(streams[0].out)
        player.flush({"kept"} if keep else ())
        await asyncio.sleep(1.0)
        await player.close()
        return before

    try:
        before = asyncio.run(play())
    finally:
        coordinator.close()
    out = np.concatenate(streams[0].out)
    assert not (out < 0).any()  # the dropped reply is never heard
    if keep:
        heard = out[out > 0]
        assert (np.diff(heard) >= 0).all()  # nothing twice
        # To its end, a few milliseconds at most lost at the cut.
        assert heard[-1] == 800 and len(np.unique(heard)) >= 700
    else:
        # Two blocks at most: the one going out, and the one asked for during the cut.
        assert np.count_nonzero(np.concatenate(streams[0].out[before:])) <= 2 * _BLOCK
