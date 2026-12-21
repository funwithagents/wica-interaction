"""The Reachy Mini embodiment (specs/reachy-embodiment.md).

Its names are imported on first access (PEP 562), so importing the package, or its ``setup``
module, imports none of its libraries (specs/setup.md, "Found by name").
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wica_interaction.embodiments.reachy.config import ReachyConfig
    from wica_interaction.embodiments.reachy.embodiment import ReachyEmbodiment

__all__ = ["ReachyConfig", "ReachyEmbodiment"]

# Each name, and the submodule that defines it.
_WHERE = {
    "ReachyConfig": "config",
    "ReachyEmbodiment": "embodiment",
}


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
