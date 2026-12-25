"""Functional tests for the computer's webcam (specs/computer-embodiment.md, "Testing"), over a
fake capture: no camera, no OpenCV device."""

from __future__ import annotations

import sys
import threading
import time
import types
from collections.abc import Callable
from typing import Any, ClassVar

import numpy as np
import pytest

from tests.embodiments.computer.fakes import FakeCapture
from wica_interaction.embodiments.computer.camera import (
    ComputerCameraDevice,
    OpenCVCapture,
    WebcamSource,
    read_one_frame,
)
from wica_interaction.embodiments.computer.config import CameraConfig

_FPS = 100.0
_FRAME = np.full((4, 4, 3), 200, dtype=np.uint8)


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


# --- WebcamSource --------------------------------------------------------------------------------


def _webcam(inner: FakeCapture, *, fps: float = 100.0) -> WebcamSource:
    return WebcamSource(0, fps=fps, opener=lambda _device: inner)


def test_webcam_reads_frames_and_paces_them_to_fps() -> None:
    inner = FakeCapture(_FRAME)
    source = _webcam(inner, fps=50.0)
    source.open()
    try:
        t0 = time.monotonic()
        for _ in range(6):
            assert source.read() is _FRAME
        elapsed = time.monotonic() - t0
        assert (
            elapsed >= 5 * 0.02 * 0.9
        )  # 6 reads span at least 5 intervals (with slack)
        assert inner.opens == 1  # opened once, not per read
    finally:
        source.close()


def test_webcam_waits_before_it_reads_so_the_frame_is_fresh() -> None:
    """The interval is waited out before the device is polled, not after: the first read returns
    at once, and the second returns what the device holds when the interval ends, not a frame
    captured at its start and held back."""
    inner = FakeCapture(_FRAME)
    source = _webcam(inner, fps=2.0)  # a 0.5 s interval
    later = np.full_like(_FRAME, 7)
    source.open()
    try:
        t0 = time.monotonic()
        assert source.read() is _FRAME
        assert time.monotonic() - t0 < 0.25  # the first frame is not paced
        threading.Timer(0.1, lambda: setattr(inner, "frame", later)).start()
        assert source.read() is later  # captured at the end of the interval
        assert time.monotonic() - t0 >= 0.5 * 0.9
    finally:
        source.close()


def test_a_device_that_cannot_be_opened_is_visible_and_heals() -> None:
    """An unplugged webcam shows on the Vision line and keeps retrying at the poll rate; `open()`
    never raises, and a later success clears the error."""
    inner = FakeCapture(_FRAME)
    inner.raise_on_open = "device 0 not found"
    source = _webcam(inner)

    source.open()  # must not raise
    assert source.capture_error is not None
    assert "camera open failed" in source.capture_error
    assert "device 0 not found" in source.capture_error

    threading.Timer(0.05, lambda: setattr(inner, "raise_on_open", None)).start()
    try:
        frame = source.read()  # blocks through the failed opens, returns once it works
        assert frame is _FRAME
        assert source.capture_error is None  # cleared by the success
        assert inner.opens > 1  # it kept retrying the open
    finally:
        source.close()


def test_a_failing_read_is_recorded_and_retried() -> None:
    inner = FakeCapture(_FRAME)
    source = _webcam(inner)
    source.open()
    try:
        inner.raise_on_read = "device disappeared"
        threading.Timer(0.05, lambda: setattr(inner, "raise_on_read", None)).start()
        assert source.read() is _FRAME  # it polled through the failure
        assert source.capture_error is None
    finally:
        source.close()


def test_a_missing_frame_is_not_the_end_of_the_stream() -> None:
    """The provider ends for good on a `None`, so "nothing yet" must wait and poll again."""
    inner = FakeCapture(_FRAME)
    inner.frame = None
    source = _webcam(inner)
    source.open()
    threading.Timer(0.05, lambda: setattr(inner, "frame", _FRAME)).start()
    try:
        assert source.read() is _FRAME
        assert inner.reads >= 2
        assert inner.opens == 1  # a device warming up is polled, not reopened
    finally:
        source.close()


def test_a_stream_that_ended_is_reopened_in_the_same_poll() -> None:
    """OpenCV reads an image file once and then returns no frame without raising: the source
    reopens it within the poll, so the file loops with no gap and no error."""
    inner = FakeCapture(_FRAME)
    inner.frames_per_open = 1
    source = _webcam(inner)
    source.open()
    try:
        for _ in range(4):
            assert source.read() is _FRAME
        assert source.capture_error is None
        assert inner.opens == 4  # one per frame
        assert inner.closes == 3  # each ended stream released before its reopen
    finally:
        source.close()


def test_a_stream_that_ended_and_cannot_be_reopened_is_visible() -> None:
    """A webcam unplugged mid-stream: OpenCV stops returning frames and the reopen fails, so the
    Vision line says so instead of going silent with a clean status."""
    inner = FakeCapture(_FRAME)
    inner.frames_per_open = 1
    source = _webcam(inner)
    source.open()
    try:
        assert source.read() is _FRAME
        inner.raise_on_open = "device 0 not found"
        frames: list[np.ndarray | None] = []
        reader = threading.Thread(target=lambda: frames.append(source.read()))
        reader.start()  # the stream has ended: the reopen fails, and the poll keeps retrying
        # Waited for, not slept on: the capture thread records the failure when it gets there,
        # later on a slow machine.
        deadline = time.monotonic() + 2.0
        while source.capture_error is None and time.monotonic() < deadline:
            time.sleep(0.01)
        error = source.capture_error
        assert error is not None and "camera open failed" in error
        inner.raise_on_open = None
        reader.join(2.0)
        assert len(frames) == 1 and frames[0] is _FRAME
        assert source.capture_error is None  # healed once the device came back
    finally:
        source.close()


def test_close_unblocks_read_and_releases_the_device() -> None:
    inner = FakeCapture(_FRAME)
    inner.frame = None
    source = _webcam(inner, fps=1.0)
    source.open()
    threading.Timer(0.05, source.close).start()

    t0 = time.monotonic()
    assert source.read() is None  # only close() makes read() return None
    assert time.monotonic() - t0 < 0.5  # did not wait out the 1 s interval
    assert inner.closes == 1


def test_an_open_that_completes_after_close_is_closed_again() -> None:
    """The retry-open runs on the capture thread while `close()` runs on the main one. When the
    close lands *during* the open it finds nothing to close — so the device the open then yields
    must be released, not kept past the source's life."""
    inner = FakeCapture()
    source = _webcam(inner)
    real_open = inner.open

    def open_while_closing() -> None:
        real_open()
        source.close()  # teardown arrives while the device is still opening

    inner.open = open_while_closing  # type: ignore[method-assign]
    source.open()

    assert inner.opens == 1
    assert inner.closes == 1  # released, even though close() itself saw it unopened
    assert source.read() is None


def test_a_non_positive_fps_is_rejected() -> None:
    with pytest.raises(ValueError, match="fps must be > 0"):
        WebcamSource(0, fps=0.0, opener=lambda _d: FakeCapture())


# --- OpenCVCapture, over a scripted cv2 ----------------------------------------------------------


class _VideoCapture:
    """`cv2.VideoCapture`: a read that takes a while, and what overlapped it."""

    opened = True
    made: ClassVar[list[_VideoCapture]]

    def __init__(self, device: Any) -> None:
        self.device = device
        self.reading = False
        self.released_during_read = False
        self.released = False
        type(self).made.append(self)

    def isOpened(self) -> bool:
        return self.opened

    def read(self) -> tuple[bool, np.ndarray | None]:
        self.reading = True
        time.sleep(0.05)
        self.reading = False
        return True, _FRAME

    def release(self) -> None:
        self.released_during_read |= self.reading
        self.released = True


@pytest.fixture
def cv2(monkeypatch: pytest.MonkeyPatch) -> type[_VideoCapture]:
    class Capture(_VideoCapture):
        pass

    Capture.made = []

    monkeypatch.setitem(sys.modules, "cv2", types.SimpleNamespace(VideoCapture=Capture))
    return Capture


def test_the_capture_is_not_released_under_a_read(cv2: type[_VideoCapture]) -> None:
    capture = OpenCVCapture(3)
    capture.open()
    capture.open()  # held: not opened twice
    (device,) = cv2.made
    assert device.device == 3
    reader = threading.Thread(target=capture.read)
    reader.start()
    assert _wait_until(lambda: device.reading)
    capture.close()
    reader.join()
    assert device.released and not device.released_during_read
    assert capture.read() is None  # closed


def test_a_webcam_that_does_not_open_is_an_error_and_is_released(
    cv2: type[_VideoCapture],
) -> None:
    cv2.opened = False
    with pytest.raises(RuntimeError, match="cannot open video source 5"):
        read_one_frame(5)
    assert cv2.made[0].released


def test_one_frame_is_read_and_the_webcam_released(cv2: type[_VideoCapture]) -> None:
    assert read_one_frame(0) is _FRAME
    assert cv2.made[0].released


# --- ComputerCameraDevice ---------------------------------------------------------------------------


def test_the_device_gives_its_feeds_newest_image_and_error() -> None:
    inner = FakeCapture(_FRAME)
    opened: list[int | str] = []

    def opener(device: int | str) -> FakeCapture:
        opened.append(device)
        return inner

    camera = ComputerCameraDevice(CameraConfig(device=2), opener=opener)
    assert camera.latest() is None and camera.error is None
    feed = camera.feed(fps=_FPS)
    assert opened == [2] and inner.opens == 0
    feed.open()
    try:
        assert _wait_until(lambda: camera.latest() is _FRAME)
        inner.raise_on_read = "gone"
        assert _wait_until(lambda: camera.error is not None)
        assert feed.capture_error is not None
    finally:
        feed.close()
