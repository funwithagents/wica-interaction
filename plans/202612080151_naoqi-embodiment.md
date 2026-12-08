# The NAOqi embodiment: a Nao

**Status:** Done

Implements [specs/naoqi-embodiment.md](../specs/naoqi-embodiment.md), with the packaging it needs ([specs/project.md](../specs/project.md), "Two simulators, one at a time") and its end-to-end scenarios ([specs/e2e.md](../specs/e2e.md), "The NAOqi embodiment"): a third body over `naoqi-bridge`, run as `wica-interaction-naoqi`. Left out: a conversation class in the end-to-end tier, a run on a physical robot.

## Scope

- `pyproject.toml`, `uv.lock` — the `naoqi` and `naoqi-sim` extras, the `naoqi-bridge` git source with the `qi` index and the bridge's naoqi-sim and naoqi-viewer pins, the `websockets` override, the simulators declared as conflicting (`sim-reachy` / `sim-naoqi` groups), the `wica-interaction-naoqi` script
- `src/wica_interaction/naoqi/config.py` — `NaoqiConfig`, `load_config`, the streams switched on
- `src/wica_interaction/naoqi/embodiment.py` — `NaoqiEmbodiment`, `say` in sentences, `SpeechGate`, `RobotMicSource`, `RobotCameraFeed`
- `src/wica_interaction/naoqi/robot_control.py` — the action Commands over the robot's catalog
- `src/wica_interaction/naoqi/people.py`, `touch.py` — the two inputs and their persona sections
- `src/wica_interaction/naoqi/view.py`, `app.py` — the page view, the entry point
- `prompts/naoqi.md`, `config.naoqi.example.json` — the persona and the template
- `tests/naoqi/` — the fast tests, on the bridge's `fake` backend
- `tests-e2e/` — `test_naoqi.py`, `configs/naoqi.json`, the Nao's fixtures in `conftest.py`, `SimStage` and `SimVoice` in `person.py`, the Nao's scenarios in `scenarios.py`
- `.github/workflows/ci.yml` — the `e2e-naoqi` job, once per NAOqi version ([specs/ci.md](../specs/ci.md))
- `tests/test_docs.py` — the naoqi template and the `naoqi` section's fields join the checks
- `AGENTS.md`, `README.md`, `docs/` (a guide, `guides/nao.md`; the install, configuration and agent references; the index), `specs/` (the new spec; `_index.md`, `_overview.md`, `embodiment.md`, `configuration.md`, `project.md`, `e2e.md`)

## Steps

1. Declare the dependency: the extras, the sources, the override and the conflicts, until `uv lock` resolves; `uv sync --dev` for the default environment.
2. The config loader, then the embodiment's voice, microphone and camera, each with its tests on the fake.
3. `RobotControl` over the catalog, with the motor precondition and tracking.
4. `PeopleInput` and `TouchInput`, and the page view.
5. The entry point, the persona, the template.
6. The project map, the specs, the docs, and the two documentation checks extended.
7. The end-to-end fixtures and scenarios; a second environment holding naoqi-sim; the scenarios run on a NAOqi 2.1 sim and a 2.8 sim.
8. The CI job: `e2e-naoqi`, one entry per NAOqi version, the sim's images built on the runner and cached; started by hand on the branch.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest` in the default environment. Then, from the environment that holds naoqi-sim, `NAOQI_E2E_TARGET=sim NAOQI_E2E_SIM_VERSION=2.1 uv run --no-group sim-reachy --group sim-naoqi pytest tests-e2e/test_naoqi.py -rs`, and the same with `2.8`. Mark this plan `Done` (here and in [_index.md](_index.md)) once all pass.
