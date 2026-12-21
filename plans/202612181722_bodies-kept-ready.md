# Bodies kept ready, and getting a body ready from the page

**Status:** Done

Implements `specs/embodiment-switch.md` ("A body kept ready", "The page", "What the loader returns") and the matching rule of `specs/configuration.md`. A body's definition may say `"keep_ready": true`: the session makes it ready in the background when it starts, and once switched away from the body is stopped and stays ready instead of being exited. A robot or a simulator then comes up once, at start, and a switch to it only starts it. The page gets two buttons on the body chosen: "Get it ready" (`prepare_embodiment`) and "Shut it down" (`release_embodiment`). No new body state: ready is already connected and not started. It leaves out an agent Command to prepare a body, and preparing every body at start.

## Scope

- `src/wica_interaction/config.py` — `keep_ready` accepted on a body's definition (a boolean), `BodyDefinition.keep_ready`, `BodyReport.keep_ready`
- `src/wica_interaction/session.py` — `add_embodiment(..., keep_ready=)`, `HeldBody.keep_ready`; `start()` prepares the bodies kept ready without waiting; switched away from, such a body is stopped, not exited; a refused switch leaves it ready; `close()` cancels a preparation still running, the body exited
- `src/wica_interaction/app/ui.py` — "Get it ready" and "Shut it down"; "ready, kept ready" in the body's row
- `src/wica_interaction/app/check.py` — a body kept ready said so
- `tests/test_embodiment_switch.py`, `tests/test_config.py`, `tests/app/test_check.py`, `tests/app/test_app_ui.py`, `tests/fakes.py` (a connect that hangs)
- `tests-e2e/test_switch.py`, `tests-e2e/scenarios.py`, `tests-e2e/conftest.py` — the switch with the robot kept ready, against the simulator
- `docs/reference/configuration.md`, `docs/guides/switching-bodies.md`

## Steps

1. `config.py`: the key, its check, and the field carried to `BodyDefinition` and the report.
2. `session.py`: the body's flag; `start()` schedules `aprepare_embodiment` for each defined body kept ready, a failure logged with the body's `error` set; `_ends` stops a kept body instead of exiting it; the refusal path keeps it ready; a cancelled `enter` exits the body; `close()` cancels the preparations first.
3. The page's two buttons and the row's wording; the check's line.
4. Tests, the live scenario, then the specs and docs.

Rebased on main on 2026-12-21, after the switch (#62, with its review fixes) and definitions for some bodies (#63) were merged. Main's `close()` already lets a preparation or a switch in progress end first (its settle step) and exits a body whose entry is cancelled; this branch's own cancel step went into it: the preparations of bodies kept ready are cancelled at once by the settle step, which still waits for the others. The page's word for a defined body is main's "not ready".

After review, on 2026-12-21: `start()` makes the bodies kept ready ready with no agent, or one that failed to start; a preparation that waited for another of the same body takes its outcome rather than connecting again, and never enters once the session is closing; the page's buttons are "Get ready" and "Release", as decided on 2026-12-18; the spec says several bodies may be ready, that a refused switch keeps a body kept ready, that the robots' drivers unwind a cancelled `connect()`, that a body kept ready does nothing, and reopens open question 2 for devices held together for the run. Already on main from the switch's own fixes: close's settle step (no five-second cut of a cancelled body's exit, every preparation and switch waited for or cancelled), and a release refused during a switch or while the body gets ready.

## Verification

Done 2026-12-18: ruff check and format clean, pyright 0 errors, `uv run pytest` 1044 passed (1059 after the rebase of 2026-12-21, 1064 after the review's fixes); live on macOS with BlackHole and the Reachy Mini simulator, `tests-e2e/test_switch.py` 2 passed (the switch, and the switch with the robot kept ready).

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`, and `uv run pytest tests-e2e/test_switch.py -rs` against the Reachy Mini simulator. Mark this plan `Done` (here and in [_index.md](_index.md)) and both specs `Implemented` once all pass.
