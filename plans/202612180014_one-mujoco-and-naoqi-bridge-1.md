# One MuJoCo for both simulators, and naoqi-bridge 1.0

**Status:** Done

Implements `specs/project.md` ("One MuJoCo for both simulators", "Two bridges, one `websockets`", "The `dev` group") and the `state` block of naoqi-bridge 1.0 in `specs/naoqi-embodiment.md`. `reachy-mini-bridge`'s `sim` extra now accepts the MuJoCo naoqi-sim needs, so the two simulators share one environment. naoqi-bridge moves to 1.0, where basic awareness is set by its `state` block. Left out: the hosted realtime config the user keeps locally.

## Scope

- `pyproject.toml` — both simulators in the `dev` group and in `all`; no `sim-reachy`/`sim-naoqi` groups, no `conflicts`, no extra default group; the `websockets>=17.2` override; the `realtime` extra uncapped
- `uv.lock` — reachy-mini-bridge (MuJoCo 3.15+), naoqi-bridge 1.0.0, MuJoCo 3.17.0 alone, websockets 17.4, langgraph-sdk 0.4.17 (its websockets cap lifted)
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — the tracking settings read from `bridge.config.state.awareness`
- `examples/configs/naoqi.json`, `examples/configs/naoqi-realtime.json`, `docs/reference/configuration.md`, `specs/naoqi-embodiment.md` — `awareness` moved into the bridge's `state` block
- `examples/configs/naoqi.json`, `examples/configs/naoqi-realtime.json`, `tests-e2e/conftest.py`, `tests-e2e/test_naoqi.py` — `state.restore_at_stop: false`: naoqi-bridge 1.0 puts back the state it found at `stop()`, which can outlast the session's 5 s teardown bound; cancelled, it leaves the audio service registered and the next start fails
- `tests/test_docs.py`, `tests/embodiments/naoqi/test_config.py`, `tests/embodiments/naoqi/test_robot_control.py` — the same move; tracking with no `state.awareness`
- `.github/workflows/ci.yml`, `specs/ci.md`, `specs/e2e.md` — the Nao's job on the default sync
- `AGENTS.md`, `docs/guides/embodiments/naoqi-robot.md`, `docs/reference/install.md` — one environment

## Steps

1. Merge the sim groups into `dev`, drop the conflicts, and set the `websockets>=17.2` override.
2. `uv lock --upgrade-package reachy-mini-bridge --upgrade-package naoqi-bridge --upgrade-package mujoco --upgrade-package langgraph-sdk`, then `uv sync --dev`.
3. Read awareness from `state`, and move the block in configs, docs, specs and tests.
4. Turn `state.restore_at_stop` off in the templates and the e2e tier's bridge configs.

## Verification

`ruff check`, `ruff format`, `pyright` and `pytest` in the default environment; there, `import mujoco, naoqi_sim, naoqi_viewer, reachy_mini` on one MuJoCo, 3.17.0. The live tier: `tests-e2e/test_naoqi.py` on naoqi-sim and `tests-e2e/test_reachy.py` on the Reachy simulator, from that same environment.
