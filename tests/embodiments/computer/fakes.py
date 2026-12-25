"""Doubles for the computer embodiment's tests: the coordinator, a webcam's capture, and
a sound card's output stream."""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np


class FakeCoordinator:
    """The slice of `AudioProcessingCoordinator` the embodiment wires: the two endpoints it hands
    the engines, the far-rate binding it records, and how often it was closed."""

    def __init__(self) -> None:
        self.sink = object()
        self.source = object()
        self.bound: list[int] = []
        self.closed = 0
        self.capture_error: str | None = None
        self.output_latency: float | None = 0.03

    def bind_far_rate(self, rate: int) -> None:
        self.bound.append(rate)

    def close(self) -> None:
        self.closed += 1


class FakeCapture:
    """The `CaptureDevice` that `WebcamSource` drives.

    `frame` is what `read()` returns (settable mid-run); `raise_on_open` / `raise_on_read` make the
    corresponding call raise, the way a missing or unplugged device does. `frames_per_open` ends
    the stream after that many frames, until the next open — what OpenCV does with a file (an image
    is one frame), returning nothing rather than raising. Counts opens and closes.
    """

    def __init__(self, frame: np.ndarray | None = None) -> None:
        self.frame: np.ndarray | None = (
            frame if frame is not None else np.zeros((4, 4, 3), dtype=np.uint8)
        )
        self.raise_on_open: str | None = None
        self.raise_on_read: str | None = None
        self.frames_per_open: int | None = None
        self.opens = 0
        self.closes = 0
        self.reads = 0
        self._since_open = 0

    def open(self) -> None:
        self.opens += 1
        if self.raise_on_open is not None:
            raise RuntimeError(self.raise_on_open)
        self._since_open = 0

    def read(self) -> np.ndarray | None:
        self.reads += 1
        if self.raise_on_read is not None:
            raise RuntimeError(self.raise_on_read)
        if self.frames_per_open is not None:
            if self._since_open >= self.frames_per_open:
                return None
            self._since_open += 1
        return self.frame

    def close(self) -> None:
        self.closes += 1


class FakeStream:
    """An output stream a test drives by hand: `pull(frames)` runs the callback as the device would
    and returns what it wrote."""

    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.active = False
        self.closed = False

    def start(self) -> None:
        self.active = True

    def stop(self) -> None:
        self.active = False

    def close(self) -> None:
        self.closed = True

    def pull(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 1), dtype=np.int16)
        self.callback(out, frames, None, None)
        return out[:, 0].copy()


def run[T](coro: Any) -> Any:
    """Run one coroutine on a throwaway loop, as the app loop would."""
    return asyncio.run(coro)
