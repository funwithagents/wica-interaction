"""The agent embodied in the machine it runs on: a TTS voice, the local mic, a webcam.

Speech out through the local speakers via a [`tts-engine`](../../../../tts-engine) ``TTSEngine``,
speech in from the local microphone — optionally cleaned by
[audio processing](audio_processing.py) (WebRTC echo cancellation and noise suppression) — and the
person's hand signs read through a webcam. It has no actions beyond speaking. One implementation of
the [Embodiment](../embodiment.py) protocol; see specs/computer-embodiment.md.

Construction does no I/O and opens no device: ``enter()`` builds the coordinator (when a processing
feature is on) and the TTS engine, wiring the two together through the seams the engines already
expose — the sink for the far-end reference, the source for the cleaned mic — and recording each
failure in ``missing`` rather than raising, so a body with a degraded voice or no processing is
still a body. The voice keeps the one contract every embodiment's ``say`` has: it stays wired, and
with no engine it answers ``"TTS error: …"`` instead of disappearing.

A config with no ``tts`` section is a body with no voice by choice, not a degraded one: its output
Command is ``TextVoice.say``, which speaks nothing — the page shows the text — and nothing of
tts-engine is built.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from asr_engine.audio import AudioSource
from tts_engine.config import TTSEngineConfig
from tts_engine.engine import TTSEngine
from tts_engine.modules.base import TTSError
from tts_engine.utterance import (
    ATTR_OUTPUT_LATENCY_SECONDS,
    EVENT_FIRST_AUDIO,
    EVENT_PLAYBACK_STARTED,
)
from tts_engine.utterance import SPAN_NAME as UTTERANCE_SPAN
from vision_modules import FrameSource, OpenCVSource
from wica import Command, OutputStream

from wica_interaction.computer.audio_processing import (
    AudioProcessingCoordinator,
    build_coordinator,
)
from wica_interaction.computer.config import ComputerConfig
from wica_interaction.embodiment import (
    EMPTY_UTTERANCE,
    EmbodimentView,
    Input,
    Voice,
    display_frame,
)
from wica_interaction.gesture_input import CameraFeed, StreamFeed
from wica_interaction.latency import EffectStart
from wica_interaction.sayable import speakable

logger = logging.getLogger(__name__)

# What the text-only `say` answers for a tag with nothing in it.
EMPTY_TEXT = "Error: text must not be empty"

# Appended to the persona when the config has no `tts` section: the persona file describes a spoken
# conversation, and the model must know its replies are read.
TEXT_ONLY_ADDENDUM = """## Your replies are shown as text

You have no voice on this computer. The person still talks to you out loud, but what you write \
inside a `<say>…</say>` tag is shown to them as text on their screen, not spoken. Write it to be \
read: keep it short and plain, with no headings, bullet points or code blocks, and write numbers \
and times the usual written way ("3:20 PM")."""


class TextVoice:
    """The computer's output Command when the config has no ``tts`` section: a ``say`` that speaks
    nothing. The page already shows what the agent set out to say, from the Command's own text, so
    there is nothing to play and nothing to build. Its own class because the Command's name is the
    tag the model writes (``say``) and its docstring is what the model is taught about it — which
    must differ from the spoken voice's."""

    async def say(self, text: OutputStream) -> str:
        """Your replies to the user: shown as text on their screen. Nothing is spoken aloud."""
        if not (await text.read()).strip():
            return EMPTY_TEXT
        return "OK"


class WebcamSource:
    """The local webcam as a ``CameraSource``, over ``vision-modules``' own ``OpenCVSource`` (OpenCV
    is the library's ``opencv`` extra, pulled by the app's ``vision`` extra and imported only when
    the device is opened). The embodiment hands it to the gesture input behind a ``StreamFeed``.

    Obeys the three rules every camera source does (specs/gesture-input.md, "``StreamFeed``"): it
    paces itself to ``fps`` (the provider calls ``read()`` back-to-back, and a
    webcam delivering 30 fps into a 10 fps hand stage would be wasted captures) by waiting *before*
    it reads the device, so the frame it returns was just captured, not held back for an interval;
    a device that cannot
    be opened — or a read that fails — is recorded in ``capture_error`` and retried at the poll rate,
    so an unplugged webcam shows on the Vision line and heals when plugged back in; and only
    ``close()`` makes ``read()`` return ``None``. A device that delivered frames and then yields
    none has ended (a video file played through, an image file read once, a webcam unplugged
    mid-stream: OpenCV returns no frame rather than raising), so it is reopened in the same poll;
    one that has delivered nothing yet is still warming up and is polled again as is. No
    mirroring: the classifier sees the frame as captured.
    """

    def __init__(
        self,
        device: int | str,
        *,
        fps: float,
        opener: Callable[[int | str], FrameSource] = OpenCVSource,
    ) -> None:
        if fps <= 0:
            raise ValueError("fps must be > 0")
        self._interval = 1.0 / fps
        # When the next poll of the device is due (capture thread only). Reset by `open()`, so
        # the first read is immediate.
        self._next_poll = 0.0
        self._inner = opener(device)  # constructed, not opened: open() does that
        self._opened = False
        # Whether the device delivered a frame since it was last opened: a missing frame after one
        # is the end of the stream, before one it is a webcam still warming up.
        self._delivered = False
        self._error: str | None = None
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._closed.set()

    @property
    def capture_error(self) -> str | None:
        """Why the device could not be opened or read; ``None`` while healthy."""
        with self._lock:
            return self._error

    def open(self) -> None:
        """Open the device — never raises: a device that is not there is a ``capture_error`` the UI
        shows, and ``read()`` keeps retrying the open at the poll rate."""
        self._next_poll = 0.0
        self._closed.clear()
        self._open_device()

    def _open_device(self) -> None:
        # Nothing to open once closed: a poll that was already past its closed check when `close()`
        # ran must not open the device again only to release it.
        if self._opened or self._closed.is_set():
            return
        try:
            self._inner.open()
        except Exception as exc:  # noqa: BLE001 - a missing device is visible, not fatal
            self._record(f"camera open failed: {exc}")
            return
        # `close()` may have run while the open was in flight (a retry on the capture thread racing
        # teardown on the main one). It then found nothing to close, so the device opened here
        # would outlive the source: close it again instead of keeping it.
        with self._lock:
            closed_meanwhile = self._closed.is_set()
            self._opened = not closed_meanwhile
            self._delivered = False
        if closed_meanwhile:
            self._inner.close()
            return
        self._clear_error()

    def read(self) -> np.ndarray | None:
        """The next frame, or ``None`` once closed. Never ``None`` for "no frame yet"."""
        while not self._closed.is_set():
            # Pace first, read after: the interval is waited out before the device is polled, so
            # the frame handed over is fresh. Waiting after the read would age every frame by a
            # whole interval before the hand stage could see it.
            if self._closed.wait(max(self._next_poll - time.monotonic(), 0.0)):
                break
            self._next_poll = time.monotonic() + self._interval
            self._open_device()  # a retry when a previous open failed; a no-op once open
            frame = self._read_frame() if self._opened else None
            if frame is not None:
                self._clear_error()
                return frame
        return None

    def _read_frame(self) -> np.ndarray | None:
        try:
            frame = self._inner.read()
        except Exception as exc:  # noqa: BLE001 - a device that went away is visible, not fatal
            self._record(f"camera read failed: {exc}")
            # The device is gone: drop it so the next poll re-opens rather than re-reading a dead one.
            self._drop_device()
            return None
        if frame is not None:
            self._delivered = True
            return frame
        if not self._delivered:
            return None  # still warming up: poll again
        # The stream ended: reopen now, so a file loops with no gap and a webcam that went away
        # shows its open failure.
        self._drop_device()
        self._open_device()
        if not self._opened:
            return None
        try:
            frame = self._inner.read()
        except Exception as exc:  # noqa: BLE001 - as above
            self._record(f"camera read failed: {exc}")
            self._drop_device()
            return None
        if frame is not None:
            self._delivered = True
        return frame

    def _drop_device(self) -> None:
        """Release the device so the next open is a real one (``OpenCVSource.open()`` is a no-op
        while its capture is held)."""
        with self._lock:
            opened, self._opened = self._opened, False
        if opened:
            self._inner.close()

    def _record(self, message: str) -> None:
        with self._lock:
            transition = self._error != message
            self._error = message
        if transition:  # log the transition, not every poll
            logger.warning(
                "webcam unavailable; vision is receiving no frames: %s", message
            )

    def _clear_error(self) -> None:
        with self._lock:
            recovered = self._error is not None
            self._error = None
        if recovered:
            logger.info("webcam recovered")

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            opened, self._opened = self._opened, False
        if opened:
            self._inner.close()

    def fps(self) -> float:
        """The poll rate this source paces itself to (a webcam's own rate is unknown or irrelevant)."""
        return 1.0 / self._interval


class ComputerEmbodiment:
    """The agent embodied in the machine the app runs on (specs/computer-embodiment.md)."""

    display_name = "computer"

    def __init__(
        self,
        config: ComputerConfig,
        *,
        tts_engine: TTSEngine | None = None,  # test seam
        coordinator_factory: Callable[
            [ComputerConfig], AudioProcessingCoordinator
        ] = build_coordinator,
    ) -> None:
        self._config = config
        self._injected_engine = tts_engine
        self._factory = coordinator_factory
        self._coordinator: AudioProcessingCoordinator | None = None
        self._engine: TTSEngine | None = None
        self._feed: StreamFeed | None = (
            None  # the webcam, once `camera()` built it (vision on)
        )
        # Why there is no engine, once `enter()` failed to build one: what `say` answers with.
        self._voice_error: str | None = None
        # No `tts` section (and no engine injected): the replies are text on the page.
        self._text_only = config.tts_engine is None and tts_engine is None
        self._text_voice = TextVoice()
        self.missing: list[str] = []

    async def enter(self) -> None:
        """Build the audio-processing coordinator (when a feature is on) and the voice, on the app
        loop. Neither failure is fatal: each is one ``missing`` line and the member it backs
        degrades — no coordinator means the mic goes straight to ASR, no engine means a ``say`` that
        reports the TTS error. With no ``tts`` section there is no voice to build, and echo
        cancellation, having nothing to cancel, is off."""
        ap = self._config.audio_processing
        if ap.echo_cancellation.enabled and not self._config.echo_cancellation_on:
            logger.info("no tts section: echo cancellation has no voice to cancel, off")
        if self._config.processing_on:
            try:
                self._coordinator = self._factory(self._config)
            except Exception as exc:  # noqa: BLE001 - processing degrades alone, whatever broke it
                # The extra absent (ImportError), an ASR source the processor cannot capture
                # (RuntimeError), or anything else a native audio dependency raises: the body is
                # up, its mic going straight to ASR.
                self.missing.append(f"Audio processing: {exc}")
        # The TTS far-end tap (and its rate binding) is needed only for echo cancellation; noise
        # suppression processes the mic alone. So the sink is wired only when AEC is on.
        sink = (
            self._coordinator.sink
            if self._coordinator is not None and self._config.echo_cancellation_on
            else None
        )
        if self._text_only:
            return
        try:
            engine = (
                self._injected_engine
                if self._injected_engine is not None
                else TTSEngine(_required(self._config.tts_engine), sink=sink)
            )
            if sink is not None:
                assert (
                    self._coordinator is not None
                )  # sink is set only with a coordinator
                # Two-step: the sink's player/resampler need the module's rate, known only now.
                self._coordinator.bind_far_rate(engine.sample_rate)
            self._engine = engine
        except Exception as exc:  # noqa: BLE001 - the voice degrades alone, whatever broke it
            # A key unset or a misconfigured module (tts-engine's ConfigError), the provider's extra
            # not installed (ImportError — the SDK import is lazy inside the module), or anything
            # else a provider's constructor raises (a local model that fails to load): the body is
            # up — mic and camera included — it just cannot speak, and `say` says why.
            self._voice_error = str(exc)
            self.missing.append(f"TTS: {exc}")

    async def exit(self) -> None:
        """Close the coordinator's voice stream, kept open for the app's lifetime so the echo's delay
        stays put (specs/audio-processing.md); stopping the ASR bridge has already stopped the
        injected source (capture + pump)."""
        if self._coordinator is not None:
            self._coordinator.close()

    @property
    def voice(self) -> Voice | None:
        """The ``say`` below, always — the same contract as the robot's: with no engine it stays
        wired and reports the TTS error itself, so the persona's `<say>` tag still reaches a real
        output Command and the model can see why nothing was heard. With no ``tts`` section it is
        the text-only ``say``: the same tag, shown on the page instead of spoken."""
        return self._text_voice.say if self._text_only else self.say

    async def say(self, text: OutputStream) -> str:
        """Your voice: spoken aloud to the user through the machine's speakers."""
        if self._engine is None:
            # Nothing to speak with: let the tag finish, then say why it was not heard.
            await text.read()
            return f"TTS error: {self._voice_error or 'no voice was built'}"
        words = await speakable(text)
        if words is None:
            return EMPTY_UTTERANCE
        try:
            # Synthesis starts on the first words and plays as the model writes the rest; returns
            # once the whole utterance has been played (the engine drains its sink).
            await self._engine.say_stream(words)
        except TTSError as exc:
            return f"TTS error: {exc}"
        return "OK"

    @property
    def mic(self) -> AudioSource | None:
        """The processed mic when a coordinator was built, else ``None``: the ASR engine then opens
        its own capture on the ASR config's ``audio_source.device``."""
        return self._coordinator.source if self._coordinator is not None else None

    @property
    def mic_error(self) -> str | None:
        """Why the processed mic went silent (the coordinator's pump failed), ``None`` while
        healthy. Without a coordinator, always ``None``: the engine's own capture, when it dies,
        raises inside the engine, which reports it its own way."""
        return (
            self._coordinator.capture_error if self._coordinator is not None else None
        )

    def camera(self, *, fps: float) -> CameraFeed:
        """The webcam, paced at ``fps``, behind the gesture module's ``StreamProvider`` adapter: the
        hand stage samples a latest-value slot here as it does on the robot; ``open()`` opens the
        device, ``close()`` releases it, ``capture_error`` is the webcam's."""
        # The opener is named here, not left to the default, so the module attribute is what is
        # resolved at call time (a test swaps it for a fake device).
        self._feed = StreamFeed(
            WebcamSource(self._config.camera.device, fps=fps, opener=OpenCVSource)
        )
        return self._feed

    def effects(self) -> Mapping[str, EffectStart]:
        """The voice's first sound (specs/latency-view.md, "`EffectStart`"). Through the engine's
        own player, the moment it started the device plus the latency the device reports. With echo
        cancellation the voice plays through the app's always-open stream instead, which the engine
        does not stamp: the first audio it queued there, plus that stream's reported latency. With
        no ``tts`` section nothing is declared: the text is on the page when ``say`` starts."""
        if self._text_only:
            return {}
        coordinator = self._coordinator
        if coordinator is not None and self._config.echo_cancellation_on:
            return {
                "say": EffectStart(
                    UTTERANCE_SPAN,
                    EVENT_FIRST_AUDIO,
                    latency_s=coordinator.output_latency,
                    label="the first sound",
                    note="the first audio queued on the echo canceller's open stream, plus its reported latency",
                )
            }
        return {
            "say": EffectStart(
                UTTERANCE_SPAN,
                EVENT_PLAYBACK_STARTED,
                latency_attribute=ATTR_OUTPUT_LATENCY_SECONDS,
                label="the first sound",
                note="the audio device started, plus the latency it reports",
            )
        }

    def view(self) -> EmbodimentView:
        """The webcam on the page: the newest frame of the feed `camera()` built — the one the
        gesture input samples, so the page opens no device of its own — mirrored like a selfie, no
        status. Nothing before vision built the feed or its first frame."""
        frame = self._feed.latest() if self._feed is not None else None
        if frame is None:
            return EmbodimentView()
        return EmbodimentView(frame=display_frame(frame.image)[:, ::-1].copy())

    def commands(self) -> Sequence[Command | Callable[..., Any]]:
        """Empty: the computer has nothing to act with beyond speaking."""
        return ()

    def inputs(self) -> Sequence[Input]:
        """Empty: the computer perceives nothing of its own (its webcam feeds the hand signs)."""
        return ()

    @property
    def prompt_addendum(self) -> str:
        """Empty with a voice. With no ``tts`` section, the section telling the model its replies
        are read, not heard (the persona file describes a spoken conversation)."""
        return TEXT_ONLY_ADDENDUM if self._text_only else ""


def _required(config: TTSEngineConfig | None) -> TTSEngineConfig:
    """The voice's config where one is needed: `enter()` builds an engine only with a ``tts``
    section, so `None` here is a wiring bug, reported like any other voice build failure."""
    if config is None:
        raise RuntimeError("no tts section in the config")
    return config
