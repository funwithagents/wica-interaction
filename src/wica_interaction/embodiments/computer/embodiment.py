"""The agent embodied in the machine it runs on: a body of devices only.

The local microphone — optionally cleaned by [audio processing](audio_processing.py) (WebRTC echo
cancellation and noise suppression) — the local speakers and a webcam, each a device in its slot
(specs/device.md), each when the file activates it. What the agent hears, sees
and says through them are the app's capabilities, built over these devices; the body provides none
of its own and imports no TTS engine. See specs/computer-embodiment.md.

Construction does no I/O and opens no device: ``connect()`` builds the coordinator (when a
processing feature is on), recording its failure in ``missing`` rather than raising, and the
devices read it at use — the source for the cleaned microphone, the sink for the far-end reference.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import numpy.typing as npt
from asr_engine.audio import (
    AudioCapture,
    AudioFormat,
    AudioSource,
    FileAudioSource,
    read_file_format,
)
from asr_engine.config import AudioSourceConfig
from vision_modules import FrameSource, OpenCVSource

from wica_interaction.device import (
    CameraDevice,
    CameraFeed,
    Device,
    MicrophoneDevice,
    SpeakerDevice,
    StreamFeed,
)
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiments.computer.audio_processing import (
    AudioProcessingCoordinator,
    build_coordinator,
)
from wica_interaction.embodiments.computer.config import (
    DEVICES,
    CameraConfig,
    ComputerConfig,
    SpeakerConfig,
    from_definition,
)

if TYPE_CHECKING:
    from tts_engine.audio import AudioSink

logger = logging.getLogger(__name__)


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


class _DeviceCapture:
    """An input device as an asr-engine ``AudioSource`` that declares its format before it is
    opened: the capture is created at each ``start()``, on the running loop, as the engine would
    have opened it."""

    def __init__(self, device: str | None, audio_format: AudioFormat) -> None:
        self._device = device
        self.audio_format = audio_format
        self._capture: AudioCapture | None = None

    def start(self) -> asyncio.Queue[bytes]:
        self._capture = AudioCapture(
            self._device, asyncio.get_running_loop(), self.audio_format
        )
        return self._capture.start()

    def stop(self) -> None:
        if self._capture is not None:
            self._capture.stop()
            self._capture = None


class ComputerMicrophoneDevice(MicrophoneDevice):
    """The computer's microphone, in the ``microphone`` slot (specs/computer-embodiment.md, "The
    devices"): the audio-processing coordinator's cleaned source when one was built, else a plain
    capture of the configured device."""

    def __init__(
        self,
        config: AudioSourceConfig,
        coordinator: Callable[[], AudioProcessingCoordinator | None],
    ) -> None:
        self._config = config
        self._coordinator = coordinator

    def source(self, preferred: AudioFormat) -> AudioSource:
        """The processed microphone, in its own 16 kHz format, when processing runs. Otherwise the
        configured device, opened at each start at each field of its ``audio_format`` the config
        sets, else *preferred*'s; or, for a file, asr-engine's own source for it, at the file's
        rate and channels."""
        coordinator = self._coordinator()
        if coordinator is not None:
            return coordinator.source
        config = self._config
        if config.type == "file":
            assert config.audio_file is not None  # the loader requires it of a file
            rate, channels = read_file_format(config.audio_file)
            return FileAudioSource(
                config.audio_file,
                AudioFormat(
                    sample_rate=rate, channels=channels, encoding=preferred.encoding
                ),
                trailing_silence_s=config.trailing_silence_s,
            )
        asked = config.audio_format
        return _DeviceCapture(
            config.device,
            AudioFormat(
                sample_rate=asked.sample_rate or preferred.sample_rate,
                channels=asked.channels or preferred.channels,
                encoding=asked.encoding or preferred.encoding,
            ),
        )

    @property
    def error(self) -> str | None:
        """Why the processed microphone went silent (the coordinator's pump failed), ``None``
        while healthy. Without a coordinator, always ``None``: a plain capture that dies raises
        inside the engine, which reports it its own way."""
        coordinator = self._coordinator()
        return coordinator.capture_error if coordinator is not None else None


class ComputerSpeakerDevice(SpeakerDevice):
    """The computer's speakers, in the ``speaker`` slot. With echo cancellation running, a voice
    plays through the coordinator's sink, the canceller's far-end tap; otherwise through its own
    player on the configured output device."""

    played = "through the computer's speakers"

    def __init__(
        self,
        config: SpeakerConfig,
        coordinator: Callable[[], AudioProcessingCoordinator | None],
        *,
        echo_cancellation: bool,
    ) -> None:
        self.output_device = config.device
        self._coordinator = coordinator
        self._echo_cancellation = echo_cancellation

    def _tap(self) -> AudioProcessingCoordinator | None:
        return self._coordinator() if self._echo_cancellation else None

    @property
    def sink(self) -> AudioSink | None:
        coordinator = self._tap()
        return coordinator.sink if coordinator is not None else None

    def bind_rate(self, sample_rate: int) -> None:
        """Two-step: the sink's player and resampler need the voice's rate, known only once its
        engine is built."""
        coordinator = self._tap()
        if coordinator is not None:
            coordinator.bind_far_rate(sample_rate)

    @property
    def output_latency(self) -> float | None:
        """The reported latency of the coordinator's always-open stream, once a voice bound its
        rate: what the latency view adds to the first audio queued there."""
        coordinator = self._tap()
        return coordinator.output_latency if coordinator is not None else None


class ComputerCameraDevice(CameraDevice):
    """The computer's webcam, in the ``camera`` slot: paced at the rate asked, behind the gesture
    module's ``StreamProvider`` adapter, so the hand stage samples a latest-value slot here as it
    does on a robot. The feed's ``open()`` opens the device and its ``close()`` releases it: the
    webcam is opened when something reads it, never by the body."""

    def __init__(self, config: CameraConfig) -> None:
        self._config = config
        self._source: WebcamSource | None = None
        self._feed: StreamFeed | None = None

    def feed(self, *, fps: float) -> CameraFeed:
        # The opener is named here, not left to the default, so the module attribute is what is
        # resolved at call time (a test swaps it for a fake device).
        self._source = WebcamSource(self._config.device, fps=fps, opener=OpenCVSource)
        self._feed = StreamFeed(self._source)
        return self._feed

    def latest(self) -> npt.NDArray[np.uint8] | None:
        """The newest frame of the feed it built — the one the gesture input samples, so a page
        opens no device of its own. ``None`` before a feed was built, or its first frame."""
        frame = self._feed.latest() if self._feed is not None else None
        return frame.image if frame is not None else None

    @property
    def error(self) -> str | None:
        return self._source.capture_error if self._source is not None else None


class ComputerEmbodiment(Embodiment):
    """The agent embodied in the machine the app runs on (specs/computer-embodiment.md): a body of
    devices only, its microphone, its speakers and its webcam, each when the file activates it.
    It provides no capability of its own."""

    type_name = "computer"
    # Its devices' own threads too: the microphone's capture and the speaker's player, which a
    # capability reads through, are the body's (specs/logging.md).
    loggers = (
        "wica_interaction.embodiments.computer",
        "asr_engine.audio",
        "tts_engine.audio",
    )
    fills: ClassVar[Mapping[str, type[Device]]] = DEVICES
    description: ClassVar[str] = "the computer you run on"

    def __init__(
        self,
        config: ComputerConfig,
        *,
        coordinator_factory: Callable[
            [ComputerConfig], AudioProcessingCoordinator
        ] = build_coordinator,
    ) -> None:
        super().__init__("computer")
        self._config = config
        self._factory = coordinator_factory
        self._coordinator: AudioProcessingCoordinator | None = None
        built: dict[str, Device] = {
            "microphone": ComputerMicrophoneDevice(config.microphone, self._processing),
            "speaker": ComputerSpeakerDevice(
                config.speaker,
                self._processing,
                echo_cancellation=config.echo_cancellation_on,
            ),
            "camera": ComputerCameraDevice(config.camera),
        }
        # Only the devices the file activates fill their slot.
        for slot in config.devices:
            self.add_device(slot, built[slot])

    def _processing(self) -> AudioProcessingCoordinator | None:
        """The coordinator, for the devices: read at use, since it exists only once connected."""
        return self._coordinator

    async def connect(self) -> None:
        """Build the audio-processing coordinator, when a feature is on, on the app loop. Its
        failure is not fatal: one ``missing`` line, and the microphone goes straight to the
        recognizer, a voice straight to its own player. It never raises: the computer is always
        there."""
        ap = self._config.audio_processing
        if ap.echo_cancellation.enabled and not self._config.echo_cancellation_on:
            logger.info(
                "echo cancellation is off: it needs both the microphone and the speaker"
            )
        if self._config.processing_on:
            try:
                self._coordinator = self._factory(self._config)
            except Exception as exc:  # noqa: BLE001 - processing degrades alone, whatever broke it
                # The extra absent (ImportError), a microphone the processor cannot capture
                # (RuntimeError), or anything else a native audio dependency raises: the body is
                # up, its microphone going straight to the recognizer.
                self.missing.append(f"Audio processing: {exc}")

    async def disconnect(self) -> None:
        """Close the coordinator's voice stream, kept open for the app's lifetime so the echo's delay
        stays put (specs/audio-processing.md); stopping the ASR bridge has already stopped the
        capture and its pump."""
        if self._coordinator is not None:
            self._coordinator.close()

    @classmethod
    def parse(
        cls,
        name: str,
        config: Mapping[str, Any],
        *,
        devices: tuple[str, ...],
        capabilities: tuple[str, ...],
        path: str,
    ) -> ComputerConfig:
        """Its definition's *config*, checked when the file loads (``computer/config.py``)."""
        return from_definition(
            name, config, devices=devices, capabilities=capabilities, path=path
        )

    @classmethod
    def from_config(cls, config: ComputerConfig) -> ComputerEmbodiment:
        return cls(config)
