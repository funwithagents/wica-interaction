"""``self_setup``'s settings: what its ``config`` holds, read and checked (specs/activation.md,
"``self_setup``").

A module of its own, apart from the capability, so the type's setup reads it without importing
the capability (specs/setup.md, "Found by name").
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_SETTINGS = frozenset({"locked"})


@dataclass(frozen=True)
class SelfSetupConfig:
    """Its settings: the capabilities the agent may not turn on or off, by their names in the
    session (``hearing``, ``reachy.speech``)."""

    locked: tuple[str, ...] = ()


def read_settings(settings: Mapping[str, Any], *, path: str) -> SelfSetupConfig:
    """*settings* read and checked; ``ValueError`` naming the file *path* and what is wrong."""
    unknown = sorted(set(settings) - _SETTINGS)
    if unknown:
        raise ValueError(
            f"config file {path!r}: 'self_setup' has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
    locked = settings.get("locked", [])
    if not isinstance(locked, list) or not all(isinstance(n, str) for n in locked):
        raise ValueError(
            f"config file {path!r}: 'self_setup.locked' must be a list of names"
        )
    return SelfSetupConfig(locked=tuple(locked))
