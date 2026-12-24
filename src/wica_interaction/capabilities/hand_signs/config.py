"""``hand_signs``' settings: what its ``config`` holds, read and checked (specs/gesture-input.md).

A module of its own, apart from the capability, so the type's setup reads it without importing the
hand-sign pipeline (specs/setup.md, "Found by name").
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_KEYS = frozenset({"threshold", "fps", "max_hands", "hold_s", "release_hold_s"})


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class HandSignsConfig:
    """The ``hand_signs`` settings. Its defaults are the library's (threshold 0.55, two hands) and
    the app's (10 fps for the camera poll, hand stage and classifier alike; a 0.3 s hold before a
    sign counts and a 0.5 s one before it counts as gone). The models run on the CPU: there is no
    device to choose."""

    threshold: float = 0.55
    fps: float = 10.0
    max_hands: int = 2
    hold_s: float = 0.3
    release_hold_s: float = 0.5

    @classmethod
    def from_dict(
        cls, data: Any, *, path: str, name: str = "hand_signs"
    ) -> HandSignsConfig:
        where = f"config file {path!r}: {name!r}"
        if not isinstance(data, Mapping):
            raise ValueError(f"{where} must be an object")  # noqa: TRY004
        unknown = sorted(set(data) - _KEYS)
        if unknown:
            raise ValueError(
                f"{where} has unknown key(s): {', '.join(repr(k) for k in unknown)}"
            )
        threshold = data.get("threshold", cls.threshold)
        fps = data.get("fps", cls.fps)
        max_hands = data.get("max_hands", cls.max_hands)
        hold_s = data.get("hold_s", cls.hold_s)
        release_hold_s = data.get("release_hold_s", cls.release_hold_s)
        if not _is_number(threshold) or not 0.0 <= threshold <= 1.0:
            raise ValueError(f"{where}: threshold must be a number in [0, 1]")
        if not _is_number(fps) or fps <= 0:
            raise ValueError(f"{where}: fps must be a number > 0")
        if not _is_number(max_hands) or isinstance(max_hands, float) or max_hands < 1:
            raise ValueError(f"{where}: max_hands must be an integer >= 1")
        if not _is_number(hold_s) or hold_s < 0:
            raise ValueError(f"{where}: hold_s must be a number >= 0")
        if not _is_number(release_hold_s) or release_hold_s < 0:
            raise ValueError(f"{where}: release_hold_s must be a number >= 0")
        return cls(
            threshold=float(threshold),
            fps=float(fps),
            max_hands=max_hands,
            hold_s=float(hold_s),
            release_hold_s=float(release_hold_s),
        )
