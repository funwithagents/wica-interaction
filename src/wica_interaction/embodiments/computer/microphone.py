"""The computer's microphone: an input device of the sound card, or a sound file played as one
(specs/computer-embodiment.md, "The devices"). ``sounddevice`` and ``soundfile`` are imported when a
source starts or reads a file, not with the module.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from wica_interaction.embodiments.computer.config import MicrophoneConfig
from wica_interaction.microphone_device import (
    AudioFormat,
    AudioSource,
    MicrophoneDevice,
)

if TYPE_CHECKING:
    from wica_interaction.embodiments.computer.audio_processing import (
        AudioProcessingCoordinator,
    )

# How much audio a chunk holds.
CHUNK_S = 0.1


def linear16_to_mulaw(pcm: bytes) -> bytes:
    """Signed 16-bit little-endian PCM as G.711 μ-law, one byte per sample (``audioop``, which
    did it, is gone from Python 3.13)."""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.int32)
    bias, clip = 0x84, 32635
    sign = (samples >> 8) & 0x80  # 0x80 for negatives, else 0
    magnitude = np.minimum(np.abs(samples), clip) + bias
    segment = (magnitude >> 7) & 0xFF
    exponent = np.zeros_like(segment)
    nonzero = segment > 0
    exponent[nonzero] = np.floor(np.log2(segment[nonzero])).astype(np.int32)
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    encoded = ~(sign | (exponent << 4) | mantissa) & 0xFF
    return encoded.astype(np.uint8).tobytes()


def _encoded(pcm: bytes, fmt: AudioFormat) -> bytes:
    """*pcm*, captured or decoded as 16-bit, in *fmt*'s encoding."""
    return linear16_to_mulaw(pcm) if fmt.encoding == "mulaw" else pcm


def _chunk_frames(fmt: AudioFormat) -> int:
    return max(round(fmt.sample_rate * CHUNK_S), 1)


def _open_input(
    device: int | str | None, fmt: AudioFormat, callback: Callable[..., None]
) -> Any:
    """An input stream of ``sounddevice``, not started. A name must be exactly an input device's;
    the error lists them."""
    import sounddevice as sd

    if isinstance(device, str):
        devices: Any = sd.query_devices()
        names = [d["name"] for d in devices if d["max_input_channels"] > 0]
        if device not in names:
            raise ValueError(
                f"input device {device!r} not found; this machine has: "
                f"{', '.join(names) or 'none'}"
            )
    return sd.InputStream(
        samplerate=fmt.sample_rate,
        channels=fmt.channels,
        dtype="int16",
        blocksize=_chunk_frames(fmt),
        device=device,
        callback=callback,
    )


StreamFactory = Callable[[int | str | None, AudioFormat, Callable[..., None]], Any]


class InputDeviceSource:
    """An input device as an ``AudioSource``, opened at each ``start()`` at *audio_format*. The
    capture is always 16-bit; ``mulaw`` is encoded from it."""

    def __init__(
        self,
        device: int | str | None,
        audio_format: AudioFormat,
        *,
        stream_factory: StreamFactory = _open_input,
    ) -> None:
        self._device = device
        self.audio_format = audio_format
        self._open = stream_factory
        self._stream: Any = None

    def start(self) -> asyncio.Queue[bytes]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes] = asyncio.Queue()
        fmt = self.audio_format

        def captured(indata: Any, _frames: int, _time: object, _status: object) -> None:
            # On the audio library's thread, over a buffer it reuses: copied before it is queued.
            loop.call_soon_threadsafe(queue.put_nowait, _encoded(bytes(indata), fmt))

        stream = self._open(self._device, fmt, captured)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self._stream = stream
        return queue

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()


def read_file_format(path: str | Path) -> tuple[int, int]:
    """The sample rate and the channel count of the sound file at *path*, from its header.
    ``FileNotFoundError`` for a missing file, ``ValueError`` for one that cannot be read."""
    import soundfile as sf

    if not Path(path).is_file():
        raise FileNotFoundError(f"sound file not found: {path}")
    try:
        info = sf.info(str(path))
    except sf.LibsndfileError as exc:
        raise ValueError(f"{path}: not a readable sound file ({exc})") from exc
    return info.samplerate, info.channels


class FileSource:
    """A sound file as an ``AudioSource``: decoded and queued at the pace of real time, then
    *trailing_silence_s* of silence, then nothing more. *audio_format* has the file's own rate
    and channels: nothing is resampled."""

    def __init__(
        self,
        path: str | Path,
        audio_format: AudioFormat,
        *,
        trailing_silence_s: float = 0.0,
    ) -> None:
        self._path = Path(path)
        self.audio_format = audio_format
        self._trailing_silence_s = trailing_silence_s
        self._task: asyncio.Task[None] | None = None

    def start(self) -> asyncio.Queue[bytes]:
        queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._task = asyncio.get_running_loop().create_task(self._play(queue))
        return queue

    def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()

    async def _play(self, queue: asyncio.Queue[bytes]) -> None:
        length = _chunk_frames(self.audio_format) / self.audio_format.sample_rate
        for chunk in self._chunks():
            queue.put_nowait(chunk)
            await asyncio.sleep(length)

    def _chunks(self) -> Iterator[bytes]:
        import soundfile as sf

        fmt = self.audio_format
        frames = _chunk_frames(fmt)
        for block in sf.blocks(
            str(self._path), blocksize=frames, dtype="int16", always_2d=True
        ):
            yield _encoded(np.ascontiguousarray(block, dtype="<i2").tobytes(), fmt)
        silence = _encoded(bytes(frames * fmt.channels * 2), fmt)
        for _ in range(int(self._trailing_silence_s * fmt.sample_rate / frames)):
            yield silence


class ComputerMicrophoneDevice(MicrophoneDevice):
    """The computer's microphone, in the ``microphone`` slot: the audio-processing coordinator's
    cleaned source when *coordinator* gives one, else what the config names, an input device or a
    sound file played as one."""

    def __init__(
        self,
        config: MicrophoneConfig,
        coordinator: Callable[[], AudioProcessingCoordinator | None] = lambda: None,
    ) -> None:
        self._config = config
        self._coordinator = coordinator

    def capture(self, preferred: AudioFormat) -> AudioSource:
        """The processed microphone, in its own 16 kHz format, when processing runs. Otherwise the
        input device, opened at each start at each field of ``audio_format`` the config sets, else
        *preferred*'s; or the file, at its own rate and channels."""
        coordinator = self._coordinator()
        if coordinator is not None:
            return coordinator.source
        config = self._config
        if config.type == "file":
            assert config.audio_file is not None  # the parser requires it of a file
            rate, channels = read_file_format(config.audio_file)
            return FileSource(
                config.audio_file,
                AudioFormat(rate, channels, preferred.encoding),
                trailing_silence_s=config.trailing_silence_s,
            )
        return InputDeviceSource(config.device, config.audio_format.over(preferred))

    @property
    def error(self) -> str | None:
        """Why the processed microphone went silent (the coordinator's pump failed), ``None``
        while healthy. Without a coordinator, always ``None``: a plain capture that dies raises
        in what reads it, which reports it its own way."""
        coordinator = self._coordinator()
        return coordinator.capture_error if coordinator is not None else None
