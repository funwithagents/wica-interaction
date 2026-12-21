# The switch after review: the agent's own reply waited for, closing and releasing guarded

**Status:** Done

Implements what review found missing in [specs/embodiment-switch.md](../specs/embodiment-switch.md) before #62 merges: a reply the external agent says itself is waited for ("With an external agent"), `close()` lets a preparation or a switch end first ("Closing during a switch"), a release is refused during a switch or a preparation, a start that raises is stopped, and no hook runs for a switch made before the session starts. It leaves out the window between the end of the wait and the first step of the apply, where a Command of a rebound capability may start and not be cancelled: unlikely, and recorded here only.

## Scope

- `src/wica_interaction/embodiment_switch.py`: `plan_switch(..., agent_voice=)`, the output Command waited for whenever the external agent says the replies itself
- `src/wica_interaction/session.py`: `agent_voice` from the agent's `current_reply_mode`; preparations and switches recorded as tasks; `close()` settling them first (`_SETTLE_TIMEOUT_S`, then cancelled), a cancelled or late entry exiting its body; `the session is closed` for a preparation, a switch or a release once closed, and for a call `close()` cancelled; release refused while getting ready or during a switch; a start that raises stopped; the hooks of a switch only once started; a body's stop and exit at close bounded as in a switch
- `src/wica_interaction/capabilities/self_setup/capability.py`: "not yours to switch from", no "leave"
- `src/wica_interaction/app/ui.py`: a defined body reads "not ready", a ready one being also not started
- `specs/embodiment-switch.md`: the above; the lock's cost; a capability without `rebind` nor definition suspended for the run; a NAOqi robot's state after a refused switch; the frontmatter and the Testing section naming the files that hold the tests
- `specs/session.md`, `specs/device.md`, `specs/app.md`: `close()`; the stale "suspended with it" of a body's own; the page's word
- `docs/guides/switching-bodies.md`, `docs/guides/personas.md`: the page's word; a config written before the persona split
- `tests/test_embodiment_switch.py`, `tests/agents/realtime/test_agent.py`, `tests/app/test_app_ui.py`: the tests below

## Steps

1. `plan_switch` takes `agent_voice`; the session passes it from `external_agent.current_reply_mode == "audio"`.
2. `aprepare_embodiment` and `aswitch_embodiment` refuse once closed and record their task while they run; the work moves to `_prepare` and `_switch`, the switch calling `_prepare` within its own task.
3. `_prepare` exits the body when its entry is cancelled, or ends once closing has begun.
4. `close()` runs `_settle_bodies` first: wait, cancel past the bound, wait for the cancelled.
5. `arelease_embodiment` refuses during a switch and while the body is getting ready.
6. `_start_body` stops a start that raised; `_ends` runs the hooks only once the session has started.
7. Specs, docs and the page's word; then the tests.

## Verification

- New tests: a reply the agent says itself waited for, in the plan and in the session; the realtime agent in `"audio"` refusing a body with no speaker and waiting for its `say`; close during a preparation, a preparation that never ends cancelled with its body exited, close during a switch; refused once closed; a release refused during a switch and while getting ready. The close tests were checked to fail without the settle step, and the reply test without `agent_voice`.
- Updated: a start that raises is stopped before the release; a switch before `start()` runs no hook.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
