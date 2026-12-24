# A switch that fails, or is cut short

**Status:** In progress

Implements [specs/embodiment-switch.md](../specs/embodiment-switch.md) ("Applying it", "Cancelling a switch", "Closing during a switch", "Making a body ready") and [specs/embodiment.md](../specs/embodiment.md) ("A body that can be switched to"). A switch cancelled halfway left the session between two bodies; a body kept ready whose link dropped was refused for the rest of the run while the page said "ready"; a device that failed to open once was never tried again; closing during a release cut the disconnection. What is on after a switch that went through is the next plan's ([202612242322_after-a-switch.md](202612242322_after-a-switch.md)).

## Scope

- `src/wica_interaction/session.py`: the switch in a task the session owns, cut or finished when its caller is cancelled; the target connected again once; a target that does not start left defined; a release tracked for `close`; the definitions a missing device kept from being built, built at a later entry.
- `src/wica_interaction/embodiment.py`: `enter` fills the declared slots again.
- `src/wica_interaction/capabilities/self_setup/capability.py`: the agent told of a switch it cancelled too late.
- `tests/test_switch_failures.py` (new), `tests/test_embodiment_switch.py`, `tests/test_after_a_switch.py` (what the agent is told).

## Steps

1. `aswitch_embodiment` runs `_switch` in a task of its own, awaited behind a shield. A cancel of the caller cancels that task until the switch is committed, just before `_apply`; past it, the task ends alone.
2. `_switch` split: one attempt (prepare, plan, start, wait, apply) and what surrounds it (the second connection, the undo, the ends, the callbacks). A start cut short is stopped.
3. `_exit_body` counts the body as entered until its exit has ended, so that an exit cut short is done again by `close`.
4. `arelease_embodiment` recorded as a body task.
5. `Embodiment` keeps the devices it was declared with apart from the slots filled at this entry.
6. A body entered again builds the definitions still waiting for a device.

## Verification

- Each row of "Cancelling a switch" is a test; so are the second connection (done, and failed), the device tried again, a definition built at a second entry, a close during a release.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The switch's end-to-end tests: `uv run pytest tests-e2e/test_switch.py -rs`.
