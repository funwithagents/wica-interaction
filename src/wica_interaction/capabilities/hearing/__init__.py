"""The ``hearing`` capability and its parts: the recognizer bridge and the mic the person can
mute (specs/asr-bridge.md).

Its names are imported on first access (PEP 562), so importing the package, or its ``setup``
module, imports none of its libraries (specs/setup.md, "Found by name").
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wica_interaction.capabilities.hearing.capability import (
        SPEECH_INPUT,
        HearingCapability,
    )
    from wica_interaction.capabilities.hearing.mic import MutableMic

__all__ = ["SPEECH_INPUT", "HearingCapability", "MutableMic"]

# Each name, and the submodule that defines it.
_WHERE = {
    "SPEECH_INPUT": "capability",
    "HearingCapability": "capability",
    "MutableMic": "mic",
}


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
