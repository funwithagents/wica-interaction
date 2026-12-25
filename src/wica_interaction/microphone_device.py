"""The microphone: ``MicrophoneDevice``, what it gives (``AudioFormat``, ``AudioSource``), and the
mute every body's microphone shares (specs/device.md).

A capability adapts its own library to these types, so this module imports no recognizer and no
audio library.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

from wica_interaction.device import Device

# One sample's worth of digital silence per encoding: μ-law's zero is not the zero byte.
_SILENCE = {"linear16": b"\x00", "mulaw": b"\xff"}


@dataclass(frozen=True)
class AudioFormat:
    """The format of raw audio: a rate, a channel count (interleaved when more than one) and an
    encoding, ``linear16`` (signed 16-bit little-endian) or ``mulaw`` (G.711)."""

    sample_rate: int = 16000
    channels: int = 1
    encoding: str = "linear16"

    def __post_init__(self) -> None:
        if self.encoding not in _SILENCE:
            raise ValueError(
                f"unsupported audio encoding {self.encoding!r}: it is one of "
                f"{', '.join(repr(e) for e in _SILENCE)}"
            )
        if self.sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {self.sample_rate}")
        if self.channels <= 0:
            raise ValueError(f"channels must be positive, got {self.channels}")


class AudioSource(Protocol):
    """What a microphone gives.

    A source that produces a format of its own says so in an ``audio_format`` attribute (an
    ``AudioFormat``), readable before ``start()``; one without the attribute, or with ``None``
    there, produces the format it was asked for."""

    def start(self) -> asyncio.Queue[bytes]:
        """Open it, on the running loop, and return the queue it owns and feeds with chunks of
        raw audio, of any reasonable size."""
        ...

    def stop(self) -> None:
        """Close it; it can be started again."""
        ...


class _MutableSource:
    """An ``AudioSource`` over what a microphone captures: each chunk as it is, or, while
    the microphone is muted, silence of the same length, so that what listens keeps receiving a
    continuous stream (specs/device.md, "Muting the microphone")."""

    def __init__(
        self, microphone: MicrophoneDevice, inner: AudioSource, preferred: AudioFormat
    ) -> None:
        self._microphone = microphone
        self._inner = inner
        self._preferred = preferred
        self._pump: asyncio.Task[None] | None = None

    @property
    def audio_format(self) -> AudioFormat | None:
        """What the captured source declares; ``None`` (the preferred format) when nothing."""
        return getattr(self._inner, "audio_format", None)

    def start(self) -> asyncio.Queue[bytes]:
        incoming = self._inner.start()
        outgoing: asyncio.Queue[bytes] = asyncio.Queue()
        encoding = (self.audio_format or self._preferred).encoding
        silence = _SILENCE.get(encoding, b"\x00")

        async def pump() -> None:
            while True:
                chunk = await incoming.get()
                # Only audio is silenced: anything else on the queue passes as it is.
                if self._microphone.muted and isinstance(chunk, bytes | bytearray):
                    chunk = silence * len(chunk)
                outgoing.put_nowait(chunk)

        self._pump = asyncio.get_running_loop().create_task(pump())
        return outgoing

    def stop(self) -> None:
        pump, self._pump = self._pump, None
        if pump is not None:
            pump.cancel()
            self._inner.stop()


class MicrophoneDevice(Device):
    """A microphone: what a recognizer reads.

    A body's microphone writes ``capture``; what listens calls ``source``, which is silent while
    ``muted``. So the person's mute holds for whatever reads the microphone, which has nothing to do
    for it (specs/device.md, "Muting the microphone")."""

    # Whether the person muted it: the session's to set, from any thread; read once per chunk.
    muted: bool = False

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.source is not MicrophoneDevice.source:
            raise TypeError(
                f"{cls.__name__} overrides 'source', which mutes the microphone: write "
                "'capture' instead"
            )

    def source(self, preferred: AudioFormat) -> AudioSource:
        """The ``AudioSource`` a listener reads: what ``capture`` gives, silent while
        the microphone is muted. *preferred* is the listener's own format; a source with a format
        of its own declares it as its ``audio_format``, which the listener converts from."""
        return _MutableSource(self, self.capture(preferred), preferred)

    def capture(self, preferred: AudioFormat) -> AudioSource:
        """What the microphone hears, muted or not: what a body writes. A device that can open at
        any format honours *preferred*; one with a format of its own ignores it and declares its
        ``audio_format``."""
        raise NotImplementedError
