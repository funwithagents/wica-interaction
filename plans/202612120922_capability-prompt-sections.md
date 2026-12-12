# The capabilities' instructions as WICA prompt sections

**Status:** Done

Implements [specs/app.md](../specs/app.md) ("Wiring and lifecycle", build steps 4 to 6) and [specs/capability.md](../specs/capability.md) ("Lifecycle", steps 5 and 6) as revised: each capability's instructions become a WICA prompt section of its own, added once its entries are registered, instead of a persona string the app composes before `Wica.init`. Uses the framework's prompt sections; its `unregister_command` is not used yet (nothing is removed while running in this step).

## Scope

- `pyproject.toml`, `uv.lock` — `wica` from the framework branch that adds prompt sections and Command removal, until it reaches `main`; then back to `rev = "main"`.
- `src/wica_interaction/system.py` — `_build_capabilities` returns each capability with its section name (`<body>.<capability>` for the body's, the definition's name, `page`); `build_system` initialises WICA with the config as written and adds each kept capability's section; `compose_persona` and `_seeded_wica_config` are removed.
- `tests/fakes.py` — `ScriptedInput(instructions=…)`.
- `tests/test_system.py` — the section names in order; a capability the World refuses adds no section; the template's prompt read from `prompt_sections`.
- `specs/app.md`, `specs/capability.md`, `AGENTS.md` — the build steps, the lifecycle and the map row.

## Steps

1. Pin `wica` to the framework branch; `uv lock --upgrade-package wica`, `uv sync --dev`.
2. `_build_capabilities`: pairs `(section, capability)` through the `requires` check and the second-output rule; the page last as `("page", …)`.
3. `build_system`: `Wica.init(config.wica, loop=loop)` (an unreadable persona file is a `ConfigError` there, the same `Agent: …` line); after a capability's entries are registered, `wica.add_prompt_section(section, instructions)` when they are not blank.
4. Specs and map as above.
5. Once the framework branch is merged: `rev = "main"`, `uv lock --upgrade-package wica`.

## Verification

`uv run ruff format .`, `uv run ruff check .`, `uv run pyright`, `uv run pytest` (564 passed). Live tier on macOS arm64: `tests-e2e/test_computer.py` and `tests-e2e/test_reachy.py`.
