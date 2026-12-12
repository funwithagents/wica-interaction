# WICA Interaction as a library: the session

**Status:** Done

Implements `specs/session.md`, and the edits it makes to `specs/app.md` and `specs/capability.md`: a public, Gradio-free `Session` that holds the assembly; `Capability` as an ordinary class that every capability is an instance of, each built from code by its class's constructor (the config path, `parse` and `from_definition`, ending there), its parts as attributes; and `include_in_prompt` on an entry. The app's `build_system` runs on the session. Porting Pictionagent onto the library is a follow-up in its own repository. Shared Gradio pieces are deferred (the spec's open question 1).

## Scope

- `src/wica_interaction/session.py`: new. `Session` and `Added`: enter, init_agent, add (wired at once, undone on failure), start, close, find.
- `src/wica_interaction/capability.py`: `Capability` as a class (no longer a frozen dataclass, no `state`), with `type_name`, `parse` and `from_definition`, checked in `__init_subclass__`; `CapabilityType` gone; `load_types` returns classes; `InputEntry.include_in_prompt`.
- `src/wica_interaction/capabilities/`: new subpackage. `hearing.py` (`HearingCapability`), `hand_signs.py` (`HandSignsCapability`) and `page.py` (`PageCapability`), moved from the package root; `speech.py` (`SpeechCapability`, with "How you speak" moved from `embodiment.py`).
- `src/wica_interaction/reachy/robot_control.py`, `reachy/people.py`: `RobotControlCapability`, `TrackingCapability`, `PeopleCapability`; `reachy/embodiment.py` and `computer/embodiment.py` build them.
- `src/wica_interaction/config.py`, `pyproject.toml`: definitions name capability classes; the entry points name `HearingCapability` and `HandSignsCapability`. `AppConfig` becomes `WicaInteractionConfig`, loaded like every config of the family (`from_dict`, `from_json`, `from_json_file`); `load_config` goes, so a host holds this config under a `wica_interaction` section of its own file and loads it with `from_dict`.
- `src/wica_interaction/system.py`: `build_system` on a `Session`. `wire` and `_register_entries` removed; `_start` and `_shutdown` delegate to it. `AppSystem.session`.
- `tests/test_session.py`: new, the session driven from code.
- `tests/test_hearing.py`, `tests/test_hand_signs.py`, `tests/test_page.py`: the constructors; `tests/test_capability.py`, `tests/test_config.py`: scripted capability classes, the config path required of a class with `type_name`.
- `tests/test_system.py`, `tests-e2e/conftest.py`: no `wire`; the wiring-failure test becomes a dropped capability; the shutdown timeout is patched on the session module.
- `specs/session.md`, `specs/app.md`, `specs/capability.md`, `specs/_index.md`: the design and the statuses.
- `AGENTS.md`: `session.py` and the `capabilities/` modules in the project map.
- `docs/`: a guide to the library, linked from the index.

## Steps

1. `InputEntry.include_in_prompt`, passed to `world.register`.
2. `session.py`: the loop thread at construction; `enter`; `init_agent` with the degrade lines `build_system` writes today; `add` in the spec's order, undoing the entries, Commands and guards on a `ValueError`, a second output left unused without changing the capability; `start` and `close` with the 5 s bound per step (`_SHUTDOWN_TIMEOUT_S` moves here); `find`, `output`, `entry_labels`, `capabilities`.
3. `Capability` as a class, and the capability classes: `HearingCapability`, `HandSignsCapability`, `PageCapability`, `SpeechCapability` in `capabilities/`, the robot's three beside their parts. The config path's `from_definition` calls the constructor with the body's mic, mic error and camera, and the context's seams.
4. The bodies build their capabilities as these classes.
5. The config: `WicaInteractionConfig` with the three loaders, `from_dict` holding what `load_config` did; the entry point, the tests and the end-to-end conftest call `from_json_file`.
6. `build_system` on the session: create it with the collector, preload the hand models, enter, install tracing, build the capabilities (the body's from `capabilities()`, then the definitions, as today minus the `requires` and output checks, which `add` makes), read the persona, `init_agent`, add each capability, then the page. `AppSystem` is filled from the session. `_start` and `_shutdown` call `start` and `close`. `wire` goes, and `_serve` loses its call.
7. Tests: `tests/test_session.py` as the spec lists; the factories; `test_system.py` and the e2e conftest adapted.
8. Specs, project map, docs, statuses.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`, then the live tier for both bodies (`WICA_E2E_MIC_DEVICE="BlackHole 2ch" REACHY_MINI_E2E_SIM_VIEWER=1 uv run pytest tests-e2e -rs`, one suite at a time). Mark this plan `Done` (here and in [_index.md](_index.md)), and the three specs `Implemented`, once all pass.
