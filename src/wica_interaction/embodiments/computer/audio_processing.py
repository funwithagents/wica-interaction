"""The computer embodiment's mic processing: keep ASR from hearing the app's own TTS, and denoise.

A coordinator sits between the two engines and bridges their existing injection seams,
running the mic through one WebRTC audio-processing module that can do **echo cancellation** (remove
the app's own TTS) and **noise suppression** (attenuate ambient noise), independently:

- ``.sink`` is handed to the TTS engine — **only when echo cancellation is on** — and plays through a
  ``ContinuousPlayer``: one output stream kept open for the app's lifetime, whose callback taps every
  block it sends to the device as the **far-end reference** (resampled to 16 k), and
- ``.source`` wraps the real mic ``AudioCapture`` and runs each frame through the processor before the
  cleaned audio reaches ASR (subtracting the reference when echo cancellation is on; denoising when
  noise suppression is on).

Noise suppression works without echo cancellation: the mic is always routed through the processor
when either feature is on, and the TTS far-end tap is wired only for echo cancellation.

The stream stays open between utterances, playing silence, so the echo's delay — output buffering,
the room, input buffering — stays where the canceller learned it; a stream per utterance moved it by
tens of milliseconds at each reply, and the canceller let the echo through while it relearned. The
reference is taken in the stream's callback, from the samples actually going out, so it is on time
whatever the size of the TTS module's chunks. Playback stays at the TTS module's native rate (full
quality); only the *reference copy* is downsampled — with a stateful ``samplerate`` resampler, so a long utterance resamples without drift or
boundary artifacts (drift would de-align the reference from the mic, which AEC punishes). The WebRTC
backend and the resampler are imported lazily so the whole feature is an optional dependency: absent,
the embodiment degrades to no-processing (``ComputerEmbodiment.enter`` catches the ``ImportError``).
The Reachy Mini embodiment needs none of this — its XVF3800 does it in firmware. See
specs/audio-processing.md.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from asr_engine.audio import AudioCapture, AudioFormat, AudioSource

if TYPE_CHECKING:
    from tts_engine.audio import AudioSink

    from wica_interaction.embodiments.computer.config import ComputerConfig

logger = logging.getLogger(__name__)

NEAR_RATE = 16000  # the ASR/processing working rate; the WebRTC APM runs here
FRAME_SAMPLES = 160  # one 10 ms frame at 16 kHz
FRAME_BYTES = FRAME_SAMPLES * 2  # s16 mono
# What the processor captures and hands the ASR engine, which converts it for a module fed another
# format (asr-engine's specs/format-conversion.md).
NEAR_FORMAT = AudioFormat(sample_rate=NEAR_RATE, channels=1, encoding="linear16")

# Cap the far-end reference backlog (samples @16 kHz) so a stalled mic pump can't grow it without
# bound. Reached only pathologically — feed is real-time-paced by blocking playback — so on overflow
# the oldest reference is dropped (a brief realignment) rather than leaking memory.
_MAX_FAR_SAMPLES = NEAR_RATE * 5


class FrameProcessor(Protocol):
    """A swappable processing backend operating on aligned 10 ms frames of s16 mono @16 kHz.

    ``near`` and ``far`` are each one ``FRAME_BYTES``-byte frame (``far`` is the playback reference,
    ignored when echo cancellation is off); ``process`` returns the cleaned near frame."""

    def process(self, near: bytes, far: bytes) -> bytes: ...


class WebRtcAudioProcessor:
    """``FrameProcessor`` over the WebRTC audio-processing module (``aec-audio-processing``).

    Imported lazily so the dependency stays optional. Runs at 16 kHz mono. Echo cancellation and noise
    suppression are independent flags on the one processor; the far-end reference is fed via
    ``process_reverse_stream`` only when echo cancellation is enabled.
    """

    def __init__(
        self,
        *,
        echo_cancellation: bool = False,
        stream_delay_ms: int = 0,
        noise_suppression: bool = False,
        ns_level: int = 2,
    ) -> None:
        from aec_audio_processing import AudioProcessor  # lazy: optional dependency

        ap = AudioProcessor(
            enable_aec=echo_cancellation,
            enable_ns=noise_suppression,
            ns_level=ns_level,
            enable_agc=False,
            enable_vad=False,
        )
        ap.set_stream_format(NEAR_RATE, 1)
        ap.set_reverse_stream_format(NEAR_RATE, 1)
        frame = ap.get_frame_size()
        if frame != FRAME_SAMPLES:
            raise RuntimeError(
                f"WebRTC APM frame size is {frame} samples, expected {FRAME_SAMPLES} "
                f"(is it running at {NEAR_RATE} Hz?)"
            )
        if echo_cancellation:
            ap.set_stream_delay(stream_delay_ms)
        self._ap = ap
        self._aec_enabled = echo_cancellation

    def process(self, near: bytes, far: bytes) -> bytes:
        if self._aec_enabled:
            self._ap.process_reverse_stream(far)
        return self._ap.process_stream(near)


class Resampler(Protocol):
    """Downsamples one chunk of s16 mono PCM (bytes) to int16 samples at the near rate."""

    def process(self, pcm: bytes) -> np.ndarray: ...


class _StreamingResampler:
    """Stateful downsampler (src_rate→16 kHz) over ``samplerate``; int16 bytes in, int16 array out.

    One instance, fed sequential chunks: libsamplerate carries filter state across ``process`` calls,
    so there is no per-chunk boundary artifact and no cumulative length drift.
    """

    def __init__(self, src_rate: int, dst_rate: int = NEAR_RATE) -> None:
        import samplerate  # lazy: optional dependency

        self._ratio = dst_rate / src_rate
        self._resampler = samplerate.Resampler("sinc_fastest", channels=1)

    def process(self, pcm: bytes) -> np.ndarray:
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        out = self._resampler.process(samples, self._ratio)
        return np.clip(np.round(out * 32768.0), -32768, 32767).astype(np.int16)


# How far the TTS engine may feed ahead of the device: `feed` blocks beyond it, as a blocking write
# would, so a cancelled utterance stops within this much audio instead of playing out all it fed.
_MAX_AHEAD_S = 0.1


class Player(Protocol):
    """The voice's output, owned by the coordinator: ``feed``/``drain`` as an ``AudioSink``, and
    ``close`` when the app exits."""

    def feed(self, chunk: bytes) -> None: ...
    def drain(self) -> None: ...
    def discard(self) -> None: ...
    def close(self) -> None: ...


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
    """One output stream for the app's lifetime: what ``feed`` queues plays, silence otherwise.

    The stream's callback hands every block of an utterance to *on_played* — the samples as they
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
        on_played: Played,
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
        if n or speaking:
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


# Injection seams (defaulted to the real implementations; tests pass fakes).
ResamplerFactory = Callable[[int], Resampler]
PlayerFactory = Callable[[str | int | None, int, Played], Player]
CaptureFactory = Callable[
    [str | None, asyncio.AbstractEventLoop, AudioFormat], AudioSource
]


def _default_resampler(src_rate: int) -> Resampler:
    return _StreamingResampler(src_rate)


def _default_player(
    device: str | int | None, sample_rate: int, on_played: Played
) -> Player:
    return ContinuousPlayer(device, sample_rate, on_played)


def _default_capture(
    device: str | None, loop: asyncio.AbstractEventLoop, fmt: AudioFormat
) -> AudioSource:
    return AudioCapture(device, loop, audio_format=fmt)


# Upper bound on processed mic chunks waiting for the engine. It drains in real time; if it stalls,
# the oldest audio is dropped (stale speech is useless) instead of PCM piling up without limit. A
# chunk is one capture block, 100 ms, so 20 chunks is 2 s of backlog — the robot mic's bound too.
_OUT_QUEUE_MAXSIZE = 20


class _ProcessingSink:
    """The ``AudioSink`` handed to ``TTSEngine`` — plays each chunk; the player taps it as the
    reference when it goes out."""

    def __init__(self, coordinator: AudioProcessingCoordinator) -> None:
        self._c = coordinator

    def feed(self, chunk: bytes) -> None:
        self._c._feed(chunk)

    def drain(self) -> None:
        self._c._drain()

    def discard(self) -> None:
        self._c._discard()


class _ProcessingSource:
    """The ``AudioSource`` handed to ``ASREngine`` — processed mic frames onto the queue it drains."""

    def __init__(self, coordinator: AudioProcessingCoordinator) -> None:
        self._c = coordinator

    @property
    def audio_format(self) -> AudioFormat:
        """What the queue carries: the processor's working format. The engine reads it at its
        construction and converts for an ASR module fed another one."""
        return self._c._near_format

    def start(self) -> asyncio.Queue[bytes]:
        return self._c._source_start()

    def stop(self) -> None:
        self._c._source_stop()


class AudioProcessingCoordinator:
    """Bridges the TTS sink (far-end reference) to the ASR source (processed mic), via a ``FrameProcessor``.

    Construct it, wire ``.source`` into ``ASREngine(audio_source=…)`` always, and — when echo
    cancellation is on — ``.sink`` into ``TTSEngine(sink=…)`` and then call
    ``bind_far_rate(tts_engine.sample_rate)`` (the sink's ``ContinuousPlayer`` and the reference
    resampler are built there, once the TTS module's rate is known — the two-step in
    specs/audio-processing.md). Noise-suppression-only setups skip the sink and ``bind_far_rate``: the
    source still runs, cancelling against silence. ``.source`` captures and delivers the 16 kHz mono
    ``near_format`` (the working rate) and declares it, so the engine converts it for an ASR module
    fed another format.
    """

    def __init__(
        self,
        processor: FrameProcessor,
        *,
        asr_device: str | None,
        tts_device: str | int | None,
        near_format: AudioFormat = NEAR_FORMAT,
        resampler_factory: ResamplerFactory = _default_resampler,
        player_factory: PlayerFactory = _default_player,
        capture_factory: CaptureFactory = _default_capture,
        out_maxsize: int = _OUT_QUEUE_MAXSIZE,
    ) -> None:
        self._processor = processor
        self._out_maxsize = out_maxsize
        self._capture_error: str | None = None
        self._asr_device = asr_device
        self._tts_device = tts_device
        self._near_format = near_format
        self._resampler_factory = resampler_factory
        self._player_factory = player_factory
        self._capture_factory = capture_factory

        # Far-end (playback reference) path — built at bind_far_rate (echo cancellation only).
        self._player: Player | None = None
        self._resampler: Resampler | None = None
        self._far_rate: int | None = None
        self._far = np.zeros(0, dtype=np.int16)
        self._far_lock = threading.Lock()

        # Near-end (mic) path — built at source start.
        self._capture: AudioSource | None = None
        self._out_queue: asyncio.Queue[bytes] | None = None
        self._pump_task: asyncio.Task[None] | None = None
        self._near_buf = np.zeros(0, dtype=np.int16)

        self.sink: AudioSink = _ProcessingSink(self)
        self.source: AudioSource = _ProcessingSource(self)

    def bind_far_rate(self, far_rate: int) -> None:
        """Build the real player + reference resampler once the TTS module's ``sample_rate`` is known.

        Called only when echo cancellation is on (the sink is wired to TTS). Noise-suppression-only
        setups never call it — the far buffer stays empty and the processor sees silence references.
        The player's stream opens here and stays open until ``close``.

        Binding again at the same rate keeps the player: a speaker's ``play_stream`` binds before
        each run it plays. At another rate the old player is closed before the new one opens: a
        stream left running with nothing holding it is collected while PortAudio still calls it,
        which crashes the process.
        """
        if self._player is not None:
            if far_rate == self._far_rate:
                return
            self.close()
        self._resampler = self._resampler_factory(far_rate)
        self._player = self._player_factory(self._tts_device, far_rate, self._played)
        self._far_rate = far_rate

    @property
    def output_latency(self) -> float | None:
        """The voice's output latency as its player reports it, ``None`` before ``bind_far_rate`` or
        when the stream reports none."""
        latency = getattr(self._player, "output_latency", None)
        return latency if isinstance(latency, float) else None

    def close(self) -> None:
        """Close the player's stream (the app is exiting); a no-op when none was built."""
        if self._player is not None:
            self._player.close()
            self._player = None
            self._far_rate = None

    # --- Far-end reference ------------------------------------------------------------------------

    def _played(self, block: np.ndarray) -> None:
        """A block the player just sent to the device (its stream callback): the reference."""
        if self._resampler is None:
            return
        reference = self._resampler.process(block.tobytes())  # → int16 @16 kHz
        with self._far_lock:
            self._far = np.concatenate([self._far, reference])
            if (
                len(self._far) > _MAX_FAR_SAMPLES
            ):  # pathological backlog: keep the most recent
                self._far = self._far[-_MAX_FAR_SAMPLES:]

    def _feed(self, chunk: bytes) -> None:
        player = self._player
        if player is None:
            # feed before bind_far_rate — a wiring bug; drop rather than crash the TTS worker.
            logger.warning(
                "audio-processing sink fed before bind_far_rate(); dropping chunk"
            )
            return
        player.feed(chunk)  # the reference is taken as it plays (`_played`)

    def _drain(self) -> None:
        if self._player is not None:
            self._player.drain()
        # The far buffer is left to empty as the pump consumes it: at drain time it still holds the
        # reference for audio the mic has not finished hearing (output-buffer + acoustic latency), so
        # clearing it would leak the echo tail. The same goes for a discard.

    def _discard(self) -> None:
        if self._player is not None:
            self._player.discard()

    def _pop_far(self, n: int) -> np.ndarray:
        """Take the next *n* reference samples, zero-padded when the buffer is short (no playback)."""
        with self._far_lock:
            if len(self._far) >= n:
                frame = self._far[:n]
                self._far = self._far[n:]
                return frame
            frame = np.concatenate(
                [self._far, np.zeros(n - len(self._far), dtype=np.int16)]
            )
            self._far = np.zeros(0, dtype=np.int16)
            return frame

    # --- Near-end (mic) path (runs on the app event loop) ---------------------------------------

    def _source_start(self) -> asyncio.Queue[bytes]:
        loop = asyncio.get_running_loop()
        self._capture = self._capture_factory(self._asr_device, loop, self._near_format)
        raw_queue = self._capture.start()
        self._out_queue = asyncio.Queue(maxsize=self._out_maxsize)
        self._near_buf = np.zeros(0, dtype=np.int16)
        self._capture_error = None
        self._pump_task = asyncio.create_task(self._pump(raw_queue, self._out_queue))
        return self._out_queue

    @property
    def capture_error(self) -> str | None:
        """Why the processed mic went silent on its own (the pump failed); ``None`` while healthy.
        The embodiment's ``mic_error``: the engine goes on reporting ``running`` over a queue
        nothing fills any more."""
        return self._capture_error

    async def _pump(
        self, raw_queue: asyncio.Queue[bytes], out_queue: asyncio.Queue[bytes]
    ) -> None:
        """Process the raw mic into *out_queue* until cancelled, dropping the oldest chunk when the
        queue is full. A failure — a chunk that cannot be framed, the processor raising — is logged
        and kept as ``capture_error`` (cancellation by ``stop()`` is not one: it propagates)."""
        try:
            while True:
                chunk = await raw_queue.get()
                processed = self._process_chunk(chunk)
                if not processed:
                    continue
                if out_queue.full():
                    out_queue.get_nowait()  # the engine fell behind: drop the stalest chunk
                out_queue.put_nowait(processed)
        except Exception as exc:  # any pump failure is surfaced, not lost
            logger.exception("mic processing failed; ASR is receiving no audio")
            self._capture_error = f"mic processing failed: {exc}"

    def _process_chunk(self, chunk: bytes) -> bytes:
        """Run one mic chunk through the processor, framing it into 160-sample frames.

        Buffers across chunks so any chunk size works; emits processed audio for whole frames only, so
        the output stream tracks the mic's cadence (a <160-sample remainder waits for the next chunk).
        """
        self._near_buf = np.concatenate(
            [self._near_buf, np.frombuffer(chunk, dtype=np.int16)]
        )
        out: list[bytes] = []
        while len(self._near_buf) >= FRAME_SAMPLES:
            near_frame = self._near_buf[:FRAME_SAMPLES]
            self._near_buf = self._near_buf[FRAME_SAMPLES:]
            far_frame = self._pop_far(FRAME_SAMPLES)
            out.append(
                self._processor.process(near_frame.tobytes(), far_frame.tobytes())
            )
        return b"".join(out)

    def _source_stop(self) -> None:
        if self._pump_task is not None:
            self._pump_task.cancel()
            self._pump_task = None
        if self._capture is not None:
            self._capture.stop()
            self._capture = None


def build_coordinator(config: ComputerConfig) -> AudioProcessingCoordinator:
    """Build the audio-processing coordinator (WebRTC backend + resampler), or raise.

    The one caught build point, called from ``ComputerEmbodiment.connect()`` through its
    ``coordinator_factory`` seam. Raises ``ImportError`` if an optional dependency is absent — the
    WebRTC backend, or (when echo cancellation is on) the resampler the far-end tap needs — and
    ``RuntimeError`` if the computer's ``microphone`` is not an input device left at its default
    format: the processor opens that device itself, at its own 16 kHz mono linear16.
    Either is caught by the caller and reported in ``missing`` so the embodiment degrades to
    no-processing rather than failing. Validating the resampler here, not lazily in
    ``bind_far_rate``, keeps a partial install (backend present, resampler absent) on the
    graceful-degrade path.
    """
    ap = config.audio_processing
    mic = config.microphone
    if mic.type != "input-device":
        raise RuntimeError(
            f"audio processing needs the computer's microphone.type 'input-device' (the "
            f"microphone it opens and cleans), got '{mic.type}'"
        )
    # The processor captures at its working format, whatever the module is fed (the engine
    # converts). A format asked for the device is one it cannot honour: say so, not ignore it.
    wanted = mic.audio_format
    if (
        wanted.sample_rate not in (None, NEAR_FORMAT.sample_rate)
        or wanted.channels not in (None, NEAR_FORMAT.channels)
        or wanted.encoding not in (None, NEAR_FORMAT.encoding)
    ):
        raise RuntimeError(
            "audio processing captures at 16 kHz mono linear16: remove the computer's "
            "microphone.audio_format, or turn audio processing off"
        )
    # Echo cancellation needs a speaker to take its reference from; whether a voice is configured
    # is not this body's to know (specs/audio-processing.md, "Without a voice").
    echo_cancellation = config.echo_cancellation_on
    processor = WebRtcAudioProcessor(
        echo_cancellation=echo_cancellation,
        stream_delay_ms=ap.echo_cancellation.stream_delay_ms,
        noise_suppression=ap.noise_suppression.enabled,
        ns_level=ap.noise_suppression.level,
    )
    if echo_cancellation:
        # Echo cancellation resamples the far-end reference (in bind_far_rate, during the TTS build);
        # validate that dependency here — at the caught build point — so a missing resampler degrades
        # like a missing backend instead of surfacing later as an uncaught error.
        importlib.import_module("samplerate")
    return AudioProcessingCoordinator(
        processor,
        asr_device=mic.device,
        tts_device=config.speaker.device,
    )
