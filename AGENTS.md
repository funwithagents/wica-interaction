# Agent instructions

Start at [specs/_index.md](specs/_index.md) for an overview of the specs and their status before making design decisions or writing code — it lists each spec and whether it's still open ("Draft"/"Not started"), design-validated ("Stable"), or built ("Implemented"). For what's been (or is being) built, see [plans/_index.md](plans/_index.md), which lists each implementation plan and its status ("Todo"/"In progress"/"Done").

## Project map

Where things live. This is a coarse, module-level map — for the full file inventory use `git ls-files`; for design detail follow the spec links.

### Top-level layout

| Path | What's there |
|---|---|
| `README.md` | The landing page: what the app is, its status, the install recipes, the quick start, the links into `docs/`, how it is developed |
| `CONTRIBUTING.md` | How the project is run: one maintainer, no external pull requests for now, feedback through issues |
| `docs/` | The consumer documentation, entered through [docs/index.md](docs/index.md) (by task): [getting-started.md](docs/getting-started.md); `reference/` — the config file ([configuration.md](docs/reference/configuration.md): every section, the templates, what a loader rejects), the install ([install.md](docs/reference/install.md): the extras, the platforms, the first-run downloads) and the agent's surface ([agent.md](docs/reference/agent.md): the World entries, the Commands, the persona sections, the transcript); `guides/` — one page per task (hand signs, dictation, personas, benchmarking, limits, troubleshooting, the library), with one page per body under `guides/embodiments/` (the computer, the Reachy Mini, the Nao and the Pepper). One home per fact: a reference page owns it, every other page links there; the specs stay the normative design, and this file the operating manual ([specs/project.md](specs/project.md) "Repo shape") |
| `prompts/` | One persona per embodiment, `computer.md`, `reachy.md` and `naoqi.md`, selected by the config's `persona_file` ([specs/app.md](specs/app.md) "World, Commands, persona") |
| `config.computer.example.json`, `config.reachy.example.json`, `config.naoqi.example.json` | One config template per embodiment, copied and adapted by a user ([specs/configuration.md](specs/configuration.md)) |
| `src/wica_interaction/` | The library itself, in four areas ([specs/project.md](specs/project.md), "Layout"): the core at the top level, one package per embodiment under `embodiments/`, one per capability under `capabilities/`, the reference app under `app/` (see below) |
| `specs/` | Pre-implementation design docs, one per concept, each with a `**Status:**` — indexed by [specs/_index.md](specs/_index.md) |
| `plans/` | Implementation plans turning settled specs into buildable steps — indexed by [plans/_index.md](plans/_index.md) |
| `analysis/` | Working analyses — dated write-ups exploring a direction before any spec exists (e.g. benchmarking models); not specs, govern no code |
| `tests/` | Fast, deterministic, no-network tests; mirrors the `src/wica_interaction/` module structure, embodiment subpackages included (`tests/embodiments/computer/`, `tests/embodiments/reachy/`, `tests/embodiments/naoqi/`); `test_project_map.py` keeps this map and the spec frontmatter honest, `test_docs.py` the documentation (links and anchors, the tables that mirror code — [specs/project.md](specs/project.md) "Documentation checks") |
| `.github/workflows/` | The CI workflow: the static gate and the fast tier on every pull request and push to `main` ([specs/ci.md](specs/ci.md)) |
| `.github/actions/` | The CI's own composite action: `apt-install`, the Linux system packages installed through a cache of their `.deb` files ([specs/ci.md](specs/ci.md), "System packages") |
| `tests-e2e/` | Opt-in live tests that call real external services or load real models (not collected by default `pytest`): the end-to-end tier, every module real and only the devices replaced ([specs/e2e.md](specs/e2e.md)) |

### `src/wica_interaction/` modules

<!-- One row per concept module. Keep this in sync with the code (a test enforces it). -->

The core is the top-level modules; a body is a package under `embodiments/`, a capability one under `capabilities/`, the Gradio app is `app/`. The core imports none of the three, and a body or a capability imports only the core (`tests/test_layout.py`).

| Module | Role | Spec |
|---|---|---|
| [config.py](src/wica_interaction/config.py) | The one config file: its shape (`wica`, an external agent as one `{type, config}` definition under `agent` when WICA's own is not used, the body as one `{type, config}` definition under `embodiments`, the capabilities as definitions under `capabilities`, what is `activated`), the rules across them (`config_problems`), and `WicaInteractionConfig`, loaded like every config of the family (`from_dict`, `from_json`, `from_json_file`): each `type` finds its class in the registry, the body's `config` goes to that class's `parse`, each activated definition's to its own; a capability whose needed slot the body does not fill is refused, so is one written for another body type, and a definition of the type of a capability the body activates itself is set aside | [configuration.md](specs/configuration.md), [device.md](specs/device.md) |
| [app/main.py](src/wica_interaction/app/main.py) | The `wica-interaction` entry point, one for every body: load the config, construct the body it describes through its class, `run_app` | [app.md](specs/app.md) |
| [embodiment.py](src/wica_interaction/embodiment.py) | `Embodiment`, the body the lifecycle is written against: an ordinary class, usable as an empty body or subclassed. Its devices by slot (`add_device`, `remove_device`, `device`), `enter`/`exit` around the body's own `connect`/`disconnect`, the capabilities bound to it (`add_capability`, the call the body uses for its own and anyone for theirs; `capabilities()`, all it holds), `view()` (`EmbodimentView`: what the page shows of it), and `parse`/`from_config` for a body a config can define | [embodiment.md](specs/embodiment.md), [device.md](specs/device.md) |
| [external_agent.py](src/wica_interaction/external_agent.py) | The session's agent when it is not WICA's own: `AgentSetup`, the calls the session makes on either agent (`Wica` satisfies it as it is), `ExternalAgent`, the base class a config's `agent` block names by type, found by entry point (group `wica_interaction.agents`), with what it needs of the body (`needs`) and the capability types it does the job of (`stands_for`), and `ExternalAgentContext`, what it is built from: the `Wica` with no agent of its own, the body, the loop | [external-agent.md](specs/external-agent.md) |
| [capability.py](src/wica_interaction/capability.py) | The capability: `Capability`, the package of World entries (`InputEntry`), Commands, output, instructions, guards, effects and producer the agent needs for one thing — an ordinary class, used directly or subclassed by a capability with parts of its own, whose constructor builds them; one a config can define sets `type_name`, declares the slots it `needs`, and implements `parse` and `from_definition` (checked when the class is defined), taking its devices from the `BuildContext`; one written for a body type says so (`embodiment`, `written_for`), reads that body (`embodiment_of`) and may give it something before it connects (`before_enter`) | [capability.md](specs/capability.md), [device.md](specs/device.md) |
| [device.py](src/wica_interaction/device.py) | Devices: the hardware a capability reads or drives. `Device` and its kinds (`MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`; a client subclasses `Device` for its own), and what a camera gives whoever reads it: `CameraFeed`, the latest-value frame slot, with `CameraSource` and `StreamFeed`, its adapter over a frame source | [device.md](specs/device.md), [gesture-input.md](specs/gesture-input.md) |
| [voice.py](src/wica_interaction/voice.py) | What every voice shares: the `Voice` type of the `say` output Command, `speaking_prompt_section` ("How you speak"), and what reaches a TTS being sayable: `speakable`, which both voices hand their TTS — a `<say>` tag's body cleaned as it streams (ellipsis runs collapsed, markup, emoji and invisible characters dropped, whitespace collapsed), or `None` with nothing sayable left | [embodiment.md](specs/embodiment.md) |
| [capabilities/hearing/asr_bridge.py](src/wica_interaction/capabilities/hearing/asr_bridge.py) | Speech-in: wraps the `ASREngine`, maps closed segments to `on_final_segment` (final only) + a live partial view, hosts the dictation Commands | [asr-bridge.md](specs/asr-bridge.md) |
| [capabilities/hearing/mic.py](src/wica_interaction/capabilities/hearing/mic.py) | The mic the person can mute: `MutableMic`, the source the ASR engine reads, wrapping the source the body's microphone device gives and feeding silence of the same length while muted | [asr-bridge.md](specs/asr-bridge.md) |
| [capabilities/hearing/capability.py](src/wica_interaction/capabilities/hearing/capability.py) | `HearingCapability`: built over a `MicrophoneDevice` (its source asked at the recognizer's own format, through the mutable mic), the engine and the `AsrBridge` its attributes; gives the agent `speech_input`, the dictation Commands and the "Dictation" section | [asr-bridge.md](specs/asr-bridge.md), [capability.md](specs/capability.md), [session.md](specs/session.md) |
| [capabilities/hand_signs/gesture_input.py](src/wica_interaction/capabilities/hand_signs/gesture_input.py) | Vision-in: runs the embodiment's camera feed (a latest-value slot — the bridge's `camera` feed (`bridge.camera`), or a `StreamFeed` over a webcam `FrameSource`) through `vision-modules`' hand + gesture pipeline, reduces each hand to one sign of the app's vocabulary (`stop`, `like`, `ok`, counts …), delivers changes to the World's per-hand `hand_gesture_<n>` entries (triggering the agent whenever a sign is shown), each delivered sign inside a perception span from its first frame; owns the "Hand signs" persona section | [gesture-input.md](specs/gesture-input.md), [latency-view.md](specs/latency-view.md) |
| [capabilities/hand_signs/capability.py](src/wica_interaction/capabilities/hand_signs/capability.py) | `HandSignsCapability`: its settings (`HandSignsConfig`), a `GestureInput` over the feed of a `CameraDevice` (its `gesture`), one `hand_gesture_<n>` entry per hand and the "Hand signs" section; `prepare` imports the hand models' libraries before a body is entered | [gesture-input.md](specs/gesture-input.md), [capability.md](specs/capability.md), [session.md](specs/session.md) |
| [capabilities/page/capability.py](src/wica_interaction/capabilities/page/capability.py) | `PageCapability`, the page the app builds always: typed text as `typed_input` (`submit`), and the text-only `say` it provides when no other capability has a voice | [capability.md](specs/capability.md) |
| [capabilities/speech/capability.py](src/wica_interaction/capabilities/speech/capability.py) | `SpeechCapability`, a voice a config defines: a `TTSEngine` playing through a `SpeakerDevice` (through its sink when it has one), its `say` as the output Command, the "How you speak" section saying where the voice comes out, the first sound as its effect | [device.md](specs/device.md), [capability.md](specs/capability.md) |
| [registry.py](src/wica_interaction/registry.py) | The registry: what is installed, by name. `Registry.installed()` reads the entry points packages declare (the body types, the capability types, the external agent types) and turns a config's `type` into its class, loaded only when looked up; a name two packages declare is refused when used; `add_embodiment` and `add_capability` put a class in from code | [session.md](specs/session.md) |
| [session.py](src/wica_interaction/session.py) | The library's assembly, Gradio-free: `Session`, a body, the capabilities added to it and a WICA agent on one owned loop — `enter`, `init_agent`, `add` (each capability's entries, Commands, guards, prompt section, output and effects wired at once, all undone when one is refused; its producer started when the session is), `start`, `close`, `find`; and `Session.from_config`, which builds what a config describes, a capability written for the body given it before it is entered and added to it; what any app builds on | [session.md](specs/session.md) |
| [app/system.py](src/wica_interaction/app/system.py) | The app's lifecycle on a `Session`, embodiment-agnostic: `build_system` is `Session.from_config` plus the page's capability and the latency view's collection (the OpenTelemetry SDK installed, the collector); `_serve` starts and stops it; `run_app` | [app.md](specs/app.md), [session.md](specs/session.md), [latency-view.md](specs/latency-view.md) |
| [app/ui.py](src/wica_interaction/app/ui.py) | The Gradio presentation layer: the `display_entry` hook, the page layout (`build_ui` — WICA's `wica.contrib.gradio` observability panels next to the app's own ASR + Vision panel and the Camera panel over the embodiment's `view()`, the latency view's glance line and timeline, and its debug row), the live views its timers poll | [app.md](specs/app.md), [latency-view.md](specs/latency-view.md) |
| [latency.py](src/wica_interaction/latency.py) | The latency view's measure: the OpenTelemetry SDK installed once per process, a collector joining the spans of the agent and the libraries with WICA's records into one `ReactionRecord` per reaction (an origin, every step typed as work, configured wait or not measured, the effect start each Command's `EffectStart` declares), the app's own `perception` span for hand signs and the robot's people, the statistics per trigger kind | [latency-view.md](specs/latency-view.md) |
| [app/latency_view.py](src/wica_interaction/app/latency_view.py) | What the page shows of the latency records: pure functions from a snapshot to the glance line, the live timeline, the summary, the table rows and the waterfall (work solid, a configured wait light, not measured hatched) | [latency-view.md](specs/latency-view.md) |
| [embodiments/computer/config.py](src/wica_interaction/embodiments/computer/config.py) | The computer embodiment's config: its three devices, `microphone` (asr-engine's `audio_source` document), `speaker` and `camera`, each on by default and turned off with `enabled`, and `audio_processing`; the slots it fills | [computer-embodiment.md](specs/computer-embodiment.md) |
| [embodiments/computer/embodiment.py](src/wica_interaction/embodiments/computer/embodiment.py) | `ComputerEmbodiment`, a body of devices only: `ComputerMicrophoneDevice` (the processed source, or a capture of the device), `ComputerSpeakerDevice` (the echo canceller's sink when it runs), `ComputerCameraDevice` (a paced `WebcamSource` behind a feed); `connect` builds the audio-processing coordinator | [computer-embodiment.md](specs/computer-embodiment.md) |
| [embodiments/computer/audio_processing.py](src/wica_interaction/embodiments/computer/audio_processing.py) | The computer's mic processing: one WebRTC coordinator doing echo cancellation (TTS far-end reference) and noise suppression, bridging the TTS sink to the ASR source | [audio-processing.md](specs/audio-processing.md) |
| [embodiments/reachy/config.py](src/wica_interaction/embodiments/reachy/config.py) | The Reachy Mini embodiment's config: a `reachy-mini-bridge` config, whole and untouched, the slots the robot fills (its microphone and camera), and the rules that refuse an activated capability it cannot serve (`speech` with no `tts`, `people` with no face detection running) | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [embodiments/reachy/embodiment.py](src/wica_interaction/embodiments/reachy/embodiment.py) | `ReachyEmbodiment`: one `ReachyMiniBridge`, its public `bridge` (built on first read, readable before the body is entered), started in `connect`, behind its two devices (`RobotMicrophoneDevice` over the mic source, `RobotCameraDevice` over `RobotCameraFeed`, a no-op-lifecycle adapter over `bridge.camera`) and its four capabilities, added with `add_capability` like anyone else's: `speech` (`RobotSpeechCapability`, a voice of its own over the bridge's `say`), `robot_control` (the emotions and motors), `people`, `tracking` | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [embodiments/reachy/robot_control.py](src/wica_interaction/embodiments/reachy/robot_control.py) | The robot's action commands and the two capabilities over them, `RobotControlCapability` and `TrackingCapability`: non-raising WICA commands wrapping `reachy-mini-bridge` verbs — play an emotion (its description naming the names), get/set motor state, and, when the robot sees people, start/stop following a person with its head (presence, breathing, wobbling stay bridge-managed) | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [embodiments/reachy/people.py](src/wica_interaction/embodiments/reachy/people.py) | The people in front of the robot, the `people` capability (`PeopleCapability`, holding its `PeopleInput`, the entries and producer): the bridge's people present and head tracking worded into one entry per concept — `person_event` (arrived, left: waking the agent), the standing `people_in_view`, `personal_space` (waking the agent when who is inside changes) and `tracked_person`; the persona's "The people around you" section | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [embodiments/reachy/view.py](src/wica_interaction/embodiments/reachy/view.py) | What the page shows of the robot (its `view()`): the camera with each detected face boxed and labelled `#<id>` (the followed one thicker), mirrored like a selfie, and the head line and the people present as a Markdown table | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [embodiments/naoqi/config.py](src/wica_interaction/embodiments/naoqi/config.py) | The NAOqi embodiment's config: a `naoqi-bridge` config, whole and untouched, under `bridge`, the body's own `voice` and `microphone` blocks next to it, the slots the robot fills (its microphone and its top camera), and the rules that refuse what is activated and the bridge's config does not run (the `microphone` with no audio stream, the `camera` with no top-camera stream, `people` with no people perception) | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [embodiments/naoqi/embodiment.py](src/wica_interaction/embodiments/naoqi/embodiment.py) | `NaoqiEmbodiment` (a Nao or a Pepper, as the robot reports it): one `NaoqiBridge`, its public `bridge` (built on first read, readable before the body is entered), started in `connect`, behind its two devices (`RobotMicrophoneDevice` over `RobotMicSource`, silent while the robot speaks: the `SpeechGate`; `RobotCameraDevice` over `RobotCameraFeed`, the top camera) and its five capabilities, added with `add_capability` like anyone else's: `speech` (`RobotSpeechCapability`, the robot's own voice said sentence by sentence), `robot_control`, `people`, `tracking`, `touch` | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [embodiments/naoqi/robot_control.py](src/wica_interaction/embodiments/naoqi/robot_control.py) | The robot's action commands and the two capabilities over them, `RobotControlCapability` and `TrackingCapability`: non-raising WICA commands wrapping `naoqi-bridge` verbs — wake up and rest, stand and (a Nao only) sit, the eyes' colour, what the robot's catalog holds (reactions, dances, arm, hand and head movements, each described by its names), and start/stop following a person with its head (NAOqi's basic awareness); the "Your body", "How you move" and "What you can play" sections | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [embodiments/naoqi/people.py](src/wica_interaction/embodiments/naoqi/people.py) | The people NAOqi perceives, the `people` capability (`PeopleCapability`, holding its `PeopleInput`, the entries and producer): `person_event` (arrived, left: waking the agent on whom it attends to), the standing `people_in_view` and `tracked_person`; the "The people around you" section | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [embodiments/naoqi/touch.py](src/wica_interaction/embodiments/naoqi/touch.py) | A touch on the robot's head, the `touch` capability (`TouchCapability`, holding its `TouchInput`): `touch_event`, a stroke over several sensors written as one touch; the "Touch" section | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [embodiments/naoqi/view.py](src/wica_interaction/embodiments/naoqi/view.py) | What the page shows of the robot (its `view()`): the top camera mirrored, which robot it is, the posture, whom the head follows and the people present as a Markdown table | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |

**Keep this map current:** when you add, rename, or remove a `src/wica_interaction/` module or a root directory, update the map in the same change — same discipline as keeping spec/plan statuses honest (below). A test (`tests/test_project_map.py`) enforces that every `src/wica_interaction/*.py` module appears here and vice-versa — and that the spec frontmatter (see below) stays honest too.

## Keeping statuses current

Specs and plans both carry a status, and you are responsible for keeping it honest as work progresses — update it in the same change that does the work, not as an afterthought:

- **Spec status** (`**Status:**` line near the top of each spec, and the Status column in [specs/_index.md](specs/_index.md)) tracks *design maturity* and *whether the code reflects the spec*, as a lifecycle: `Not started` → `Draft` (open questions remain) → `Stable` (design settled, reviewed and validated — open questions are deferrals only — but **not necessarily implemented yet**) → `Implemented` (a `Done` plan has built it and the code matches the spec). Keep the `**Status:**` line and the index row in sync.
  - **`Stable` is the design-review gate, not an implementation claim.** Promote `Draft` → `Stable` once the core design is settled and its remaining open questions are genuine deferrals (not load-bearing unknowns) — this is where the design is validated *before* code is written. No implementation is required to be `Stable`.
  - **`Implemented` means code matches.** Promote `Stable` → `Implemented` only once a plan implementing it is `Done` (lint, type check, tests all pass — see Verification). This is the one transition that asserts design and code are in sync.
  - **When you edit an `Implemented` spec in a way that requires new code, set its status to `Updated` in the same change.** `Updated` means the design is settled but the existing implementation now lags it — a stronger warning than `Stable`, because there is stale code to fix, not just code to write. Then write a new implementation plan for the gap (see below) and, once that plan is `Done`, flip the spec back to `Implemented`. This `Implemented → Updated → Implemented` loop keeps a spec's status an honest signal of whether the code actually matches it — never leave a re-designed spec sitting at `Implemented`.
  - A purely editorial edit to a `Stable` or `Implemented` spec (typos, clarifications, reordering — nothing that changes what the code should do) keeps its status; it does **not** need `Updated`.
- **Plan status** (`**Status:**` line near the top of each plan, and the Status column in [plans/_index.md](plans/_index.md)) tracks *implementation progress*: `Todo` → `In progress` → `Done`. Mark a plan `Done` only once it's implemented and verified (lint, type check, tests all pass — see Verification). Keep the `**Status:**` line and the index row in sync.
- Whenever you add a spec or plan, add its row to the relevant `_index.md`; whenever you change a status, change it in both the file and the index.

## Spec frontmatter

Every spec opens with a YAML frontmatter block naming the code and tests it governs:

```
---
code:
  - src/wica_interaction/<module>.py
tests:
  - tests/test_<module>.py
---
```

This is the **spec → code/tests** mapping — the inverse of the module → spec column in the Project map above. Its job is to give the **spec-drift checks** an explicit, version-controlled scope: the exact files to diff a spec against, so a checker never has to guess which code implements a given spec. `code:` names the implementation the spec specifies; `tests:` names the tests that pin its behavior (may be empty/absent).

The mapping is **many-to-many**: a file can be governed by several specs, so the same path legitimately appears in more than one spec's frontmatter.

**Keep it current** (same discipline as statuses): when you move, rename, or delete a file a spec governs — or add a new `src/wica_interaction/` module — update the affected spec's `code:`/`tests:` in the same change. `tests/test_project_map.py` enforces three invariants: every listed path exists, every spec declares a non-empty `code:` list, and every concept module in `src/wica_interaction/` is named by at least one spec (`__init__.py` is exempt as package glue).

## Testing

- Write functional tests: exercise what a feature/function actually does (inputs → outputs, state changes, side effects), not just that it runs or matches its signature.
- Avoid trivial/tautological tests — e.g. asserting a constant, asserting an object is not `None`, asserting a mock was called. If a test would pass for a broken implementation, it's not worth writing.
- Prefer driving the public API the way a real caller would over asserting on internals.

### Live/e2e tests

Some tests call real external services over the network, or load real models. They live in `tests-e2e/`, a directory separate from `tests/`, so the default `uv run pytest` never runs them — no network access or credentials are needed for the normal dev loop. Run them explicitly (`uv run pytest tests-e2e -rs`, the `-rs` printing why each skipped test skipped), and only when you actually want to verify against a live service. Tests that lack their required credentials should **skip**, not fail, so the tier is safe to run with only the keys you happen to have: `tests-e2e/support.require_env(NAME)` skips when the variable is unset. Today the tier holds the end-to-end scenarios of the three embodiments ([specs/e2e.md](specs/e2e.md)): for the computer and the Reachy Mini, the real app with a virtual audio cable as its mic (`WICA_E2E_MIC_DEVICE`, BlackHole on macOS), needing `WICA_ANTHROPIC_API_KEY` and `DEEPGRAM_API_KEY`; the computer (`test_computer.py`) with an image file as its webcam, the robot (`test_reachy.py`) in the MuJoCo sim the bridge's harness spawns, hand photos as props of its scene (on macOS its camera needs the viewer: `REACHY_MINI_E2E_SIM_VIEWER=1`). The Nao (`test_naoqi.py`) runs on a naoqi-sim the bridge's harness starts in Docker (`NAOQI_E2E_SIM_VERSION`: `2.1` or `2.8` for a Nao, `2.5` for a Pepper), the person's voice played into the sim's fake microphone, with no cable; it needs the same two keys, the sim's images (`uv run naoqi-sim fetch-and-build-images --naoqi 2.1 2.5 2.8`) and the environment that holds naoqi-sim instead of the Reachy simulator (below, "The two simulators"). A missing key or device skips, and `WICA_E2E_FAIL_ON_MISSING=1` makes it fail instead (`NAOQI_E2E_TARGET=sim` for a sim that cannot start). The first run downloads the hand models and the phonon voice, a few hundred megabytes.

## Developing against a sibling checkout

The six first-party dependencies (`wica`, `asr-engine`, `tts-engine`, `reachy-mini-bridge`, `naoqi-bridge`, `vision-modules`) are git sources on their `main` branch, each pinned to an exact commit by `uv.lock` ([specs/project.md](specs/project.md) "Sibling sources"). To pick up a newer commit of one: `uv lock --upgrade-package <name>` (for instance `reachy-mini-bridge`), then `uv sync --dev`, and commit `uv.lock` with the change that needs it.

To work on a sibling locally against this app, point its `[tool.uv.sources]` entry at the checkout for the duration — `<name> = { path = "../<repo>", editable = true }` — then `uv sync --dev`. `tts-engine` alone also needs `[tool.uv] override-dependencies = ["tts-engine"]`, because the bridge names it by a GitHub URL in its own metadata and uv refuses two different URLs for one package (the spec has the detail). Either edit is an **uncommitted convenience**: revert it before committing — the declared dependency is always the GitHub source.

## The two simulators

The Reachy Mini simulator and naoqi-sim need different MuJoCo versions, so one environment holds one of them ([specs/project.md](specs/project.md) "Two simulators, one at a time"). The default `uv sync --dev` holds the Reachy one (the `sim-reachy` group). For naoqi-sim, keep a second environment next to it:

```
export UV_PROJECT_ENVIRONMENT=.venv-naoqi-sim
uv sync --no-group sim-reachy --group sim-naoqi
uv run --no-group sim-reachy --group sim-naoqi pytest tests-e2e/test_naoqi.py -rs
```

Lint, type check and the fast tier run in the default environment: neither needs a simulator.

## Implementation plans

- Write implementation plans as files in the [plans](plans/) folder.
- Name each file `YYYYMMDDHHmm_plan-title.md`: a compact date-time prefix, then an underscore, then a kebab-case title (words separated by `-`).
  - Example: `202607201830_world-registry-refactor.md`
- Give each plan a `**Status:**` line just under its title (`Todo`/`In progress`/`Done`) and add a row for it to [plans/_index.md](plans/_index.md). Keep both current as work progresses (see "Keeping statuses current" above).
- Start from [plans/_plan-template.md](plans/_plan-template.md).

## Verification

After any code change, run linting, formatting, type checking, and tests (see Commands), and fix any failures before considering the work done. `ruff format .` rewrites files in place — its changes belong in the same change as the work.

## Commands

```
uv sync --dev
uv run ruff check .
uv run ruff format .
uv run pyright
uv run pytest                 # the fast tier
uv run pytest tests-e2e -rs   # the live tier, opt-in: what has its models or keys runs, the rest skips
```
