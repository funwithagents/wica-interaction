# One app, one config

**Status:** Done

Implements [specs/configuration.md](../specs/configuration.md) ("One file, one body", "Rules across sections", "Loading"), [specs/app.md](../specs/app.md) ("Wiring and lifecycle", step 0 and step 6) and [specs/project.md](../specs/project.md) ("Entry point", the body extras). One command, `wica-interaction`, replaces the command per embodiment: the config says which body runs, one loader reads it, and speech recognition becomes optional. Left out on purpose: built-in default configs, command-line overrides and a command that prints a config (considered on 2026-12-11 and dropped: the app takes a config file and relies on no default); a third body (the NAOqi robots are adapted to this in their own change, as one more `Body` entry); the page's Setup tab.

## Scope

- `src/wica_interaction/config.py` — the `Body` declarations (`COMPUTER`, `ROBOTS`), `SECTIONS`, `body_of`, `config_problems`, `load_config` (the one loader), `import_body` (a missing body extra as a `ValueError` naming it); `load_app_config` loses its `sections` argument; `AppConfig.asr_engine` may be `None`
- `src/wica_interaction/computer/config.py`, `src/wica_interaction/reachy/config.py` — `load_config` and `SECTIONS` removed, `from_data(data, app, *, path)` in their place; a `body` class attribute on each config class
- `src/wica_interaction/app.py` — new: `embodiment_for`, `load`, `main`
- `src/wica_interaction/computer/app.py`, `src/wica_interaction/reachy/app.py` — removed
- `src/wica_interaction/system.py` — no recognizer without an `asr` section, and no banner line for it
- `src/wica_interaction/computer/audio_processing.py` — a config built in code with processing on and no recognizer is a `RuntimeError`
- `pyproject.toml` — one script, `wica-interaction`
- `tests/test_config.py`, `tests/computer/test_config.py`, `tests/reachy/test_config.py`, `tests/computer/test_audio_processing.py`, `tests/test_system.py`, `tests/test_app.py` (new), `tests-e2e/conftest.py`
- `specs/`, `AGENTS.md`, `README.md`, `docs/` — the one command, the file choosing the body, the optional `asr`

## Steps

1. `config.py`: declare the bodies; compute the accepted sections from them; `body_of` and `config_problems`; `load_config` in the spec's order, importing the body's `config_module` only then.
2. The two body packages: `from_data` over the already-parsed object and the shared `AppConfig`; the `reachy` section required to be an object (it is the selector, so never absent).
3. `app.py`: the one entry point, importing the embodiment module of `config.body`; remove the two old entry points and their scripts.
4. Optional `asr`: `AppConfig.asr_engine` `None`, the lifecycle's speech-in step skipped without it.
5. Tests: the body tests go through `load_config` and assert the body they got; new tests for the body selection, each rule across sections, a `null` section, a missing body extra, the lifecycle without a recognizer, and the entry point's `load` and degraded start.
6. Specs, the project map, the README and the docs.

## What existing users change

- The command: `wica-interaction --config <file>` instead of `wica-interaction-computer` / `wica-interaction-reachy`.
- Config files: nothing, with one exception. A robot's file must hold its `reachy` section (an empty one is the bridge's defaults); a file without it is now the computer's.
- A host importing this package: `computer.config.load_config`, `reachy.config.load_config` and both `SECTIONS` are gone (`wica_interaction.config.load_config`, `SECTIONS`); `load_app_config` no longer takes `sections`. The config classes, `AppConfig`, `engine_block` and `read_config_file` are unchanged.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: all pass. The end-to-end tier was not run for this change (it needs the keys and the audio cable); its fixtures load through the new loader and are type-checked.
