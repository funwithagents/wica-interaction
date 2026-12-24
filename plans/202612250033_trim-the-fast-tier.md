# The fast tier trimmed

**Status:** Done

Implements [specs/testing.md](../specs/testing.md): every fast-tier test read, and those that protect nothing another does not removed. No behaviour loses its only test. Deliberately left out: patching reachy-mini-bridge's own time constant to shorten the people tests, and sharing one process between the import checks, which would blame a library on the wrong package.

## Scope

- `tests/`: 87 cases of 1356 gone: repeats of another test (at another level or in the same file), tests of a library's own parser or of a fake, guards on a past state of the code, parameter cases taking one path. No file is removed.
- `src/wica_interaction/session.py`: `_run_bounded` reads its default bound when it is called, so that a test can shorten it.
- `specs/reachy-embodiment.md`, `specs/gesture-input.md`: "Testing" says what is still pinned here.

## Steps

1. The repeats removed, each after finding the test that covers its claim.
2. The tests of one scenario merged, keeping every assertion that is not repeated elsewhere.
3. The parameter cases reduced to one per path.
4. Two shutdown tests that did not prove what they say: the hung step waited the real 5 s, and the exit of a cancelled body passed even when it was given up on, since closing exited it a second time.
5. The three tests waiting out an input's time-to-live run on a short one.

## Verification

- For the merged tests, the behaviour broken in a copy of the code and the test seen to fail.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
