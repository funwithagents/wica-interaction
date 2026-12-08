# Agent instructions

Start at [specs/_index.md](specs/_index.md) for an overview of the specs and their status before making design decisions or writing code — it lists each spec and whether it's still open ("Draft"/"Not started"), design-validated ("Stable"), or built ("Implemented"). For what's been (or is being) built, see [plans/_index.md](plans/_index.md), which lists each implementation plan and its status ("Todo"/"In progress"/"Done").

## Project map

Where things live. This is a coarse, module-level map — for the full file inventory use `git ls-files`; for design detail follow the spec links.

### Top-level layout

| Path | What's there |
|---|---|
| `README.md` | The landing page: what the app is, its status, the install recipes, the quick start, the links into `docs/`, how it is developed |
| `CONTRIBUTING.md` | How the project is run: one maintainer, no external pull requests for now, feedback through issues |
| `docs/` | The consumer documentation, entered through [docs/index.md](docs/index.md) (by task): [getting-started.md](docs/getting-started.md); `reference/` — the config file ([configuration.md](docs/reference/configuration.md): every section, the templates, what a loader rejects), the install ([install.md](docs/reference/install.md): the extras, the platforms, the first-run downloads) and the agent's surface ([agent.md](docs/reference/agent.md): the World entries, the Commands, the persona sections, the transcript); `guides/` — one page per task (the computer, the Reachy Mini, hand signs, dictation, personas, benchmarking, limits, troubleshooting). One home per fact: a reference page owns it, every other page links there; the specs stay the normative design, and this file the operating manual ([specs/project.md](specs/project.md) "Repo shape") |
| `prompts/` | One persona per embodiment, `computer.md`, `reachy.md` and `naoqi.md`, selected by the config's `wica.agent.system_prompt_file` ([specs/app.md](specs/app.md) "World, Commands, persona") |
| `config.computer.example.json`, `config.reachy.example.json`, `config.naoqi.example.json` | One config template per embodiment, copied and adapted by a user ([specs/configuration.md](specs/configuration.md)) |
| `src/wica_interaction/` | The library itself — one module per shared concept, one subpackage per embodiment (see below) |
| `specs/` | Pre-implementation design docs, one per concept, each with a `**Status:**` — indexed by [specs/_index.md](specs/_index.md) |
| `plans/` | Implementation plans turning settled specs into buildable steps — indexed by [plans/_index.md](plans/_index.md) |
| `analysis/` | Working analyses — dated write-ups exploring a direction before any spec exists (e.g. benchmarking models); not specs, govern no code |
| `tests/` | Fast, deterministic, no-network tests; mirrors the `src/wica_interaction/` module structure, embodiment subpackages included (`tests/computer/`, `tests/reachy/`, `tests/naoqi/`); `test_project_map.py` keeps this map and the spec frontmatter honest, `test_docs.py` the documentation (links and anchors, the tables that mirror code — [specs/project.md](specs/project.md) "Documentation checks") |
| `.github/workflows/` | The CI workflow: the static gate and the fast tier on every pull request and push to `main` ([specs/ci.md](specs/ci.md)) |
| `.github/actions/` | The CI's own composite action: `apt-install`, the Linux system packages installed through a cache of their `.deb` files ([specs/ci.md](specs/ci.md), "System packages") |
| `tests-e2e/` | Opt-in live tests that call real external services or load real models (not collected by default `pytest`): the end-to-end tier, every module real and only the devices replaced ([specs/e2e.md](specs/e2e.md)) |

### `src/wica_interaction/` modules

<!-- One row per concept module. Keep this in sync with the code (a test enforces it). -->

| Module | Role | Spec |
|---|---|---|
| [config.py](src/wica_interaction/config.py) | The shared config sections: one JSON's `wica`/`asr`/`vision` — each delegated to its owner's loader — plus the file and unknown-section rules every embodiment's loader reuses | [configuration.md](specs/configuration.md) |
| [embodiment.py](src/wica_interaction/embodiment.py) | The `Embodiment` protocol the lifecycle is written against: enter/exit, voice, mic, camera, commands, inputs (the body's own perceptions: `Input`, `InputEntry` — the mirror of commands), prompt addendum, effects (`EffectStart`: when each Command's effect can first be perceived, for the latency view), view (`EmbodimentView`: what the page shows of the body — its camera frame and status) | [embodiment.md](specs/embodiment.md) |
| [sayable.py](src/wica_interaction/sayable.py) | What reaches a TTS is sayable: `speakable`, which both voices hand their TTS — a `<say>` tag's body cleaned as it streams (ellipsis runs collapsed, markup, emoji and invisible characters dropped, whitespace collapsed), or `None` with nothing sayable left | [embodiment.md](specs/embodiment.md) |
| [asr_bridge.py](src/wica_interaction/asr_bridge.py) | Speech-in: owns the `ASREngine` (fed the embodiment's mic), maps segments to World `speech_input` (final only) + live partial view, hosts the dictation command | [asr-bridge.md](specs/asr-bridge.md) |
| [mic.py](src/wica_interaction/mic.py) | The mic the person can mute: `MutableMic`, the source the ASR engine reads, wrapping the embodiment's mic (or opening the configured device when it supplies none) and feeding silence of the same length while muted | [asr-bridge.md](specs/asr-bridge.md) |
| [gesture_input.py](src/wica_interaction/gesture_input.py) | Vision-in: runs the embodiment's camera feed (a latest-value slot — the bridge's `camera` feed (`bridge.camera`), or a `StreamFeed` over a webcam `FrameSource`) through `vision-modules`' hand + gesture pipeline, reduces each hand to one sign of the app's vocabulary (`stop`, `like`, `ok`, counts …), delivers changes to the World's per-hand `hand_gesture_<n>` entries (triggering the agent whenever a sign is shown), each delivered sign inside a perception span from its first frame; owns the "Hand signs" persona section | [gesture-input.md](specs/gesture-input.md), [latency-view.md](specs/latency-view.md) |
| [system.py](src/wica_interaction/system.py) | Wiring + lifecycle, embodiment-agnostic: builds the agent, ASR and vision around an `Embodiment` on one event loop, wires the voice and its commands, installs the OpenTelemetry SDK and the latency collector, `run_app` | [app.md](specs/app.md), [latency-view.md](specs/latency-view.md) |
| [app_ui.py](src/wica_interaction/app_ui.py) | The Gradio presentation layer: the `display_entry` hook, the page layout (`build_ui` — WICA's `wica.contrib.gradio` observability panels next to the app's own ASR + Vision panel and the Camera panel over the embodiment's `view()`, the latency view's glance line and timeline, and its debug row), the live views its timers poll | [app.md](specs/app.md), [latency-view.md](specs/latency-view.md) |
| [latency.py](src/wica_interaction/latency.py) | The latency view's measure: the OpenTelemetry SDK installed once per process, a collector joining the spans of the agent and the libraries with WICA's records into one `ReactionRecord` per reaction (an origin, every step typed as work, configured wait or not measured, the effect start each Command's `EffectStart` declares), the app's own `perception` span for hand signs and the robot's people, the statistics per trigger kind | [latency-view.md](specs/latency-view.md) |
| [latency_view.py](src/wica_interaction/latency_view.py) | What the page shows of the latency records: pure functions from a snapshot to the glance line, the live timeline, the summary, the table rows and the waterfall (work solid, a configured wait light, not measured hatched) | [latency-view.md](specs/latency-view.md) |
| [computer/config.py](src/wica_interaction/computer/config.py) | The computer embodiment's config: the shared sections plus `tts` (its voice), `audio_processing` and `camera` | [computer-embodiment.md](specs/computer-embodiment.md) |
| [computer/embodiment.py](src/wica_interaction/computer/embodiment.py) | `ComputerEmbodiment`: a `TTSEngine` voice through the speakers, the local (optionally processed) mic, a `WebcamSource`, no actions | [computer-embodiment.md](specs/computer-embodiment.md) |
| [computer/audio_processing.py](src/wica_interaction/computer/audio_processing.py) | The computer's mic processing: one WebRTC coordinator doing echo cancellation (TTS far-end reference) and noise suppression, bridging the TTS sink to the ASR source | [audio-processing.md](specs/audio-processing.md) |
| [computer/app.py](src/wica_interaction/computer/app.py) | The `wica-interaction-computer` entry point: load the config, construct the embodiment, `run_app` | [computer-embodiment.md](specs/computer-embodiment.md) |
| [reachy/config.py](src/wica_interaction/reachy/config.py) | The Reachy Mini embodiment's config: the shared sections plus `reachy` — a verbatim `reachy-mini-bridge` config, voice included | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [reachy/embodiment.py](src/wica_interaction/reachy/embodiment.py) | `ReachyEmbodiment`: one `ReachyMiniBridge` behind `say`, the mic source and the camera feed (`RobotCameraFeed`, a no-op-lifecycle adapter over the bridge's `camera` feed (`bridge.camera`)), plus the emotion names seeded into the prompt | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [reachy/robot_control.py](src/wica_interaction/reachy/robot_control.py) | The robot's action commands: non-raising WICA commands wrapping `reachy-mini-bridge` verbs — play an emotion (its description naming the names), get/set motor state, and, when the robot sees people, start/stop following a person with its head (presence, breathing, wobbling stay bridge-managed) | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [reachy/people.py](src/wica_interaction/reachy/people.py) | The people in front of the robot as the agent's input (`PeopleInput`, an embodiment `Input`): the bridge's people present and head tracking worded into one entry per concept — `person_event` (arrived, left: waking the agent), the standing `people_in_view`, `personal_space` (waking the agent when who is inside changes) and `tracked_person`; the persona's "The people around you" section | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [reachy/view.py](src/wica_interaction/reachy/view.py) | What the page shows of the robot (its `view()`): the camera with each detected face boxed and labelled `#<id>` (the followed one thicker), mirrored like a selfie, and the head line and the people present as a Markdown table | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [reachy/app.py](src/wica_interaction/reachy/app.py) | The `wica-interaction-reachy` entry point: load the config, construct the embodiment, `run_app` | [reachy-embodiment.md](specs/reachy-embodiment.md) |
| [naoqi/config.py](src/wica_interaction/naoqi/config.py) | The NAOqi embodiment's config: the shared sections plus `naoqi` — the bridge's config under `bridge`, the app's `voice` and `hearing` blocks next to it, and the streams the body needs switched on | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/embodiment.py](src/wica_interaction/naoqi/embodiment.py) | `NaoqiEmbodiment` (a Nao or a Pepper, as the robot reports it): one `NaoqiBridge` behind `say` (the robot's own voice, said sentence by sentence), the mic source (`RobotMicSource`, silent while the robot speaks: the `SpeechGate`) and the camera feed (`RobotCameraFeed` over the top camera) | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/robot_control.py](src/wica_interaction/naoqi/robot_control.py) | The robot's action commands: non-raising WICA commands wrapping `naoqi-bridge` verbs — wake up and rest, stand and (a Nao only) sit, the eyes' colour, and what the robot's catalog holds (reactions, dances, arm movements, each described by its names); when the robot sees people, start/stop following a person with its head (NAOqi's basic awareness) | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/people.py](src/wica_interaction/naoqi/people.py) | The people NAOqi perceives as the agent's input (`PeopleInput`): `person_event` (arrived, left: waking the agent on whom it attends to), the standing `people_in_view` and `tracked_person`; the persona's "The people around you" section | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/touch.py](src/wica_interaction/naoqi/touch.py) | A touch on the robot's head as the agent's input (`TouchInput`): `touch_event`, a stroke over several sensors written as one touch; the persona's "Touch" section | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/view.py](src/wica_interaction/naoqi/view.py) | What the page shows of the robot (its `view()`): the top camera mirrored, which robot it is, the posture, whom the head follows and the people present as a Markdown table | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |
| [naoqi/app.py](src/wica_interaction/naoqi/app.py) | The `wica-interaction-naoqi` entry point: load the config, construct the embodiment, `run_app` | [naoqi-embodiment.md](specs/naoqi-embodiment.md) |

**Keep this map current:** when you add, rename, or remove a top-level `src/wica_interaction/` module or a root directory, update the map in the same change — same discipline as keeping spec/plan statuses honest (below). A test (`tests/test_project_map.py`) enforces that every `src/wica_interaction/*.py` module appears here and vice-versa — and that the spec frontmatter (see below) stays honest too.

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
