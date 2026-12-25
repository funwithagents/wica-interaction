# Overview — WICA Interaction

*A global map of the project: what it is, how the pieces fit, and where to read next. This is an orientation document, not a governing spec — it declares no `code:`/`tests:` and the drift-guard tests skip it (the leading `_`). The authoritative design lives in the per-concept specs it links.*

## What this is

One **interaction application** on the **WICA** agentic framework, in which a person **speaks** to an AI agent and the agent **speaks — and, given a body, acts — back**. One command, `wica-interaction`, runs it in different **embodiments**, chosen by the config it is given ([configuration.md](configuration.md), "`embodiments`"):

- **The computer** (a `computer` definition) — the agent on the machine it runs on: a body of devices only, a local microphone, the speakers and a webcam, each of which can be turned off. A plain voice assistant, its voice a `speech` capability over the speakers (a [`tts-engine`](https://github.com/funwithagents/tts-engine) voice); formerly the sibling `vocal-interaction-wica` repo.
- **The Reachy Mini** (a `reachy` definition) — the agent in a [Reachy Mini](https://github.com/pollen-robotics/reachy_mini): it speaks out of the robot's speaker, listens through the robot's echo-cancelled mic, sees through the robot's camera, plays emotions and manages its motors, all through [`reachy-mini-bridge`](https://github.com/funwithagents/reachy-mini-bridge)'s `ReachyMiniBridge`.
- **A Nao or a Pepper** (a `naoqi` definition) — the agent in one of the robots running Aldebaran's NAOqi (which one is read from the robot): it speaks in the robot's own voice, listens through its microphone (silent to the recognizer while the robot speaks), sees through its top camera, wakes and rests its motors, stands, sits and plays what the robot has installed, and perceives the people in front of it and a touch on its head, all through [`naoqi-bridge`](https://github.com/funwithagents/naoqi-bridge)'s `NaoqiBridge` ([naoqi-embodiment.md](naoqi-embodiment.md)).

Everything WICA-side is shared — the capabilities that are not a body's (`speech`, `hearing` with its dictation Commands, `hand_signs`, the page's typed text), the transcript and observability panels, the lifecycle. What varies is captured by one small class, the **[Embodiment](embodiment.md)**: the **[devices](device.md)** it has (a microphone, a camera, a speaker, or a kind of its own), which the capabilities are built over, and the **[capabilities](capability.md)** only it can provide (what the agent can act with, what it perceives, the robot's own voice). A body is one package subclassing it, found by entry point: the NAOqi robots, the third, needed no change to it.

The **agent** is one per run, of two types ([external-agent.md](external-agent.md)): WICA's own, a language model called from the app with `hearing` in front of it and a voice behind it, or an **external agent** a config names by type, built over the same World and given the same capabilities. The first external agent is `realtime` ([realtime-agent.md](realtime-agent.md)): one session on a server speaking the OpenAI Realtime protocol, which hears through the body's microphone, thinks and may speak, and so stands for `hearing` and, with audio replies, for `speech`.

The elements and how they connect are drawn in [../docs/architecture.md](../docs/architecture.md), with one page per element (agents, embodiments, devices, capabilities) and one for a run, from the config file to a reaction, under [../docs/architecture/](../docs/architecture/a-run.md).

The building blocks are **first-party sibling packages**, each a git dependency on its GitHub repo ([project.md](project.md), "Sibling sources"), consumed **in-process** as libraries (no MCP servers), selected by extras ([project.md](project.md)): [**WICA**](https://github.com/funwithagents/wica-framework) (the agent), the [**ASR engine**](https://github.com/funwithagents/asr-engine) (speech in), the [**TTS engine**](https://github.com/funwithagents/tts-engine) (the computer's voice, and the voice the bridge builds for the robot), [**`vision-modules`**](https://github.com/funwithagents/vision-modules) (the hand pipeline), [**`reachy-mini-bridge`**](https://github.com/funwithagents/reachy-mini-bridge) (the Reachy Mini) and [**`naoqi-bridge`**](https://github.com/funwithagents/naoqi-bridge) (the Nao and the Pepper). Compared with WICA's conversation demo (`wica-framework/specs/conversation-demo.md`; a text box faking speech), speech in is a live mic, speech out real audio, the robot really moves — while the same observability panels (WICA's `wica.contrib.gradio`) let you watch the framework work.

## The core idea: state, not a transcript

WICA's model is that you don't thread a conversation — you maintain **World state**, and every reasoning step renders the relevant state into the prompt. This app has a deliberately tiny World, each entry brought by a capability: a **`speech_input`** entry (the thing the person just said, `hearing`'s), a **`typed_input`** entry (a line typed on the page), one **`hand_gesture_<n>`** entry per hand with `hand_signs` (the sign that hand just showed, if any), on a robot the people in front of it and a touch (`people`, `touch`), plus the command entries WICA tracks automatically. The inputs are one-shot: each is observed by the step it triggers, then cleared by a short TTL and omitted from every later prompt ([app.md](app.md), "Inputs are transient"). Speaking is a **Command** (`say`), and so is every robot action — so the voice and the moves are real, observable, cancellable actions, and the model's free text becomes visible *private thinking*.

## End-to-end data flow

```
 camera device ────▶ hand_signs: GestureInput (vision-modules: hand stage → gesture classifier)
                        └─ (hand, sign/None) on change ─▶ world.update("hand_gesture_<n>") ──▶ WICA Agent  [triggered when a sign is shown]
 microphone device ▶ hearing: AsrBridge (asr-engine)
                        │  interim segment ─▶ ASR panel (live partial text)   [agent NOT triggered]
                        └─ final segment ───▶ world.update("speech_input") ──▶ WICA Agent
                                                                                ├─ <say>…</say> ─▶ speech ─▶ speaker device / robot speaker
                                                                                ├─ a capability's Command ─▶ e.g. robot_control's play_emotion ─▶ robot
                                                                                └─ text outside the tag ─▶ private (💭 thought, in the transcript)
```

The load-bearing rule: **partial speech is visible but inert; only a *closed* segment reaches the agent**, exactly once, as one complete utterance. With the realtime agent the microphone goes to the server instead, which decides where an utterance ends; the app writes its transcript to `speech_input` for the page. Vision follows the same shape: the classifier runs continuously, but only a *change* reaches the World and only a sign being *shown* wakes the agent — which decides from context what the sign means, except `stop` ([gesture-input.md](gesture-input.md)).

**Echo, per embodiment.** The mic must not hear the agent's own voice. On the Reachy Mini the XVF3800 does it in firmware, which is why the robot embodiment plays and listens through the bridge ([reachy-embodiment.md](reachy-embodiment.md)). On the computer, an opt-in WebRTC coordinator subtracts the TTS playback from the mic ([audio-processing.md](audio-processing.md)). On a Nao or a Pepper nothing cancels it, so the recognizer is fed silence while the robot speaks ([naoqi-embodiment.md](naoqi-embodiment.md), "The microphone").

## The two modes

| Mode | Segmentation | What the person does |
|---|---|---|
| **Conversation** (default) | `utterance` — one segment per spoken sentence | Talks in short turns; each turn is a `speech_input` the agent replies to. |
| **Dictation** (agent-invoked) | `timeout` / `trigger_word` — segment closes on a pause or trigger word | Speaks a longer free-form passage that arrives as one big `speech_input`. |

Dictation is entered by the **agent**, on request, via a `start_dictation` Command; it captures a single passage and reverts automatically. A UI status indicator plus a **Stop dictation** button give a manual hatch.

## The modules

The package is laid out in five areas ([project.md](project.md), "Layout"): the core is the top-level modules of `src/wica_interaction/`, each embodiment is a package under `embodiments/`, each capability one under `capabilities/`, each external agent one under `agents/`, and the Gradio app is `app/`. The core imports none of the four, and a body, a capability or an external agent imports only the core:

| Module | Role | Spec |
|---|---|---|
| `config.py` | The one config file: its shape (`wica`, `embodiments`, `capabilities`, `activated`), the rules across it, and the one loader, which hands the body's definition to its package and each capability's settings to its type | [configuration.md](configuration.md) |
| `capability.py` | The capability: `Capability`, the package of entries, Commands, output, instructions and producer, a class each capability with parts of its own subclasses; one a config can define implements `parse` and `from_definition` and is found by entry point | [capability.md](capability.md) |
| `embodiment.py` | `Embodiment`, the body: its devices by slot, `enter`/`exit`, its page view, and the capabilities only it provides; usable as an empty body or subclassed | [embodiment.md](embodiment.md), [device.md](device.md) |
| `device.py` | `Device`, the base of every kind of device | [device.md](device.md) |
| `microphone_device.py` | `MicrophoneDevice`, with its mute, and what it gives: the audio format and source | [device.md](device.md) |
| `camera_device.py` | `CameraDevice`, and what it gives: the frame, the camera feed, and `StreamFeed` for a camera that is read | [device.md](device.md), [gesture-input.md](gesture-input.md) |
| `speaker_device.py` | `SpeakerDevice`, playing a stream, and the sink it plays through | [device.md](device.md) |
| `registry.py` | The registry: what is installed, by name; a config's `type` to its class, from the entry points (bodies, capabilities, external agents) | [session.md](session.md) |
| `external_agent.py` | The session's agent when it is not WICA's own: the calls the session makes on either agent, and `ExternalAgent`, the base class a config's `agent` block names by type, with the devices it needs and the capability types it stands for | [external-agent.md](external-agent.md) |
| `speech_input.py` | What was heard, as one World entry: its key, time-to-live and label, shared by `hearing` and the realtime agent | [asr-bridge.md](asr-bridge.md), [realtime-agent.md](realtime-agent.md) |
| `latency.py` | The latency view's measure: one record per reaction, from the end of the person's input to the first effect of a Command | [latency-view.md](latency-view.md) |
| `voice.py` | What every voice shares: the `say` Command's shape, "How you speak", and the cleaning of what the model wrote into sayable text | [embodiment.md](embodiment.md) |
| `capabilities/hearing/asr_bridge.py` | Speech-in: the `ASREngine`'s segments → finals (one `speech_input` each) + the live view, the dictation Commands | [asr-bridge.md](asr-bridge.md) |
| `capabilities/hearing/capability.py` | `HearingCapability`: the recognizer over a microphone device, `speech_input`, the dictation Commands and section | [asr-bridge.md](asr-bridge.md), [session.md](session.md) |
| `capabilities/hearing/mic.py` | The relay the engine is built over, given the microphone's source after | [asr-bridge.md](asr-bridge.md) |
| `capabilities/hand_signs/gesture_input.py` | Vision-in: the body's camera through the hand + gesture pipeline → one sign per hand, delivered on change; the "Hand signs" persona section | [gesture-input.md](gesture-input.md) |
| `capabilities/hand_signs/capability.py` | `HandSignsCapability`: its settings, the gesture input over a camera device, one `hand_gesture_<n>` entry per hand | [gesture-input.md](gesture-input.md), [session.md](session.md) |
| `capabilities/page/capability.py` | `PageCapability`: typed text as `typed_input`, and the text-only `say` when no other capability has a voice | [capability.md](capability.md) |
| `capabilities/speech/capability.py` | `SpeechCapability`: a voice a config defines, a TTS engine over a speaker device, its "How you speak" section and its effect | [device.md](device.md), [capability.md](capability.md) |
| `session.py` | The library's assembly, Gradio-free: `Session`, a body, the capabilities added to it (each wired as it is added) and a WICA agent on one loop, built from code or from a config (`Session.from_config`); what any app builds on | [session.md](session.md) |
| `app/system.py` | The app's lifecycle on a `Session`: `build_system(config, embodiment)`, which is `Session.from_config` plus the page, start/teardown, `run_app` | [app.md](app.md) |
| `app/main.py` | The `wica-interaction` entry point, one for every body: load the config, construct the embodiment it describes, `run_app` | [app.md](app.md) |
| `app/ui.py` | The Gradio presentation layer: the `display_entry` hook, the page (WICA's contrib panels next to the app's ASR panel + Vision line, the Camera panel over the body's view) | [app.md](app.md) |
| `app/latency_view.py` | What the page shows of the latency records: the glance line, the timeline, the table and the waterfall | [latency-view.md](latency-view.md) |
| `embodiments/computer/` | `ComputerEmbodiment` (its three devices: the processed or raw microphone, the speaker, the webcam), its definition, `audio_processing.py` | [computer-embodiment.md](computer-embodiment.md), [audio-processing.md](audio-processing.md) |
| `embodiments/reachy/` | `ReachyEmbodiment` (one `ReachyMiniBridge` behind its four capabilities and its three devices, the microphone, the camera and the speaker), `robot_control.py`, `people.py`, its definition | [reachy-embodiment.md](reachy-embodiment.md) |
| `embodiments/naoqi/` | `NaoqiEmbodiment` (one `NaoqiBridge` behind its five capabilities and its two devices, the gated microphone and the top camera), `robot_control.py`, `people.py`, `touch.py`, its definition | [naoqi-embodiment.md](naoqi-embodiment.md) |
| `agents/realtime/` | `RealtimeAgent`, the `realtime` external agent: its settings, the session logic (the World as instructions, event items and tools; replies said by the voice or played on the speaker; barge-in and the interrupt judge), the connection, the microphone as the server wants it, a scripted server for tests | [realtime-agent.md](realtime-agent.md) |

Plus two cross-cutting specs: [project.md](project.md) (tooling/layout/extras) and [testing.md](testing.md) (the two-tier test strategy).

## Configuration in one file

The app is stood up from a single JSON file: the agent (`wica`, or an external one as a `{type, config}` definition under `agent`), the body as one named definition (`embodiments`: its `type` and its own `config`, the robot's being its bridge's config untouched), the app's capabilities as named definitions (`capabilities`: each a `type` — `hearing`, `hand_signs`, or one another package provides — and its `config`), and what is activated (`activated`: the body with the capabilities of its catalogue that are on, then the definitions that are). Each library's block holds *exactly* the document that library's own loader expects. Switching provider, voice, ASR backend, robot backend, camera, persona or body is a file edit, not a code change. Keys are referenced by env-var name, never stored; a missing key surfaces as that library's own error, and the app still opens and says what to set. One template per embodiment is committed (`examples/configs/computer.json`, `examples/configs/reachy.json`, `examples/configs/naoqi.json`), and the realtime agent's next to them (`examples/configs/*-realtime*.json`). Full detail: [configuration.md](configuration.md), [capability.md](capability.md).

## What it is (and isn't) — v1

- **One app, several bodies.** The agent's persona, actions and senses follow the embodiment; the framework side is written once ([embodiment.md](embodiment.md)).
- **Echo handling: yes; barge-in: with the realtime agent only.** Each embodiment keeps the mic from hearing the agent's own voice. With WICA's own agent, *talking over* the agent isn't supported — WICA is one reasoning call at a time, and inputs arriving mid-step are dropped. The realtime agent can be cut by the person's voice (`barge_in`), with an interrupt judge deciding whether it was meant to stop it.
- **The config is what a run starts with.** The agent is its own for the run; the capabilities are turned on and off ([activation.md](activation.md)), added or removed from code, and the agent moves between the bodies the file defines ([embodiment-switch.md](embodiment-switch.md)), all while it runs.
- **It sees hand signs, and on a robot people.** A small per-hand vocabulary, and the people in front of the robot as numbered, located arrivals and departures; the frame itself is not shown to the agent, and only `stop` comes with an instruction.
- **The robot sees people; its gaze is the agent's choice of whom, never a pose.** With a face detector, the robot tells the agent which people arrive and leave, who is present, who is in its personal space and whom its head follows, and the agent starts and stops following a person ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`"). No manual movement or gaze pose: the bridge drives presence and breathing, and aims the head itself.
- **Streamed speech, no persistence** — `say` speaks from the first words of its tag, while the model is still writing; the World starts empty each run.

## Where to start reading

To **run** the app rather than change it, the user documentation is the place: [../docs/index.md](../docs/index.md), by task, with [../docs/getting-started.md](../docs/getting-started.md) first and the config file in [../docs/reference/configuration.md](../docs/reference/configuration.md). The specs below are for the design and its rationale:

- The pieces: [capability.md](capability.md), [device.md](device.md), then [session.md](session.md), which assembles them
- The agent, WICA's own or an external one: [external-agent.md](external-agent.md), [realtime-agent.md](realtime-agent.md)
- The whole product & UI: [app.md](app.md)
- The seam between the app and a body: [embodiment.md](embodiment.md), then [computer-embodiment.md](computer-embodiment.md) / [reachy-embodiment.md](reachy-embodiment.md) / [naoqi-embodiment.md](naoqi-embodiment.md)
- The speech-in rule and dictation: [asr-bridge.md](asr-bridge.md)
- The hand signs: [gesture-input.md](gesture-input.md)
- The config file: [configuration.md](configuration.md)
- Status of every spec: [_index.md](_index.md); build status: [../plans/_index.md](../plans/_index.md)
