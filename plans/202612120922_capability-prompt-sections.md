# The capabilities' instructions as WICA prompt sections, the persona set by the app

**Status:** Done

Implements [specs/app.md](../specs/app.md) ("Wiring and lifecycle", build steps 4 to 6) and [specs/capability.md](../specs/capability.md) ("Lifecycle", steps 5 and 6) as revised: each capability's instructions become a WICA prompt section of its own, added once its entries are registered, instead of a persona string the app composes before `Wica.init`. Uses the framework's prompt sections; its `unregister_command` is not used yet (nothing is removed while running in this step). With the framework's persona API, the persona leaves WICA's block for the app's own `persona_file` ([specs/configuration.md](../specs/configuration.md)), read by the app and set with `set_persona_prompt`.

## Scope

- `pyproject.toml`, `uv.lock` — `wica` at a commit of its `main` that has prompt sections, Command removal and the persona API (from its branch while they were in review).
- `src/wica_interaction/config.py` — the top-level `persona_file` (a non-empty string, located against the file's directory, `AppConfig.persona_file`); a persona in `wica`'s block refused with where it went.
- the two templates and `tests-e2e/configs/*.json` — `persona_file` at the top; `tests-e2e/conftest.py` makes it absolute.
- `src/wica_interaction/system.py` — `_build_capabilities` returns each capability with its section name (`<body>.<capability>` for the body's, the definition's name, `page`); `build_system` initialises WICA with the config as written and adds each kept capability's section; `compose_persona` and `_seeded_wica_config` are removed.
- `tests/fakes.py` — `ScriptedInput(instructions=…)`.
- `tests/test_system.py` — the section names in order; a capability the World refuses adds no section; the template's prompt read from `prompt_sections`.
- `specs/app.md`, `specs/capability.md`, `AGENTS.md` — the build steps, the lifecycle and the map row.

## Steps

1. Pin `wica` to the framework branch; `uv lock --upgrade-package wica`, `uv sync --dev`.
2. `_build_capabilities`: pairs `(section, capability)` through the `requires` check and the second-output rule; the page last as `("page", …)`.
3. `build_system`: the persona file read (`ConfigError` when unreadable, the same `Agent: …` line), `Wica.init(config.wica, loop=loop)`, `set_persona_prompt`; after a capability's entries are registered, `wica.add_prompt_section(section, instructions)` when they are not blank.
4. Specs and map as above.
5. Once the framework branch is merged: `rev = "main"`, `uv lock --upgrade-package wica` (done: both framework changes are on its `main`).

## Verification

`uv run ruff format .`, `uv run ruff check .`, `uv run pyright`, `uv run pytest`. Live tier on macOS arm64: `tests-e2e/test_computer.py` and `tests-e2e/test_reachy.py`.
