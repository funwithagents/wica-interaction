"""The camera: ``CameraDevice``, what it gives (``Frame``, ``CameraFeed``), and ``StreamFeed``, which
makes a feed of a camera that is read frame by frame (``CameraSource``) (specs/device.md).

A capability gives these to its own library, so this module imports no vision library.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import numpy.typing as npt

from wica_interaction.device import Device


class Frame(Protocol):
    """One image of a camera."""

    @property
    def frame_id(self) -> int:
        """Its number, one more at each published frame."""
        ...

    @property
    def ts(self) -> float:
        """When it was captured, on ``time.perf_counter()``."""
        ...

    @property
    def image(self) -> np.ndarray:
        """``(H, W, 3)`` uint8 BGR, read-only."""
        ...


class CameraFeed(Protocol):
    """A latest-value frame slot the hand stage samples, with its lifecycle and its health.

    What the hand-sign input requires of the camera a body hands it (specs/gesture-input.md,
    "Frames come from the embodiment"): the shape the library's stages sample — ``latest()``
    returning items carrying ``frame_id``, ``ts`` and a BGR ``image`` (a ``Frame``) —
    plus ``published_count`` (the achieved-rate counter), ``capture_error`` (the feed's own failure,
    when it has one to report) and ``open``/``close``, the module's only calls into the feed's
    lifecycle: ``start()`` opens it before the stages start, ``stop()`` closes it after they are
    joined. A feed the embodiment owns end to end (the robot's, alive for the whole session) makes
    both no-ops; a feed built for this module (a webcam's) starts and stops its capture
    thread there. The vocabulary is deliberately ``open``/``close``, not ``start``/``stop``: the
    bridge's own ``bridge.camera`` must never be stopped by this module (it would blind the bridge's
    face detection), and not matching its surface keeps an adapter in between.
    """

    def open(self) -> None:
        """Begin publishing (or nothing to do)."""
        ...

    def close(self) -> None:
        """Stop publishing (or nothing to do)."""
        ...

    def latest(self) -> Frame | None:
        """The newest frame, or ``None`` before the first (and, for a feed that resets, after)."""
        ...

    @property
    def published_count(self) -> int:
        """Frames published, ever — increments exactly once per published frame."""
        ...

    @property
    def capture_error(self) -> str | None:
        """The feed's own failure; ``None`` while healthy, or when it has none to report."""
        ...


class CameraSource(Protocol):
    """A camera that is read, frame after frame: what ``StreamFeed`` turns into a feed.

    Every implementation obeys the same three rules: it paces itself; a missing frame is not the
    end of the stream (only ``close()`` makes ``read()`` return ``None``, promptly, from any
    thread); and a failing read is recorded in ``capture_error`` and retried, never fatal."""

    def open(self) -> None: ...
    def read(self) -> np.ndarray | None: ...
    def close(self) -> None: ...

    @property
    def capture_error(self) -> str | None:
        """Why the last read failed; ``None`` while healthy (or before the first read)."""
        ...


@dataclass(frozen=True, eq=False)
class CapturedFrame:
    """A ``Frame`` a ``StreamFeed`` published."""

    frame_id: int
    ts: float
    image: np.ndarray


class StreamFeed:
    """A ``CameraSource`` as a ``CameraFeed``: a thread of its own reads the source and publishes
    each image as a ``Frame``, numbered from 1 and stamped when it was read, not mirrored.
    ``open()`` opens the source and starts the thread; ``close()`` closes the source, which
    unblocks a read, and waits for the thread to end."""

    def __init__(self, source: CameraSource) -> None:
        self._source = source
        self._latest: CapturedFrame | None = None
        self._count = 0
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def open(self) -> None:
        if self._thread is not None:
            return
        self._stopping.clear()
        self._source.open()
        self._thread = threading.Thread(
            target=self._run, name="StreamFeed", daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        thread, self._thread = self._thread, None
        if thread is None:
            return
        self._stopping.set()
        self._source.close()
        thread.join()

    def _run(self) -> None:
        last = float("-inf")
        while not self._stopping.is_set():
            image = self._source.read()
            if image is None:
                return  # closed
            # Strictly after the previous frame's: what reads the feed may need time to advance.
            last = max(time.perf_counter(), last + 1e-6)
            number = self._count + 1
            self._latest = CapturedFrame(number, last, image)
            self._count = number

    def latest(self) -> CapturedFrame | None:
        return self._latest

    @property
    def published_count(self) -> int:
        return self._count

    @property
    def capture_error(self) -> str | None:
        return self._source.capture_error


class CameraDevice(Device):
    """A camera: what the hand-sign input samples, and what a page shows."""

    def feed(self, *, fps: float) -> CameraFeed:
        """The latest-value frame slot to sample. *fps* is the rate to deliver frames at if the
        camera can pace itself; one running at its own rate ignores it."""
        raise NotImplementedError

    def latest(self) -> npt.NDArray[np.uint8] | None:
        """The newest BGR image the camera published, ``None`` before the first."""
        return None
