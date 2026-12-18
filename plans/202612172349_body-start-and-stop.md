# A body connected when ready, started when it is the agent's

**Status:** Done

Implements `specs/embodiment.md` ("A body that can be switched to"), `specs/embodiment-switch.md` ("Making a body ready", "Applying it", "The hooks"), `specs/reachy-embodiment.md` and `specs/naoqi-embodiment.md` ("The robot's state") over the bridges' new lifecycle, `connect()` / `start()` / `stop()` / `disconnect()`. A ready body is connected and runs nothing; the session starts it when it becomes the agent's body and stops it before its exit. The NAOqi body no longer rests the robot: its state is the bridge's `state` block. Leaves `voice.language` next to the bridge's `state.language` (open question 5 of the NAOqi spec).

## Scope

- `uv.lock` — reachy-mini-bridge at its connected reads, naoqi-bridge 1.0 with its `state` block
- `src/wica_interaction/embodiment.py` — `start()` and `stop()`, doing nothing by default
- `src/wica_interaction/session.py` — `enter` starts the starting body (exited again when it fails); a switch starts the target before it waits (refused when it fails, stopped again when the wait refuses); `_exit_body` and `close` stop a started body before its exit
- `src/wica_interaction/embodiments/reachy/embodiment.py` — `connect` is the bridge's `connect()`, `start`/`stop` its pair, `disconnect` its `disconnect()`; devices answer once connected; face detection for an injected bridge at `start`
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — the same; the voice's language and an injected bridge's perception at `start`; `on_deactivation` removed; awareness read from `state.awareness`
- `examples/configs/naoqi.json`, `examples/configs/naoqi-realtime.json` — `awareness` moved into `state`
- `tests/embodiments/reachy/fakes.py`, `tests/embodiments/reachy/test_embodiment.py`, `tests/embodiments/naoqi/test_embodiment.py`, `tests/embodiments/naoqi/test_robot_control.py`, `tests/embodiments/naoqi/fakes.py` — the new lifecycle
- `tests/fakes.py`, `tests/test_embodiment_switch.py`, `tests/test_session.py` — start and stop recorded; the switch's order and refusals
- `docs/` — the NAOqi guide and the switching guide: what the bridge's config owns

## Steps

1. Lock both bridges; move the templates and the tests' configs to `state.awareness`.
2. `Embodiment.start`/`stop`; `FakeEmbodiment` records them and can raise on start.
3. Session: `_Body.started`; `enter` → `enter()` then `start()`; `aswitch_embodiment` → plan, start, wait, plan, apply; `_exit_body` stops first; `close` stops the activated body before its exit.
4. Reachy and NAOqi bodies over the two pairs; the NAOqi `on_deactivation` removed.
5. Tests, docs, AGENTS.md map rows, spec statuses.

## Verification

Ruff, pyright and the fast tier; the live switch test (`tests-e2e/test_switch.py`, the computer and the Reachy Mini's sim). Mark this plan `Done` (here and in [_index.md](_index.md)) only once all pass.

Done 2026-12-18: ruff and pyright clean, 993 fast tests passed; `tests-e2e/test_switch.py` passed on the Reachy Mini's sim (the computer to the robot and back, its bridge connected when ready and started at the switch). The Nao sim tier was not run.
