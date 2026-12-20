---
code:
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/main.py
  - src/wica_interaction/app/ui.py
  - src/wica_interaction/app/logs.py
  - src/wica_interaction/capabilities/page/capability.py
  - prompts/computer.md
  - prompts/reachy.md
tests:
  - tests/app/test_system.py
  - tests/app/test_app.py
  - tests/app/test_app_ui.py
  - tests/app/test_logs.py
  - tests/capabilities/page/test_page.py
---

# App

**Status:** Updated

> **Code layout.** [app/system.py](../src/wica_interaction/app/system.py) holds the **wiring + lifecycle** (`build_system`, the `AppSystem` snapshot, `_start`, `_shutdown`, `run_app`), on a [Session](../src/wica_interaction/session.py), the library's assembly that any app builds on ([session.md](session.md)); [app/ui.py](../src/wica_interaction/app/ui.py) the **Gradio presentation layer** (the `display_entry` hook, `build_ui` returning an `AppUi` handle, the ASR/Vision live views its timer polls); each embodiment's `app/main.py` is a `main()` of a few lines that loads its config, constructs its embodiment, and calls `run_app`. The three framework-observability panels — Conversation, World state, Reaction — are WICA's reusable `wica.contrib.gradio` components (the `wica[gradio]` extra — `wica-framework/specs/gradio-contrib.md`), which `build_ui` places. `system` imports `build_ui` from `app_ui`; `app_ui` depends on `system` only for the `AppSystem` type, so there is no import cycle.

## Purpose

The runnable **interaction application**: a Gradio UI, modeled on WICA's conversation demo (`wica-framework/specs/conversation-demo.md`), in which a person **speaks** to a WICA agent and the agent **speaks (and, embodied in a robot, acts) back**. It builds an **embodiment** ([embodiment.md](embodiment.md): the computer's mic, speakers and webcam, or the Reachy Mini) and the **capabilities** the config activates ([capability.md](capability.md): speech-in as `hearing`, [asr-bridge.md](asr-bridge.md); hand signs as `hand_signs`, [gesture-input.md](gesture-input.md); the body's own) around a WICA agent, and shows the demo's *observability* panels (Conversation / World / Reaction, reused from `wica.contrib.gradio`) plus a live **ASR panel** of its own. Everything is stood up from one [config file](configuration.md).

This is the app the WICA demo only *simulated*: there, "speech in" was a text box and "speech out" a fake word-by-word reveal. Here they are a real microphone and real audio — and, on the robot, the agent can move.

## Data flow

```
microphone device ─▶ hearing: ASREngine ─▶ AsrBridge._on_segment
                      │  interim ─▶ ASR panel (live text)         [agent NOT triggered]
                      └─ final ──▶ deliver("speech_input") ──▶ WICA Agent reasons
typed text ─▶ page: strip, drop empty ─▶ deliver("typed_input") ──▶  │  ├─ <say>…</say> ─▶ the output (speech, or the page's text-only say) ─▶ speakers / robot / page
camera device ─▶ hand_signs: GestureInput ─ (hand, sign/None) on change ─▶ deliver("hand_gesture_<n>") ─┤  (triggered when a sign is shown)
a body capability's producer ─ deliver(key, value) ─▶ world.update(<its own entry>) ──────────────────────┤  (as its entries say: the robot's people)
                                                                     │  ├─ every capability's Commands ─▶ e.g. play_emotion ─▶ robot
                                                                     └─ text outside the tag ─▶ private (💭 thought, in the transcript)
```

Every arrow into the World is a capability's producer writing one of its own entries through the `deliver` the lifecycle gave it ([capability.md](capability.md), "The unit").

- **Speech in.** A closed ASR segment is written to the World's `speech_input` entry, which triggers one reasoning step. **Every** closed segment is written verbatim — including an empty/whitespace one (a passage that closed on silence), so the agent can react to the person saying nothing ([asr-bridge.md](asr-bridge.md)). Interim speech only updates the ASR panel. This is the `hearing` capability, when it is activated. The utterance is **transient**: 2 s after it lands the World clears it and it is gone from every later prompt (see "Inputs are transient").
- **Vision in.** The embodiment's camera runs through `vision-modules`' hand + gesture pipeline; `GestureInput` reduces each published hand to a sign (`stop`, `like`, `dislike`, `ok`, `one` … `five`) or `None`, holds it (a sign for `vision.hold_s`, 0.3 s by default; a sign going away for `vision.release_hold_s`, 0.5 s) so a flicker never counts, and writes that hand's `hand_gesture_<n>` entry **on change only**; the entries' trigger predicate wakes the agent whenever a hand shows a sign, riding the normal coalescing window ([gesture-input.md](gesture-input.md)). A sign is transient too: the World clears it 1 s after it lands.
- **Typed text.** The page's typed-text box writes `typed_input`, the `page` capability's own entry, minus empty lines (see "Typed-text input"). It is transient like speech.
- **The body's own perceptions.** An embodiment may perceive on its own and say so through a capability with entries and a producer ([embodiment.md](embodiment.md), "The body describes, the lifecycle connects"), which this app starts once the agent runs, handing it a guarded `deliver`. The robot's is its people: who arrives and leaves, who is present, who is in its personal space, and whom its head follows ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`"). The computer has none.
- **Reason.** The WICA Agent renders the World into a prompt, runs inference, and acts.
- **Speech out.** The agent speaks by writing a `<say>…</say>` tag in its response text: the tag is named after the **output Command**, the `speech` capability's `output` (or, without `speech`, the page's text-only `say` — [capability.md](capability.md), "`page`"), which WICA calls at the tag's first words with a stream of its body, so the voice speaks while the model is still writing. The output Command is not a tool; each tag is its own tracked execution (an `agent:command:<call_id>` entry, `running` while the speech plays). A response that speaks cuts off speech still running from an earlier one; other Commands are left alone. The end of the speech wakes no step unless the response carried a `<next>` note. Text the model writes outside the tag is private reasoning, never heard: WICA reports it on `on_agent_private_text`, which the transcript presenter subscribes to, so it shows in the Conversation as a 💭 item (`wica-framework/specs/agent.md`, "Output: tags in the model's text").
- **Act.** The agent can call whatever Commands its activated capabilities hold — on the robot `play_emotion` / `set_motors_state` / `get_motors_state` (`robot_control`) and `start_tracking` / `stop_tracking` (`tracking`) ([reachy-embodiment.md](reachy-embodiment.md)); on the computer none.
- **Dictation.** On request the agent calls `start_dictation` (the `hearing` capability's) to capture a longer passage as one `speech_input` ([asr-bridge.md](asr-bridge.md)).

## World, Commands, persona

Everything below is what each activated capability brings ([capability.md](capability.md), "The app's capabilities"); with a capability not activated, its part is absent.

- **World entries:** `speech_input` (`hearing`: what was heard), `typed_input` (`page`: what was typed), `hand_gesture_1` … `hand_gesture_<max_hands>` (`hand_signs`: the sign a hand just showed), the body's capabilities' entries (on the robot, `person_event`, `people_in_view`, `personal_space` and `tracked_person`, the `people` capability's — [reachy-embodiment.md](reachy-embodiment.md)), and the automatic `agent:command:*` entries WICA tracks for in-flight Commands. The app's three inputs are one-shot observations (below), and so is every event a body adds; a state a body adds may wake the agent when it changes.
- **Standing entries, by exception.** The World mirrors no embodiment state — the motors, the camera frame, the head's pose are not entries — with one exception: the robot's people, as three entries, one per concept: who is present (`people_in_view`), who is inside the personal space (`personal_space`) and whom the head follows (`tracked_person`). None has a TTL, and each is rewritten only when its value changes. They are there because the agent holds the tracking Commands: to follow person 3 it must know, in the step where it decides, that person 3 is present and whom it follows already, which a one-shot event read from history cannot say; and an arrival whose trigger was dropped while a step was in flight is still visible in them. Any further standing entry needs the same case made.
- **Commands:** every activated capability's (`start_dictation` / `stop_dictation` from `hearing`, the body's action Commands), plus WICA's auto-registered `cancel_command`. The output Command, `say`, is not among them: it is written as a tag, not called, and doing nothing is the `<noop/>` tag, not a Command.
- **Persona:** whatever the config's `persona_file` names, read by the app and set on the agent (`set_persona_prompt`) — one file per embodiment ([prompts/computer.md](../prompts/computer.md), [prompts/reachy.md](../prompts/reachy.md), [prompts/naoqi.md](../prompts/naoqi.md)): who the agent is and the rules that hold whatever is activated. Both carry the same **self-knowledge rules** ("What you can do, and what you know"): the agent can do only what its Commands do — a request none of them covers is declined out loud, never pretended — and knows what it is doing only from the Commands it called, their results and the World, so it never claims an action (following a person, dictation) that none of them shows. Prompt rules, not guards. The robot persona adds the action rules its colliding Commands need ([reachy-embodiment.md](reachy-embodiment.md), "Persona"). **What states an ability is the capability's instructions, appended at startup** in the order of `activated` — the body's capabilities first, then the app's, then the page's: "How you speak" (`speech`, saying where the voice comes out), "How you move" with "Your emotions" (`robot_control`), "The people around you" (`people`), "Following a person" (`tracking`), "Dictation" (`hearing`), "Hand signs" (`hand_signs`), "Typed text" and, without `speech`, "Your replies are shown as text" (`page`). So a persona never describes a voice it does not have, hands it cannot see, emotions it cannot play, or a dictation it cannot take.

### Inputs are transient

The three inputs are **one-shot perceptions**, not standing state: the person *said* or *typed* something, a hand *showed* a sign. WICA renders the whole World into every step (`wica-framework/specs/agent.md`, "History"), so without care a step woken by something else — a `say` finishing, a command completing, a sign — would re-read the last utterance as if it were current, and a sign would read as held long after the hand relaxed. Two World mechanisms (`wica-framework/specs/world.md`) make each input observed once and then gone, with no app-side bookkeeping:

- **A TTL on each entry.** `speech_input` is registered with `ttl=SPEECH_INPUT_TTL` (**5 s**), `typed_input` with `ttl=TYPED_INPUT_TTL` (**5 s**) and each `hand_gesture_<n>` with `ttl=HAND_GESTURE_TTL` (**3 s**), each a module constant of the capability that owns the entry. The World resets the value to `None` that long after the update that set it — a reset that advances the entry's `id`, dispatches listeners (the World panel shows it clear) but **never triggers a step**. The step the input triggers observes it well within that window (the coalescing window is ~200 ms); a step started later does not. The TTL is also how long an input written while WICA's agent is in a step stays worth answering: the agent keeps its trigger for the step after, and it lapses once the TTL has reset the value.
- **`None` renders nothing.** Every input's `serialize_fn` returns an empty `Content` for `None` — nothing said yet or the utterance expired; no sign delivered yet, the hand dropped, or the sign expired — and WICA **omits** such an entry from the render, envelope included ("Omitting an entry" in world.md). So a prompt carries a `speech_input` block only in the step the utterance triggered, and a `hand_gesture_<n>` block only while that hand's sign is live; there is no "hasn't said anything" or "not showing a sign" placeholder. History keeps what was observed (each observation is its own snapshot), so the model still sees earlier utterances and signs in context, just not as current.

**What the prompt says.** Each line says what the app *perceived*, never more than the input knows: the mic cannot tell the person in front of the app from anyone else in the room, nor the camera whose hand it sees, and a wording that claimed it would be contradicted the moment it was wrong — the app hearing its own voice, a hand at the edge of the frame.

| Entry, value | Rendered |
|---|---|
| `speech_input`, an utterance | `You hear someone say: "<text>"` |
| `typed_input`, a typed line | `Someone typed: "<text>"` |
| `speech_input`, a `DictatedPassage` ([asr-bridge.md](asr-bridge.md)) | `Dictation is over. You heard this complete dictated passage: "<text>"` |
| `hand_gesture_<n>`, a sign | `Hand gesture detected on hand <n>: "<sign>".` |
| any of them, `None` | nothing |

The dictated passage says the dictation is over because the model otherwise read it as one more sentence of the note it had asked for.

An embodiment's entries follow the same rule — what was perceived, never more — in wordings that live with the embodiment that perceives ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`": a person *came into view*, never *the same person* or a name).

Two consequences are accepted by design: an utterance whose trigger arrives while a step is in flight is kept by WICA's agent for the step after, and lapses if that step does not start within the TTL (5 s; before the TTL existed, it lingered until the next unrelated step and was then answered late); and a sign the person keeps holding reads as no sign after 3 s until the hand changes, since `GestureInput` delivers changes only and never refreshes an unchanged value.

## What the user sees

Five panels. Three are WICA's reusable observability components from `wica.contrib.gradio` — each a **presenter** built over the `Wica` (subscribing to the instrumentation Events in its constructor) plus a **panel** function called inside the `gr.Blocks` that creates the components and owns the `gr.Timer` keeping them live; the camera, **ASR** and **Vision** are the app's own. **Conversation**, the camera, **ASR** and **Vision** are the *main* surface; **World state** and **Reaction** are *debug* surfaces, hidden by default behind a **"Show debug panels"** toggle — view-only state. The page is named after the body it was launched for — title `WICA Interaction — <display_name>`, heading "Talk to a WICA agent embodied in a `<display_name>`" — from `AppSystem.display_name`, which survives a failed `enter()` (the banner says why the body is absent). Only a config that never loaded has no body to name: the page is then plainly `WICA Interaction` / "Talk to a WICA agent".

**The layout**: after the heading and the banner, two tabs. **Interaction**, the page as it opens, top to bottom: the intro; full width, the **Latency** glance line and live timeline; then the main surface in two rows of two columns of equal width — **Conversation** on the left and, on the right, the body's **camera** with the typed-text box under it; then **ASR** on the left and **Vision** on the right; last, the **"Show debug panels"** toggle, and under it, hidden until ticked, **World state** and **Reaction** side by side on one line. **Latency**: the latency view's statistics, table of reactions and waterfall ([latency-view.md](latency-view.md), "What the page shows"). Sections are titled by a plain heading, not boxed in groups.

Main surface:

1. **Conversation** — `conversation_panel(TranscriptLog(wica, display_entry), height=CONVERSATION_HEIGHT)`, 640 px tall (the contrib's default, 420, showed too few reactions). Each closed `speech_input` shows on the input side as `🗣️ "text"`; each reasoning step is a collapsible **💬 reaction** group whose outputs are labelled by channel — **🗣️ say** (what the person heard; the hook titles the `say` execution by channel and shows the spoken text as the body), **💭 private text** (what the model wrote outside its tag, never heard), 🦾 other commands, **🚫 noop** (a reaction the model declined with `<noop/>`). Every Command item shows its **execution state live** — a spinner while it runs, then ✅ complete / ❌ failed / ⏹ cancelled with result and duration — so a `say` is visibly *in flight* for the real duration of the speech.
2. **ASR.** The speech pipeline made visible: the **ASR status** (`AsrBridge.status()`: running, dictating and which mode, and a `⚠️ capture:` tail when the embodiment reports a `mic_error`); the **voice activity** line, whether the engine's VAD hears speech right now (`status()["vad"]` — [asr-bridge.md](asr-bridge.md): `🟢 speech detected`, `⚪ no speech`, `⚠️ VAD failed` when everything passes ungated, or `— no VAD` for a recognizer that ends utterances itself), on the same timer; the **live segment text** (`AsrBridge.display_text`); a **"Stop dictation"** button; a **mute button** (below). The **typed-text box** (always visible) and its **Send** button sit under the camera, beside the Conversation.
3. **Camera and Vision.** What the body sees and knows. The **Vision** section opens with the **pipeline's readout** (`tick_vision`, on the ASR's timer), a few lines rather than one long line, so they read at a glance: first the camera feed's achieved rate (the robot's daemon-paced feed, or the paced webcam) and each stage's achieved rate next to its configured one, as a short list; then, under a `Hand signs` subheading, whether the gesture input runs and its cap, and a table with one row per hand slot — the hand's raw top label and score, and its last delivered sign; then a `⚠️ camera:` / `⚠️ error:` line of its own when the camera feed reports a failure or has stalled, or a stage errored — `_Vision off._` without a `GestureInput`; the body's **camera** from `embodiment.view()` ([embodiment.md](embodiment.md), "`view()` is display-ready") shows its frame as an image beside the Conversation, mirrored like a selfie, and the body's `status` Markdown follows the Vision line — on the computer the webcam (vision on), on the robot its camera with each detected face boxed and labelled `#<id>`, the head line and the people table ([reachy-embodiment.md](reachy-embodiment.md), "The page view"). `tick_view` polls the view on a `gr.Timer` of its own (0.2 s); with no body, or a frame not there yet, the image is empty and a one-line note in the Vision section says why (`_No body._`, `_No camera frame yet._` — the computer's webcam exists only with vision on). When vision is on, the section ends with the hand demo's **snapshot controls** (the folder box on one line, **Save detector snapshot** / **Save classifier snapshot** on the next, a status line) — [gesture-input.md](gesture-input.md), "`GestureInput`".

Debug surface (behind the toggle, at the bottom):

4. **World state (live)** — `world_state_panel(wica.world)`. With no agent there is no World; the panel's place holds a one-line note.
5. **Reaction** — `reaction_panel(ReactionLog(wica, display_entry))`: every reasoning step, auto-snapping to the newest, with **Prompt** and **Instrumentation** tabs.

**The `display_entry` hook** is the one place the app injects persona knowledge into the generic panels: `hand_gesture_<n>` → `✋ hand <n>: <sign>` / `✋ hand <n>: no sign`; a `say` execution → title `🗣️ say`, body the spoken `text`; anything else → `None` (the contrib's generic default). It is the person-facing counterpart of the `speech_input` `serialize_fn` in `app/system.py`, and the *same* hook goes to both presenters so transcript items and reaction labels agree. Nothing in it is embodiment-specific: a capability's entries are labelled by the `display_fn` each `InputEntry` carries, which `entry_display(system)` composes in front of `display_entry` — the hook `build_ui` hands the presenters (`speech_input` → `🗣️ "<text>"`, `typed_input` → `⌨️ "<text>"`; on the robot, `👤` the event, `👥` who is present, `📏` the personal space, `🎯` whom the head follows).

**Refresh cost.** Each contrib panel owns its own `gr.Timer` (0.2 s) and pushes only what changed (the transcript on a change signature, the Reaction panel on a new step, the World table whole each tick). The app owns three timers: the latency view's (it sends a part only when it changed, and reads its tab's parts only while that tab is open), the ASR panel's (it reads the bridge and the gesture input) and the camera's (`view()`, a frame encoded per tick — kept apart so an image never delays the live text). The debug toggle is **visibility only** — a hidden World panel keeps ticking; a shared/injectable timer is the contrib's deferral, not this app's.

**The banner.** When `system.missing` is non-empty the page opens with a banner listing its lines and a generic explanation: the app still opens, typed text drives the agent wherever its own key is set, and what each line means for the embodiment at hand (no body ⇒ nothing to speak or move through; a body with no voice ⇒ `say` stays wired and reports a TTS error — [embodiment.md](embodiment.md)). The shared page carries no body-specific wording: an offline-development hint is part of the embodiment's own error message (the robot appends `reachy.backend = "fake"` / `"sim"` to a failed connection — [reachy-embodiment.md](reachy-embodiment.md)), which the banner shows verbatim.

### The mute button

A button in the ASR panel mutes what the agent hears ([asr-bridge.md](asr-bridge.md), "Muting the microphone"). Its label says what a click does: **"Mute microphone"**, or **"Unmute microphone"** while muted. A click flips `AppSystem.mic.muted` and returns the new label and status at once; the ASR timer carries both to every other open tab, since the mute is the app's and not a tab's.

While muted, the ASR status line reads **"🔇 Muted: the agent hears nothing until you unmute"** ahead of the voice-activity line, which then shows "no speech". A capture error is reported ahead of the mute: a dead microphone is the more urgent fact. The button is shown only when `AppSystem.mic` is set: not without `hearing`.

### What the agent can do

A section of the Interaction tab, above the debug toggle: one row per capability the session holds or could not build, with what it gives and its state in plain words, a tick box per capability that can change, and the session's sentence when a change is refused. It follows changes made by the agent or another tab on a timer of its own ([activation.md](activation.md), "The page").

### With an external agent

The conversation and reaction panels are given the voice's name (`output_command_name=`), read from the session, since a `Wica` with an external agent has no agent of its own to read it from. The page says when an external agent runs, under its heading, by its type ([external-agent.md](external-agent.md), "The page").

An external agent that hears by itself (the realtime agent) stands for `hearing`: the speech panel's status line says so, shows the agent's `error()` when it stopped by itself, and the mute button drives the agent's own mute switch (its `mic`). The page's text-only output Command is not added when the agent plays its replies itself: the page asks the agent (`current_reply_mode` is `"audio"`), not the config, so an agent left to choose (`"auto"`) is read as it stands. A line the agent gives once started (`notice()`: replies nobody will hear) is in the banner as `Agent: …`.

### The agent's body

With several bodies, the Interaction tab shows **"The agent's body"** above "What the agent can do": one row per body with its state in plain words ("in use", "ready", "not ready", "getting ready…", "could not start: …", "not available: …"), and a choice with a button, "Use this body", which switches the agent's body as the person. The heading and the camera view follow the body in use. In "What the agent can do", a suspended capability reads "paused: <reason>" and another body's own "comes with <body>" ([embodiment-switch.md](embodiment-switch.md), "The page").

## Typed-text input

A text box under the camera, **always visible**, is the app's keyboard hatch into the agent: the `page` capability's input ([capability.md](capability.md), "`page`"). Submitting it writes the text to `typed_input` through the page's own `deliver`, guarded on a running agent: input before `start()` or after teardown, or with no agent, is dropped, not raised. It triggers one reasoning step like a closed ASR segment and shows in the transcript as `⌨️ "<text>"`. It needs neither the ASR engine nor an ASR key, so it is the path by which the app stays useful with only the agent key set, and the only way in without `hearing`. An **empty or whitespace line is ignored**. It shares the one-call-at-a-time limit with spoken input. `typed_input` is registered with `triggers_llm_call=True` and no trigger condition, so repeating the same text triggers again.

`AppSystem.submit_text(text)` is the page's handle on it: strips, drops empty, delivers through the page's producer (`typed`, the `page` capability's state).

## Wiring and lifecycle

The composition follows the demo's **build → UI → start → launch → close**. The capabilities are wired as the build adds them to the session ([session.md](session.md)): `Wica.init` takes no application callables, and WICA accepts the output Command, the Commands, the guards and the sections before and after `start()`. The UI comes before `start()` because its presenters subscribe to the agent's Events as they are built, so they see the first reaction. Nothing is bound late and nothing back-patched: every object is built after the ones it needs, and everything is wired before `start()`.

**0. The entry point — `wica_interaction.app.main:main`, the `wica-interaction` command.** One for every body. `wica-interaction check …` is the other form of the command: it reports on a file and starts nothing ([activation.md](activation.md), "The check that reports"). Otherwise it calls `run_app(description, load)` with its own `load(path, activated=None) -> tuple[WicaInteractionConfig, Embodiment]`: `WicaInteractionConfig.from_json_file(path, activated=…)`, the optional `--activated` file replacing the config's block ([configuration.md](configuration.md), "Loading"), then `config.embodiment()`, which constructs the body through the class the config names, found by entry point ([device.md](device.md), "Bodies a config can define"), with no I/O in the constructor. `run_app` takes a **required** `--config` (no default: the committed example files are templates to copy and adapt), calls `load`, degrades a `ValueError` into `_degraded_system(message)` (a do-nothing system carrying only the banner line), else `build_system(app_config, embodiment)`; then `_serve(system)`, which owns everything after the build (step 4). `run_app` keeps `load` as a parameter: it is the seam the lifecycle's tests drive with a fake body.

**1. Build — `build_system(config: WicaInteractionConfig, embodiment: Embodiment) -> AppSystem`.** Gradio-free; builds, *enters* and wires the system but starts nothing. Steps 2 and 4 to 6 below, the page's capability aside, are the library's `Session.from_config` ([session.md](session.md), "A session from a config"), which this function calls; they are listed here as the app sees them. It walks the capabilities as [capability.md](capability.md) ("Lifecycle") says, on a `Session`:

1. Create the session with a `LatencyCollector`: it owns the loop and starts its daemon thread (see "One event loop"). Each activated definition's `prepare` runs first ([capability.md](capability.md), "Capabilities a config can define").
2. **Enter the embodiment**. First each activated definition's `before_enter` is given the body, on the loop: what a capability written for the body hands it before it connects ([capability.md](capability.md), "Capabilities bound to a body"). Then `session.enter(embodiment)`, which runs `embodiment.enter()` on the loop: the body's own `connect()`, then each of its devices opened ([device.md](device.md), "The embodiment"), then `embodiment.start()`: what the body runs while it is the agent's ([embodiment.md](embodiment.md)). **Any** exception degrades to *no embodiment* — `missing` gets `<display_name>: <exc>`, and the embodiment is `None` from here on (typed text still drives the agent; nothing that needs a body is built) — its `display_name` is kept on the `AppSystem` all the same, for the page. After a successful enter, `embodiment.missing` (the per-component degrade lines gathered inside — the voice's key unset, a dependency absent, the emotion library unreadable) is appended to `missing`.
3. **The latency view's collection**, before the agent so its first spans are seen: `install_tracing(collector)`, which installs the OpenTelemetry SDK once per process and points it at this collector; an exporter the environment asks for and cannot be had is a `Latency: …` line ([latency-view.md](latency-view.md), "Installing the SDK").
4. **The capabilities**, in the order `activated` gives, each with the name of its prompt section: the body's (`config.body.capabilities`) from `embodiment.capabilities()`, their sections named `<body>.<capability>` (`reachy.speech`), since a definition may share a capability's name; then each activated definition, its section named after the definition, through its class's `from_definition(name, settings, BuildContext(…))`, which takes the body's device in each slot the capability needs, or the body itself for a capability written for it; such a capability is then added to the body (`add_capability`) and its section named after the body. One that raises is a `<name>: …` banner line; with no body, `hearing`, `hand_signs` and `speech` are not built. A definition the config set aside is not in the list ([device.md](device.md), "What is active"); the names are logged.
5. **The agent**: the persona file read (`cfg.persona_file`; none, an empty persona; an unreadable file is an `Agent: …` line and no agent), then `session.init_agent(cfg.wica, persona=<the file's text>)`: `Wica.init` on the loop, `set_persona_prompt`, `collector.attach(wica)`. `MissingSecretError`, any other `ConfigError` and `ImportError` (a missing provider extra) each degrade to an `Agent: …` line. No Events subscribed here.
6. **Each capability added**, in order, then `page` (`PageCapability(fallback=…)`, its text-only `say` the output while no capability with a voice is on, `fallback=False` when an external agent plays its replies itself; [activation.md](activation.md), "The fallback output"): `session.add(capability, section=…)` ([session.md](session.md), "The session"). Adding checks `requires` against what is already added (`<name>: needs <required>`), drops a second output with a banner line, and with an agent registers each `InputEntry` as declared with a `deliver` of its own (a closure writing `world.update(key, value)` for its declared keys only, another key logged and dropped, guarded on a running agent), registers its Commands and guards, adds its non-empty `instructions` as its prompt section (WICA places the sections after the persona, in the order added, and keeps them when the output Command recomposes the prompt), sets its output with `set_output_command` (setting it recomposes the system prompt to teach the `<say>` tag), and merges its effects into the latency collector's. A key, Command or section name already held drops that capability with a `<name>: …` banner line, whatever it had registered undone, and the rest of the app comes up. Without an agent, a capability is held for the page and nothing is registered. Every entry's `display_fn` lands on the `AppSystem`. Nothing is started here.

The returned `AppSystem` is a frozen snapshot: `session`, `loop`, `display_name`, `embodiment` (or `None`), `wica`, `capabilities` (the built ones, in order, each with its `deliver`, `None` without an agent), `input_displays` (key → `display_fn`), `missing`, `latency` (the collector; `None` without an agent), and what the page reads of the app's own capabilities, taken from their attributes: `bridge` and `mic` (the `HearingCapability`'s `AsrBridge` and the `MutableMic` it reads, the mute's handle; `None` without `hearing`), `gesture` (the `HandSignsCapability`'s `GestureInput`) and `typed` (the `PageCapability`'s producer, behind `submit_text`). `output` is the one output Command, the first capability's that carries one. Any component that failed to build is absent with its reason in `missing`.

**2. UI — `build_ui(system)` → `gr.Blocks`.** The UI **owns its presenters** — `TranscriptLog(system.wica, entry_display(system))` and `ReactionLog(system.wica, entry_display(system))`, each subscribing in its constructor, hence built after the system — lays out the page (title from `system.display_name`, the three contrib panels, the ASR panel with the Vision line, the typed-text hatch, the banner, the debug toggle) and returns the `gr.Blocks`. It wires nothing into the agent. Input widgets only touch `system.submit_text` / the `hearing` state; they never wire anything.

**3. Serve — `_serve(system)`: UI, start, launch, close.** It runs step 2, then `_start` and `blocks.launch()`, all three **inside** the one `try` whose `finally` runs `_shutdown`: `build_system` has already entered the embodiment (a robot session, a daemon the bridge spawned), so a raise *anywhere* after the build — the page failing to build, `wica.start()` / `asr_bridge.start()` — must still exit it and stop the loop. `_start` is `session.start()`: `wica.start()`, then each capability's producer `start(deliver)` scheduled onto the loop and awaited, in order (only with an agent, there being nothing else to consume what they deliver; one that raises is logged and stays silent, the next still starts); then `blocks.launch()`. `_shutdown` is `session.close()`, run on the Gradio thread once `launch()` returns (never from a sink, Command or Event subscriber — those run on the loop): `wica.close()`, then each producer's `stop()` on the loop, in reverse order (before the body stops: what a producer reads is the body's — the robot's camera feed and mic are the bridge's session's and reset when it stops, so the hand stages are joined and the mic pump cancelled while they are live), then `embodiment.stop()` and `embodiment.exit()` on the loop, then `loop.stop`; a second call does nothing. Each step runs **in isolation**, each loop hop bounded by a 5 s timeout: a step that raises or hangs is logged and the rest still run, so one failure cannot strand a media session or the loop thread.

The ordering rules this obeys, all from the contrib's contract: presenters after `Wica.init`; sink, output Command and Commands wired **before `start()`**; `world.update()` works only while running, so start before `launch()`; one `display_entry` hook for both presenters.

**One event loop — the app owns it; WICA and the embodiment adopt it.** A single asyncio loop runs the Agent, the ASR engine, and the embodiment's async verbs (`say`, the robot api, the mic pump). This is not optional: the `ASREngine` binds `asyncio.get_running_loop()` when it starts, and `say` and the action Commands run there as Commands. **`Wica` exposes no public accessor for the loop it creates**, so the app *owns* it — the session's `asyncio.new_event_loop()`, run in a daemon thread from the session's construction ([session.md](session.md)) — and injects it as `Wica.init(…, loop=loop)`; WICA adopts it and spawns no loop thread of its own. Coroutines are scheduled onto it with `run_coroutine_threadsafe` from the main/Gradio thread: `embodiment.enter()` and the producers' `start()` at startup, `stop_dictation()` from the Stop button, the producers' `stop()` and `embodiment.exit()` at teardown. The ASR callback runs on that loop and calls `world.update`, thread-safe and with no cross-loop hazard.

## Startup logs

A robot's simulator can take a minute to come up, and the page opens only once the build is done. Meanwhile the terminal says what is happening, part by part. `run_app` configures logging before it reads the file, through `app/logs.py` (`configure_logging(value)`, `value` the option's or the variable's); the library logs and never configures ([session.md](session.md), "What the session logs").

**The format** carries the time and the logger's name, so each line says which part it comes from:

```
12:56:31.373 INFO    wica_interaction.app: Loaded examples/configs/computer.json: body computer, 3 capabilities activated, 0 ready
12:56:31.374 INFO    wica_interaction.session: Preparing hand_signs
12:56:35.124 INFO    wica_interaction.session: Prepared hand_signs (3.8 s)
12:56:35.124 INFO    wica_interaction.session: Entering computer
12:56:35.141 INFO    wica_interaction.session: computer connected (0.0 s)
12:56:35.150 INFO    wica_interaction.session: Building speech (speech)
12:56:38.252 INFO    wica_interaction.session: Built speech (3.1 s)
12:56:38.996 INFO    wica_interaction.session: Building the agent (huggingface-hub, openai/gpt-oss-120b)
12:56:38.997 WARNING wica_interaction.session: Agent: environment variable 'WICA_HF_TOKEN' is not set
12:56:39.134 INFO    wica_interaction.app: Built in 7.8 s
```

`%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s`, the time as `%H:%M:%S`, on stderr.

**The default levels**: what we drive at INFO, what is noisy at WARNING.

| Logger | Level | Why |
|---|---|---|
| `wica_interaction`, `wica` | INFO | our own steps, and the agent's |
| `naoqi_bridge`, `naoqi_sim`, `naoqi_viewer`, `reachy_mini_bridge` | INFO | a robot or a simulator coming up: the step it is at during the minute it takes |
| `asr_engine`, `tts_engine`, `vision_modules` | INFO | a model downloaded or loaded |
| `asr_engine.engine` | WARNING | it logs every interim and final transcript at INFO; the page shows them |
| everything else (`httpx`, `websockets`, `gradio`, …) | WARNING | the root logger's level |

**`--log-level`**, or the `WICA_INTERACTION_LOG` variable when the option is not given, changes them. Its value is a comma-separated list of items:

- **a level** (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`, case ignored; `WARN` taken as `WARNING`) sets every logger of the table that is at INFO by default: `--log-level DEBUG` for detail, `--log-level WARNING` for a quiet terminal;
- **`<logger>=<level>`** sets one logger and its children: `--log-level naoqi_sim=DEBUG,asr_engine.engine=INFO`.

Items apply in order, a later one winning. A logger's name holds no `=`. A value that does not parse stops the command with a usage error naming the item and where the value came from (`--log-level: 'loud' is not a level …`, or `WICA_INTERACTION_LOG: …` when the option was not given), before anything is read. `wica-interaction check` logs nothing and takes no `--log-level`.

**Each line also names its component**, a body, a capability, the agent or the app, and the file says per component whether its lines go to this log, to a file of their own, or both ([logging.md](logging.md)).

**What `run_app` logs itself**, under `wica_interaction.app`:

- the file loaded, at INFO: the starting body with its type, how many capabilities are activated and how many ready; then, for each definition whose `config` extends, its place and its chain (`embodiments.naoqi extends presets/my-mac.json, then naoqi:sim-desktop`, [configuration.md](configuration.md), "`extends`");
- a file that fails to load, at ERROR, with the message the banner carries: the reason is in the terminal too, where the person who launched the app is looking;
- the build's end, with its total time, before the page is launched.

## Degraded start

Like the WICA demo, the app **opens even when something could not be built** and says what to fix, rather than crashing. Every failure lands as one line in `AppSystem.missing`, shown in the banner; the surviving components still work (typed text reaches the agent whenever the agent built). Nothing contacts a model, ASR or TTS provider, or a robot, without its prerequisite in place.

| Failure | Raised as | Caught in | Effect |
|---|---|---|---|
| Config file missing / invalid / unknown or old-shape key / a rule broken / bad block / unknown type / the body's extra not installed | `ValueError` from `WicaInteractionConfig.from_json_file` ([configuration.md](configuration.md)) | `run_app` | A do-nothing system carrying only the message; the UI opens with the banner and no agent. |
| The body unavailable (the robot cannot be connected) | any exception from `embodiment.enter()` | `build_system` | `embodiment = None`, banner `<display_name>: …`; no body capability, no `hearing`, no `hand_signs`; the page's text-only `say` is the output. |
| A component of the body (the robot's voice failing to build, audio-processing dependency absent, emotions unreadable, a device that fails to open) | recorded in `embodiment.missing` by `enter()` | merged by the session once the body is entered, before it starts ([session.md](session.md), "What the session logs") | That part degrades (the robot's `say` stays wired and reports the TTS error, `robot_control` without emotion names, `people` absent, the microphone raw, a slot left empty and the capability that needs it absent); the rest of the body is up. |
| Agent key env var unset | WICA `MissingSecretError` at `Wica.init` | `build_system` | `wica = None`; banner names the env var. The presenters are built over `None` (empty, nothing subscribed); the World panel's place shows a note; the capabilities are held but nothing is registered; ASR capture is not started. |
| Persona file unreadable, or any other WICA config error | WICA `ConfigError` (from the app's own persona read, or `Wica.init`) | `build_system` | `wica = None`; banner carries WICA's message. |
| Configured agent provider's extra not installed | `ImportError` at `Wica.init` | `build_system` | `wica = None`; banner says what to install. |
| A capability that fails to build: the ASR key unset, a module misconfigured, a provider extra missing (`hearing`); the voice's key unset or its provider extra missing (`speech`: the page's text-only `say` is then the output); any exception constructing `GestureInput` (`hand_signs`); any exception from a third-party capability's `from_definition` | raised by its class's `from_definition` (its constructor) | `build_system` | That capability absent, banner `<name>: …`; the ASR panel shows "stopped", typed text remains the way in. A model that fails to load *after* start shows on the Vision line's `⚠️ error:` tail instead. |
| A capability's `requires` not met | — | `session.add` | That capability absent, banner `<name>: needs <required>`. |
| A capability's key, Command or section name already held (another capability's, or twice in itself) | WICA `ValueError` | `session.add` | That capability absent, banner `<name>: …`, whatever it had registered undone; the rest of the app up. |

## Testing

Fast, deterministic, no browser/mic/camera/network/robot ([testing.md](testing.md)). The lifecycle tests in `tests/app/test_system.py` stand the real app up through the same Gradio-free steps `run_app` uses — `build_system(config, FakeEmbodiment(...))`, the config's `hearing` and `hand_signs` of the subclasses that fake only the recognizer and the hand models (`fake_hearing`, `fake_hand_signs`), with scripted capability types where a test needs one ([capability.md](capability.md), "Testing"), then a `TranscriptLog` (and, where a test reads prompts, a `ReactionLog`) the test builds itself, playing the UI's role, then `_start` — against WICA's scripted `fake` provider, and assert on the embodiment's recorded side effects (a `<say>` tag's body reaching its voice, a registered command routing back to it), on the presenters' `snapshot()`s (the transcript's input items, a typed line as `typed_input`, the 💭 item carrying the text outside the tag, a step's prompt carrying each capability's instructions in order, a capability's delivery reaching the prompt and waking the agent as its entry says), and on the degrade and teardown paths ([embodiment.md](embodiment.md), "Testing") — `_serve` included, with `build_ui` stubbed: a raise while building the page or while starting each still exits the body and stops the loop, and a Command name taken twice drops that capability with a banner line. `tests/app/test_logs.py` drives the logging setup `run_app` uses: the default levels of the table, a level and `<logger>=<level>` items applied in order, the variable used without the option and ignored with it, a bad item refused with its name (a logger name holding `=` among them), `CRITICAL` and `WARN` taken, a bad variable refused under the variable's name, the line format; and `run_app`'s own lines (`caplog`): the file loaded with its body and counts and each chain it extends, a file that fails to load at ERROR. The session itself is driven from code in `tests/test_session.py` ([session.md](session.md), "Testing"). `build_ui` itself is not driven (no browser); `tests/app/test_app_ui.py` covers `display_entry` and its composition with the capabilities' `display_fn`s (`entry_display`), the ASR status line (the muted status and both button labels included, a capture error ahead of the mute), the Vision line and the page's name (a live body, a body that failed to enter, no config) over a system with a fake embodiment. The three contrib panels are tested in WICA's own suite.

## Out of scope (v1)

- **Barge-in:** *talking over* the agent is handled only as a reaction — WICA drops a trigger only while a **model call** is in flight; `say` runs as a detached output, so speech that closes while `say` is *playing* starts a new step with the running `say` visible in the World, and the first is cut off only if that step speaks (or cancels it). (The mic hearing the app's *own* voice *is* handled, per embodiment.)
- **A word-by-word reveal on the page:** the voice streams, but the transcript shows a `say` item once its text is complete.
- **Persistence:** the World starts empty each run.

## Open questions

1. **Pausing the hidden World panel.** If three always-on timers ever prove costly, the fix is the contrib's deferred injectable `timer=`, not a local reimplementation. Deferred until measured.
2. ~~**Embodiment state in the UI.**~~ Answered on 2026-11-18 by the page's camera and the Vision section over `embodiment.view()`.
