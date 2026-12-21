# Fast tier shared fixtures.
#
# If the package has process-global or singleton state (a module-level registry,
# a cached client, a configured logger), add an `autouse=True` fixture here that
# resets it before and after each test so state can't leak between tests. Keep
# this tier deterministic and network-free — anything that hits a real service
# belongs in tests-e2e/ instead.

import logging
from collections.abc import Iterator

import pytest

from wica_interaction.app.logs import DEFAULT_LEVELS


@pytest.fixture(autouse=True)
def _logging_restored() -> Iterator[None]:
    """`run_app` configures logging for the process (specs/app.md, "Startup logs"): the root's
    handlers and level, and the levels of the app's loggers. Put back after each test, so a test
    that runs the app neither drops pytest's capture handler nor changes what the next one logs."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    levels = {name: logging.getLogger(name).level for name in DEFAULT_LEVELS}
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    for name, saved in levels.items():
        logging.getLogger(name).setLevel(saved)
