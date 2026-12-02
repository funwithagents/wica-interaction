"""The microphone the person can mute (specs/asr-bridge.md, "Muting the microphone").

``MutableMic`` is the audio source the ASR engine reads whenever it listens to a microphone. It
wraps another source — the embodiment's mic, or a capture of the input device it opens itself when
the embodiment supplies none — and passes each chunk through unchanged, or, while ``muted``, as
silence of the same length. The recognizer keeps receiving a continuous stream either way, so
nothing downstream of the audio knows about the mute.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from asr_engine.audio import AudioFormat, AudioSource

# One sample's worth of digital silence per encoding: μ-law's zero is not the zero byte.
_SILENCE = {"linear16": b"\x00", "mulaw": b"\xff"}


def silence_like(chunk: bytes, encoding: str) -> bytes:
    """Silence as long as *chunk*, in *encoding*."""
    return _SILENCE.get(encoding, b"\x00") * len(chunk)


class MutableMic:
    """An asr-engine ``AudioSource`` over *inner*, silent while ``muted``.

    Built over no source, it opens one at each ``start()`` with the factory ``use`` was given.
    ``muted`` is written from any thread and read once per chunk. ``encoding`` is the encoding of
    the chunks when the source declares no format: the engine's, set by whoever builds the engine.
    """

    def __init__(self, inner: AudioSource | None = None) -> None:
        self._inner = inner
        self._open: Callable[[], AudioSource] | None = None
        self._opened_format: AudioFormat | None = None
        self._active: AudioSource | None = None
        self._pump: asyncio.Task[None] | None = None
        self.muted = False
        self.encoding = "linear16"

    @property
    def wraps_a_source(self) -> bool:
        """Whether it was built over a source, as opposed to opening its own."""
        return self._inner is not None

    def use(
        self,
        open_source: Callable[[], AudioSource],
        audio_format: AudioFormat | None = None,
    ) -> None:
        """The factory for the source to open at ``start()`` when built over none, and the format
        that source will produce, when it is known before it is opened."""
        self._open = open_source
        self._opened_format = audio_format

    @property
    def audio_format(self) -> AudioFormat | None:
        """What the wrapped source declares, or the format ``use`` was given; ``None`` (the
        engine's own format) when neither says."""
        if self._inner is not None:
            return getattr(self._inner, "audio_format", None)
        return self._opened_format

    def start(self) -> asyncio.Queue[bytes]:
        source = self._inner
        if source is None:
            if self._open is None:
                raise ValueError("the microphone has no source to open")
            source = self._open()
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
