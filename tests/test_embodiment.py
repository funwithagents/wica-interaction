"""Functional tests for the ``Embodiment`` base class (specs/device.md, "The embodiment"): a body's
devices by slot, their opening and closing around the body's own way in and out, the default page
view, and what is required of a body a config can define."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from tests.fakes import FakeCameraDevice, FakeMicrophoneDevice
from wica_interaction.camera_device import CameraDevice
from wica_interaction.capability import Capability
from wica_interaction.device import Device
from wica_interaction.embodiment import Embodiment
from wica_interaction.microphone_device import MicrophoneDevice
from wica_interaction.speaker_device import SpeakerDevice


class _Recorded(Device):
    """A device that records its lifecycle in a shared log, and may fail to open."""

    def __init__(self, name: str, log: list[str], *, fail: str | None = None) -> None:
        self._name, self._log, self._fail = name, log, fail

    async def open(self) -> None:
        if self._fail is not None:
            raise RuntimeError(self._fail)
        self._log.append(f"open {self._name}")

    async def close(self) -> None:
        self._log.append(f"close {self._name}")


class _Rig(Embodiment):
    """A body with a way in and out of its own, recorded with its devices'."""

    def __init__(self, log: list[str], *, fail: str | None = None) -> None:
        super().__init__("rig")
        self._log, self._fail = log, fail

    async def connect(self) -> None:
        if self._fail is not None:
            raise RuntimeError(self._fail)
        self._log.append("connect")

    async def disconnect(self) -> None:
        self._log.append("disconnect")


# --- The devices ---------------------------------------------------------------------------------


def test_an_empty_body_has_no_device_and_no_capability() -> None:
    body = Embodiment("workbench")

    assert body.display_name == "workbench"
    assert dict(body.devices) == {} and body.capabilities() == ()
    assert body.view().frame is None
    asyncio.run(body.enter())
    asyncio.run(body.exit())
    assert body.missing == []


def test_devices_are_added_to_named_slots_and_read_back_by_kind() -> None:
    body = Embodiment("workbench")
    microphone = FakeMicrophoneDevice()
    body.add_device("microphone", microphone)
    body.add_device("camera", FakeCameraDevice())

    assert list(body.devices) == ["microphone", "camera"]
    assert body.device("microphone", MicrophoneDevice) is microphone
    # Any kind it is an instance of serves, the base one included.
    assert body.device("microphone", Device) is microphone


def test_an_empty_slot_and_another_kind_each_say_what_is_missing() -> None:
    body = Embodiment("workbench")
    body.add_device("camera", FakeCameraDevice())

    with pytest.raises(
        LookupError, match="no microphone: workbench fills no such slot"
    ):
        body.device("microphone", MicrophoneDevice)
    with pytest.raises(
        LookupError,
        match="the camera of workbench is a FakeCameraDevice, not a SpeakerDevice",
    ):
        body.device("camera", SpeakerDevice)


def test_a_filled_slot_is_refused_and_a_device_is_replaced_by_removing_it_first() -> (
    None
):
    body = Embodiment("workbench")
    first, second = FakeCameraDevice(), FakeCameraDevice()
    body.add_device("camera", first)

    with pytest.raises(ValueError, match="slot 'camera' is already filled"):
        body.add_device("camera", second)
    assert body.remove_device("camera") is first
    body.add_device("camera", second)
    assert body.device("camera", CameraDevice) is second
    with pytest.raises(KeyError):
        body.remove_device("lidar")


def test_the_devices_cannot_change_once_the_body_is_entered() -> None:
    body = Embodiment("workbench")
    body.add_device("camera", FakeCameraDevice())
    asyncio.run(body.enter())

    with pytest.raises(RuntimeError, match="cannot change once the body is entered"):
        body.add_device("microphone", FakeMicrophoneDevice())
    with pytest.raises(RuntimeError, match="cannot change once the body is entered"):
        body.remove_device("camera")

    asyncio.run(body.exit())
    body.remove_device("camera")  # left: its devices are its own to change again


def test_a_client_adds_a_kind_of_its_own_by_subclassing() -> None:
    """Nothing is registered: what provides a kind and what needs it share the class."""

    class LidarDevice(Device):
        def scan(self) -> list[float]:
            return [1.0, 2.0]

    body = Embodiment("workbench")
    body.add_device("lidar", LidarDevice())

    assert body.device("lidar", LidarDevice).scan() == [1.0, 2.0]


# --- enter and exit ------------------------------------------------------------------------------


def test_enter_connects_then_opens_the_devices_and_exit_undoes_it_in_reverse() -> None:
    log: list[str] = []
    body = _Rig(log)
    body.add_device("a", _Recorded("a", log))
    body.add_device("b", _Recorded("b", log))

    asyncio.run(body.enter())
    asyncio.run(body.exit())

    assert log == ["connect", "open a", "open b", "close b", "close a", "disconnect"]


def test_a_device_that_fails_to_open_costs_its_slot_and_one_line() -> None:
    log: list[str] = []
    body = _Rig(log)
    body.add_device("a", _Recorded("a", log, fail="unplugged"))
    body.add_device("b", _Recorded("b", log))

    asyncio.run(body.enter())

    assert body.missing == ["a: unplugged"]
    assert list(body.devices) == ["b"]  # the slot is left empty, the rest is up
    asyncio.run(body.exit())
    assert log == ["connect", "open b", "close b", "disconnect"]


def test_a_body_that_cannot_connect_raises_and_opens_nothing() -> None:
    log: list[str] = []
    body = _Rig(log, fail="no daemon reachable")
    body.add_device("a", _Recorded("a", log))

    with pytest.raises(RuntimeError, match="no daemon reachable"):
        asyncio.run(body.enter())
    assert log == []


# --- The page view -------------------------------------------------------------------------------


def test_the_default_view_is_the_cameras_newest_frame_mirrored() -> None:
    image = np.zeros((2, 3, 3), dtype=np.uint8)
    image[:, :, 0] = np.arange(3) * 40  # B, by column
    image[:, :, 2] = 7  # R
    body = Embodiment("workbench")
    camera = FakeCameraDevice(image)
    body.add_device("camera", camera)
    assert body.view().frame is None  # no feed yet, nothing published

    feed = camera.feed(fps=100.0)
    feed.open()
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and body.view().frame is None:
            time.sleep(0.005)
        frame = body.view().frame
    finally:
        feed.close()

    assert frame is not None and frame.shape == image.shape
    assert (frame[:, :, 0] == 7).all()  # RGB: red first
    assert list(frame[0, :, 2]) == [80, 40, 0]  # mirrored like a selfie


# --- A body a config can define ------------------------------------------------------------------


def test_a_body_that_sets_a_type_name_must_implement_the_config_path() -> None:
    with pytest.raises(TypeError, match="does not implement parse and from_config"):

        class _Half(Embodiment):
            type_name = "half"

    class _Whole(Embodiment):
        type_name = "whole"

        @classmethod
        def parse(
            cls,
            name: str,
            config: Mapping[str, Any],
            *,
            devices: tuple[str, ...],
            capabilities: tuple[str, ...],
            path: str,
        ) -> Any:
            return dict(config)

        @classmethod
        def from_config(cls, config: Any) -> _Whole:
            return cls("whole")

    assert _Whole.from_config({}).display_name == "whole"


def test_a_body_from_code_needs_no_config_path() -> None:
    with pytest.raises(NotImplementedError, match="cannot be defined in a config"):
        Embodiment.parse("x", {}, devices=(), capabilities=(), path="app.json")


# --- The capabilities bound to it ----------------------------------------------------------------


class _Arm(Embodiment):
    """A body type a capability can be written for."""

    type_name = "arm"

    @classmethod
    def parse(
        cls,
        name: str,
        config: Mapping[str, Any],
        *,
        devices: tuple[str, ...],
        capabilities: tuple[str, ...],
        path: str,
    ) -> Any:
        return dict(config)

    @classmethod
    def from_config(cls, config: Any) -> _Arm:
        return cls("arm")


class _LongArm(_Arm):
    """A body of a type that subclasses the arm's."""


class _ForTheArm(Capability):
    embodiment = "arm"


def test_a_body_holds_what_is_added_to_it_in_order() -> None:
    body = _Arm("arm")
    own, theirs, generic = (
        _ForTheArm("draw", "Draw"),
        _ForTheArm("wave", "Wave"),
        Capability("count", "Count"),
    )

    body.add_capability(own)
    body.add_capability(theirs)
    body.add_capability(generic)

    assert body.capabilities() == (own, theirs, generic)


def test_a_body_refuses_a_name_it_holds_and_a_capability_written_for_another_body() -> (
    None
):
    arm = _Arm("arm")
    arm.add_capability(_ForTheArm("draw", "Draw"))

    with pytest.raises(ValueError, match="already holds a capability 'draw'"):
        arm.add_capability(Capability("draw", "Draw again"))
    with pytest.raises(
        ValueError, match="'draw' is for a arm embodiment; workbench is a Embodiment"
    ):
        Embodiment("workbench").add_capability(_ForTheArm("draw", "Draw"))
    assert [c.name for c in arm.capabilities()] == ["draw"]


def test_a_capability_written_for_a_body_type_is_added_to_a_body_that_subclasses_it() -> (
    None
):
    body = _LongArm("long arm")
    body.add_capability(_ForTheArm("draw", "Draw"))

    assert [c.name for c in body.capabilities()] == ["draw"]


def test_a_body_stops_holding_a_capability_removed_from_it() -> None:
    body = Embodiment("workbench")
    first, second = Capability("first", "1"), Capability("second", "2")
    body.add_capability(first)
    body.add_capability(second)
    assert body.remove_capability("first") is first
    assert body.capabilities() == (second,)
    with pytest.raises(KeyError):
        body.remove_capability("first")
    body.add_capability(Capability("first", "again"))  # the name is free again
