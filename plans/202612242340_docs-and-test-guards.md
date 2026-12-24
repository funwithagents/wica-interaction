# Docs and tests brought up to date

**Status:** In progress

Implements [specs/project.md](../specs/project.md) ("Documentation checks") and [specs/testing.md](../specs/testing.md). Corrects what the docs and specs say of timeouts, downloads, platforms and the live tier, and guards the live tier's table.

## Scope

- `docs/`, `specs/`: the passages that no longer matched the code.
- `AGENTS.md`, `specs/e2e.md`: `test_switch.py`.
- `tests/test_project_map.py`: the live tier's table and its specs.
- `tests/app/test_system.py`: an order in place of a duration a Windows timer can cut short.

## Steps

1. The passages.
2. The guard.
3. The test.

## Verification

- The tests above, each failing on the code before this plan where it fixes a behaviour.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
