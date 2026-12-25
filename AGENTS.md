# Agent instructions

Start at [specs/_index.md](specs/_index.md) before making design decisions or writing code: it lists each spec and its status. For the architecture, read [specs/_overview.md](specs/_overview.md). For what has been or is being built, see [plans/_index.md](plans/_index.md).

## Project map

A coarse map: where things live and which spec governs them. The detail is in each module's docstring and in its spec; the full inventory is `git ls-files`.

### Top-level layout

| Path | What's there |
|---|---|
| `README.md`, `CONTRIBUTING.md` | The short landing page; how the project is run (one maintainer, feedback through issues) |
| `docs/` | The consumer documentation, entered through [docs/index.md](docs/index.md): `getting-started.md`, `architecture.md` and `architecture/`, `reference/` (the config file, the install, the agent's surface), `guides/` (one page per task, one per body under `embodiments/`, one per kind of element to write under `extending/`), `diagrams/` (HTML rendered to a light and a dark PNG by `render.sh`). One home per fact: a reference page owns it, every other page links there ([specs/project.md](specs/project.md), "Repo shape") |
| `prompts/` | The persona: `character.md`, named by the config's `persona_file`, and one part per embodiment (`computer.md`, `reachy.md`, `naoqi.md`), named by a body's own ([specs/embodiment-switch.md](specs/embodiment-switch.md)) |
| `examples/configs/` | The config templates a user copies, listed in its `README.md`; their `persona_file` paths are relative to the folder ([specs/configuration.md](specs/configuration.md)) |
| `examples/front_door/` | A capability and an embodiment of your own, runnable with no device. The README and `docs/guides/extending/` quote its files (each quote marked `<!-- from <file> -->`); `tests/examples/` runs it and checks the quotes |
| `src/wica_interaction/` | The library (below) |
| `specs/` | Design docs, one per concept, each with a status |
| `plans/` | Implementation plans, each with a status |
| `analysis/` | Dated working analyses; not specs, they govern no code |
| `tests/` | The fast tier: deterministic, no network, mirroring the package. `test_project_map.py` guards this map and the spec frontmatter, `test_docs.py` the documentation (links, anchors, the tables that mirror code), `test_layout.py` the import rules |
| `tests-e2e/` | The opt-in live tier ([specs/e2e.md](specs/e2e.md)) |
| `.github/` | The CI workflow and its `apt-install` composite action ([specs/ci.md](specs/ci.md)) |

### `src/wica_interaction/` modules

Five areas ([specs/project.md](specs/project.md), "Layout"): the core at the top level, one package per embodiment under `embodiments/`, one per capability under `capabilities/`, one per external agent under `agents/`, the reference app under `app/`. The core imports none of the others, and a body, a capability or an external agent imports only the core. A recognizer, voice, vision or hardware library is imported by one area only.

The Spec column names files under `specs/`, without `.md`.

**Core**

| Module | Role | Spec |
|---|---|---|
| [config.py](src/wica_interaction/config.py) | The one config file: its shape, the rules across its sections, the loader (`WicaInteractionConfig`) | configuration, device |
| [embodiment.py](src/wica_interaction/embodiment.py) | `Embodiment`, the body: devices by slot, `enter`/`exit`, `start`/`stop`, the capabilities bound to it, its page `view()` | embodiment, device |
| [capability.py](src/wica_interaction/capability.py) | `Capability`: the entries, Commands, output, instructions, guards, effects and producer for one thing | capability, device |
| [device.py](src/wica_interaction/device.py) | `Device`, the base of every kind of device; each kind below imports it and no other | device |
| [microphone_device.py](src/wica_interaction/microphone_device.py) | `MicrophoneDevice` with its mute; `AudioFormat`, `AudioSource` | device |
| [camera_device.py](src/wica_interaction/camera_device.py) | `CameraDevice`; `Frame`, `CameraFeed`; `StreamFeed`, a camera that is read as a feed | device, gesture-input |
| [speaker_device.py](src/wica_interaction/speaker_device.py) | `SpeakerDevice`, playing a stream and its cut; `AudioSink` | device |
| [embodiment_switch.py](src/wica_interaction/embodiment_switch.py) | The plan of a body switch, changing nothing: `plan_switch`, `EmbodimentSwitchPlan`; `misfit`, why a capability cannot run with a body | embodiment-switch |
| [external_agent.py](src/wica_interaction/external_agent.py) | The session's agent when it is not WICA's own: `AgentSetup`, `ExternalAgent`, `ExternalAgentContext` | external-agent |
| [extends.py](src/wica_interaction/extends.py) | `extends`: a definition's `config` merged over a preset its type ships or a file of its own | configuration |
| [registry.py](src/wica_interaction/registry.py) | What is installed, by name: a config's `type` to its class and its presets, from entry points | session |
| [session.py](src/wica_interaction/session.py) | `Session`, the Gradio-free assembly: a body, its capabilities (activated or ready, turned on and off while it runs) and a WICA agent on one loop; `Session.from_config` | session, activation |
| [setup.py](src/wica_interaction/setup.py) | Setup per type (app-setup's contract, its defaults, forwarding to a library's) and the check at launch | setup |
| [speech_input.py](src/wica_interaction/speech_input.py) | The `speech_input` World entry, shared by `hearing` and the realtime agent | asr-bridge, realtime-agent |
| [voice.py](src/wica_interaction/voice.py) | What every voice shares: the `say` Command's type, "How you speak", `speakable` text cleaning | embodiment |
| [log_context.py](src/wica_interaction/log_context.py) | Which component a log line belongs to: the step being worked for, else the loggers its type drives (`type_loggers`) | logging |
| [latency.py](src/wica_interaction/latency.py) | The latency measure: OpenTelemetry spans joined into one `ReactionRecord` per reaction | latency-view |

**`app/`**, the Gradio reference app

| Module | Role | Spec |
|---|---|---|
| [main.py](src/wica_interaction/app/main.py) | The `wica-interaction` entry point: load the config, build the body, `run_app` | app |
| [check.py](src/wica_interaction/app/check.py) | `wica-interaction check`: what a config file describes and every problem in it, nothing started | activation |
| [system.py](src/wica_interaction/app/system.py) | The app's lifecycle on a `Session`: `build_system`, start and stop, `run_app` | app, session, latency-view |
| [ui.py](src/wica_interaction/app/ui.py) | The page: layout (`build_ui`), the `display_entry` hook, the live views | app, latency-view |
| [latency_view.py](src/wica_interaction/app/latency_view.py) | Pure functions from latency records to what the page shows | latency-view |
| [logs.py](src/wica_interaction/app/logs.py) | The logs: the format, the levels, `--log-level`, each component to the main log, its own file or both | app, logging |

**`agents/realtime/`**, the `realtime` external agent (spec: realtime-agent)

| Module | Role |
|---|---|
| [agent.py](src/wica_interaction/agents/realtime/agent.py) | `RealtimeAgent`: the devices it takes, the `hearing` it brings, `start`/`stop` |
| [config.py](src/wica_interaction/agents/realtime/config.py) | `RealtimeSettings`; `needs` and `stands_for` by reply mode |
| [engine.py](src/wica_interaction/agents/realtime/engine.py) | The session logic, free of any device: World to instructions and tools, replies, cuts, spans |
| [connection.py](src/wica_interaction/agents/realtime/connection.py) | `Connection`, the seam to a server, and the websocket one |
| [huggingface.py](src/wica_interaction/agents/realtime/huggingface.py) | What is specific to Hugging Face's speech-to-speech server |
| [playback.py](src/wica_interaction/agents/realtime/playback.py) | What is being said and how much was heard: the players and the voices |
| [judge.py](src/wica_interaction/agents/realtime/judge.py) | The interrupt judge (STOP or CONTINUE) |
| [audio.py](src/wica_interaction/agents/realtime/audio.py) | The microphone as the server wants it: resampler, mute, `AudioClock` |
| [fake_server.py](src/wica_interaction/agents/realtime/fake_server.py) | A scripted realtime server with no model, in-process or as a websocket server |
| [setup.py](src/wica_interaction/agents/realtime/setup.py) | Its setup: the `realtime` extra, the key variables it names (spec: setup) |

**`capabilities/`**

| Module | Role | Spec |
|---|---|---|
| [hearing/capability.py](src/wica_interaction/capabilities/hearing/capability.py) | `HearingCapability`: `speech_input` and the dictation Commands over a microphone | asr-bridge, capability, session |
| [hearing/asr_bridge.py](src/wica_interaction/capabilities/hearing/asr_bridge.py) | `AsrBridge`: the `ASREngine`'s final segments and live partial view | asr-bridge |
| [hearing/mic.py](src/wica_interaction/capabilities/hearing/mic.py) | `MicRelay`: the source the engine is built over, given to it after | asr-bridge |
| [hearing/timing.py](src/wica_interaction/capabilities/hearing/timing.py) | What a spoken input took, from the recognizer's timing: its perception's origin and steps | asr-bridge, latency-view |
| [hearing/setup.py](src/wica_interaction/capabilities/hearing/setup.py) | Its setup: asr-engine installed, then asr-engine's, forwarded | setup |
| [hand_signs/capability.py](src/wica_interaction/capabilities/hand_signs/capability.py) | `HandSignsCapability`: one `hand_gesture_<n>` entry per hand, over a camera | gesture-input, capability, session |
| [hand_signs/config.py](src/wica_interaction/capabilities/hand_signs/config.py) | `HandSignsConfig`: its settings, read and checked apart from the pipeline | gesture-input, setup |
| [hand_signs/setup.py](src/wica_interaction/capabilities/hand_signs/setup.py) | Its setup: the `vision` extra, the two models, preparable | setup |
| [hand_signs/gesture_input.py](src/wica_interaction/capabilities/hand_signs/gesture_input.py) | `GestureInput`: the camera feed through the hand and gesture pipeline to signs | gesture-input, latency-view |
| [page/capability.py](src/wica_interaction/capabilities/page/capability.py) | `PageCapability`: `typed_input`, and a text-only `say` when nothing else has a voice | capability |
| [self_setup/setup.py](src/wica_interaction/capabilities/self_setup/setup.py) | Its setup: its schema | setup |
| [self_setup/capability.py](src/wica_interaction/capabilities/self_setup/capability.py) | `SelfSetupCapability`: the agent turning its own capabilities on and off, the catalog in its prompt | activation |
| [self_setup/config.py](src/wica_interaction/capabilities/self_setup/config.py) | `SelfSetupConfig`: its settings, read and checked apart from the capability | activation, setup |
| [speech/capability.py](src/wica_interaction/capabilities/speech/capability.py) | `SpeechCapability`: a `TTSEngine` through a speaker, as the `say` output Command | device, capability |
| [speech/setup.py](src/wica_interaction/capabilities/speech/setup.py) | Its setup: tts-engine installed, then tts-engine's, forwarded | setup |

**`embodiments/computer/`** (spec: computer-embodiment)

| Module | Role |
|---|---|
| [config.py](src/wica_interaction/embodiments/computer/config.py) | Its config: `microphone`, `speaker`, `camera`, `audio_processing` |
| [embodiment.py](src/wica_interaction/embodiments/computer/embodiment.py) | `ComputerEmbodiment`, a body of devices only |
| [microphone.py](src/wica_interaction/embodiments/computer/microphone.py) | `ComputerMicrophoneDevice`: an input device, or a sound file played as one, processed or not |
| [speaker.py](src/wica_interaction/embodiments/computer/speaker.py) | `ComputerSpeakerDevice`, and `ContinuousPlayer`, an output stream kept open |
| [camera.py](src/wica_interaction/embodiments/computer/camera.py) | `ComputerCameraDevice`: the webcam (`WebcamSource`) behind a `StreamFeed` |
| [audio_processing.py](src/wica_interaction/embodiments/computer/audio_processing.py) | Echo cancellation and noise suppression on the mic (spec: audio-processing) |
| [setup.py](src/wica_interaction/embodiments/computer/setup.py) | Its setup: the `computer` extra, its schema, its parser as `check_config`, a camera probe (spec: setup) |

**`embodiments/reachy/`** (spec: reachy-embodiment)

| Module | Role |
|---|---|
| [config.py](src/wica_interaction/embodiments/reachy/config.py) | Its config: a `reachy-mini-bridge` config, the slots it fills, what it refuses |
| [embodiment.py](src/wica_interaction/embodiments/reachy/embodiment.py) | `ReachyEmbodiment`: one `ReachyMiniBridge` behind three devices and four capabilities |
| [robot_control.py](src/wica_interaction/embodiments/reachy/robot_control.py) | `RobotControlCapability` and `TrackingCapability`: emotions, motors, head following |
| [people.py](src/wica_interaction/embodiments/reachy/people.py) | `PeopleCapability`: who is in view, arrivals, personal space, the tracked person |
| [view.py](src/wica_interaction/embodiments/reachy/view.py) | What the page shows of the robot |
| [setup.py](src/wica_interaction/embodiments/reachy/setup.py) | Its setup: the `reachy` extra, then reachy-mini-bridge's (spec: setup) |

**`embodiments/naoqi/`**, a Nao or a Pepper (spec: naoqi-embodiment)

| Module | Role |
|---|---|
| [config.py](src/wica_interaction/embodiments/naoqi/config.py) | Its config: a `naoqi-bridge` config, `voice`, `microphone`, the slots it fills, what it refuses |
| [embodiment.py](src/wica_interaction/embodiments/naoqi/embodiment.py) | `NaoqiEmbodiment`: one `NaoqiBridge` behind two devices and five capabilities |
| [robot_control.py](src/wica_interaction/embodiments/naoqi/robot_control.py) | `RobotControlCapability` and `TrackingCapability`: posture, eyes, the catalog, head following |
| [people.py](src/wica_interaction/embodiments/naoqi/people.py) | `PeopleCapability`: who is in view, arrivals, the tracked person |
| [touch.py](src/wica_interaction/embodiments/naoqi/touch.py) | `TouchCapability`: a touch on the robot's head |
| [view.py](src/wica_interaction/embodiments/naoqi/view.py) | What the page shows of the robot |
| [setup.py](src/wica_interaction/embodiments/naoqi/setup.py) | Its setup: the `naoqi` extra, then naoqi-bridge's on `bridge` (spec: setup) |

**Keep this map current, and keep it short.** When you add, rename or remove a module or a root directory, update the map in the same change; `tests/test_project_map.py` checks that every `src/wica_interaction/**/*.py` module (`__init__.py` aside) has a row and that no row is stale. A row is one line that says what the module is: what it does in detail belongs in its docstring and its spec, not here. This file is loaded into every agent session.

## Keeping statuses current

Specs and plans carry a `**Status:**` line under their title and a Status column in their index ([specs/_index.md](specs/_index.md), which has the legend, and [plans/_index.md](plans/_index.md)). Change both in the same change that does the work, and add a row to the index for every new spec or plan.

- **Spec:** `Not started` → `Draft` (open questions remain) → `Stable` → `Implemented`.
  - `Stable` is the design-review gate: the design is settled and the remaining open questions are deferrals. It claims nothing about code.
  - `Implemented` means the code matches: promote only once a plan implementing it is `Done`.
  - Editing an `Implemented` spec in a way that needs new code sets it to `Updated` in the same change. Write a plan for the gap, and flip it back to `Implemented` when that plan is `Done`. Never leave a re-designed spec at `Implemented`.
  - An editorial edit (typos, clarifications, reordering) keeps the status.
- **Plan:** `Todo` → `In progress` → `Done`, the last only once implemented and verified (see Verification).

## Spec frontmatter

Every spec opens with a YAML block naming the code and tests it governs, the scope the spec-drift checks diff against:

```
---
code:
  - src/wica_interaction/<module>.py
tests:
  - tests/test_<module>.py
---
```

The mapping is many-to-many. Update it in the same change when you move, rename, delete or add a file a spec governs. `tests/test_project_map.py` enforces that every spec has a non-empty `code:` list, that an `Implemented` spec names only paths that exist, and that every module (`__init__.py` aside) is named by at least one spec.

## Testing

- Write functional tests: exercise what a feature actually does (inputs → outputs, state changes, side effects), not just that it runs or matches its signature.
- Avoid trivial or tautological tests (asserting a constant, that an object is not `None`, that a mock was called). If a test would pass for a broken implementation, it is not worth writing.
- Prefer driving the public API the way a real caller would over asserting on internals.
- The fast tier runs in parallel by default, on up to eight workers (pytest-xdist, `addopts` in `pyproject.toml`), so a test depends on no other and on no order. `uv run pytest -n 0` runs it serially: for a debugger, or when a timing assertion looks flaky. `tests-e2e/` always runs serially.

### Live/e2e tests

Tests that call real services or load real models live in `tests-e2e/`, which the default `uv run pytest` never collects. Run them explicitly, and only to verify against the real thing: `uv run pytest tests-e2e -rs` (`-rs` prints why each skipped test skipped). A test that lacks a key or a device **skips**, through `tests-e2e/support.require_env(NAME)`; `WICA_E2E_FAIL_ON_MISSING=1` makes it fail instead.

What each file needs (the full account is [specs/e2e.md](specs/e2e.md)):

| File | Keys | Devices and simulators |
|---|---|---|
| `test_computer.py` | `WICA_ANTHROPIC_API_KEY`, `DEEPGRAM_API_KEY` | the cable |
| `test_reachy.py` | both, except its two realtime tests | the cable; the Reachy sim with a camera |
| `test_naoqi.py` | both, except its realtime test | Docker and the naoqi-sim images; `NAOQI_E2E_SIM_VERSION` picks 2.1 (the default), 2.5 or 2.8, and the realtime test skips when it is set to anything but 2.8 |
| `test_realtime.py` | none: the fake server, or the server at `WICA_E2E_REALTIME_URL` | the cable |
| `test_switch.py` | both | the cable; the Reachy sim |
| `test_front_door.py` | `WICA_ANTHROPIC_API_KEY` | none |

On macOS:

| Variable | Value | What it does |
|---|---|---|
| `WICA_E2E_MIC_DEVICE` | `BlackHole 2ch` | the cable: the app listens on it, the test plays the person's voice into it |
| `REACHY_MINI_E2E_SIM_VIEWER` | `1` | gives the Reachy sim its camera, which it lacks headless; opens a MuJoCo window, so it needs an unlocked GUI session |
| `WICA_E2E_SPEAKER_DEVICE` | optional, `BlackHole 16ch` | gives the computer's tests an echo; without it the app speaks on the default output |

```
WICA_E2E_MIC_DEVICE="BlackHole 2ch" REACHY_MINI_E2E_SIM_VIEWER=1 uv run pytest tests-e2e -rs
```

On Linux (null sinks, a headless sim rendered through EGL), see specs/e2e.md, "Platforms". The first run downloads a few hundred megabytes of models.

## Developing against a sibling checkout

The seven first-party dependencies (`wica`, `asr-engine`, `tts-engine`, `reachy-mini-bridge`, `naoqi-bridge`, `vision-modules`, and `app-setup` in the dev group) are git sources on their `main` branch, each pinned to a commit by `uv.lock` ([specs/project.md](specs/project.md), "Sibling sources"). To pick up a newer commit of one: `uv lock --upgrade-package <name>`, then `uv sync --dev`, and commit `uv.lock` with the change that needs it.

To work on a sibling locally, point its `[tool.uv.sources]` entry at the checkout, `<name> = { path = "../<repo>", editable = true }`, then `uv sync --dev`. `tts-engine` also needs `[tool.uv] override-dependencies = ["tts-engine"]` (the spec says why). Either edit is an **uncommitted convenience**: revert it before committing.

Both simulators share one MuJoCo (3.15 or later, below 4), so `uv sync --dev` installs them into one environment. Sync again, or delete, an environment made with another MuJoCo or a leftover `.venv-naoqi-sim`.

## Implementation plans

- Write plans as files in [plans/](plans/), starting from [plans/_plan-template.md](plans/_plan-template.md).
- Name each `YYYYMMDDHHmm_plan-title.md`, for example `202607201830_world-registry-refactor.md`.
- Give each a `**Status:**` line under its title and a row in [plans/_index.md](plans/_index.md).

## Verification

After any code change, run the lint, the formatter, the type check and the tests below, and fix any failure before considering the work done. `ruff format .` rewrites files in place: its changes belong in the same change as the work.

## Commands

```
uv sync --dev
uv run ruff check .
uv run ruff format .
uv run pyright
uv run pytest                 # the fast tier
uv run pytest tests-e2e -rs   # the live tier, opt-in: what has its models or keys runs, the rest skips
```
