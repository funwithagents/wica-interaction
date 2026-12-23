"""Which component a log line belongs to (specs/logging.md, "The component of a line").

A component is a body, a capability definition, ``agent``, or ``app``. A record's component is
found in three ways, in order:

1. the component the session is working for when the line is written: a context variable it sets
   around each step, which asyncio copies into every task created under it;
2. the logger the record comes from, which a held component's type claims (``type_loggers``: its
   own package, and the libraries it declares in ``loggers``): the longest claimed prefix wins, and a logger several components claim gives all their names,
   joined (``dictation+hearing``);
3. otherwise ``app``.

The library only sets and reads this; the app's handlers put it in each line (``app/logs.py``).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Awaitable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# The core's package: what its base classes and the app's own lines are in, no type's own.
_CORE = __name__.rpartition(".")[0]

APP = "app"


_current: ContextVar[str | None] = ContextVar(
    "wica_interaction_component", default=None
)
# Logger prefix -> the components claiming it, each with its kind (its type's name). Replaced, never
# changed in place: another thread's `component_of` reads it while the loop claims.
_claims: dict[str, dict[str, str]] = {}


def current_component() -> str | None:
    """The component the session is working for here, or ``None``."""
    return _current.get()


@contextmanager
def in_component(name: str) -> Iterator[None]:
    """Work for *name*: what runs under it, and every task created under it, logs as *name*."""
    token = _current.set(name)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def outside_component() -> Iterator[None]:
    """Work for no component: what runs under it, and what it schedules, is found by its logger.
    The session hands a producer's World update to the agent this way, so that the agent's
    reaction, its Commands and its voice never log as the producer that woke it."""
    token = _current.set(None)
    try:
        yield
    finally:
        _current.reset(token)


async def as_component[T](name: str, awaitable: Awaitable[T]) -> T:
    """Await *awaitable* working for *name*."""
    with in_component(name):
        return await awaitable


def type_loggers(cls: type) -> dict[str, int]:
    """The loggers a body, capability or external agent type drives, each with its default level:
    the package its class is defined in, and those of the classes it extends, at INFO; then what
    it declares in ``loggers``, which may give its own package another level."""
    own: dict[str, int] = {}
    for base in reversed(cls.__mro__):
        if not hasattr(base, "loggers"):
            continue  # `object`, a mixin: not one of our types
        module = sys.modules.get(base.__module__)
        # A module outside any package is its own.
        package = getattr(module, "__package__", None) or base.__module__
        if package != _CORE:
            own[package] = logging.INFO
    return {**own, **getattr(cls, "loggers", {})}


def claim(component: str, loggers: Iterable[str], *, kind: str) -> None:
    """*component*, of type *kind*, owns the records of *loggers* and their children."""
    global _claims
    claims = {prefix: dict(owners) for prefix, owners in _claims.items()}
    for logger in loggers:
        claims.setdefault(logger, {})[component] = kind
    _claims = claims


def component_of(record: logging.LogRecord) -> str:
    """*record*'s component: the one being worked for, else its logger's claim, else ``app``."""
    current = _current.get()
    if current is not None:
        return current
    name = record.name
    while True:
        owners = _claims.get(name)
        if owners:
            # Several: the line is one of theirs, which one it cannot say.
            return "+".join(sorted(owners))
        if "." not in name:
            return APP
        name = name.rsplit(".", 1)[0]


def reset() -> None:
    """Forget every claim: a new session in the same process, a test."""
    global _claims
    _claims = {}
