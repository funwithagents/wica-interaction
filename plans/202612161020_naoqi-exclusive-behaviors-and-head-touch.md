# NAOqi: exclusive behaviors, apps and a hand on the head

**Status:** Done

Implements `specs/naoqi-embodiment.md` ("Exclusive behaviors", the `run_app` Command, "Touch: `TouchInput`", "Persona") and `specs/realtime-agent.md` ("Text replies": a call that answers other than `"OK"` was not heard). Built on the bridge's `exclusive` block and `BusyError`, pinned to the bridge's branch until it merges. Leaves out a cancel performed by the body: a hand on the head is the agent's to act on.

## Scope

- `pyproject.toml`, `uv.lock` — the bridge pinned to its `exclusive-behaviors` branch (back to `main` once it merges)
- `src/wica_interaction/embodiments/naoqi/robot_control.py` — `run_app` and the apps in "What you can play"; the items that play alone marked; `BusyError` answered; the gate closed while an exclusive item plays; the dancer's manners in "How you move"
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — the catalog's apps and the gate handed to `RobotControl`; `say` answering `BusyError`
- `src/wica_interaction/embodiments/naoqi/touch.py` — the sensors held down, the hold, `whole_head`, the wordings, the section without the rule
- `prompts/naoqi.md` — "A hand on your head"
- `src/wica_interaction/agents/realtime/playback.py`, `engine.py` — a call's answer read; one other than `"OK"` deletes the reply and fails its execution
- `tests/embodiments/naoqi/test_robot_control.py`, `test_embodiment.py`, `test_touch.py`, `tests/agents/realtime/…` — the tests the specs list
- `docs/reference/agent.md`, `docs/guides/embodiments/` — the Commands, the entry, the config block

## Steps

1. `RobotControl`: an `apps` catalog and a `gate`; `run_app` registered when there are apps, its description naming them; `_play` takes the bridge's kind and, when `bridge.config.exclusive.covers` it, runs inside `gate.speaking()`; `_do` maps `BusyError` to the busy reply; `moves_prompt_section` lists the apps and marks what plays alone; "How you move" gains the apps and the dancer's manners.
2. The body passes `get_app_behaviors()` and its `SpeechGate`; `say` answers `BusyError` with "Not said: …".
3. `TouchInput`: the sensors down kept from presses and releases; a new touch held for `HAND_HOLD_S` on the loop, written at once when the three are down; three down within a written stroke a new touch; `Touch.whole_head`; the stroke over three named; "Touch" states facts only.
4. The persona's "A hand on your head".
5. `CommandVoice` keeps a call's answer and hands `on_said` an error for a string other than `"OK"`; the engine, on a failed reply in text mode, deletes the item from the server's history.
6. Docs; statuses.

## Verification

- The tests listed in each spec's "Testing".
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The NAOqi end-to-end tier is not run here (no naoqi-sim environment in this change).
