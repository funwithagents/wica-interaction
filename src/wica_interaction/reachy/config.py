"""The Reachy Mini embodiment's config: the shared sections plus a verbatim bridge config.

``from_data`` is what ``wica_interaction.config.load_config`` calls for a file with a ``reachy``
section: the section is handed whole to the bridge's ``ReachyMiniConfig.from_dict``, so every
field, default and validation rule — the voice included — is the bridge's own. See
specs/reachy-embodiment.md, "Configuration".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from reachy_mini_bridge.config import ReachyMiniConfig

from wica_interaction.config import AppConfig


@dataclass
class ReachyConfig:
    """This embodiment's whole config: the shared sections plus the robot backend (voice included)."""

    body: ClassVar[Literal["reachy"]] = "reachy"

    app: AppConfig
    reachy: ReachyMiniConfig


def from_data(data: Mapping[str, Any], app: AppConfig, *, path: str) -> ReachyConfig:
    """This body's config from the parsed file *data* and its shared part *app*.

    The `reachy` section is what selected this body, so it is there; ``{}`` is the bridge's own
    defaults (the `real` backend, upstream defaults, no voice). Field-level errors propagate from
    the bridge's loader unchanged (its ``ConfigError`` is a ``ValueError`` subclass).
    """
    section = data.get("reachy")
    if not isinstance(section, dict):
        raise ValueError(f"config file {path!r}: section 'reachy' must be an object")  # noqa: TRY004
    return ReachyConfig(app=app, reachy=ReachyMiniConfig.from_dict(section))
