"""``self_setup``'s setup (specs/setup.md, "The app's types"): its schema; it needs nothing of
the machine."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from wica_interaction.setup import describe, field, no_item, parse_problems


def config_schema() -> dict[str, Any]:
    return describe(
        "The agent turns its own capabilities on and off",
        {
            "type": "object",
            "properties": {
                "locked": field(
                    "array",
                    "The capabilities the agent may not turn on or off.",
                    items={"type": "string"},
                    default=[],
                ),
            },
        },
    )


def required_extras(config: dict[str, Any]) -> list[str]:
    return []


def check_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """The capability's own reading of its block."""
    from wica_interaction.capabilities.self_setup.config import read_settings

    return parse_problems(lambda: read_settings(config, path="<config>"))


def check_setup(
    config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    return []


def prepare(
    config: dict[str, Any],
    item: str,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    base_dir: str | None = None,
) -> None:
    raise no_item(item)


def options(
    name: str, config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    return []


def probe(config: dict[str, Any], *, base_dir: str | None = None) -> dict[str, Any]:
    return {
        "ok": True,
        "message": "Nothing to test: it needs nothing of the machine.",
        "duration_s": 0,
    }
