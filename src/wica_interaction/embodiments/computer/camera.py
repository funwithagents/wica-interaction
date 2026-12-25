"""The computer's webcam (specs/computer-embodiment.md, "The devices"). OpenCV is imported when a
webcam opens, not with the module.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from wica_interaction.camera_device import CameraDevice, CameraFeed, StreamFeed
from wica_interaction.embodiments.computer.config import CameraConfig

logger = logging.getLogger(__name__)


class CaptureDevice(Protocol):
    """What ``WebcamSource`` drives. ``open()`` raises when the device cannot be opened and does
    nothing when it is; ``read()`` is ``None`` when the device gives no frame."""

    def open(self) -> None: ...
    def read(self) -> np.ndarray | None: ...
    def close(self) -> None: ...


class OpenCVCapture:
    """``cv2.VideoCapture``, opened on demand. A ``VideoCapture`` is not thread-safe: a lock makes
    ``close()`` wait for a read under way, one frame at most, instead of racing it."""

    def __init__(self, device: int | str) -> None:
        self._device = device
        self._capture: Any = None
        self._lock = threading.Lock()

    def open(self) -> None:
        import cv2

        with self._lock:
            if self._capture is not None:
                return
            capture = cv2.VideoCapture(self._device)
            if not capture.isOpened():
                capture.release()
                raise RuntimeError(f"cannot open video source {self._device!r}")
            self._capture = capture

    def read(self) -> np.ndarray | None:
        with self._lock:
            if self._capture is None:
                return None
            ok, image = self._capture.read()
            return image if ok else None

    def close(self) -> None:
        with self._lock:
            capture, self._capture = self._capture, None
            if capture is not None:
                capture.release()


class WebcamSource:
    """This machine's webcam as a ``CameraSource``.

    Obeys the three rules every camera source does: it paces itself to ``fps`` (the feed's thread
    calls ``read()`` back-to-back, and a webcam delivering 30 fps to a reader that wants 10 would
    be wasted captures) by waiting *before* it reads the device, so the frame it returns was just
    captured, not held back for an interval; a device that cannot be opened — or a read that fails —
    is recorded in ``capture_error`` and retried at the poll rate, so an unplugged webcam shows on
    the page and heals when plugged back in; and only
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
        opener: Callable[[int | str], CaptureDevice] = OpenCVCapture,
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
        """Release the device so the next open is a real one (``OpenCVCapture.open()`` is a no-op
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


class ComputerCameraDevice(CameraDevice):
    """The computer's webcam, in the ``camera`` slot: paced at the rate asked, behind a ``StreamFeed``. The feed's
    ``open()`` opens the webcam and its ``close()`` releases it, so a camera nobody reads is never
    opened."""

    def __init__(
        self,
        config: CameraConfig,
        *,
        opener: Callable[[int | str], CaptureDevice] = OpenCVCapture,
    ) -> None:
        self._config = config
        self._opener = opener
        self._source: WebcamSource | None = None
        self._feed: StreamFeed | None = None

    def feed(self, *, fps: float) -> CameraFeed:
        self._source = WebcamSource(self._config.device, fps=fps, opener=self._opener)
        self._feed = StreamFeed(self._source)
        return self._feed

    def latest(self) -> npt.NDArray[np.uint8] | None:
        """The newest image of the feed it built, the one a capability samples, so a page opens no
        device of its own. ``None`` before a feed was built, or its first frame."""
        frame = self._feed.latest() if self._feed is not None else None
        return frame.image if frame is not None else None

    @property
    def error(self) -> str | None:
        return self._source.capture_error if self._source is not None else None


def read_one_frame(device: int | str) -> np.ndarray:
    """One frame of the webcam *device*, which is opened and released: ``RuntimeError`` when it
    cannot be opened or gives none."""
    capture = OpenCVCapture(device)
    capture.open()
    try:
        image = capture.read()
    finally:
        capture.close()
    if image is None:
        raise RuntimeError(f"camera {device!r} gave no frame")
    return image
