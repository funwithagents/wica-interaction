# Release on a refused switch, and no wake of the app's own

**Status:** Done

Implements [specs/embodiment-switch.md](../specs/embodiment-switch.md) ("Making a body ready": a switch that refuses releases the body it prepared) and the return of [specs/naoqi-embodiment.md](../specs/naoqi-embodiment.md) to no wake of the app's own (open question 5: a wake at start belongs to the robot's bridge's config). It leaves out splitting the bridges' bring-up from their behaviours, which is a change in the bridges first.

## Scope

- `src/wica_interaction/session.py` — `aswitch_embodiment` exits the target it made ready when it then refuses; one ready before stays ready
- `src/wica_interaction/embodiments/naoqi/config.py`, `embodiment.py`, `robot_control.py` — `wake_on_activation`, the background wake and the section's variant removed
- `tests/test_embodiment_switch.py` — a refusal releasing the body it prepared, and keeping one prepared beforehand
- `tests/embodiments/naoqi/` — the wake's tests removed
- `docs/` — the option removed from the reference page and the guides; the switching guide says a refused switch stops the body it started

## Steps

1. The release in `aswitch_embodiment`, for each refusal after the preparation: the plan's problems, the Commands still running.
2. The NAOqi files back to before `wake_on_activation`; the docs and the project map with them.
3. Tests, statuses.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
