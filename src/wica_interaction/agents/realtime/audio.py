"""The microphone, as the server wants it (specs/realtime-agent.md, "Hearing").

A body's microphone gives 16-bit PCM in its own format; the server takes mono PCM at its own rate
(24 kHz by default). The agent converts with its own small resampler, so the package stands on
its own. It also has its own mute: silence of the same length while the person has muted it, or
while a reply is being said with ``mute_while_speaking``.
"""

from __future__ import annotations

import asyncio
import bisect
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from asr_engine.audio import AudioFormat, AudioSource

_logger = logging.getLogger(__name__)

# The OpenAI Realtime protocol's PCM rate; Hugging Face's server also takes its native 16 kHz.
TARGET_RATE = 24000


def target_format(rate: int = TARGET_RATE) -> AudioFormat:
    """The format asked of a microphone: mono 16-bit PCM at *rate*."""
    return AudioFormat(sample_rate=rate, channels=1, encoding="linear16")


class Resampler:
    """16-bit PCM at any rate and channel count to mono 16-bit PCM at *rate*.

    Channels are averaged. A whole-number rate ratio (48 kHz to 16 kHz) averages blocks of
    samples; any other ratio interpolates linearly, carrying samples over from one chunk to the
    next so that chunks join without a step. Another encoding is refused when built."""

    def __init__(self, source: AudioFormat, rate: int = TARGET_RATE) -> None:
        if source.encoding != "linear16":
            raise ValueError(
                f"the microphone gives {source.encoding!r} audio; the realtime agent reads "
                "16-bit PCM ('linear16') only"
            )
        self._rate = source.sample_rate
        self._target = rate
        self._channels = source.channels
        self._ratio = self._rate / rate
        self._whole = self._rate % rate == 0 and self._rate >= rate
        # Samples left over: a partial block, or the tail for interpolation.
        self._pending = np.zeros(0, dtype=np.float32)
        self._position = 0.0  # where the next output sample falls, in pending's samples

    def __call__(self, pcm: bytes) -> bytes:
        if not pcm:
            return b""
        frame = 2 * self._channels
        usable = len(pcm) - len(pcm) % frame
        samples = np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32)
        if self._channels > 1:
            samples = samples.reshape(-1, self._channels).mean(axis=1)
        if self._rate == self._target:
            return _to_pcm(samples)
        data = np.concatenate([self._pending, samples])
        if self._whole:
            step = self._rate // self._target
            blocks = len(data) // step
            out = data[: blocks * step].reshape(blocks, step).mean(axis=1)
            self._pending = data[blocks * step :]
            return _to_pcm(out)
        positions = np.arange(self._position, len(data) - 1, self._ratio)
        if len(positions) == 0:
            self._pending = data
            return b""
        out = np.interp(positions, np.arange(len(data)), data)
        following = positions[-1] + self._ratio
        consumed = min(int(following), len(data) - 1)
        self._position = following - consumed
        self._pending = data[consumed:]
        return _to_pcm(out)


def _to_pcm(samples: np.ndarray) -> bytes:
    return np.clip(np.round(samples), -32768, 32767).astype("<i2").tobytes()


@dataclass
class MuteSwitch:
    """The person's mute: read and set by the page's mute button, read by the microphone."""

    muted: bool = False


class AudioClock:
    """When each part of the audio sent was captured: positions in the session's input audio, in
    milliseconds from its first sample, as a server reports them (``audio_start_ms``,
    ``audio_end_ms``), turned back into wall-clock nanoseconds.

    The microphone sends one continuous stream (silence while muted), so a position is an amount of
    audio; each chunk is recorded with when its last sample was captured: when it was read, or, for
    chunks that arrive in a burst, no sooner than the previous one's end plus its own length, since
    audio is never captured faster than it lasts. The last ``keep`` chunks are kept."""

    def __init__(self, keep: int = 20000) -> None:
        self._keep = keep
        self._starts: list[float] = []  # each chunk's first sample, in ms of audio sent
        self._ends: list[float] = []  # and its end
        self._captured: list[
            int
        ] = []  # when its last sample was captured, wall-clock ns
        self._sent_ms = 0.0

    def add(self, duration_ms: float, read_ns: int) -> None:
        captured = read_ns
        if self._captured:
            captured = max(read_ns, self._captured[-1] + round(duration_ms * 1_000_000))
        self._starts.append(self._sent_ms)
        self._sent_ms += duration_ms
        self._ends.append(self._sent_ms)
        self._captured.append(captured)
        if len(self._ends) > 2 * self._keep:
            del self._starts[: self._keep]
            del self._ends[: self._keep]
            del self._captured[: self._keep]

    def at(self, position_ms: float) -> int | None:
        """When the audio at *position_ms* was captured, or ``None`` past what was sent or older
        than what is kept."""
        if (
            not self._ends
            or position_ms > self._sent_ms
            or position_ms < self._starts[0]
        ):
            return None
        i = min(bisect.bisect_left(self._ends, position_ms), len(self._ends) - 1)
        return self._captured[i] - round((self._ends[i] - position_ms) * 1_000_000)


class Microphone:
    """The body's microphone read, converted and handed on, chunk by chunk.

    While ``silent()`` is true (the person muted it, or a reply is being said with
    ``mute_while_speaking``) it sends silence of the same length instead of what was heard: the
    server keeps its timing, and hears nothing."""

    def __init__(
        self,
        source: AudioSource,
        send: Callable[[bytes], None],
        *,
        silent: Callable[[], bool] = lambda: False,
        rate: int = TARGET_RATE,
    ) -> None:
        self._source = source
        self._send = send
        self._silent = silent
        fmt = getattr(source, "audio_format", None)
        self._convert = Resampler(
            fmt if isinstance(fmt, AudioFormat) else target_format(rate), rate
        )
        self._rate = rate
        self._task: asyncio.Task[None] | None = None
        # When each part of what was sent was captured (specs/realtime-agent.md, "What the page
        # shows").
        self.clock = AudioClock()
        # Why the microphone stopped by itself; None while it runs.
        self.error: str | None = None

    def start(self) -> None:
        queue = self._source.start()
        self._task = asyncio.get_running_loop().create_task(self._pump(queue))

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        try:
            self._source.stop()
        except Exception:
            _logger.exception("the microphone did not stop cleanly")

    async def _pump(self, queue: asyncio.Queue[bytes]) -> None:
        try:
            while True:
                chunk = await queue.get()
                read_ns = time.time_ns()
                if not isinstance(chunk, bytes | bytearray) or not chunk:
                    continue
                pcm = self._convert(bytes(chunk))
                if not pcm:
                    continue
                if self._silent():
                    pcm = bytes(len(pcm))
                self.clock.add(len(pcm) / 2 / self._rate * 1000, read_ns)
                self._send(pcm)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - reported as the agent's error
            self.error = f"the microphone stopped: {type(exc).__name__}: {exc}"
            _logger.warning("%s", self.error)
