# WICA Interaction as a library: the session

**Status:** Done

Implements `specs/session.md`, and the edits it makes to `specs/app.md` and `specs/capability.md`: a public, Gradio-free `Session` that holds the assembly, the app's capabilities built from code by plain factories, their public states, and `include_in_prompt` on an entry. The app's `build_system` runs on the session. Porting Pictionagent onto the library is a follow-up in its own repository. Shared Gradio pieces are deferred (the spec's open question 1).

## Scope

- `src/wica_interaction/session.py`: new. `Session` and `Added`: enter, init_agent, add (wired at once, undone on failure), start, close, state.
- `src/wica_interaction/capability.py`: `InputEntry.include_in_prompt`.
- `src/wica_interaction/hearing.py`: `build_hearing`, which `HearingType.build` calls.
- `src/wica_interaction/hand_signs.py`: `build_hand_signs`, which `HandSignsType.build` calls.
- `src/wica_interaction/reachy/embodiment.py`: `people`'s state is its `PeopleInput`.
- `src/wica_interaction/system.py`: `build_system` on a `Session`. `wire` and `_register_entries` removed; `_start` and `_shutdown` delegate to it. `AppSystem.session`.
- `tests/test_session.py`: new, the session driven from code.
- `tests/test_hearing.py`, `tests/test_hand_signs.py`: the factories.
- `tests/test_system.py`, `tests-e2e/conftest.py`: no `wire`; the wiring-failure test becomes a dropped capability; the shutdown timeout is patched on the session module.
- `specs/session.md`, `specs/app.md`, `specs/capability.md`, `specs/_index.md`: the design and the statuses.
- `AGENTS.md`: `session.py` in the project map.
- `docs/`: a guide to the library, linked from the index.

## Steps

1. `InputEntry.include_in_prompt`, passed to `world.register`.
2. `session.py`: the loop thread at construction; `enter`; `init_agent` with the degrade lines `build_system` writes today; `add` in the spec's order, undoing the entries, Commands and guards on a `ValueError`; `start` and `close` with the 5 s bound per step (`_SHUTDOWN_TIMEOUT_S` moves here); `state`, `output`, `entry_labels`, `capabilities`.
3. The factories `build_hearing` and `build_hand_signs`. The types' `build` call them with the body's mic, mic error and camera, and the context's seams.
4. `people` carries its `PeopleInput` as its state.
5. `build_system` on the session: create it with the collector, preload the hand models, enter, install tracing, build the capabilities (the body's from `capabilities()`, then the definitions, as today minus the `requires` and output checks, which `add` makes), read the persona, `init_agent`, add each capability, then the page. `AppSystem` is filled from the session. `_start` and `_shutdown` call `start` and `close`. `wire` goes, and `_serve` loses its call.
6. Tests: `tests/test_session.py` as the spec lists; the factories; `test_system.py` and the e2e conftest adapted.
7. Specs, project map, docs, statuses.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`, then the live tier for both bodies (`WICA_E2E_MIC_DEVICE="BlackHole 2ch" REACHY_MINI_E2E_SIM_VIEWER=1 uv run pytest tests-e2e -rs`, one suite at a time). Mark this plan `Done` (here and in [_index.md](_index.md)), and the three specs `Implemented`, once all pass.
