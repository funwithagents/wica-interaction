---
code:
  - src/wica_interaction/naoqi/embodiment.py
  - src/wica_interaction/naoqi/robot_control.py
  - src/wica_interaction/naoqi/people.py
  - src/wica_interaction/naoqi/touch.py
  - src/wica_interaction/naoqi/view.py
  - src/wica_interaction/naoqi/config.py
  - src/wica_interaction/naoqi/app.py
  - prompts/naoqi.md
  - config.naoqi.example.json
tests:
  - tests/naoqi/fakes.py
  - tests/naoqi/test_embodiment.py
  - tests/naoqi/test_robot_control.py
  - tests/naoqi/test_people.py
  - tests/naoqi/test_touch.py
  - tests/naoqi/test_view.py
  - tests/naoqi/test_config.py
---

# NAOqi embodiment

**Status:** Implemented

## Purpose

The agent embodied in a robot that runs **NAOqi**, Aldebaran's robot software — a **Nao** or a **Pepper**: it speaks in the robot's own voice, listens through the robot's microphone, sees through its top camera, and acts — wakes its motors and rests them, stands and, on a Nao, sits, plays the reactions, dances and arm, hand and head movements installed on the robot, colours its eyes, follows a person with its head — through `naoqi-bridge`'s `NaoqiBridge`. It also perceives on its own: the **people** NAOqi sees in front of it, and a **touch** on its head. One implementation of the [Embodiment](embodiment.md) protocol, the third body after the [computer](computer-embodiment.md) and the [Reachy Mini](reachy-embodiment.md). Its persona is [prompts/naoqi.md](../prompts/naoqi.md). It runs as `wica-interaction-naoqi --config <file>`.

The package, the command and the config section are named after the software (`naoqi`), since that is what the bridge drives, the same way on either robot; what a person sees on the page is the robot the session found (`display_name`: `"Nao"` or `"Pepper"`).

**Which robot it is comes from the robot, never from the config.** The bridge reads it at the session's start (`bridge.robot_info`: the model, the body's type and version, the postures it can go to), and this body follows that data in three places, with no other branch on the model: the Commands it registers (no `sit_down` on a robot without a Sit posture), the persona's "Your body" section, and the name on the page. One config file, one persona file and one command serve both robots.

## What differs from the other bodies

The protocol holds as it is: nothing in the shared lifecycle changed for this body. Four things are its own:

| | Computer | Reachy Mini | Nao, Pepper |
|---|---|---|---|
| The voice | a `tts-engine` synthesizer, streamed | the bridge's `tts-engine` synthesizer, streamed | **NAOqi's own text-to-speech**, which takes whole texts: a reply is said one or more sentences at a time |
| Its own echo | cancelled in software, opt-in | cancelled in the robot's hardware | **not cancelled**: the recognizer is fed silence while the robot speaks |
| The motors | none | on, assumed on | **off at start**: the agent wakes the robot before it moves |
| Who is there | nothing | the bridge's own face detection | **NAOqi's people perception**, on the robot |

## Configuration

The file carries the shared sections (`wica`, `asr`, optional `vision` — [configuration.md](configuration.md)) plus one of this embodiment's own, parsed by `naoqi/config.py`'s `load_config(path) -> NaoqiConfig`:

```json
{
  "wica": { "agent": { "…": "…", "system_prompt_file": "prompts/naoqi.md" } },
  "asr": { "engine": { "…": "…" } },
  "naoqi": {
    "bridge": {
      "backend": "real",
      "robot": { "ip": "192.168.1.42" },
      "streams": { "audio": { "enabled": true, "channel": "front" }, "cameras": { "top": { "enabled": true, "resolution": "qvga", "fps": 10 } } },
      "perception": { "people": { "enabled": true } },
      "awareness": { "enabled": false, "engagement_mode": "SemiEngaged", "tracking_mode": "Head" }
    },
    "voice": { "language": "English" },
    "hearing": { "while_speaking": false, "resume_after_s": 0.5 }
  },
  "vision": { "enabled": true }
}
```

```python
@dataclass
class NaoqiConfig:
    app: AppConfig  # the shared sections
    bridge: NaoqiBridgeConfig
    voice: VoiceConfig  # language
    hearing: HearingConfig  # while_speaking, resume_after_s
```

- **`naoqi` wraps the bridge's config, as the bridge's own servers do** (`{"bridge": …, "server": …}` there). `bridge` is handed whole to `NaoqiBridgeConfig.from_dict`: every field, default and validation rule is the bridge's own (`naoqi-bridge/specs/config.md`), so the block copies to and from a bridge server's config. The Reachy section is the bridge's config itself because that bridge holds the voice; here the app needs two settings the bridge has no place for, and a second top-level section for one body would break "one section per body".
  - `backend` — `"fake"` (the bridge's default: an in-process stand-in, no robot), `"sim"` (naoqi-sim: Aldebaran's NAOqi in Docker, a Nao on 2.1 or 2.8 and a Pepper on 2.5, started or borrowed by the bridge) or `"real"` (a Nao or a Pepper at `robot.ip`).
  - `streams`, `perception`, `awareness`, `sim`, `viewer` — the bridge's.
- **The streams this body cannot run without are switched on whatever the file says** (`with_required_streams`): the microphone always, since it is the app's only ear; the top camera when `vision.enabled`, since the hand signs read it. A stream the file left off is switched on with an `INFO` log, its other fields (`channel`, `resolution`, `fps`) kept. Rejecting the file instead would make a working config depend on a switch whose only valid value is `true`.
- **People perception is the file's switch**: `bridge.perception.people.enabled` decides whether the robot sees people (the input, the tracking Commands, the persona section). It costs the robot its camera processing, so it is not forced; the template turns it on.
- **`voice.language`** — the robot's text-to-speech language (`"English"`, `"French"`, whatever the robot has installed), set at `enter()`; `null` or absent keeps the one the robot is set to.
- **`hearing`** — what the recognizer is fed while the robot speaks ("The microphone" below): `while_speaking` (default `false`) and `resume_after_s` (default `0.5`, a number ≥ 0).

An absent `naoqi` section is the bridge's default, the offline `fake`. A `sim` backend needs the `naoqi-sim` extra installed, or the config fails to load naming it (the bridge's rule). The bridge's errors are its `ConfigError`, a `ValueError` subclass, so `load_config`'s one error type holds. Any top-level key outside `wica`/`asr`/`vision`/`naoqi` is rejected, another body's section included.

## `NaoqiEmbodiment`

```python
class NaoqiEmbodiment:
    display_name: str  # "NAOqi robot" until enter(), then "Nao" or "Pepper"

    def __init__(
        self, config: NaoqiConfig, *, bridge: NaoqiBridge | None = None
    ) -> None: ...
```

Construction keeps the config (and the injected bridge, a test's). `enter()`, awaited on the app loop:

1. **The one `NaoqiBridge`.** `NaoqiBridge(config.bridge)`, then `await bridge.start()`: on `sim` the simulator is started or borrowed first, then the robot is connected (one attempt, bounded by `robot.connect_timeout_s`), the streams opened and the catalog read. Any exception propagates out of `enter()` — the "no embodiment" degrade of [embodiment.md](embodiment.md). On a backend that needs something outside the process (`real`, `sim`) it is re-raised as a `RuntimeError` whose text is the original message (the bridge's, which says what to do: start Docker, build the images, check the address) plus how to develop with no robot; on `fake` it propagates untouched.
2. **The voice's language**, when configured: `bridge.set_tts_language(language)`. A failure (a language the robot has not installed) is `missing` `TTS: language '<name>' unavailable: …`; the robot speaks in the language it was set to.
3. **The mic**: `RobotMicSource(bridge, gate)`.
4. **The catalog**: what this robot can play, read from the bridge once (`get_expressive_reaction_types()`, `get_dance_behaviors()`, `get_body_action_behaviors()`), given to `RobotControl`.
5. **The inputs**: `PeopleInput(bridge)` when people perception is on; `TouchInput(bridge)` always.

The members:

- **`voice`** — the bound `say` below, always.
- **`mic`** — the `RobotMicSource`; **`mic_error`** — its `capture_error`.
- **`camera(fps=…)`** — `RobotCameraFeed(bridge)`; `fps` is ignored (the feed runs at `streams.cameras.top.fps`).
- **`commands()`** — `RobotControl.commands()`, below.
- **`inputs()`** — the people input when it is up, then the touch input.
- **`prompt_addendum`** — `moves_prompt_section()` (what the robot can play), then `people_prompt_section()` when it sees people, then `touch_prompt_section()`.
- **`effects()`** — `{}`: the bridge publishes no stamp of the robot's first sound or first motion, so the latency view takes each Command's effect to start when the Command does ([latency-view.md](latency-view.md)). Open question 3.
- **`view()`** — `robot_view(bridge)`, below.
- **`exit()`** — `await bridge.stop()`: the streams, the robot connection, and the simulator when the bridge started it.

### `say`

```python
async def say(self, text: OutputStream) -> str:
    """Your voice: spoken aloud to the person, in the robot's own voice."""
```

A non-raising wrapper over `bridge.say`, NAOqi's animated speech: the robot's own synthesizer, with the small gestures NAOqi adds. No `tts-engine` voice is involved: the bridge has no way to play a client's audio on the robot, and the robot's voice is part of what a Nao is.

- **Sentence by sentence.** `bridge.say(text)` takes a whole text and returns once it was spoken, so the tag's body, cleaned by `speakable` ([embodiment.md](embodiment.md), "What reaches a TTS is sayable"), is cut into sentences as it is written (`speak_in_sentences`): the **first sentence is said as soon as it is complete**, and each time the robot finishes, **every sentence written meanwhile is said in one call** — so speech starts on the first sentence, and the rest comes in as few, as long calls as the model's pace allows, since each call is one breath of the robot's voice. A sentence ends at `.`, `!`, `?` or `…` followed by whitespace; the text left when the tag closes is said whatever it ends on.
- **The contract** is every voice's: `"OK"` once everything was spoken; a tag with nothing sayable answers `"TTS error: text must not be empty"` without touching the robot; any exception from the bridge maps to `"TTS error: <message>"`. Cancelling the output's task cancels the `bridge.say` in flight, which stops the robot's speech before the cancel returns (the bridge's guarantee) and drops the sentences not yet said.
- **The gate.** `say` holds the `SpeechGate` closed for its whole duration (next).

### The microphone: `RobotMicSource` and the `SpeechGate`

`RobotMicSource` is the `AudioSource` the ASR engine drains: one subscriber of the bridge's mic feed (`bridge.audio_input()`), every chunk in order, int16 mono at `bridge.mic.sample_rate` (16 kHz), declared as its `audio_format`. Synchronous, restartable `start()` / `stop()`, a bounded drop-oldest queue (60 chunks, about 5 s of NAOqi's 85 ms buffers), a stream that raises or ends on its own kept as `capture_error` — the Reachy source's design ([reachy-embodiment.md](reachy-embodiment.md), "`RobotMicSource`").

**A Nao hears itself, and nothing cancels it.** Its microphones pick up its loudspeakers, and NAOqi has no echo canceller for a client's recognizer; the computer's canceller ([audio-processing.md](audio-processing.md)) needs the played audio as a reference, which NAOqi's synthesizer does not give. Left alone, the robot's reply comes back as a `speech_input` and the agent answers itself. So the embodiment does what NAOqi's own speech recognition does: **it stops listening while the robot speaks.**

```python
class SpeechGate:
    def __init__(
        self, resume_after_s: float, *, enabled: bool = True, clock=time.monotonic
    ) -> None: ...
    def speaking(self) -> ContextManager: ...  # the robot speaks for the block
    @property
    def closed(self) -> bool: ...  # speaking, or within resume_after_s of the last word
```

- While the gate is closed, the mic source passes each chunk on **as silence of the same length**: the recognizer keeps a continuous stream, as with the page's mute ([asr-bridge.md](asr-bridge.md), "Muting the microphone"), and never hears the robot.
- The gate closes at the first word of a `say` and reopens `hearing.resume_after_s` (0.5 s) after its last: the loudspeakers' tail and the audio still on its way from the robot.
- `hearing.while_speaking: true` leaves the gate open: for a robot whose voice is muted, or to try a recognizer that copes with the echo.
- **The cost is spoken barge-in**: what the person says while the robot speaks is lost. The persona says so (replies short, room left for the person), and the two interruptions that still work are named there: a hand sign (`stop`), and a touch on the head.
- The gate covers the voice only. A reaction or a dance plays its own sound, which the recognizer hears; none of them is speech, and a recognizer rarely makes words of them. Open question 2.

### `RobotCameraFeed`

The `CameraFeed` ([gesture-input.md](gesture-input.md), "Frames come from the embodiment") over `bridge.cameras["top"]`: `latest()` and `published_count` forward to the bridge's feed, whose `CameraFrame` (`frame_id`, `ts`, a BGR `image`) is a `FrameLike` as it stands; `open()` / `close()` are no-ops, since the feed's lifecycle is the session's; `capture_error` is always `None` (a camera that goes quiet shows through the gesture input's stall line). The bottom camera is not used.

A Nao's camera over Wi-Fi delivers a few frames a second at QVGA, 10 over Ethernet (`naoqi-bridge/docs/reference/backends.md`); the hand stages pace themselves on what arrives.

## `RobotControl` — the action commands

```python
class RobotControl:
    def __init__(
        self,
        bridge: NaoqiBridge,
        *,
        reactions: Sequence[str] = (),
        dances: Sequence[str] = (),
        body_actions: Sequence[str] = (),
        tracking: bool = False,
        awareness: AwarenessSettings | None = None,
        robot: RobotInfo | None = None,
    ) -> None: ...
    def commands(self) -> tuple[Command | Callable[..., Any], ...]: ...
```

| Command | Bridge verb | Needs the motors |
|---|---|---|
| `wake_up()` | `wake_up()` | — |
| `rest()` | `rest()` | — |
| `stand_up()` | `stand_up()` | yes |
| `sit_down()`, on a robot with a Sit posture | `sit_down()` | yes |
| `set_eyes_color(color)` | `change_eyes_color(color)` | no |
| `play_reaction(name)` | `expressive_reaction(name)` | yes |
| `dance(name)` | `dance(name)` | yes |
| `body_action(name)` | `body_action(name)` | yes |
| `start_tracking(person=None)`, `stop_tracking()` | `start_awareness(…)`, `stop_awareness()` | no (the head moves only with them on) |

- **The robot decides whether it sits.** `sit_down` is registered when the robot's postures include `Sit`, or when it named none (the read failed: NAOqi's own answer then decides). A Pepper has no Sit posture, so it has no `sit_down`; called all the same, the bridge refuses it by name (`NotSupportedError`) before anything moves, and the Command answers that message.
- **The catalog decides what is registered.** `play_reaction`, `dance` and `body_action` are each registered only when the robot has something of that kind, as a `Command` whose description lists the valid names; a simulated robot has reactions and nothing else, a stock Nao or Pepper all three. A body action is an arm, hand or head movement (raise an arm, open a hand, nod). The names are also seeded into the persona (`moves_prompt_section`, "What you can play"), so there is no listing Command to spend a turn on. A name the catalog does not hold answers the valid ones, without a call to the robot. Apps (`run_app`) are not exposed: an app takes the robot over, speech included (open question 4).
- **Non-raising.** A verb that moves the body with the motors off (`MotorsOffError`) answers `"Can't do that: the motors are off. Call wake_up first."`; any other failure `"<verb> failed: <message>"`; success a short confirmation. Each awaits its verb to the end, so the Command stays `running` for the move's duration and cancelling it stops the move (the bridge's guarantee).
- **The motors are the agent's, and off at start.** A robot at rest has its motors off, and waking it makes it stiffen and get up (a Pepper straightens to its full height, which takes about 16 s on the simulator): the app never does that on its own, at `enter()` or before a move. **A Pepper at rest leans forward with its head down, so its camera sees the floor**: it perceives no person and no hand sign until the agent wakes it, which its "Your body" section says (open question 5). The persona tells the agent to wake up before it moves and not to wake up just to talk; the precondition message is the recovery. This is the opposite of the Reachy persona ("assume the motors on"), because the body's normal state is the opposite.
- **Tracking is NAOqi's basic awareness**, registered only when the robot sees people. `start_tracking(person)` engages that person, held on them (`engagement_mode: "FullyEngaged"`); `start_tracking()` lets awareness choose, in the config's `bridge.awareness.engagement_mode`; both use the config's `tracking_mode`. The agent says *whether* and *whom*, the config *how*. A person no longer present (the bridge's `ValueError`) answers `"Can't follow person <n>: they are not in view."`. With the motors off awareness starts all the same and the head does not move; the Command's description says so.
- **Not agent-facing:** breathing, the gestures NAOqi adds to speech, Autonomous Life.

## People: `PeopleInput`

The people in front of the robot, delivered through `inputs()` ([embodiment.md](embodiment.md), "`inputs()` is the mirror of `commands()`"), read from `bridge.people` (NAOqi's people perception) and `bridge.awareness` (whom the head follows). It is the Reachy input's design ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`") over another perception, with what NAOqi does not give left out:

| Entry | Kind | Wakes the agent | Rendered (examples) |
|---|---|---|---|
| `person_event` | transient (`PERSON_EVENT_TTL`, 2 s), `tuple[PersonChange, ...]` | on a change that `wakes`: the tracked person leaving, a person arriving (or present at start) while nobody is tracked | `A person came into view: person 3, about 1 m away, in front of you.` · `Person 3, whom your head was following, left your view.` |
| `people_in_view` | standing, `tuple[PersonInView, ...]` | never | `In view: person 3 (about 1 m away, in front of you).` · `Nobody is in view.` · omitted while people perception is off |
| `tracked_person` | standing, a `TrackedPerson` | never | `Your head is following person 3, as you chose.` · `Your head will turn to whoever draws your attention; it follows nobody yet.` · `You are not following anyone with your head.` |

- **The same wake rule as the Reachy**, for the same reason: only what concerns whom the robot attends to wakes the agent. An arrival while it follows someone, and a person it does not follow leaving, change `people_in_view` only.
- **Where a person is.** The side from the person's position in the robot's frame (NAOqi's y points to the robot's left): beyond 0.3 rad to a side is `to your left` / `to your right`, else `in front of you`; the distance NAOqi estimates, rounded as it is said. Relative to the robot's body, not its head.
- **No personal space.** NAOqi has engagement zones, which the bridge does not read. Deferred with them.
- **Departures.** Only `"left"` (NAOqi forgot the person) of the tracked person is an event; `"reset"` and `"stopped"` are not.
- **A number is NAOqi's id while it perceives someone.** On a Nao a person who moves around may come back under a new one, which then reads as a departure and an arrival: with the head following them, the agent is woken for both. Open question 1.
- **The standing entries** are re-rendered on every report and once a second, and written only when the value changed. Events written within `EVENT_JOIN_S` (0.5 s) are joined. An event is written inside a perception span from the report's time ([latency-view.md](latency-view.md)).

## Touch: `TouchInput`

A Nao's head has three tactile sensors (front, middle, rear); the bridge re-emits each press and release on `bridge.on_touch`, on the app loop.

| Entry | Kind | Wakes the agent | Rendered |
|---|---|---|---|
| `touch_event` | transient (2 s), a `Touch` (`places`, `touch`) | on a new touch | `Someone touched the front of your head.` · `… the front and the top of your head.` · `… your whole head.` |

- A **press** is a touch; a release is nothing.
- **A stroke is one touch**: presses within `TOUCH_JOIN_S` (1 s) of the previous one are appended to it and do not wake the agent again.
- **What it is for**, in the persona's "Touch" section: attention or affection, answered briefly; and, since the robot hears nothing while it speaks, **the way a person interrupts it** — touched while speaking or playing something, the agent cancels it and says so. This is a persona rule, not a guard: the touch is an input like the others, and what to do with it is the agent's.
- Always on: the bridge subscribes to touch at no cost, on every backend.

## The page view

`robot_view(bridge, people=…)`, from `naoqi/view.py`, one read of what the bridge already published:

- **The frame** — the top camera's newest image through `display_frame`, mirrored. No face is boxed: NAOqi's people perception gives a person's place around the robot, not a box in the image. Without the camera (vision off), no frame.
- **The status** — `**Robot:** Pepper (body 1.1.0)`, from `bridge.robot_info` (the model, else NAOqi's own name for the body; nothing for a robot that does not say, or outside a session); `**Posture:** Stand` (or `moving to Sit`), from `bridge.posture`; then, when the robot sees people, a **head line** (`follows #3, pinned`, `watching`, `tracking off`) and a **people table**, one row per person present: `#id` (`●` on the one the head follows), `seen`, where.

## Entry point

`wica_interaction.naoqi.app:main` — `wica-interaction-naoqi` in `[project.scripts]`, the two-line shape of the other bodies: `load_config`, `NaoqiEmbodiment(config)`, `run_app`.

`config.naoqi.example.json` is a template to copy and point at a robot: the `real` backend at a placeholder address, the microphone and the top camera on, people perception on, awareness left to the agent, English, vision on. The simulator is one block away (`"backend": "sim"` and a `sim` block, with the `naoqi-sim` extra); the template cannot be it, because a `sim` config loads only where that extra is installed, and the default development environment holds the other robot's simulator ([project.md](project.md), "Two simulators, one at a time").

## Persona

[prompts/naoqi.md](../prompts/naoqi.md): the voice and mind of a humanoid robot, written for either robot; which one it is is appended at startup as **"Your body"** (`body_prompt_section`, from the model the robot reports: a Nao's size and legs; a Pepper's size, hands, wheels and tablet it has no command for, that waking takes a while, that at rest it sees only the floor, and that it cannot sit). A robot that does not say which it is gets no such section. Beyond the shared voice and dictation rules, it carries what is this body's:

- **While you speak, you hear nothing**: replies short, and how a person can still interrupt.
- **The motors are off at start**: `wake_up` before moving, `rest` to finish, never woken just to talk.
- **What it can play** is listed further down (the seeded section); a reaction is kept for a real moment, a dance for when it is asked.
- The shared **self-knowledge rules** and the **one-body rules** (no two colliding actions in a turn; order across turns; a spoken answer to every request), worded for this body: speech collides with a reaction or a dance, a change of posture with anything else that moves it.

The body section, what it can play, and the people and touch sections are appended at startup, as the hand-signs section is.

## Testing

`tests/naoqi/` — the bridge's own `fake` backend (no robot, no `qi`, no Docker), whose robot records every command in NAOqi's terms, starts with its motors off, serves a fixed catalog and lets a test raise NAOqi's events:

- **Config:** the `bridge` block is the bridge's config; an absent section is the fake with the app's defaults; the microphone is switched on whatever the file says and the top camera follows vision, their other fields kept; a malformed section is a `ValueError` naming the field; another body's section is rejected; the committed template loads.
- **Enter / members:** the name is the family's before `enter()` and the robot's after; on a fake that says it is a Pepper, the name, no `sit_down`, the body section and the page's robot line; construction does no I/O; `enter()` starts the bridge and wires every member; with people perception, the people input, the tracking pair and the persona section; the language is set on the robot; a robot that cannot be reached raises with the offline hint; `exit()` stops the bridge.
- **`say`:** a streaming output Command named `say`; the cleaned text reaches the robot and `say` answers `"OK"`; nothing sayable answers the empty error without a call; a failing voice is a readable `TTS error`; the first sentence is spoken before the tag closes; a cancel stops the robot's speech; sentences written while the robot speaks are said in one call; a sentence is cut only where it ends.
- **The microphone:** the gate closes while speaking and reopens after the delay; the source declares the robot's format and passes its audio on; while the robot speaks the recognizer receives silence of the same length, and the audio again after; a session that ends under the source is a `capture_error`.
- **The camera:** the adapter forwards the bridge's feed and never stops it; a sign on the fake's frames reaches the gesture input.
- **`RobotControl`:** a Pepper has no `sit_down`, is told its body and that it cannot sit, and a `sit_down` called all the same is refused by name with nothing sent; a robot that does not say which it is keeps every Command; the Commands follow the catalog and name what it holds; a move with the motors off answers the fix and sends nothing; a posture not reached is a readable failure; playing runs the catalog's behavior, an unknown name lists the valid ones; the eyes need no motors; tracking is registered only when the robot sees people, starts awareness in the config's modes, pins a person present, refuses one who is not, and stops.
- **`PeopleInput`:** the three entries and which wakes; the empty room at start; an arrival with nobody tracked; someone already there; no event once someone is followed; the followed person leaving; a person nobody follows leaving; two arrivals joined; a move rewriting the standing entry only when its words change; perception switched off; `stop`. The wordings as pure functions.
- **`TouchInput`:** a press is one waking event, a release none; a stroke is one touch, a later press a new one; the wordings.
- **The page view:** the top camera mirrored, the posture line; no camera; the people table and the head line.

The live tier runs the real app on a naoqi-sim: a Nao on NAOqi 2.1 and 2.8, a Pepper on 2.5 ([e2e.md](e2e.md), "The NAOqi embodiment").

## Open questions

1. **A person who changes number.** NAOqi may give someone who moves a new id; with the head following them the agent is woken twice, a departure then an arrival. Joining the two (a departure followed within a second or two by an arrival at the same place is nobody leaving) needs a measure on a Nao first.
2. **Barge-in by voice.** Fed silence while it speaks, the robot cannot be interrupted out loud. What would lift it: the played audio as a canceller's reference (NAOqi does not give its synthesizer's), a voice played by the app on the robot (the bridge has no audio output), or a recognizer robust to the robot's own voice. The sounds of reactions and dances are not gated either.
3. **The latency view's effect.** The bridge has no OpenTelemetry stamps: a reply's measure stops when `say` starts, not at the robot's first sound. NAOqi raises `ALTextToSpeech/TextStarted`; a stamp there is a change for the bridge.
4. **Apps.** The bridge's `run_app` runs an installed application, which speaks and listens by itself; whether the agent may hand the robot over, and how it gets it back, is not designed.
5. **A wake-up of the app's own.** `wake_up` at `enter()` behind a config switch would save the agent a turn; it moves a robot nobody asked to move. It matters more on a Pepper, which sees nobody until it is awake: a person who walks up to a resting Pepper is not announced, and has to speak first. Deferred until asked for.
6. **Touch elsewhere.** A Nao also has hand and foot sensors, a Pepper hand sensors and bumpers, which the bridge does not read.
7. **What a Pepper has more.** Its wheels, its tablet and its hand-to-hand gestures (a handshake, a high-five) have no verb in the bridge, so no Command here; the persona says it stays where it is. A Nao v6 on a real robot is not verified by the bridge yet.
