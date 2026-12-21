"""The ``realtime`` agent: a session on a server speaking the OpenAI Realtime protocol
(specs/realtime-agent.md). Imports only the core of WICA Interaction.

Its names are imported on first access (PEP 562), so importing the package, or its ``setup``
module, imports none of its libraries (specs/setup.md, "Found by name").
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from wica_interaction.agents.realtime.agent import RealtimeAgent

__all__ = ["RealtimeAgent"]

# Each name, and the submodule that defines it.
_WHERE = {
    "RealtimeAgent": "agent",
}


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
