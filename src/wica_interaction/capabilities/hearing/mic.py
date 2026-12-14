"""The microphone the person can mute (specs/asr-bridge.md, "Muting the microphone").

``MutableMic`` is the audio source the ASR engine reads. It wraps another source — the one the
body's microphone device gives — and passes each chunk through unchanged, or, while ``muted``, as
silence of the same length. The recognizer keeps receiving a continuous stream either way, so
nothing downstream of the audio knows about the mute.
"""

from __future__ import annotations

import asyncio

from asr_engine.audio import AudioFormat, AudioSource

# One sample's worth of digital silence per encoding: μ-law's zero is not the zero byte.
_SILENCE = {"linear16": b"\x00", "mulaw": b"\xff"}


def silence_like(chunk: bytes, encoding: str) -> bytes:
    """Silence as long as *chunk*, in *encoding*."""
    return _SILENCE.get(encoding, b"\x00") * len(chunk)


class MutableMic:
    """An asr-engine ``AudioSource`` over another one, silent while ``muted``.

    Built empty, then given the source to wrap (``wrap``): the microphone device's source is asked
    for at the recognizer's own format, which is known only once its engine exists. ``muted`` is
    written from any thread and read once per chunk. ``encoding`` is the encoding of the chunks
    when the source declares no format: the engine's, set by whoever builds the engine.
    """

    def __init__(self, inner: AudioSource | None = None) -> None:
        self._inner = inner
        self._active: AudioSource | None = None
        self._pump: asyncio.Task[None] | None = None
        self.muted = False
        self.encoding = "linear16"

    def wrap(self, source: AudioSource) -> None:
        """The source to read, set before the first ``start()``."""
        self._inner = source

    @property
    def audio_format(self) -> AudioFormat | None:
        """What the wrapped source declares; ``None`` (the engine's own format) when it declares
        nothing, or before a source was given."""
        return getattr(self._inner, "audio_format", None)

    def start(self) -> asyncio.Queue[bytes]:
        source = self._inner
        if source is None:
            raise ValueError("the microphone has no source to read")
        incoming = source.start()
        self._active = source
        declared = getattr(source, "audio_format", None)
        encoding = declared.encoding if declared is not None else self.encoding
        outgoing: asyncio.Queue[bytes] = asyncio.Queue()

        async def pump() -> None:
            while True:
                chunk = await incoming.get()
                # Only audio is silenced: anything else on the queue passes as it is.
                if self.muted and isinstance(chunk, bytes | bytearray):
                    chunk = silence_like(chunk, encoding)
                outgoing.put_nowait(chunk)

        self._pump = asyncio.get_running_loop().create_task(pump())
        return outgoing

    def stop(self) -> None:
        if self._pump is not None:
            self._pump.cancel()
            self._pump = None
        if self._active is not None:
            self._active.stop()
            self._active = None
