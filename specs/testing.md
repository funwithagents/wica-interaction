---
code:
  - tests/conftest.py
  - tests/fakes.py
  - tests-e2e/conftest.py
  - tests-e2e/support.py
tests:
---

# Testing

**Status:** Implemented

## Purpose

WICA Interaction's testing strategy — the two-tier structure and what a good test looks like. It's a **cross-cutting practice**, not a runtime concept: nothing here ships in the library. It exists as a spec so the decisions have one honest home that stays in sync with the setup, rather than living half in [project.md](project.md) (the tooling choices) and half in [AGENTS.md](../AGENTS.md) (the operational how-to). The concrete shell commands to run each tier live in [AGENTS.md](../AGENTS.md) "Testing".

## Two tiers, physically separated

Tests split into two directories, and the split is structural — a directory boundary, not a marker or an opt-out flag:

| Tier | Directory | Network | Deterministic | Runs by default |
|---|---|---|---|---|
| Unit / integration | `tests/` | never | yes | **yes** |
| Live / e2e | `tests-e2e/` | real service | no | **no** |

- **`tests/` is the normal dev loop.** Fast, deterministic, no real network, no credentials, no audio device, no camera, no robot. `pyproject.toml`'s `testpaths = ["tests"]` points the default `uv run pytest` here, so this is what runs on every change and what any contributor or CI can run with zero credentials.
- **`tests-e2e/` is opt-in.** It calls a real external service — network, credentials, non-deterministic output — so it is deliberately *not* collected by the default run. Because `testpaths` already excludes it, no pytest marker or `--run-e2e` flag is needed: the physical separation is the whole mechanism. Run it explicitly (`uv run pytest tests-e2e`).

## The fast tier runs in parallel

`uv run pytest` spreads `tests/` over up to eight worker processes (pytest-xdist, in the `dev` group; the options are `addopts` in `pyproject.toml`). The tier mostly waits, on real clocks and event loops, so the workers overlap those waits: on an Apple silicon Mac with 15 cores, 2 min 25 s serially and 27 s on eight workers.

- **`-n logical`, eight at most.** `auto` counts physical cores when psutil is importable, which halves the workers of a hyperthreaded runner for a tier that waits more than it computes. Each worker is an interpreter with the package imported, hence the ceiling.
- **`--dist worksteal`.** An idle worker takes tests still queued on a busy one, so slow tests that sit side by side in a file do not run one after another on the same worker.
- **A test depends on no other**, nor on their order: two tests of one file can run in two processes at once. What it writes goes under `tmp_path`, and a server it starts takes a free port.
- **`uv run pytest -n 0` runs it serially**: to use a debugger, or to tell a test that fails under load from one that is broken.
- **`tests-e2e/` stays serial.** Its tests share one audio cable and one simulator, so its `conftest.py` forces the worker count to zero whatever the command line says.

## Layout mirrors the package

The `tests/` tier mirrors `src/wica_interaction/`: `test_<module>.py` for each core module (`test_config.py`, `test_device.py`, `test_embodiment.py`), plus the guards (`test_project_map.py`, `test_docs.py`, `test_layout.py`) and `fakes.py` (below); `tests/app/`, `tests/capabilities/<name>/`, `tests/agents/<name>/` and `tests/embodiments/<name>/` mirror the subpackages, and `tests/examples/` runs the examples. The subfolders are packages (`__init__.py`) so same-named files in two folders do not collide under pytest's default import mode. `tests-e2e/` is organized around live scenarios rather than modules.

**Fakes are shared, not duplicated.** `tests/fakes.py` holds the doubles more than one test module needs: `FakeASREngine` (the slice of `ASREngine` the bridge and the lifecycle touch) with `asr_factory(engine)`, the `engine_factory` that hands it to `HearingCapability` and records the `audio_source` it was built over, `fake_hearing`, `fake_hand_signs` and `fake_speech` (the app's capability types with only their recognizer, their hand models or their TTS engine faked, what `app_config` activates), `FakeEmbodiment` (an [Embodiment](embodiment.md) subclass with fake devices in its slots, recording what the lifecycle asked of it — [embodiment.md](embodiment.md), "Testing"), the fake devices themselves (`FakeMicrophoneDevice`, `FakeCameraDevice`, `FakeSpeakerDevice`), `FakeTTSEngine`, and a scripted-provider `WicaConfig` builder. Embodiment-specific doubles (`FakeReachyMiniBridge`, a fake `OpenCVSource`) live next to the tests that use them, under their subfolder.

**The lifecycle is tested once, over the fake embodiment.** `tests/app/test_system.py` drives `build_system` / `_start` / `_shutdown` with a `FakeEmbodiment` and WICA's scripted `fake` provider, so it knows nothing about either real body; each embodiment's `tests/embodiments/<embodiment>/test_embodiment.py` pins that the real body honours each member against its own fakes, and `tests/test_embodiment.py` and `tests/test_device.py` pin the base class and the devices. No test builds a real body.

## What a good test asserts

- **Functional, not tautological.** Exercise what a feature actually does — inputs → outputs, state changes, side effects — not that it runs or matches its own signature. A test that would pass against a broken implementation (asserting a constant, that an object isn't `None`, that a mock was called) isn't worth writing.
- **Drive the public API like a real caller.** Prefer exercising the public surface the way a consumer would over reaching into internals; assert on the observable result.
- **In the e2e tier, assert on behavior, not exact output.** Real service responses vary run to run, so a live test asserts a robust property ("a non-empty result came back", "the side effect happened"), never a specific string.

**An external agent** is tested over `FakeExternalAgent` (`tests/fakes.py`), a type added to a registry from code that records what the session gives it ([external-agent.md](external-agent.md), "Testing"), and can be told to refuse a call once started and records what it is asked to cancel ([activation.md](activation.md), "Testing").

**A capability activated while the agent runs** binds Commands after WICA's scripted model has checked its script against the tools bound at its first call; `allow_late_commands(wica)` (`tests/fakes.py`) lets that model call them. `app_config(..., ready=…)` holds definitions ready.

**The realtime agent** is tested on the fake realtime server its package ships (`agents/realtime/fake_server.py`): in-process for the fast tier, as a websocket server for its end-to-end tests ([realtime-agent.md](realtime-agent.md), "Testing").

## Test isolation

If the package holds process-global or singleton state, both tiers carry an identical autouse fixture (in each tier's `conftest.py`) that resets it before and after every test, so no state — or background timers/threads — leaks across tests. The fixture is duplicated rather than shared because `tests-e2e/` isn't a package that imports from `tests/`, and it's only a few lines.

Resources a test *creates* are its own to release. In particular, every lifecycle test that calls `build_system` ends — in a `finally` — with `_shutdown(system)`, the same teardown `run_app` runs, so no loop thread or media session outlives the test that opened it.

## Live tier: skip without credentials

A live test needs real credentials, and it must **skip — never fail** — when they're absent, so you exercise only the services you hold keys for and a contributor (or CI) with none is never broken. `tests-e2e/support.require_env(NAME)` implements this: it returns the env var or calls `pytest.skip(...)` when it's unset. Credentials come from the environment, never committed. The tier holds the end-to-end scenarios of [e2e.md](e2e.md): every module real, only the devices replaced. It extends this rule: a missing device or sim capability skips too, and a run that sets `WICA_E2E_FAIL_ON_MISSING=1` (CI) fails instead of skipping.

## Tooling

- **`pytest`** is the runner; **`ruff`** lints/formats; **`pyright`** (`standard` mode) type-checks. All three are the gate after any change — lint (`ruff check`), format (`ruff format`), type check, and tests must pass before work is considered done ([AGENTS.md](../AGENTS.md), "Verification").
- **`pyright` covers test code too:** its `include` is `src`, `tests`, `tests-e2e` and `examples`, so tests and the examples are type-checked alongside the library rather than being a blind spot.

### Fakes for the body switch

`tests/fakes.py`'s `FakeEmbodiment` records its hooks and how many times it connected, and can be told to fail or hang in a hook; `FakeExternalAgent` refuses bodies by name, records each change of body, and says what it stands for now. Two of them with different slots and catalogues are enough to drive every rule of a switch ([embodiment-switch.md](embodiment-switch.md), "Testing").

## Open questions

None. The static gate, the fast tier and the end-to-end jobs run on GitHub's hosted runners ([ci.md](ci.md)).
