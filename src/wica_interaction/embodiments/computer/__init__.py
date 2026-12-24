"""The computer embodiment: a body of devices only (specs/computer-embodiment.md).

Its names are imported on first access (PEP 562), so importing the package, or its ``setup``
module, imports none of its libraries (specs/setup.md, "Found by name").
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wica_interaction.embodiments.computer.config import ComputerConfig
    from wica_interaction.embodiments.computer.embodiment import ComputerEmbodiment

__all__ = ["ComputerConfig", "ComputerEmbodiment"]

# Each name, and the submodule that defines it.
_WHERE = {
    "ComputerConfig": "config",
    "ComputerEmbodiment": "embodiment",
}


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
