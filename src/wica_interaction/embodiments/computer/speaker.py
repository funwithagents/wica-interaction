"""The computer's speakers (specs/computer-embodiment.md, "The devices"): an output stream that stays open
and plays what is queued. ``sounddevice`` is imported when a stream opens, not with the module.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np

from wica_interaction.embodiments.computer.config import SpeakerConfig
from wica_interaction.speaker_device import AudioSink, SpeakerDevice

if TYPE_CHECKING:
    from wica_interaction.embodiments.computer.audio_processing import (
        AudioProcessingCoordinator,
    )

logger = logging.getLogger(__name__)

# How far the TTS engine may feed ahead of the device: `feed` blocks beyond it, as a blocking write
# would, so a cancelled utterance stops within this much audio instead of playing out all it fed.
_MAX_AHEAD_S = 0.1


Played = Callable[[np.ndarray], None]
StreamFactory = Callable[[str | int | None, int, Callable[..., None]], Any]


# The length of the blocks the stream asks its callback for. Left to PortAudio, a device whose own
# rate is not the voice's can ask for blocks of under a millisecond (15 samples, 1600 times a
# second, on a MacBook's speakers at 24 kHz): a Python callback cannot keep that pace once another
# thread holds the interpreter, and the voice comes out in pieces.
_BLOCK_S = 0.02


def _default_stream(
    device: str | int | None, sample_rate: int, callback: Callable[..., None]
) -> Any:
    import sounddevice as sd

    return sd.OutputStream(
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
        device=device,
        callback=callback,
        blocksize=int(_BLOCK_S * sample_rate),
    )


class ContinuousPlayer:
    """One output stream kept open: what ``feed`` queues plays, silence otherwise.

    The stream's callback hands every block of an utterance to *on_played*, when given — the samples as they
    go to the device, from its first ``feed`` until ``drain`` returns, a gap in the voice included —
    which is the echo canceller's reference; the silence between utterances is not handed over.
    ``feed`` returns once the
    queue is within ``_MAX_AHEAD_S`` of the device; ``drain`` once the queue has gone out (the end of
    an utterance), leaving the stream open; ``discard`` drops the queue, so that a cut is heard at
    the next block; ``close`` stops it. A stream that has stopped on its own (the device gone)
    unblocks both, dropping what was queued, rather than hanging the TTS worker, and the next
    ``feed`` opens another; it raises when the device cannot be opened, so that the voice says so.
    """

    def __init__(
        self,
        device: str | int | None,
        sample_rate: int,
        on_played: Played | None = None,
        *,
        stream_factory: StreamFactory = _default_stream,
    ) -> None:
        self._on_played = on_played
        self._cond = threading.Condition()
        self._queue = np.zeros(0, dtype=np.int16)
        self._ahead = int(_MAX_AHEAD_S * sample_rate)
        self._closed = False
        # Between an utterance's first `feed` and the end of its `drain`: its silence is reference.
        self._speaking = False
        self._open_stream = lambda: stream_factory(device, sample_rate, self._callback)
        self._stream = self._opened()

    def _opened(self) -> Any:
        stream = self._open_stream()
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        return stream

    def _reopen(self) -> None:
        """Open a stream in place of the one that stopped on its own (the system's audio
        restarted, a device gone). Raises when the device cannot be opened."""
        with self._cond:
            if self._closed or self._stream.active:
                return
        try:
            self._stream.close()
        except Exception:
            logger.debug("closing the stopped output stream failed", exc_info=True)
        stream = self._opened()
        with self._cond:
            closed = self._closed
            if not closed:
                self._stream = stream
        if closed:  # while it opened: nobody else would stop it
            stream.stop()
            stream.close()
            return
        logger.warning("the audio output had stopped: opened again")

    def _callback(
        self, outdata: np.ndarray, frames: int, _time: object, _status: object
    ) -> None:
        block = np.zeros(frames, dtype=np.int16)
        with self._cond:
            n = min(frames, len(self._queue))
            block[:n] = self._queue[:n]
            self._queue = self._queue[n:]
            speaking = self._speaking
            self._cond.notify_all()
        outdata[:, 0] = block
        # A block with the voice in it, or the silence of a gap inside an utterance (the TTS stream
        # late): that silence goes out too, so the reference carries it, or everything after it
        # would pair with the mic that much early and the canceller let the echo through while it
        # re-tracked. Between utterances nothing is handed over: the far buffer empties, and the
        # next utterance starts close to the mic.
        if self._on_played is not None and (n or speaking):
            self._on_played(block)

    def _wait(self, done: Callable[[], bool]) -> None:
        with self._cond:
            while not done() and not self._closed:
                if not self._stream.active:
                    self._queue = np.zeros(0, dtype=np.int16)
                    return
                self._cond.wait(0.1)

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        self._reopen()
        with self._cond:
            self._queue = np.concatenate(
                [self._queue, np.frombuffer(chunk, dtype=np.int16)]
            )
            self._speaking = True
        self._wait(lambda: len(self._queue) <= self._ahead)

    def drain(self) -> None:
        self._wait(lambda: len(self._queue) == 0)
        with self._cond:
            self._speaking = False

    def discard(self) -> None:
        """Drop what is queued: silence from the next block on."""
        with self._cond:
            self._queue = np.zeros(0, dtype=np.int16)
            self._cond.notify_all()

    @property
    def output_latency(self) -> float | None:
        """The stream's reported output latency in seconds (PortAudio's), ``None`` when it reports
        none: what separates a queued block from its sound."""
        latency = getattr(self._stream, "latency", None)
        return float(latency) if isinstance(latency, int | float) else None

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        try:
            self._stream.stop()
        finally:
            self._stream.close()


class ComputerSpeakerDevice(SpeakerDevice):
    """The computer's speakers, in the ``speaker`` slot. With echo cancellation running, a voice or
    a stream plays through the coordinator's sink, the canceller's far-end tap. Otherwise there is
    no ``sink``: a voice plays through its own player on ``output_device``, and a stream through a
    ``ContinuousPlayer`` of the device's, one per rate, opened at the first stream at that rate and
    closed with the device."""

    played = "through the computer's speakers"

    def __init__(
        self,
        config: SpeakerConfig,
        coordinator: Callable[[], AudioProcessingCoordinator | None] = lambda: None,
        *,
        echo_cancellation: bool = False,
        player_factory: Callable[
            [int | str | None, int], ContinuousPlayer
        ] = ContinuousPlayer,
    ) -> None:
        self.output_device = config.device
        self._coordinator = coordinator
        self._echo_cancellation = echo_cancellation
        self._player_factory = player_factory
        self._players: dict[int, ContinuousPlayer] = {}

    def _tap(self) -> AudioProcessingCoordinator | None:
        return self._coordinator() if self._echo_cancellation else None

    @property
    def sink(self) -> AudioSink | None:
        coordinator = self._tap()
        return coordinator.sink if coordinator is not None else None

    def bind_rate(self, sample_rate: int) -> None:
        """Two-step: the sink's player and resampler need the voice's rate, known only once its
        engine is built."""
        coordinator = self._tap()
        if coordinator is not None:
            coordinator.bind_far_rate(sample_rate)

    @property
    def output_latency(self) -> float | None:
        """The reported latency of the coordinator's always-open stream, once a voice bound its
        rate: what the latency view adds to the first audio queued there."""
        coordinator = self._tap()
        return coordinator.output_latency if coordinator is not None else None

    def stream_sink(self, rate: int) -> AudioSink:
        if self.sink is not None:
            return super().stream_sink(rate)
        player = self._players.get(rate)
        if player is None:
            player = self._player_factory(self.output_device, rate)
            self._players[rate] = player
        return player

    async def close(self) -> None:
        players, self._players = self._players, {}
        for player in players.values():
            try:
                player.close()
            except Exception:
                logger.exception("the speaker's output stream did not close cleanly")
