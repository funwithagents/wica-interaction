"""Functional tests for the ``hand_signs`` capability type's settings (specs/gesture-input.md,
"The ``hand_signs`` capability"). The gesture input it builds is tested in
``tests/test_gesture_input.py``, its place in the lifecycle in ``tests/test_system.py``."""

from __future__ import annotations

import pytest

from tests.fakes import FakeBodyConfig
from wica_interaction.capability import ParseContext
from wica_interaction.hand_signs import HAND_SIGNS, HandSignsConfig


def _parse(settings: object) -> HandSignsConfig:
    return HAND_SIGNS.parse(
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
