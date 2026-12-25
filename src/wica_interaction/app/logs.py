"""The logs: the format, the default levels, ``--log-level`` (specs/app.md, "Startup logs"), and
where each component's lines go (specs/logging.md).

``run_app`` calls ``configure_logging`` before it reads the config, so a slow start is followed
part by part, then again with the file's ``logging`` and each definition's ``logs``. Each line
names its component (``log_context.component_of``): to the main log on stderr, to a file of its
own in the run's folder, or both, at its own level. The library itself logs and never configures.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import threading
import traceback
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from wica_interaction.log_context import component_of, owners_of

if TYPE_CHECKING:
    from wica_interaction.config import LoggingSettings

# The app's own steps and the agent's at INFO; the rest at WARNING, the root's level, until the
# file's types say what they drive (`LoggingSettings.type_levels`, specs/logging.md, "The levels").
DEFAULT_LEVELS: Mapping[str, int] = {
    "wica_interaction": logging.INFO,
    "wica": logging.INFO,
}

FORMAT = (
    "%(asctime)s.%(msecs)03d %(levelname)-7s %(component_tag)s %(name)s: %(message)s"
)
DATE_FORMAT = "%H:%M:%S"
# The bracket's column widens to the names seen, up to this; a longer name is printed whole and
# pushes its own line only.
MAX_TAG_WIDTH = 24
ENV_VAR = "WICA_INTERACTION_LOG"
# Native stderr, captured on request: its logger and its component (specs/logging.md).
NATIVE = "native"
MAIN_FILE = "main.log"
# A run folder's name: the time the app started.
RUN_FOLDER = "%Y-%m-%d_%H-%M-%S"
_RUN_PATTERN = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(-\d+)?$")

_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}
# What Python's logging also takes, not offered in the messages.
_ALIASES = {"WARN": logging.WARNING}

# The main log's level of each logger configured, the root's for the rest: what the main log
# shows of a component with no level of its own.
_main_levels: dict[str, int] = {}
# The command line's `<logger>=<level>` items: they win over a component's own level.
_cli_levels: dict[str, int] = {}

# Every logger a call set a level on, with the level it had before: the next call puts them back
# first, so a reconfigure starts from the same place as the first configure.
_set_levels: dict[str, int] = {}


def forget_levels() -> None:
    """Forget which levels a call set, without putting them back: for the tests, which restore
    every logger's level themselves."""
    _set_levels.clear()


def _set_level(name: str, level: int) -> None:
    logger = logging.getLogger(name)
    _set_levels.setdefault(name, logger.level)
    logger.setLevel(level)


_logger = logging.getLogger(__name__)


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


def _longest(levels: Mapping[str, int], name: str) -> int | None:
    """The level of the longest prefix of logger *name* in *levels*, or ``None``."""
    while True:
        level = levels.get(name)
        if level is not None:
            return level
        if "." not in name:
            return None
        name = name.rsplit(".", 1)[0]


def main_level(name: str) -> int:
    """The main log's level for logger *name*: the longest configured prefix's, else the root's."""
    level = _longest(_main_levels, name)
    return level if level is not None else logging.getLogger().level


class _ComponentFormatter(logging.Formatter):
    """The app's format: the component in brackets, padded to *width*, which grows with the names
    seen (a robot's capabilities are not known when the file is loaded), up to
    ``MAX_TAG_WIDTH``."""

    def __init__(self, width: int) -> None:
        super().__init__(FORMAT, DATE_FORMAT)
        self._width = min(width, MAX_TAG_WIDTH)

    def format(self, record: logging.LogRecord) -> str:
        component = getattr(record, "component", None) or component_of(record)
        tag = f"[{component}]"
        if len(tag) <= MAX_TAG_WIDTH:
            self._width = max(self._width, len(tag))
        record.component_tag = tag.ljust(self._width)
        return super().format(record)


class _ComponentFilter(logging.Filter):
    """Sets ``record.component`` once, then keeps a record only where its component goes, at its
    component's level, or its logger's main level without one."""

    def __init__(self, destination: str, settings: LoggingSettings | None) -> None:
        super().__init__()
        self._destination = destination
        self._settings = settings

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "component"):
            record.component = component_of(record)
        return accepts(record, self._destination, self._settings)


def _configured_as(component: str, settings: LoggingSettings | None) -> str:
    """The name whose ``logs`` *component* follows, and whose file it writes to: its own when it
    has some, else the nearest of its owners that has, else its furthest owner's (its body, the
    agent)."""
    names = (component, *owners_of(component))
    configured = settings.components if settings is not None else {}
    return next((n for n in names if n in configured), names[-1])


def accepts(
    record: logging.LogRecord, destination: str, settings: LoggingSettings | None
) -> bool:
    """Whether *record*, its component set, goes to *destination* (``"main"`` or ``"file"``)."""
    component: str = record.component  # type: ignore[attr-defined]
    if settings is None:
        return destination == "main" and record.levelno >= _threshold(record, None)
    if destination not in settings.destinations(_configured_as(component, settings)):
        return False
    return record.levelno >= _threshold(record, settings)


def _threshold(record: logging.LogRecord, settings: LoggingSettings | None) -> int:
    """The level *record* must reach: the command line's item for its logger, else its
    component's own level, else its logger's main level."""
    cli = _longest(_cli_levels, record.name)
    if cli is not None:
        return cli
    component: str = record.component  # type: ignore[attr-defined]
    own = (
        settings.level(_configured_as(component, settings))
        if settings is not None
        else None
    )
    if own is not None:
        return own
    if component == NATIVE:
        return logging.INFO
    return main_level(record.name)


class _Reported:
    """A handler whose own failure (a full disk) is told on the real stderr: with ``native``, the
    process's stderr is read back into the log, whose failure would then feed itself."""

    def handleError(self, record: logging.LogRecord) -> None:
        stream = _native.get("stream")
        if stream is None:
            super().handleError(record)  # type: ignore[misc]
        elif logging.raiseExceptions:
            try:
                traceback.print_exc(file=stream)  # type: ignore[arg-type]
            except (OSError, ValueError):
                pass  # nowhere left to tell it


class _MainLog(_Reported, logging.StreamHandler):
    """The main log on the terminal."""


class _MainFile(_Reported, logging.FileHandler):
    """The main log's file."""


class _ComponentFiles(_Reported, logging.Handler):
    """Each component's lines in its own file in the run's folder, opened at its first line; what
    belongs to a body or the agent in its file."""

    def __init__(self, folder: Path, settings: LoggingSettings) -> None:
        super().__init__()
        self._folder = folder
        self._settings = settings
        self._files: dict[str, TextIO] = {}

    def emit(self, record: logging.LogRecord) -> None:
        try:
            component = _configured_as(
                record.component,  # type: ignore[attr-defined]
                self._settings,
            )
            stream = self._files.get(component)
            if stream is None:
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", component) or "unnamed"
                stream = self._files[component] = (self._folder / f"{name}.log").open(
                    "a", encoding="utf-8"
                )
            stream.write(self.format(record) + "\n")
            stream.flush()
        except Exception:  # noqa: BLE001 - a log line never breaks the app
            self.handleError(record)

    def close(self) -> None:
        for stream in self._files.values():
            stream.close()
        self._files.clear()
        super().close()


def configure_logging(
    value: str | None = None,
    settings: LoggingSettings | None = None,
    *,
    started: datetime | None = None,
) -> Path | None:
    """The main log on stderr with the app's format and levels, then *value*'s items applied in
    order: a bare level sets every logger whose default is INFO, ``<logger>=<level>`` that one,
    over any component's own level too. The defaults are the app's, plus, with *settings*, those
    of the loggers its types declare. With *settings*, each component's lines go where its ``to``
    says, at its ``level``, and with any file a run folder is made, named by *started*. Returns
    the run folder, or ``None``: also when the folder cannot be made, which is logged and costs
    the files only. Raises ``ValueError`` for a value that does not parse, before changing
    anything."""
    items = parse_log_level(value) if value else []
    defaults = dict(DEFAULT_LEVELS)
    if settings is not None:
        defaults.update(settings.type_levels)
    _main_levels.clear()
    _main_levels.update(defaults)
    _cli_levels.clear()
    for name, level in items:
        if name is None:
            for default_name, default in defaults.items():
                if default == logging.INFO:
                    _main_levels[default_name] = level
                    # A later bare level wins over an earlier item for the same logger.
                    _cli_levels.pop(default_name, None)
        else:
            _main_levels[name] = level
            _cli_levels[name] = level
            for under in defaults:
                # A type's own default under it follows, unless an item names it.
                if (
                    under.startswith(name + ".")
                    and _longest(_cli_levels, under) == level
                ):
                    _main_levels[under] = level

    for name, before in _set_levels.items():
        logging.getLogger(name).setLevel(before)
    _set_levels.clear()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.WARNING)
    for name, level in _main_levels.items():
        _set_level(name, level)

    # The bracket padded to the widest name the file defines, so the logger names line up.
    width = len("[agent]")
    if settings is not None:
        names = [*settings.names, *settings.components, "app", "agent", "page"]
        width = max(width, *(len(n) + 2 for n in names))
        # A component asking for more than its loggers' main level: the records must be made,
        # by its loggers and by their children that have a level of their own. The command line
        # decides for the loggers it names.
        known = {*_main_levels, *logging.root.manager.loggerDict}
        for component in settings.components.values():
            if component.level is None:
                continue
            for prefix in component.loggers:
                for name in known:
                    if name != prefix and not name.startswith(prefix + "."):
                        continue
                    if _longest(_cli_levels, name) is not None:
                        continue
                    logger = logging.getLogger(name)
                    if logger.level == logging.NOTSET and name != prefix:
                        continue  # it follows its parent, lowered here
                    if component.level < logger.getEffectiveLevel():
                        _set_level(name, component.level)
        if settings.native:
            logging.getLogger(NATIVE).setLevel(
                min(logging.INFO, settings.level(NATIVE) or logging.INFO)
            )
    formatter = _ComponentFormatter(width)

    stream = _capture_native() if settings is not None and settings.native else None
    main = _MainLog(stream or sys.stderr)
    main.setFormatter(formatter)
    main.addFilter(_ComponentFilter("main", settings))
    root.addHandler(main)

    if settings is None or not settings.writes_files:
        return None
    try:
        folder = _run_folder(
            Path(settings.directory), started or datetime.now().astimezone()
        )
        _prune(folder, settings.keep_runs)
        main_file = _MainFile(folder / MAIN_FILE, encoding="utf-8")
    except OSError as exc:
        # A folder that cannot be written costs the files, never the run.
        _logger.error("no log files for this run: %s", exc)
        return None
    main_file.setFormatter(formatter)
    main_file.addFilter(_ComponentFilter("main", settings))
    root.addHandler(main_file)
    files = _ComponentFiles(folder, settings)
    files.setFormatter(formatter)
    files.addFilter(_ComponentFilter("file", settings))
    root.addHandler(files)
    return folder


def _run_folder(directory: Path, started: datetime) -> Path:
    """The run's folder under *directory*, named by *started*, created."""
    base = started.strftime(RUN_FOLDER)
    directory.mkdir(parents=True, exist_ok=True)
    folder, n = directory / base, 1
    while True:
        try:
            # Made in one step: two runs started in the same second never share one.
            folder.mkdir()
        except FileExistsError:
            n += 1
            folder = directory / f"{base}-{n}"
        else:
            return folder


def _prune(folder: Path, keep: int) -> None:
    """Delete the run folders beside *folder*, this run's, beyond the *keep* newest with it;
    nothing else is touched. Never *folder*, whose name is not the last one when the clock went
    back."""
    runs = sorted(
        (
            p
            for p in folder.parent.iterdir()
            if p.is_dir() and _RUN_PATTERN.match(p.name) and p != folder
        ),
        key=lambda p: p.name,
    )
    for old in runs[: max(0, len(runs) - (keep - 1))]:
        shutil.rmtree(old, ignore_errors=True)


# --- Native output ---------------------------------------------------------------------------------

_native: dict[str, object] = {}


def _capture_native() -> TextIO:
    """Point fd 2 at a pipe read by a thread that logs each line under ``native``; return a
    stream on the real stderr, for the main log. Installed once per process."""
    stream = _native.get("stream")
    if stream is not None:
        return stream  # type: ignore[return-value]
    sys.stderr.flush()
    saved = os.dup(2)
    read_end, write_end = os.pipe()
    os.dup2(write_end, 2)
    os.close(write_end)
    real = os.fdopen(
        os.dup(saved), "w", buffering=1, encoding="utf-8", errors="replace"
    )
    thread = threading.Thread(
        target=_pump,
        args=(read_end,),
        name="wica-interaction-native-stderr",
        daemon=True,
    )
    thread.start()
    _native.update(stream=real, saved=saved, thread=thread)
    return real


def _pump(read_end: int) -> None:
    """Each line written to fd 2, as a ``native`` record; a progress bar's last state only."""
    log = logging.getLogger(NATIVE)
    with os.fdopen(read_end, "rb") as pipe:
        for raw in pipe:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n").split("\r")[-1]
            if line.strip():
                log.info("%s", line, extra={"component": NATIVE})


def restore_native() -> None:
    """Point fd 2 back at the real stderr; the reader thread ends. For the tests."""
    saved = _native.pop("saved", None)
    if saved is None:
        return
    sys.stderr.flush()
    os.dup2(saved, 2)  # type: ignore[arg-type]
    os.close(saved)  # type: ignore[arg-type]
    thread = _native.pop("thread", None)
    if isinstance(thread, threading.Thread):
        thread.join(timeout=2)
    stream = _native.pop("stream", None)
    if stream is not None:
        stream.close()  # type: ignore[attr-defined]
