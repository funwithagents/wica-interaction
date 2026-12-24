# The setup, after its review: checked before the classes load, in the contract, app-setup dev-only

**Status:** Done

Implements what `specs/setup.md` now says after a review of the first build ([202612201553_setup-and-launch-check.md](202612201553_setup-and-launch-check.md)), with what it changes in `specs/configuration.md` (the loaders' `blocked`), `specs/app.md` (the order at launch), `specs/activation.md` (the Machine block when the file has problems) and `specs/project.md` (app-setup a dev dependency). It leaves out the schemas derived from one field declaration per type (the analysis's step 6), the page, and a runner for another environment.

## Scope

- `pyproject.toml`, `uv.lock`: app-setup moves from the dependencies to the `dev` group.
- `src/wica_interaction/setup.py`: a local `CONTRACT_VERSION`; `item` refusing what the contract refuses; `extra_item` trying the imports; `notes` beside the items; `Embedded` and `compose` (the own part plus embedded contracts) in place of `Forward`; `parts`, `check_machine` and `prepare_machine` over the resolved document, before any class is loaded; the `--prepare` hint naming the file.
- The eight setup modules: `compose` for the four that wrap a library; `check_config` calling the type's own parser for `computer`, `hand_signs`, `self_setup`, `realtime`; no optional extra item for `computer`.
- `src/wica_interaction/config.py`: `blocked` on `from_dict`, `from_json_file` and `config_report`: a blocked part taken out of the document before it is read (its class never looked up), unavailable with its reason; a blocked starting body stood in for by a computer with no device.
- `src/wica_interaction/session.py`: a line for every blocked part.
- `src/wica_interaction/app/main.py`, `app/system.py`: the machine checked on the resolved file, then the file loaded with `blocked`, then the build.
- `src/wica_interaction/app/check.py`: the Machine block always, the report read with `blocked`.
- Tests: `tests/test_setup.py`, `tests/test_config.py`, `tests/app/test_check.py`, `tests/app/test_system.py`.
- Specs, docs, indexes.

## Steps

1. app-setup to the `dev` group; `uv lock`; `CONTRACT_VERSION = 1` in `setup.py`, a test asserting it is app-setup's.
2. `setup.py`: the helpers to the contract (`item`'s two refusals, `extra_item` with `importlib.import_module`); `ComponentCheck.notes`, part of its warnings; `Embedded(at, contract, requires, imports, drop, description)` and `compose(title, own, embedded)` returning an object with the seven functions (the schema placed at `at`, problems re-rooted, the gate's item first and the contract never loaded while it is missing, `prepare` routed by id, `drop` honoured); `parts(document, *, base_dir, registry)`, `check_machine(document, *, base_dir, registry=None, source=None)` and `prepare_machine(...)`.
3. The setups: `reachy`, `naoqi` (its `voice` and `microphone` as the own part, the bridge embedded at `bridge`), `hearing`, `speech` through `compose`; `check_config` through `computer.config.from_definition`, `HandSignsConfig.from_dict`, `SelfSetupCapability.parse`, `parse_settings`, each refusal a problem at `""`; `computer` no longer lists the audio-processing extra (its absence degrades at run time with a banner line).
4. The loader: `_without_blocked(data, blocked, registry)` before `_examine`; the config's `unavailable` and `unavailable_bodies`, and the report's listing, carry the blocked parts.
5. The session: a `missing` line and an `unavailable` entry for every blocked part, logged under its component.
6. `run_app`: `machine_check_file(path, activated)` (read, resolve, check; a file that cannot be read checks nothing) after the first logging setup; `load(path, …, blocked=…)` when something is blocked; `build_system(..., blocked=…)`.
7. `check`: the machine on the resolved document first, the report with `blocked`, the Machine block always.
8. Tests: every item of every setup on every template against the contract's rules; a part whose class cannot be imported blocked by its setup and the rest loaded (the starting body, a capability, the agent); the schemas' defaults equal to the parsers'; `check` listing the Machine block for a file whose body's extra is missing.
9. Specs, the reference and the troubleshooting page; AGENTS.md.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: clean.
- By hand: `wica-interaction check` and the app with an extra made unimportable (a module blocked on `sys.path`): that part blocked, the rest up.
- Mark this plan `Done` here and in [_index.md](_index.md); the specs back to `Implemented`.
