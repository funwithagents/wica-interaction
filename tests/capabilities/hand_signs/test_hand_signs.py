"""Functional tests for the ``hand_signs`` capability type's settings (specs/gesture-input.md,
"The ``hand_signs`` capability") and its factory from code (specs/session.md). The gesture input it builds is tested in
``tests/test_gesture_input.py``, its place in the lifecycle in ``tests/test_system.py``."""

from __future__ import annotations

import asyncio

import pytest

from tests.fakes import FakeBodyConfig, FakeCameraDevice, FakeEmbodiment
from wica_interaction.capabilities.hand_signs.capability import (
    HAND_GESTURE_TTL,
    HandSignsCapability,
    HandSignsConfig,
)
from wica_interaction.capabilities.hand_signs.gesture_input import GestureInput
from wica_interaction.capability import BuildContext, ParseContext
from wica_interaction.device import CameraDevice


def _parse(settings: object) -> HandSignsConfig:
    return HandSignsCapability.parse(
        settings,  # type: ignore[arg-type]
        ParseContext(path="app.json", body=FakeBodyConfig()),
    )


def test_an_empty_object_takes_the_defaults() -> None:
    assert _parse({}) == HandSignsConfig(
        threshold=0.55,
        fps=10.0,
        max_hands=2,
        hold_s=0.3,
        release_hold_s=0.5,
        device=None,
    )


def test_the_fields_are_carried() -> None:
    config = _parse(
        {
            "threshold": 0.7,
            "fps": 20,
            "max_hands": 1,
            "hold_s": 0,
            "release_hold_s": 1,
            "device": "cpu",
        }
    )
    assert config == HandSignsConfig(
        threshold=0.7,
        fps=20.0,
        max_hands=1,
        hold_s=0.0,
        release_hold_s=1.0,
        device="cpu",
    )
    assert isinstance(config.hold_s, float)  # the integer 0 is carried as a float


@pytest.mark.parametrize(
    ("settings", "field"),
    [
        ({"threshold": 1.5}, "threshold"),
        ({"threshold": "high"}, "threshold"),
        ({"threshold": True}, "threshold"),
        ({"fps": 0}, "fps"),
        ({"fps": -5}, "fps"),
        ({"max_hands": 0}, "max_hands"),
        ({"max_hands": 1.5}, "max_hands"),
        ({"max_hands": 2.0}, "max_hands"),
        ({"max_hands": True}, "max_hands"),
        ({"max_hands": "two"}, "max_hands"),
        ({"hold_s": -0.1}, "hold_s"),
        ({"hold_s": "0.5"}, "hold_s"),
        ({"hold_s": True}, "hold_s"),
        ({"release_hold_s": -0.1}, "release_hold_s"),
        ({"release_hold_s": "0.5"}, "release_hold_s"),
        ({"device": 3}, "device"),
    ],
)
def test_an_invalid_value_names_the_field(settings: dict, field: str) -> None:
    with pytest.raises(ValueError, match=f"'hand_signs'.*{field}"):
        _parse(settings)


@pytest.mark.parametrize("key", ["mirror", "enabled"])
def test_an_unknown_key_is_named(key: str) -> None:
    # `enabled` is gone: the capability is on when it is activated.
    with pytest.raises(ValueError, match=f"'{key}'"):
        _parse({key: True})


def test_settings_that_are_not_an_object_are_refused() -> None:
    with pytest.raises(ValueError, match="'hand_signs' must be an object"):
        _parse("on")


def test_the_constructor_gives_one_entry_per_hand() -> None:
    """The factory an app calls without a config: one triggering, one-shot entry per hand over the
    camera it is given, the gesture input as its state, the section of the vocabulary; nothing is
    loaded or opened until it starts."""
    camera = FakeCameraDevice()
    capability = HandSignsCapability(camera, HandSignsConfig(max_hands=3), name="signs")
    assert capability.name == "signs"
    assert [e.key for e in capability.entries] == [
        "hand_gesture_1",
        "hand_gesture_2",
        "hand_gesture_3",
    ]
    assert all(
        e.triggers_llm_call and e.ttl == HAND_GESTURE_TTL for e in capability.entries
    )
    assert isinstance(capability.gesture, GestureInput)
    assert "## Hand signs" in capability.instructions
    # It took one feed of its camera device, at its own rate, and opened nothing.
    (feed,) = camera.feeds
    assert feed.opens == 0
    assert HandSignsCapability.needs == {"camera": CameraDevice}


def test_the_constructor_takes_the_defaults_without_settings() -> None:
    capability = HandSignsCapability(FakeCameraDevice())
    assert capability.name == "hand_signs"
    assert len(capability.entries) == HandSignsConfig().max_hands


def test_rebound_it_reads_the_new_camera_and_keeps_its_gesture_input() -> None:
    """Changing body (specs/embodiment-switch.md, "Rebinding a capability"): the same gesture input,
    so the same hand models, reading a feed of the new camera; the old one is left closed."""
    first, second = FakeCameraDevice(), FakeCameraDevice()
    capability = HandSignsCapability(first, HandSignsConfig(fps=7))
    gesture = capability.gesture
    robot = FakeEmbodiment()
    robot.remove_device("camera")
    robot.add_device("camera", second)
    asyncio.run(
        capability.rebind(
            BuildContext(
                embodiment=robot,
                loop=asyncio.new_event_loop(),
                latency=None,
                base_dir=".",
            )
        )
    )
    assert capability.gesture is gesture
    (feed,) = second.feeds
    gesture._feed.open()
    assert feed.opens == 1 and first.feeds[0].opens == 0
    gesture._feed.close()
