"""The speaker: ``SpeakerDevice``, what it plays through (``AudioSink``), and playing a stream, with
its cut, which every body's speaker shares (specs/device.md).

A voice gives a sink to its own engine, so this module imports no voice and no audio library.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable
from typing import Protocol

from wica_interaction.device import Device


class AudioSink(Protocol):
    """What a speaker takes: 16-bit little-endian mono PCM.

    A sink may also have a ``discard()``, which drops what it has queued when a reply is cut."""

    def feed(self, chunk: bytes) -> None:
        """Play *chunk* after what came before: possibly off the loop, never two at once."""
        ...

    def drain(self) -> None:
        """Called once after the last chunk: return when it has been played."""
        ...


# How much audio is handed to a sink at a time: what a cut cannot take back.
_PIECE_S = 0.02


# How often a cut drops the queue again while a feed under way ends.
_DISCARD_AGAIN_S = 0.005


class SpeakerDevice(Device):
    """A speaker: where a voice plays.

    Without a ``sink``, a TTS engine plays through its own player on ``output_device``. With one,
    it plays through the sink (how a body's echo canceller takes its reference), and ``bind_rate``
    gives the sink the engine's sample rate once it is known."""

    # Where a voice comes out, for the model: "through the computer's speakers".
    played: str = "through the speaker"
    # What a voice's own player opens when there is no sink; None: the default output.
    output_device: int | str | None = None

    @property
    def sink(self) -> AudioSink | None:
        """What a voice plays through, when the body plays it itself; ``None`` otherwise."""
        return None

    def bind_rate(self, sample_rate: int) -> None:
        """The sample rate of what the sink will be fed (nothing to do without a sink)."""

    @property
    def output_latency(self) -> float | None:
        """With a sink: the delay from audio queued on it to the sound, when the body knows it
        (for the latency view); ``None`` otherwise."""
        return None

    def stream_sink(self, rate: int) -> AudioSink:
        """What ``play_stream`` feeds for audio at *rate*: the device's ``sink``, bound to that
        rate (so a body's echo canceller hears it). A speaker with none raises
        ``NotImplementedError``: the core opens no audio device itself."""
        sink = self.sink
        if sink is None:
            raise NotImplementedError(
                f"{type(self).__name__} cannot play a stream: it has no sink, and gives none "
                "of its own through 'stream_sink'"
            )
        self.bind_rate(rate)
        return sink

    async def play_stream(self, chunks: AsyncIterable[bytes], rate: int) -> None:
        """Play audio as it arrives: 16-bit little-endian mono PCM at *rate*, until *chunks* ends
        and it has been heard (specs/device.md, "A speaker plays a stream"). Cancelling the call
        cuts the sound: what is queued is dropped.

        It feeds what ``stream_sink(rate)`` gives, off the loop. A sink with a ``discard()`` is
        given each chunk whole and drops its queue at a cut; another is fed in short pieces, since
        what is being written to it cannot be taken back. A body that plays sound its own way
        overrides this."""
        loop = asyncio.get_running_loop()
        sink = self.stream_sink(rate)
        discard = getattr(sink, "discard", None)
        piece = max(int(rate * _PIECE_S), 1) * 2
        working: asyncio.Future[None] | None = None
        draining = False
        try:
            async for chunk in chunks:
                size = piece if discard is None else max(len(chunk), 1)
                for start in range(0, len(chunk), size):
                    working = loop.run_in_executor(
                        None, sink.feed, chunk[start : start + size]
                    )
                    await asyncio.shield(working)
            draining = True
            working = loop.run_in_executor(None, sink.drain)
            await asyncio.shield(working)
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                if discard is not None:
                    discard()
                while working is not None and not working.done():
                    # What is on its way ends first: it may be queued after what was dropped.
                    await asyncio.wait({working}, timeout=_DISCARD_AGAIN_S)
                    if discard is not None:
                        discard()
            if not draining:
                await asyncio.shield(loop.run_in_executor(None, sink.drain))
            raise
