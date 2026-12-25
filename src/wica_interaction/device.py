"""Devices: the hardware a capability reads or drives, behind a class of a declared kind
(specs/device.md).

A body fills named slots with its devices (``microphone``, ``camera``, ``speaker``, or a name of
its own), and a capability is given the device in each slot it needs: it never reads the body. A
kind is a class named ``…Device``; a client adds one by subclassing ``Device``, and nothing is
registered, since what provides it and what needs it import the same class.

The camera feed's shape and its adapter over a frame source live here too: each body's camera
device hands a feed over, and the hand-sign input samples it (specs/project.md, "Layout").
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable
from typing import TYPE_CHECKING, Protocol

import numpy as np
import numpy.typing as npt
from asr_engine.audio import AudioFormat, AudioSource
from vision_modules import FrameLike, FrameSource, StreamProvider

if TYPE_CHECKING:
    from tts_engine.audio import AudioSink


class Device:
    """One piece of hardware a capability reads or drives.

    ``open`` and ``close`` run on the app loop, when the device's body is entered and when it
    exits; both do nothing by default, and a device may leave its hardware to first use (a webcam
    is opened by its feed, when something reads it). An ``open`` that raises costs that device
    only: its slot is left empty, with one line in the body's ``missing``."""

    async def open(self) -> None:
        """Bring the device up (or nothing to do)."""

    async def close(self) -> None:
        """Release the device (or nothing to do)."""

    @property
    def error(self) -> str | None:
        """Why the device stopped working on its own; ``None`` while healthy."""
        return None


class MicrophoneDevice(Device):
    """A microphone: what a recognizer reads."""

    def source(self, preferred: AudioFormat) -> AudioSource:
        """The asr-engine ``AudioSource`` a recognizer reads. *preferred* is the recognizer's own
        format: a device that can open at any format honours it; one with a format of its own
        ignores it and declares its ``audio_format``, which the engine converts from."""
        raise NotImplementedError


class CameraDevice(Device):
    """A camera: what the hand-sign input samples, and what a page shows."""

    def feed(self, *, fps: float) -> CameraFeed:
        """The latest-value frame slot to sample. *fps* is the rate to deliver frames at if the
        camera can pace itself; one running at its own rate ignores it."""
        raise NotImplementedError

    def latest(self) -> npt.NDArray[np.uint8] | None:
        """The newest BGR image the camera published, ``None`` before the first."""
        return None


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

    async def play_stream(self, chunks: AsyncIterable[bytes], rate: int) -> None:
        """Play audio as it arrives: 16-bit little-endian mono PCM at *rate*, until *chunks* ends
        and it has been heard (specs/device.md, "A speaker plays a stream"). Cancelling the call
        cuts the sound: what is queued is dropped.

        By default through the sink when there is one (so a body's echo canceller hears it), else
        on ``output_device``. Audio is fed off the loop. A sink with a ``discard()`` is given each
        chunk whole and drops its queue at a cut; another is fed in short pieces, since what is
        being written to it cannot be taken back. A body that plays sound its own way overrides this."""
        sink = self.sink
        if sink is not None:
            self.bind_rate(rate)
        else:
            # Imported here: sounddevice is needed only by what plays without a sink.
            from tts_engine.audio import AudioPlayer

            sink = AudioPlayer(rate, self.output_device)
        loop = asyncio.get_running_loop()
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


class CameraFeed(Protocol):
    """A latest-value frame slot the hand stage samples, with its lifecycle and its health.

    What the hand-sign input requires of the camera a body hands it (specs/gesture-input.md,
    "Frames come from the embodiment"): the shape the library's stages sample — ``latest()``
    returning items carrying ``frame_id``, ``ts`` and a BGR ``image`` (``Upstream[FrameLike]``) —
    plus ``published_count`` (the achieved-rate counter), ``capture_error`` (the feed's own failure,
    when it has one to report) and ``open``/``close``, the module's only calls into the feed's
    lifecycle: ``start()`` opens it before the stages start, ``stop()`` closes it after they are
    joined. A feed the embodiment owns end to end (the robot's, alive for the whole session) makes
    both no-ops; a feed built for this module (a webcam's provider) starts and stops its capture
    thread there. The vocabulary is deliberately ``open``/``close``, not ``start``/``stop``: the
    bridge's own ``bridge.camera`` must never be stopped by this module (it would blind the bridge's
    face detection), and not matching its surface keeps an adapter in between.
    """

    def open(self) -> None:
        """Begin publishing (or nothing to do)."""
        ...

    def close(self) -> None:
        """Stop publishing (or nothing to do)."""
        ...

    def latest(self) -> FrameLike | None:
        """The newest frame, or ``None`` before the first (and, for a feed that resets, after)."""
        ...

    @property
    def published_count(self) -> int:
        """Frames published, ever — increments exactly once per published frame."""
        ...

    @property
    def capture_error(self) -> str | None:
        """The feed's own failure; ``None`` while healthy, or when it has none to report."""
        ...


class CameraSource(FrameSource, Protocol):
    """A ``FrameSource`` that paces itself to the configured fps and reports its own health — what
    ``StreamFeed`` wraps for a camera that is a source rather than a slot (the webcam).

    The library's ``FrameSource`` protocol — ``open``/``read``/``close``/``fps`` — plus
    ``capture_error``, so the Vision line can say *why* frames stopped. Every implementation obeys
    the same three rules: it paces itself to ``fps``; a missing frame is not the end of the stream
    (only ``close()`` makes ``read()`` return ``None`` — the provider would otherwise end its loop
    for good); and a failing read is recorded in ``capture_error`` and retried, never fatal.
    """

    @property
    def capture_error(self) -> str | None:
        """Why the last read failed; ``None`` while healthy (or before the first read)."""
        ...


class StreamFeed:
    """A ``CameraSource`` as a ``CameraFeed``: the library's ``StreamProvider`` (no mirror — the
    classifier sees the frame as captured) reading the source on its capture thread and publishing
    the newest ``Frame``. ``open()``/``close()`` start and stop the provider, which opens and closes
    the source; ``latest()`` and ``published_count`` are the provider's; ``capture_error`` the
    source's. The computer embodiment hands its webcam over through this (specs/gesture-input.md,
    "``StreamFeed``"); the robot needs none — the bridge already publishes a slot.
    """

    def __init__(self, source: CameraSource) -> None:
        self._source = source
        self._provider = StreamProvider(source, mirror=False)

    def open(self) -> None:
        self._provider.start()

    def close(self) -> None:
        self._provider.stop()

    def latest(self) -> FrameLike | None:
        return self._provider.latest()

    @property
    def published_count(self) -> int:
        return self._provider.published_count

    @property
    def capture_error(self) -> str | None:
        return self._source.capture_error
