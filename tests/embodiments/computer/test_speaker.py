"""Functional tests for the computer's speakers (specs/computer-embodiment.md, "Testing"), over an
output stream the test drives: no sound card."""

from __future__ import annotations

import asyncio
import sys
import threading
import types
from collections.abc import AsyncIterator
from typing import Any

import numpy as np
import pytest

from tests.embodiments.computer.fakes import FakeStream
from wica_interaction.embodiments.computer.config import SpeakerConfig
from wica_interaction.embodiments.computer.speaker import (
    ComputerSpeakerDevice,
    ContinuousPlayer,
)


def _player(rate: int = 1000) -> tuple[ContinuousPlayer, FakeStream, list[np.ndarray]]:
    played: list[np.ndarray] = []
    streams: list[FakeStream] = []

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        streams.append(FakeStream(callback))
        return streams[-1]

    player = ContinuousPlayer(None, rate, played.append, stream_factory=factory)
    return player, streams[0], played


def test_the_player_plays_what_is_fed_and_silence_between() -> None:
    """One stream, started at once: a fed chunk goes out block by block, each block handed to
    `on_played`; with nothing queued between utterances it plays silence and reports nothing."""
    player, stream, played = _player()
    assert stream.active

    assert not stream.pull(10).any()  # silence before anything is fed
    assert played == []

    player.feed(
        np.arange(1, 51, dtype=np.int16).tobytes()
    )  # 50 ms at 1 kHz: within the ahead
    first = stream.pull(30)
    assert np.array_equal(first, np.arange(1, 31))
    last = stream.pull(30)
    assert np.array_equal(last[:20], np.arange(31, 51)) and not last[20:].any()
    assert [len(b) for b in played] == [30, 30]
    player.drain()  # the utterance is over
    assert not stream.pull(10).any()  # silence again
    assert len(played) == 2


def test_a_gap_inside_an_utterance_is_reported_the_silence_between_is_not() -> None:
    """The TTS stream running late mid-utterance leaves the queue empty: the silence played then is
    reported, so the reference keeps its place against the mic. Once `drain` has returned the
    utterance is over, and the silence until the next one is not reported."""
    player, stream, played = _player()
    player.feed(np.full(20, 3, dtype=np.int16).tobytes())
    stream.pull(20)
    stream.pull(10)  # the stream late: silence, inside the utterance
    player.feed(np.full(20, 4, dtype=np.int16).tobytes())
    stream.pull(20)
    assert [b.tolist() for b in played] == [[3] * 20, [0] * 10, [4] * 20]

    player.drain()
    played.clear()
    stream.pull(10)  # between utterances
    assert played == []


def test_feed_blocks_until_the_queue_is_within_its_lead() -> None:
    """Feeding more than the lead (100 ms) blocks until the device has played the excess, as a
    blocking write would — so a cancelled utterance stops within that much audio."""
    player, stream, _played = _player()
    done = threading.Event()
    worker = threading.Thread(
        target=lambda: (player.feed(np.ones(300, dtype=np.int16).tobytes()), done.set())
    )
    worker.start()
    assert not done.wait(0.2)  # 300 ms queued, 100 ms allowed
    stream.pull(250)
    assert done.wait(2.0)
    worker.join()


def test_drain_waits_for_the_queue_and_keeps_the_stream_open() -> None:
    player, stream, _played = _player()
    player.feed(np.ones(50, dtype=np.int16).tobytes())
    done = threading.Event()
    worker = threading.Thread(target=lambda: (player.drain(), done.set()))
    worker.start()
    assert not done.wait(0.2)
    stream.pull(50)
    assert done.wait(2.0)
    worker.join()
    assert (
        stream.active and not stream.closed
    )  # the next utterance plays on the same stream

    player.close()
    assert not stream.active and stream.closed


def test_a_stream_that_stopped_does_not_hang_the_tts_worker() -> None:
    """A device gone mid-utterance stops the stream on its own: `drain` returns, dropping what was
    queued, instead of waiting forever."""
    player, stream, _played = _player()
    player.feed(np.ones(50, dtype=np.int16).tobytes())
    stream.active = False
    player.drain()  # returns


def test_a_discard_silences_the_stream_from_the_next_block() -> None:
    player, stream, _played = _player()
    player.feed(np.ones(80, dtype=np.int16).tobytes())
    assert stream.pull(20).all()
    player.discard()
    assert not stream.pull(20).any()
    player.close()


def test_the_devices_stream_asks_for_blocks_of_20_ms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Left to PortAudio they can be under a millisecond, which a Python callback cannot follow."""
    asked: dict[str, Any] = {}

    class _Stream(FakeStream):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(kwargs["callback"])
            asked.update(kwargs)

    monkeypatch.setitem(
        sys.modules, "sounddevice", types.SimpleNamespace(OutputStream=_Stream)
    )
    player = ContinuousPlayer(None, 24000, lambda _: None)
    assert asked["blocksize"] / asked["samplerate"] == pytest.approx(0.02)
    player.close()


def test_a_stream_opened_again_while_the_app_closes_does_not_outlive_it() -> None:
    streams: list[FakeStream] = []
    opening, go = threading.Event(), threading.Event()

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        if streams:
            opening.set()
            go.wait(5)
        streams.append(FakeStream(callback))
        return streams[-1]

    player = ContinuousPlayer(None, 1000, lambda _: None, stream_factory=factory)
    streams[0].active = False
    feeding = threading.Thread(target=player.feed, args=(b"\x01\x00",))
    feeding.start()
    assert opening.wait(3)
    player.close()
    go.set()
    feeding.join(3)
    assert not feeding.is_alive()
    assert [(s.active, s.closed) for s in streams] == [(False, True)] * 2


def _reopening(
    fails: list[bool],
) -> tuple[ContinuousPlayer, list[FakeStream]]:
    """A player whose stream factory raises while *fails* holds ``True`` first."""
    streams: list[FakeStream] = []

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        if fails and fails.pop(0):
            raise RuntimeError("no such device")
        streams.append(FakeStream(callback))
        return streams[-1]

    return ContinuousPlayer(None, 1000, lambda _: None, stream_factory=factory), streams


def test_a_stream_that_stopped_on_its_own_is_opened_again_by_the_next_reply() -> None:
    player, streams = _reopening([])
    streams[0].active = False  # unplugged
    chunk = np.arange(1, 51, dtype=np.int16)
    player.feed(chunk.tobytes())
    assert len(streams) == 2 and streams[0].closed and streams[1].active
    assert np.array_equal(streams[1].pull(50), chunk)
    player.close()


def test_a_device_that_cannot_be_opened_again_is_said_and_tried_at_the_next_reply() -> (
    None
):
    player, streams = _reopening([False, True])
    streams[0].active = False
    with pytest.raises(RuntimeError, match="no such device"):
        player.feed(b"\x01\x00")
    player.feed(b"\x01\x00")
    assert streams[-1].pull(1).tolist() == [1]
    player.close()


def test_a_player_nobody_listens_to_plays_all_the_same() -> None:
    streams: list[FakeStream] = []

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        streams.append(FakeStream(callback))
        return streams[-1]

    player = ContinuousPlayer(None, 1000, stream_factory=factory)
    player.feed(b"\x05\x00")
    assert streams[0].pull(2).tolist() == [5, 0]
    player.close()


# --- ComputerSpeakerDevice --------------------------------------------------------------------------


class _Speaker:
    """A `ComputerSpeakerDevice` whose streams play by themselves, recording what each opened."""

    def __init__(self) -> None:
        self.opened: list[tuple[Any, int, FakeStream]] = []
        self.heard: list[int] = []
        self.device = ComputerSpeakerDevice(
            SpeakerConfig(device="Desk Speakers"), player_factory=self._player
        )

    def _player(self, device: Any, rate: int) -> ContinuousPlayer:
        def factory(dev: Any, r: int, callback: Any) -> FakeStream:
            stream = FakeStream(callback)
            self.opened.append((dev, r, stream))
            return stream

        return ContinuousPlayer(device, rate, stream_factory=factory)

    async def play(self, samples: list[int], rate: int) -> None:
        async def chunks() -> AsyncIterator[bytes]:
            yield np.array(samples, dtype=np.int16).tobytes()

        playing = asyncio.ensure_future(self.device.play_stream(chunks(), rate))
        while not playing.done():
            await asyncio.sleep(0.001)
            for _, r, stream in self.opened:
                if r == rate:
                    self.heard += [int(v) for v in stream.pull(4) if v]
        await playing


def test_a_stream_plays_with_no_voice_library_through_one_player_per_rate() -> None:
    speaker = _Speaker()

    async def scenario() -> None:
        await speaker.play([1, 2, 3], 24000)
        await speaker.play([4, 5], 24000)
        await speaker.play([6], 16000)
        await speaker.device.close()

    asyncio.run(scenario())
    assert speaker.heard == [1, 2, 3, 4, 5, 6]
    # The configured device, opened once per rate and closed with the device.
    assert [(d, r) for d, r, _ in speaker.opened] == [
        ("Desk Speakers", 24000),
        ("Desk Speakers", 16000),
    ]
    assert all(stream.closed for _, _, stream in speaker.opened)


def test_a_voice_plays_through_its_own_player_on_the_configured_device() -> None:
    speaker = _Speaker()
    assert speaker.device.sink is None
    assert speaker.device.output_device == "Desk Speakers"
    assert speaker.opened == []  # nothing opens before a stream
