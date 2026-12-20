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

from wica_interaction.app.logs import DEFAULT_LEVELS, NATIVE, restore_native
from wica_interaction.log_context import reset as reset_claims


@pytest.fixture(autouse=True)
def _logging_restored() -> Iterator[None]:
    """`run_app` configures logging for the process (specs/app.md, "Startup logs";
    specs/logging.md): the root's handlers and level, the levels of the app's loggers, the
    components' claims, native stderr. Put back after each test, so a test that runs the app
    neither drops pytest's capture handler nor changes what the next one logs."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    names = [*DEFAULT_LEVELS, NATIVE]
    levels = {name: logging.getLogger(name).level for name in names}
    yield
    restore_native()
    for handler in root.handlers:
        if handler not in handlers:
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)
    for name, saved in levels.items():
        logging.getLogger(name).setLevel(saved)
    reset_claims()
