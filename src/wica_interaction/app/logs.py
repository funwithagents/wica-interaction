"""The terminal's logs: the format, the default levels, ``--log-level`` (specs/app.md, "Startup
logs").

``run_app`` calls ``configure_logging`` before it reads the config, so a slow start is followed
part by part. The library itself logs and never configures: what is shown is the app's choice.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping

# What the app drives logs at INFO; what is noisy stays at WARNING, the root's level.
DEFAULT_LEVELS: Mapping[str, int] = {
    "wica_interaction": logging.INFO,
    "wica": logging.INFO,
    # A robot or a simulator coming up: the step it is at during the minute it takes.
    "naoqi_bridge": logging.INFO,
    "naoqi_sim": logging.INFO,
    "naoqi_viewer": logging.INFO,
    "reachy_mini_bridge": logging.INFO,
    # A model downloaded or loaded.
    "asr_engine": logging.INFO,
    "tts_engine": logging.INFO,
    "vision_modules": logging.INFO,
    # Every interim and final transcript is an INFO line there; the page shows them.
    "asr_engine.engine": logging.WARNING,
}

FORMAT = "%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s"
DATE_FORMAT = "%H:%M:%S"
ENV_VAR = "WICA_INTERACTION_LOG"

_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}
# What Python's logging also takes, not offered in the messages.
_ALIASES = {"WARN": logging.WARNING}


def parse_log_level(value: str) -> list[tuple[str | None, int]]:
    """The items of a ``--log-level`` value, in order: ``(None, level)`` for a bare level,
    ``(logger, level)`` for ``<logger>=<level>``. Raises ``ValueError`` naming an item that is
    neither; the caller says where the value came from (the option or the variable)."""
    items: list[tuple[str | None, int]] = []
    for raw in value.split(","):
        item = raw.strip()
        if not item:
            continue
        name, sep, level_name = item.rpartition("=")
        name = name.strip()
        level_name = level_name.strip().upper()
        level = _LEVELS.get(level_name, _ALIASES.get(level_name))
        if level is None or (sep and (not name or "=" in name)):
            raise ValueError(
                f"{item!r} is not a level ({', '.join(_LEVELS)}) or <logger>=<level>"
            )
        items.append((name if sep else None, level))
    return items


def configure_logging(value: str | None = None) -> None:
    """One handler on stderr with the app's format, the default levels, then *value*'s items
    applied in order: a bare level sets every logger whose default is INFO, ``<logger>=<level>``
    sets that one. Raises ``ValueError`` for a value that does not parse, before changing
    anything."""
    items = parse_log_level(value) if value else []
    logging.basicConfig(
        level=logging.WARNING,
        format=FORMAT,
        datefmt=DATE_FORMAT,
        stream=sys.stderr,
        force=True,
    )
    for name, level in DEFAULT_LEVELS.items():
        logging.getLogger(name).setLevel(level)
    for name, level in items:
        if name is None:
            for default_name, default in DEFAULT_LEVELS.items():
                if default == logging.INFO:
                    logging.getLogger(default_name).setLevel(level)
        else:
            logging.getLogger(name).setLevel(level)
