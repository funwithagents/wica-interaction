"""The source the ASR engine is built over, given to it afterwards (specs/asr-bridge.md, "The source
is given after the engine")."""

from __future__ import annotations

import asyncio

from asr_engine.audio import AudioFormat

from wica_interaction.microphone_device import AudioSource


class MicRelay:
    """An asr-engine ``AudioSource`` that reads the device's source it was given last, touching no
    audio. This is where the core's types meet asr-engine's, which takes only its own
    ``AudioFormat`` class from a source.

    The microphone device's source is asked for at the recognizer's own format, which is known only
    once its engine exists, and a switch of body gives another: the engine keeps the relay."""

    def __init__(self) -> None:
        self._source: AudioSource | None = None
        self._active: AudioSource | None = None

    def wrap(self, source: AudioSource) -> None:
        """The source to read from the next ``start()``."""
        self._source = source

    @property
    def audio_format(self) -> AudioFormat | None:
        """What the source declares, in asr-engine's class; ``None`` (the engine's own format)
        when it declares nothing, or before one was given."""
        declared = getattr(self._source, "audio_format", None)
        if declared is None:
            return None
        return AudioFormat(
            sample_rate=declared.sample_rate,
            channels=declared.channels,
            encoding=declared.encoding,
        )

    def start(self) -> asyncio.Queue[bytes]:
        if self._source is None:
            raise ValueError("the microphone has no source to read")
        queue = self._source.start()
        self._active = self._source
        return queue

    def stop(self) -> None:
        active, self._active = self._active, None
        if active is not None:
            active.stop()
