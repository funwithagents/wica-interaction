# The NAOqi embodiment: a Nao and a Pepper

**Status:** Done

Implements [specs/naoqi-embodiment.md](../specs/naoqi-embodiment.md), with the packaging it needs ([specs/project.md](../specs/project.md), "Two simulators, one at a time"), its end-to-end scenarios ([specs/e2e.md](../specs/e2e.md), "The NAOqi embodiment") and its CI job ([specs/ci.md](../specs/ci.md), "The Nao's job"): a third body over `naoqi-bridge`, a `naoqi` definition in the one config file, driving a Nao or a Pepper as the robot reports itself. Built on the library's devices and capabilities ([specs/device.md](../specs/device.md), [specs/capability.md](../specs/capability.md)): the body was first written against the earlier `Embodiment` protocol, with a command and a config section of its own, and is reshaped here. Left out: a conversation class in the end-to-end tier, the wheels, the tablet and the hand-to-hand gestures of a Pepper (the bridge has no verb for them), a wake-up of the app's own, a run on a physical robot.

## Scope

- `pyproject.toml`, `uv.lock` — the `naoqi` and `naoqi-sim` extras, the `naoqi-bridge` git source on its `main` (with the `qi` index and the naoqi-sim and naoqi-viewer pins it brings), the `websockets` override, the simulators declared as conflicting (`sim-reachy` / `sim-naoqi` groups), the `naoqi` entry point in `wica_interaction.embodiments`
- `src/wica_interaction/embodiments/naoqi/config.py` — `NaoqiConfig`, `from_definition`: the bridge's config untouched under `bridge`, the body's `voice` and `microphone` blocks, the rules that refuse what is activated and the bridge's config does not run
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — `NaoqiEmbodiment(Embodiment)`: `connect` / `disconnect` over one `NaoqiBridge`, the two devices (`RobotMicrophoneDevice` with the `SpeechGate`, `RobotCameraDevice`), `RobotSpeechCapability` (`say` in sentences), `display_name` from the robot
- `src/wica_interaction/embodiments/naoqi/robot_control.py` — the action Commands over the robot's catalog, `sit_down` only on a robot with a Sit posture; `RobotControlCapability` and `TrackingCapability`, with their sections
- `src/wica_interaction/embodiments/naoqi/people.py`, `touch.py` — `PeopleCapability` and `TouchCapability` over their inputs
- `src/wica_interaction/embodiments/naoqi/view.py` — the page view, the robot line
- `prompts/naoqi.md`, `config.naoqi.example.json` — a persona for either robot holding only what no capability owns; the template in the file's four-key shape
- `tests/embodiments/naoqi/` — the fast tests, on the bridge's `fake` backend, a fake that says it is a Pepper included
- `tests-e2e/` — `test_naoqi.py`, `configs/naoqi.json`, the fixtures in `conftest.py`, `SimStage` and `SimVoice` in `person.py`, the scenarios in `scenarios.py`
- `.github/workflows/ci.yml` — the `e2e-naoqi` job, once per NAOqi version (2.1, 2.5, 2.8)
- `tests/test_docs.py` — the naoqi template and the body's own fields join the checks
- `AGENTS.md`, `README.md`, `docs/` (the guide `guides/embodiments/naoqi-robot.md`, the body guides moved under `guides/embodiments/`; the install, configuration and agent references; the index), `specs/` (the body's spec; `_index.md`, `_overview.md`, `embodiment.md`, `configuration.md`, `capability.md`, `device.md`, `app.md`, `project.md`, `e2e.md`, `ci.md`)

## Steps

1. Declare the dependency: the extras, the source, the override, the conflicts and the entry point, until `uv lock` resolves; `uv sync --dev` for the default environment.
2. The body's config: `from_definition` and its rules, with its tests.
3. The body: `connect`, the two devices, the voice as a capability, each with its tests on the fake.
4. `RobotControl` behind its two capabilities; `PeopleInput` and `TouchInput` behind theirs; the sections that left the persona.
5. The page view, the persona, the template.
6. The project map, the specs, the docs, and the two documentation checks extended.
7. The end-to-end fixtures on the new config shape; the scenarios run from the environment that holds naoqi-sim, on a NAOqi 2.1, a 2.5 and a 2.8 sim.
8. The CI job, started by hand on the branch.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest` in the default environment. Then, from the environment that holds naoqi-sim, `NAOQI_E2E_TARGET=sim NAOQI_E2E_SIM_VERSION=2.1 uv run --no-group sim-reachy --group sim-naoqi pytest tests-e2e/test_naoqi.py -rs`, and the same with `2.5` and `2.8`. Mark this plan `Done` (here and in [_index.md](_index.md)) once all pass.
