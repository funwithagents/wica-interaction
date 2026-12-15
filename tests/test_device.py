"""Functional tests for the device kinds and the camera feed's adapter (specs/device.md,
"Devices"; specs/gesture-input.md, "``StreamFeed``"). A body's own devices are tested with it."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable

import numpy as np
import pytest
from asr_engine.audio import DEFAULT_AUDIO_FORMAT

from tests.fakes import FakeSpeakerDevice, ScriptedCameraSource
from wica_interaction.device import (
    CameraDevice,
    Device,
    MicrophoneDevice,
    SpeakerDevice,
    StreamFeed,
)

_FPS = 100.0
_HAND_FRAME = np.full((48, 64, 3), 200, dtype=np.uint8)


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


# --- The kinds -----------------------------------------------------------------------------------


def test_a_device_opens_and_closes_to_nothing_and_is_healthy_by_default() -> None:
    """A kind is a class to subclass: what a device does not say, it does not have."""
    device = Device()
    asyncio.run(device.open())
    asyncio.run(device.close())
    assert device.error is None


def test_a_speaker_without_a_sink_plays_through_a_voices_own_player() -> None:
    speaker = SpeakerDevice()
    assert speaker.sink is None and speaker.output_device is None
    speaker.bind_rate(44100)  # nothing to bind without a sink
    assert speaker.output_latency is None


def test_a_camera_has_shown_nothing_until_it_publishes() -> None:
    assert CameraDevice().latest() is None


def test_a_kind_leaves_what_it_gives_to_its_devices() -> None:
    with pytest.raises(NotImplementedError):
        MicrophoneDevice().source(DEFAULT_AUDIO_FORMAT)
    with pytest.raises(NotImplementedError):
        CameraDevice().feed(fps=10.0)


# --- StreamFeed: a FrameSource as a feed ---------------------------------------------------------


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


class _Sink:
    """A sink recording what it is fed, and whether it was drained."""

    def __init__(self) -> None:
        self.fed: list[bytes] = []
        self.drained = False

    def feed(self, chunk: bytes) -> None:
        self.fed.append(chunk)

    def drain(self) -> None:
        self.drained = True


def test_a_speaker_with_a_sink_plays_a_stream_through_it_at_its_rate() -> None:
    sink = _Sink()
    speaker = FakeSpeakerDevice(sink=sink)

    async def chunks() -> AsyncIterator[bytes]:
        yield b"\x01\x00\x02\x00"
        yield b""
        yield b"\x03\x00"

    asyncio.run(speaker.play_stream(chunks(), 16000))
    assert sink.fed == [b"\x01\x00\x02\x00", b"\x03\x00"]
    assert sink.drained and speaker.bound == [16000]
