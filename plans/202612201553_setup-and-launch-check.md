# Setup per type, and the check at launch

**Status:** Done

Implements `specs/setup.md`, with what it adds to `specs/project.md` (the entry-point group), `specs/configuration.md` (`document`), `specs/session.md` (`blocked`), `specs/app.md` (the check at launch) and `specs/activation.md` (the Machine block, `--prepare`). Each type's setup, found by name, in app-setup's contract; every part checked before anything is built; a part this machine cannot run not started. It leaves out the page's view of the items, a setup run in another environment, and the editor schema.

Built on `component-logs` (#73).

## Scope

- `pyproject.toml`, `uv.lock`: app-setup a dev dependency (its `check_contract` and `parse_description` in the tests), a git source on `main` like the other first-party libraries; asr-engine raised to `66adb21`, the first commit with its setup module. (Its first build made app-setup a run-time dependency and forwarded with `Forward`; [202612201811_setup-review-fixes.md](202612201811_setup-review-fixes.md) replaced both.)
- `src/wica_interaction/setup.py` (new, core): `TypeSetup` and its defaults, the helpers (`extra_item`, `forward`, `probed`, `prefixed`), `ComponentCheck`, `MachineCheck`, `check_machine`.
- `src/wica_interaction/registry.py`: the `wica_interaction.setup` group, `Registry.setup(name)`.
- Eight setup modules (new): `embodiments/{computer,reachy,naoqi}/setup.py`, `capabilities/{hearing,speech,hand_signs,self_setup}/setup.py`, `agents/realtime/setup.py`.
- The eight packages' `__init__.py`: names given on first access (PEP 562).
- `pyproject.toml`: the entry points.
- `src/wica_interaction/config.py`: `WicaInteractionConfig.document`, the resolved file.
- `src/wica_interaction/session.py`: `from_config(..., blocked=)`.
- `src/wica_interaction/app/system.py`: `check_machine` between load and build; `build_system(..., blocked=)`; the logs.
- `src/wica_interaction/app/check.py`: the Machine block, a blocker as a problem, `--prepare`.
- `tests/test_setup.py` (new), `tests/app/test_check.py`, `tests/app/test_system.py`.
- `AGENTS.md`: the nine new modules. `docs/reference/configuration.md` ("Checking a file"), `docs/guides/troubleshooting.md` (the banner's new lines).
- Specs and indexes: statuses.

## Steps

1. **The lock.** `uv lock --upgrade-package asr-engine`, `uv sync --dev`; the fast tier still passes.
2. **Lazy packages.** Each of the eight `__init__.py` keeps its `__all__` and gives each name through a module `__getattr__` that imports the submodule on first access; `TYPE_CHECKING` imports keep pyright's view. A test imports each package in a subprocess and checks its libraries are absent from `sys.modules`.
3. **`setup.py` (core).**
   - `TypeSetup(module | None)`: the seven functions, each the module's when it has it, else the default of the spec's table.
   - Helpers: `extra_item(extra, modules, *, required=True)` (found with `find_spec`, the requirement `wica-interaction[<extra>]`); `item(...)`; `probed(run)`; `prefixed(problems, at)`; `forward(library, at=None)`, a callable set calling a library's setup with the sub-block at *at* (a key, or the whole block), its problems prefixed.
   - `check_machine(config, *, registry=None)`: for each body in `config.document["embodiments"]` (the computer when none), each capability definition held or activated (not those `config.unavailable` lists), and the agent, the type's `TypeSetup` on its block, `base_dir` the config's; a raise is the part's blocker. The agent: the external agent's type, else `wica.setup` on `document["wica"]` (absent: nothing); the persona files, each a `missing` required item when the file is not readable.
   - `ComponentCheck.blocker`: the first `check_config` problem, else the first required item `missing` (`<title>: <detail>`, the `--prepare` hint when it is preparable). `warnings`: the items not required and not ready, and the `unknown` ones.
4. **The registry.** `SETUP_GROUP = "wica_interaction.setup"`, read by `installed()`; `setup(name)` loads the entry's module (a name two packages declare refused, as for classes), caches it, and returns `TypeSetup`; no entry: for a class added from code, its package's `setup` module if `find_spec` finds one, else `TypeSetup(None)`.
5. **The setups**, each importing nothing heavy at module level:
   - `computer`: its four blocks' schema; `check_setup`: the audio-processing item, not required, when a feature is on; `probe`: one camera frame through `cv2` (imported in the function) when `camera` is configured.
   - `reachy`, `naoqi`: the extra item; while ready, the bridge's setup forwarded (`naoqi` at `bridge`).
   - `hearing`, `speech`: forwarded to asr-engine's and tts-engine's setups, the whole block; `speech` first checks `tts_engine` is installed.
   - `hand_signs`: as the configs analysis describes it (§3.7) over vision-modules' current names: the extra, the two models (`MODELS`, a tuple the tests replace) with their cache lookups and downloads, the probe loading both; its schema's defaults read from `HandSignsConfig`.
   - `self_setup`: its schema (`locked`), nothing else.
   - `realtime`: the extra; the named variables; `probe`: the server's address.
6. **The config.** `_examine` keeps the resolved document on the config (`document`).
7. **The session.** `from_config(..., blocked=None)`: a blocked definition is skipped by `_build_body` with `unavailable[name]` and its line; the blocked starting body is not entered (its line, no body); another blocked body goes to `unavailable_bodies`; a blocked agent is not built (`Agent: …`).
8. **`run_app` and `build_system`.** After the load and the logging, `check_machine(config)`: each blocker at ERROR and each warning at WARNING, inside `in_component(part)`; the summary line with its time; `build_system(config, embodiment, blocked=check.blocked)` passes it on.
9. **The check command.** The Machine block after the capabilities (or the bodies' blocks); each blocker added to the problems as `machine.<part>`; `--prepare` before the report: for each part's preparable items, `prepare` with a progress printer; a raise printed and the exit code 1.
10. **Tests**: every bullet of `specs/setup.md`, "Testing".
11. **Docs and the map.** AGENTS.md rows; the reference's "Checking a file" (the Machine block, `--prepare`); the troubleshooting page (a part not started at launch, and what to do).

## After review (21 December)

From the review of the stacked pull requests (`analysis/202612202007_stacked-prs-review.md`, section 7), after #74 was rebased on the split #73:

1. **A test that depended on the machine** (7.1): the two tests built from the computer template set the agent's key themselves; the fast tier passes with `WICA_HF_TOKEN` unset.
2. **"Never the class"** (7.3): `HandSignsConfig` and `SelfSetupConfig` move to `config.py` modules of their own, read by the setups; a part's `check_config` is skipped when its extra is missing.
3. **A setup that cannot load** (7.4.1) blocks its part, inside the per-part guard; `prepare_machine` skips it with its line.
4. **One namespace for parts** (7.4.2): the loader refuses a capability definition named like a body, and `agent` as a body's or a definition's name.
5. **The reason of what needs a blocked starting body** (7.4.3): the body's, not a missing slot.
6. **The own types** (7.3) listed from the package's entry points in the conformance tests.
7. The stale lines (7.2, 7.5): the type-checker claim, the computer's audio-processing item.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: clean.
- `uv run wica-interaction check --config examples/configs/naoqi.json` lists the Machine block; with Docker stopped, a sim config is refused for its body only.
- By hand on macOS: the computer template with the agent's key variable unset: the agent blocked at once, before the body enters, the rest up; a NAOqi sim config with Docker stopped: the body not entered, the logs saying why at the first second.
- Mark this plan `Done` here and in [_index.md](_index.md); the specs to `Implemented`, here and in `specs/_index.md`.
