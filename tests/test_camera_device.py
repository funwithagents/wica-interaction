"""Functional tests for the camera kind and ``StreamFeed`` (specs/device.md)."""

from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np
import pytest

from tests.fakes import (
    ScriptedCameraSource,
)
from wica_interaction.camera_device import CameraDevice, StreamFeed


def test_a_camera_has_shown_nothing_until_it_publishes() -> None:
    assert CameraDevice().latest() is None


def test_a_camera_leaves_its_feed_to_its_devices() -> None:
    with pytest.raises(NotImplementedError):
        CameraDevice().feed(fps=10.0)


_FPS = 100.0


_HAND_FRAME = np.full((48, 64, 3), 200, dtype=np.uint8)


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_stream_feed_publishes_the_sources_frames_between_open_and_close() -> None:
    source = ScriptedCameraSource(_HAND_FRAME, fps=_FPS)
    feed = StreamFeed(source)
    assert feed.latest() is None and feed.published_count == 0
    assert source.opens == 0  # construction opens nothing
    feed.open()
    try:
        assert source.opens == 1
        assert _wait_until(lambda: feed.published_count >= 3)
        frame = feed.latest()
        assert frame is not None and frame.image is _HAND_FRAME
        assert (
            frame.frame_id == feed.published_count
            or frame.frame_id + 1 >= feed.published_count
        )
    finally:
        feed.close()
    assert source.closes == 1
    count = feed.published_count
    time.sleep(0.05)
    assert feed.published_count == count  # the capture thread is gone


def test_stream_feed_forwards_the_sources_error_and_survives_no_frame_yet() -> None:
    source = ScriptedCameraSource(None, fps=_FPS)  # nothing to read yet
    source.capture_error = "camera open failed: device 0 not found"
    feed = StreamFeed(source)
    feed.open()
    try:
        assert feed.capture_error == "camera open failed: device 0 not found"
        time.sleep(0.05)
        assert feed.latest() is None  # nothing yet — and the provider has not ended
        source.capture_error = None
        source.frame = _HAND_FRAME  # the camera comes back
        assert _wait_until(lambda: feed.latest() is not None)
        assert feed.capture_error is None
    finally:
        feed.close()


def test_a_feed_opened_again_goes_on_counting_with_later_stamps() -> None:
    source = ScriptedCameraSource(_HAND_FRAME, fps=_FPS)
    feed = StreamFeed(source)
    stamps: list[tuple[int, float]] = []
    for _ in range(2):
        seen = feed.published_count
        feed.open()
        feed.open()  # already open: one thread, one open of the source
        assert _wait_until(lambda seen=seen: feed.published_count > seen)
        feed.close()
        frame = feed.latest()
        assert frame is not None
        stamps.append((frame.frame_id, frame.ts))
    feed.close()  # already closed
    assert stamps[1][0] > stamps[0][0] >= 1 and stamps[1][1] > stamps[0][1]
    assert (source.opens, source.closes) == (2, 2)
