---
code:
  - src/wica_interaction/embodiments/naoqi/embodiment.py
  - src/wica_interaction/embodiments/naoqi/robot_control.py
  - src/wica_interaction/embodiments/naoqi/people.py
  - src/wica_interaction/embodiments/naoqi/touch.py
  - src/wica_interaction/embodiments/naoqi/view.py
  - src/wica_interaction/embodiments/naoqi/config.py
  - prompts/naoqi.md
  - examples/configs/naoqi.json
  - src/wica_interaction/embodiments/naoqi/presets/robot.json
  - src/wica_interaction/embodiments/naoqi/presets/sim-desktop.json
  - src/wica_interaction/embodiments/naoqi/presets/sim-headless.json
tests:
  - tests/embodiments/naoqi/fakes.py
  - tests/embodiments/naoqi/test_embodiment.py
  - tests/embodiments/naoqi/test_robot_control.py
  - tests/embodiments/naoqi/test_people.py
  - tests/embodiments/naoqi/test_touch.py
  - tests/embodiments/naoqi/test_view.py
  - tests/embodiments/naoqi/test_config.py
---

# NAOqi embodiment

**Status:** Implemented

## Purpose

The agent embodied in a robot that runs **NAOqi**, Aldebaran's robot software — a **Nao** or a **Pepper**: it speaks in the robot's own voice, listens through the robot's microphone, sees through its top camera, and acts — wakes its motors and rests them, stands and, on a Nao, sits, plays the reactions, dances and arm, hand and head movements installed on the robot, colours its eyes, follows a person with its head — through `naoqi-bridge`'s `NaoqiBridge`. It also perceives on its own: the **people** NAOqi sees in front of it, and a **touch** on its head. One [Embodiment](embodiment.md), the third body after the [computer](computer-embodiment.md) and the [Reachy Mini](reachy-embodiment.md): two [devices](device.md), its microphone and its top camera, and five [capabilities](capability.md) only it can provide, `speech`, `robot_control`, `people`, `tracking` and `touch`. Its persona is [prompts/naoqi.md](../prompts/naoqi.md). It is the body of a config whose `embodiments` definition has `"type": "naoqi"`, run by the one command, `wica-interaction --config <file>`.

The package and the body type are named after the software (`naoqi`), since that is what the bridge drives, the same way on either robot; what a person sees on the page is the robot the session found (`display_name`: `"Nao"` or `"Pepper"`).

**Which robot it is comes from the robot, never from the config.** The bridge reads it at the session's start (`bridge.robot_info`: the model, the body's type and version, the postures it can go to), and this body follows that data in three places, with no other branch on the model: the Commands `robot_control` holds (no `sit_down` on a robot without a Sit posture), its "Your body" section, and the name on the page. One config file and one persona file serve both robots.

## What differs from the other bodies

The `Embodiment` class holds as it is: nothing in the session changed for this body. Four things are its own:

| | Computer | Reachy Mini | Nao, Pepper |
|---|---|---|---|
| The voice | the `speech` capability, a `tts-engine` synthesizer over its speaker, streamed | its own `speech`, the bridge's `tts-engine` synthesizer, streamed | its own `speech`, **NAOqi's own text-to-speech**, which takes whole texts: a reply is said one or more sentences at a time |
| Its own echo | cancelled in software, opt-in | cancelled in the robot's hardware | **not cancelled**: the recognizer is fed silence while the robot speaks |
| The motors | none | on, assumed on | **off at start**: the agent wakes the robot before it moves |
| Who is there | nothing | the bridge's own face detection | **NAOqi's people perception**, on the robot |
| What it feels | nothing | nothing | **a touch on its head**, its `touch` capability |

## Configuration

The body is one definition under `embodiments` ([configuration.md](configuration.md), "`embodiments`"), its `config` parsed by `embodiments/naoqi/config.py`'s `from_definition`, which `NaoqiEmbodiment.parse` calls when the file loads:

```json
{
  "persona_file": "prompts/naoqi.md",
  "wica": { "agent": { "…": "…" } },
  "embodiments": {
    "naoqi": {
      "type": "naoqi",
      "config": {
        "extends": "naoqi:robot",
        "bridge": {
          "robot": { "ip": "192.168.1.42" },
          "state": { "awareness": { "enabled": false, "engagement_mode": "SemiEngaged", "tracking_mode": "Head" }, "restore_at_stop": false },
          "exclusive": { "kinds": ["app"] }
        },
        "voice": { "language": "English" }
      }
    }
  },
  "capabilities": {
    "hearing": { "type": "hearing", "config": { "…": "…" } },
    "hand_signs": { "type": "hand_signs", "config": { "…": "…" } }
  },
  "activated": {
    "embodiment": {
      "name": "naoqi",
      "devices": ["microphone", "camera"],
      "capabilities": ["speech", "robot_control", "people", "tracking", "touch"]
    },
    "capabilities": ["hearing", "hand_signs"]
  }
}
```

```python
@dataclass
class NaoqiConfig:
    name: str  # the definition's name
    bridge: NaoqiBridgeConfig
    capabilities: tuple[str, ...]  # the activated ones of its catalogue, in order
    devices: tuple[str, ...]  # the activated devices
    voice: VoiceConfig  # language
    microphone: MicrophoneConfig  # while_speaking, resume_after_s
    slots: Mapping[str, type[Device]]  # the activated devices, with their kinds
```

- **The `config` wraps the bridge's config, as the bridge's own servers do** (`{"bridge": …, "server": …}` there). `bridge` is handed whole to `NaoqiBridgeConfig.from_dict`: every field, default and validation rule is the bridge's own (`naoqi-bridge/specs/config.md`), so the block copies to and from a bridge server's config. The Reachy Mini's `config` is the bridge's config itself because that bridge holds the voice; here the body needs two settings the bridge has no place for.
  - `backend` — `"fake"` (the bridge's default: an in-process stand-in, no robot), `"sim"` (naoqi-sim: Aldebaran's NAOqi in Docker, a Nao on 2.1 or 2.8 and a Pepper on 2.5, started or borrowed by the bridge) or `"real"` (a Nao or a Pepper at `robot.ip`).
  - `streams`, `perception`, `state`, `exclusive`, `sim`, `viewer` — the bridge's. `state` is the robot's state the bridge sets when it starts and puts back when it stops ("The robot's state" below). `exclusive` names what plays alone, by kind or by NAOqi name, ("Exclusive behaviors" below); empty, the bridge's default, nothing does.
- **The bridge's config is never rewritten from what is activated; what it does not run is refused**, the rule of every body ([reachy-embodiment.md](reachy-embodiment.md), "Configuration"). In the bridge's config every stream and perception is off by default, so `from_definition` raises a `ValueError` naming the field to set for: the `microphone` device without `bridge.streams.audio.enabled`, the `camera` device without `bridge.streams.cameras.top.enabled`, `people` without `bridge.perception.people.enabled`. The reverse is allowed: a stream or a perception the bridge runs and nothing activated reads. (Until 2026-12-15 the loader switched the two streams on itself; one switch per thing, written where the bridge reads it, replaced that.)
- **On the simulator, an input the agent reads must be fed.** naoqi-sim feeds the robot's microphones and its top camera from nothing by default (`audio_input.source` and `video_input.top.source` are `"none"`), and a silent microphone says nothing about why. With `bridge.backend: "sim"` and a sim the bridge starts (`bridge.sim.spawn` other than `"never"`), `from_definition` refuses:
  - the `microphone` device when the sim's `audio_input.source` is `"none"`: set `bridge.sim.config.audio_input.source` to `"mic"` (the computer's microphone) or `"fake"` (what code plays into it);
  - the `camera` device when `video_input.top.source` is `"none"`: set `bridge.sim.config.video_input.top.source` to `"webcam"` or `"render"` (the simulated scene).

  No `sim.config` is naoqi-sim's defaults, so it is refused the same way. A sim the bridge borrows (`"never"`) runs what it was started with, which the file does not describe, so it is not checked. The `sim-*` presets set both inputs ("Presets" below); the rule is for a block written by hand, until the body's own config derives the inputs from what is activated.
- **`tracking` requires `people`** (`requires`, checked by the shared loader): its Commands take a person's number from the people in view.
- **`voice.language`** — the robot's text-to-speech language (`"English"`, `"French"`, whatever the robot has installed), set in `start()` when `speech` can be served; `null` or absent keeps the one the robot is set to.
- **`microphone`** — what a recognizer is fed while the robot speaks ("The microphone" below): `while_speaking` (default `false`) and `resume_after_s` (default `0.5`, a number ≥ 0). A device's setting, so it sits in the body's config and not in `hearing`'s, which is a recognizer's and the same on every body.
- **The catalogue takes no settings**: `speech`, `robot_control`, `people`, `tracking`, `touch` are on when `activated.embodiment.capabilities` names them.

### Presets

Three presets, by where the robot runs ([configuration.md](configuration.md), "Presets"), in `embodiments/naoqi/presets/`. Each says where the robot is and switches on what the catalogue and the devices read: both streams and people perception. Each writes out, under `bridge`, every field of `backend`, `streams` and `perception`, `robot` for `naoqi:robot`, and for the `sim-*` ones `sim` with the blocks of its naoqi-sim config that say where it runs (`naoqi`, `viewer`, `audio_input`, `audio_output`, `video_input`), at the bridge's or naoqi-sim's default unless the table says otherwise. naoqi-sim's `robot` block is left out: it follows the NAOqi version, so a Pepper is the version alone. Nothing else: the voice, the robot's state, what plays alone and the microphone's gate are the file's.

| Preset | Where | `bridge` |
|---|---|---|
| `naoqi:robot` | a Nao or a Pepper on the network | `backend: "real"`; `robot` with its port and timeout, its `ip` left to the file (the bridge refuses a `real` backend without it) |
| `naoqi:sim-desktop` | naoqi-sim on this computer, with a window | `backend: "sim"`; `sim.spawn: "auto"`; `sim.config`: a Nao (`naoqi.version: "2.1"`), the viewer's window (`viewer.headless: false`), the computer's microphone as the robot's (`audio_input.source: "mic"`), the webcam as its top camera (`video_input.top: {"source": "webcam", "device": 0}`), the robot's voice on the computer's speakers (`audio_output.mode: "play"`) |
| `naoqi:sim-headless` | naoqi-sim with no window and no person in front of it: a server, CI | `backend: "sim"`; `sim.spawn: "auto"`; `sim.config`: a Nao (`naoqi.version: "2.1"`), no window, the microphone fed by code (`audio_input.source: "fake"`), the rendered scene as the top camera (`video_input.top.source: "render"`), the robot's voice played nowhere (`audio_output.mode: "silent"`) |

All three add `streams.audio.enabled`, `streams.cameras.top.enabled` and `perception.people.enabled`, each `true`. A Pepper is `"naoqi": {"version": "2.5"}` over a `sim-*` preset; another webcam, `"device": 1`. A machine's own setup is a file extending one of them.

An empty `config` is the bridge's default, the offline `fake`, with nothing streaming: a file that activates nothing of the body. A `sim` backend needs the `naoqi-sim` extra installed, or the config fails to load naming it (the bridge's rule). The bridge's errors are its `ConfigError`, a `ValueError` subclass, so the loader's one error type holds. A key of the `config` outside `bridge`, `voice` and `microphone` is refused, and so is one inside the two blocks the body owns.

## `NaoqiEmbodiment`

```python
class NaoqiEmbodiment(Embodiment):
    type_name = "naoqi"
    fills = {"microphone": MicrophoneDevice, "camera": CameraDevice}
    catalogue = {
        "speech": RobotSpeechCapability,
        "robot_control": RobotControlCapability,
        "people": PeopleCapability,
        "tracking": TrackingCapability,  # requires ("people",)
        "touch": TouchCapability,
    }

    display_name: str  # "NAOqi robot" until connect(), then "Nao" or "Pepper"
    config: NaoqiConfig  # its parsed config
    bridge: NaoqiBridge  # the one bridge, built on first read

    def __init__(
        self, config: NaoqiConfig, *, bridge: NaoqiBridge | None = None
    ) -> None: ...
```

Construction keeps the config (and the injected bridge, a test's), fills the slots the file activates with devices not yet opened, and does no I/O. The bridge has three states, disconnected, connected and running (`naoqi-bridge/specs/bridge.md`, "Construction and lifecycle"): the body's `connect()` / `disconnect()` drive the first pair, its `start()` / `stop()` the second. `connect()`, awaited on the app loop by `enter()` before the devices are opened:

1. **The one `NaoqiBridge`**, the body's public `bridge`: built from `config.bridge` on first read, so it is readable before the body is entered and is what a capability written for this body reads ([capability.md](capability.md), "Capabilities bound to a body"). Then `await bridge.connect()`: on `sim` the simulator is started or borrowed first, then the robot is connected (one attempt, bounded by `robot.connect_timeout_s`), which robot it is and what it offers read, the config checked against it and the catalog read; nothing is subscribed and nothing moves. Any exception propagates — the "no embodiment" degrade of [embodiment.md](embodiment.md). On a backend that needs something outside the process (`real`, `sim`) it is re-raised as a `RuntimeError` whose text is the original message (the bridge's, which says what to do: start Docker, build the images, check the address) plus how to develop with no robot; on `fake` it propagates untouched.
2. **Which robot it is**: `display_name` from `bridge.robot_info.model`.
3. **The people**, when the bridge runs people perception: `PeopleInput(bridge)`. A failure is `missing` `People: …` and costs `people` and `tracking`, never the rest of the robot.
4. **The capabilities**, every one of its catalogue the bridge's config can serve, activated or not, and that came up (below): the session holds what the file does not activate ready, and what the config cannot serve is unavailable, with why (`NaoqiConfig.unavailable`: `people` and `tracking` without people perception) ([activation.md](activation.md), "The body's catalogue"). Each is added with `add_capability`, the call anyone else's is added with. They are built once and held for the body's lifetime: entered again after an exit, the body connects the bridge and keeps what it holds. The catalog of what this robot can play is read from the bridge once (`get_expressive_reaction_types()`, `get_dance_behaviors()`, `get_body_action_behaviors()`) and given to `RobotControl`.

`start()`, awaited on the app loop when the robot is the agent's body: `await bridge.start()` — touch and the posture subscribed, perception and awareness followed, the robot's state set as the bridge's `state` block says (the one step that moves it), the streams started. A raise propagates: the robot cannot be the agent's body ([embodiment-switch.md](embodiment-switch.md), "Applying it"). Then:

- **The voice's language**, when a language is configured: `bridge.set_tts_language(language)`, at each start. A failure (a language the robot has not installed) is logged, `TTS: language '<name>' unavailable: …`; the robot speaks in the language it was set to.
- **People perception**, with `people` and a bridge whose config does not run it (an injected one): `set_people_perception(True)`.

`stop()` is `await bridge.stop()`: what still plays is stopped, the state found at `start()` put back (the bridge's `state.restore_at_stop`), the streams and perception stopped; the connection and the simulator stay, so the next `start()` is quick.

### The members

**The devices** ([device.md](device.md)), each in its slot when `activated.embodiment.devices` lists it:

- **`microphone`** — `RobotMicrophoneDevice`: its `open()` builds the `RobotMicSource` over the connected bridge and the body's `SpeechGate` (it subscribes to the robot's microphone only when a recognizer starts reading, once the bridge runs); `capture(preferred)` returns it, the format a recognizer prefers ignored (the robot's stream has its own, which the source declares); `error` is its `capture_error`.
- **`camera`** — `RobotCameraDevice`: `feed(fps=…)` is `RobotCameraFeed(bridge)`, `fps` ignored (the feed runs at `streams.cameras.top.fps`); `latest()` the top camera's newest image.
- **No `speaker`**: the robot speaks through NAOqi's own synthesizer, which takes text, not audio. A defined `speech` (a `tts-engine` voice) therefore cannot run in this body, and the loader refuses it for want of the device.

**The capabilities** ([capability.md](capability.md)), each written for this body (`embodiment = "naoqi"`, so another body refuses it), held by `capabilities()` in this order:

| Capability | Class | Entries | Commands | Instructions | Producer |
|---|---|---|---|---|---|
| `speech` | `RobotSpeechCapability` (`embodiment.py`) | — | — (its `output` is `say`) | "How you speak" | — |
| `robot_control` | `RobotControlCapability` (`robot_control.py`) | — | the motors, the postures, the eyes, what the catalog holds | "Your body", "How you move", "What you can play" | — |
| `people` | `PeopleCapability` (`people.py`) | `person_event`, `people_in_view`, `tracked_person` | — | "The people around you" | the `PeopleInput` |
| `tracking` | `TrackingCapability` (`robot_control.py`), requires `people` | — | `start_tracking`, `stop_tracking` | "Following a person" | — |
| `touch` | `TouchCapability` (`touch.py`) | `touch_event` | — | "Touch" | the `TouchInput` |

- **No effect is declared** by any of them: the bridge publishes no stamp of the robot's first sound or first motion, so the latency view takes each Command's effect to start when the Command does ([latency-view.md](latency-view.md)). Open question 3.
- **`view()`** — `robot_view(bridge)`, below; an empty view before the robot came up.
- **`disconnect()`** — `await bridge.disconnect()`: the session stopped if it still runs, then the robot connection, and the simulator when the bridge started it.

### The voice: `say`

```python
async def say(self, text: OutputStream) -> str:
    """Your voice: spoken aloud to the person, in the robot's own voice."""
```

A non-raising wrapper over `bridge.say`, NAOqi's animated speech: the robot's own synthesizer, with the small gestures NAOqi adds. It is the `output` of the body's `speech` capability, `RobotSpeechCapability`. No `tts-engine` voice is involved: the bridge has no way to play a client's audio on the robot, and the robot's voice is part of what a Nao is.

- **Sentence by sentence.** `bridge.say(text)` takes a whole text and returns once it was spoken, so the tag's body, cleaned by `speakable` ([embodiment.md](embodiment.md), "What reaches a TTS is sayable"), is cut into sentences as it is written (`speak_in_sentences`): the **first sentence is said as soon as it is complete**, and each time the robot finishes, **every sentence written meanwhile is said in one call** — so speech starts on the first sentence, and the rest comes in as few, as long calls as the model's pace allows, since each call is one breath of the robot's voice. A sentence ends at `.`, `!`, `?` or `…` followed by whitespace; the text left when the tag closes is said whatever it ends on.
- **The contract** is every voice's: `"OK"` once everything was spoken; a tag with nothing sayable answers `"TTS error: text must not be empty"` without touching the robot; the bridge's `BusyError`, while something plays alone, answers `"Not said: <what plays> is playing and runs alone. Cancel it with cancel_command, or wait for it to end."`; any other exception from the bridge maps to `"TTS error: <message>"`. Cancelling the output's task cancels the `bridge.say` in flight, which stops the robot's speech before the cancel returns (the bridge's guarantee) and drops the sentences not yet said.
- **The gate.** `say` holds the `SpeechGate` closed for its whole duration (next).
- **Its instructions** are the shared "How you speak" (`speaking_prompt_section`, "in the robot's own voice"), then what is this body's: its arms and head move a little as it speaks, and, when its own microphone is activated and the gate is on, **that it hears nothing while it speaks**, so replies stay short and a person interrupts with a hand sign or a touch.

### The microphone: `RobotMicSource` and the `SpeechGate`

`RobotMicSource` is the `AudioSource` the `microphone` device gives a recognizer: one subscriber of the bridge's mic feed (`bridge.audio_input()`), every chunk in order, int16 mono at `bridge.mic.sample_rate` (16 kHz), declared as its `audio_format`. Synchronous, restartable `start()` / `stop()`, a bounded drop-oldest queue (60 chunks, about 5 s of NAOqi's 85 ms buffers), a stream that raises or ends on its own kept as `capture_error` — the Reachy source's design ([reachy-embodiment.md](reachy-embodiment.md), "`RobotMicSource`").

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

- While the gate is closed, the mic source passes each chunk on **as silence of the same length**: the recognizer keeps a continuous stream, as with the page's mute ([device.md](device.md), "Muting the microphone"), and never hears the robot.
- The gate closes at the first word of a `say` and reopens `microphone.resume_after_s` (0.5 s) after its last: the loudspeakers' tail and the audio still on its way from the robot.
- `microphone.while_speaking: true` leaves the gate open: for a robot whose voice is muted, or to try a recognizer that copes with the echo.
- **The cost is spoken barge-in**: what the person says while the robot speaks is lost. `speech`'s instructions say so (replies short, room left for the person), and the two interruptions that still work are named there: a hand sign (`stop`), and a touch on the head.
- **The gate also closes for an exclusive behavior**, for its whole duration ("Exclusive behaviors" below): an app speaks in the robot's own voice, which the recognizer would take for the person's. The cost is the same: nobody is heard while it plays, and a hand on the head or a hand sign is how a person stops it.
- Otherwise the gate covers the voice only. A reaction or a dance that is not exclusive plays its own sound, which the recognizer hears; none of them is speech, and a recognizer rarely makes words of them. Open question 2.

### `RobotCameraFeed`

The `CameraFeed` ([gesture-input.md](gesture-input.md), "Frames come from the embodiment") the `camera` device hands over, over `bridge.cameras["top"]`: `latest()` and `published_count` forward to the bridge's feed, whose `CameraFrame` (`frame_id`, `ts`, a BGR `image`) is a `FrameLike` as it stands; `open()` / `close()` are no-ops, since the feed's lifecycle is the session's; `capture_error` is always `None` (a camera that goes quiet shows through the gesture input's stall line). The bottom camera is not used.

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
        awareness: AwarenessSettings | None = None,
        robot: RobotInfo | None = None,
    ) -> None: ...
    def commands(self) -> tuple[Command | Callable[..., Any], ...]: ...
    def tracking_commands(self) -> tuple[Command | Callable[..., Any], ...]: ...
```

One `RobotControl` over the bridge, behind two capabilities: `RobotControlCapability` holds `commands()`, `TrackingCapability` holds `tracking_commands()`, the last row of the table.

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
| `run_app(name)` | `run_app(name)` | yes |
| `start_tracking(person=None)`, `stop_tracking()` | `start_awareness(…)`, `stop_awareness()` | no (the head moves only with them on) |

- **The robot decides whether it sits.** `sit_down` is registered when the robot's postures include `Sit`, or when it named none (the read failed: NAOqi's own answer then decides). A Pepper has no Sit posture, so it has no `sit_down`; called all the same, the bridge refuses it by name (`NotSupportedError`) before anything moves, and the Command answers that message.
- **The catalog decides what is registered.** `play_reaction`, `dance`, `body_action` and `run_app` are each registered only when the robot has something of that kind, as a `Command` whose description lists the valid names; a simulated robot has reactions and nothing else, a stock Nao or Pepper all four. A body action is an arm, hand or head movement (raise an arm, open a hand, nod). An app is an installed application, which takes the robot over while it runs: it speaks, often listens, and moves. The names are also in `robot_control`'s instructions (`moves_prompt_section`, "What you can play"), so there is no listing Command to spend a turn on. A name the catalog does not hold answers the valid ones, without a call to the robot.
- **Non-raising.** A verb that moves the body with the motors off (`MotorsOffError`) answers `"Can't do that: the motors are off. Call wake_up first."`; one refused because something plays alone, or because an exclusive item would start over something in flight (`BusyError`), answers `"Can't do that now: <the bridge's reason>. Cancel what runs with cancel_command, or try again in a later turn, once it has ended."`; any other failure `"<verb> failed: <message>"`; success a short confirmation. Each awaits its verb to the end, so the Command stays `running` for the move's duration and cancelling it stops the move (the bridge's guarantee).
- **The motors are the agent's, and off at start unless the bridge's config wakes the robot.** A robot at rest has its motors off, and waking it makes it stiffen and get up (a Pepper straightens to its full height, which takes about 16 s on the simulator): the app never does that on its own, when the body is entered or started or before a move; the bridge's `state` block does when it says so ("The robot's state"). **A Pepper at rest leans forward with its head down, so its camera sees the floor**: it perceives no person and no hand sign until it is woken, which its "Your body" section says. `robot_control`'s "How you move" tells the agent to wake up before it moves and not to wake up just to talk; the precondition message is the recovery. This is the opposite of the Reachy persona ("assume the motors on"), because the body's normal state is the opposite.
- **Tracking is NAOqi's basic awareness**, the `tracking` capability, which requires `people`. `start_tracking(person)` engages that person, held on them (`engagement_mode: "FullyEngaged"`); `start_tracking()` lets awareness choose, in the config's `bridge.state.awareness.engagement_mode`; both use the config's `tracking_mode` (with no `state.awareness`, `Unengaged` and `Head`). The agent says *whether* and *whom*, the config *how*. A person no longer present (the bridge's `ValueError`) answers `"Can't follow person <n>: they are not in view."`. With the motors off awareness starts all the same and the head does not move; the Command's description says so.
- **Not agent-facing:** breathing, the gestures NAOqi adds to speech, Autonomous Life.

## Exclusive behaviors

A behavior can speak by itself, an app above all, and the agent speaking or moving on top of it collides with it on the one body. The bridge enforces the rule; this body words it for the agent and silences the microphone.

- **What plays alone is the bridge's config**, `bridge.exclusive`: whole kinds of the catalog (`kinds`), and behaviors by the names NAOqi gives them, a behavior's or a package's (`behaviors`), which a robot's owner knows from installing them (`naoqi-bridge/specs/bridge.md`, "Exclusive behaviors"). Empty, nothing does. The body adds no setting of its own: the bridge's block is the one switch.
- **While an exclusive item plays**, the bridge refuses every verb that speaks or moves with `BusyError`, before anything reaches the robot; `say` and the Commands answer it without raising ("The voice: `say`", "`RobotControl`"). The agent can do two things: wait for the item's Command to complete, or cancel it with `cancel_command`, which stops it on the robot.
- **An exclusive item starts alone**: started while the robot speaks, moves or plays something else, its Command is refused the same way. It does not wait: the agent decides to start it in a later turn, once it has spoken. Started in the same turn as speech, against the persona's rule, the start is lost unless the agent tries again.
- **The microphone is fed silence** for the item's whole duration, through the same `SpeechGate` as speech, and `microphone.while_speaking: true` leaves it open as it does for speech.
- **"What you can play" marks the items that play alone**, as the bridge's `is_exclusive` says (a reaction type when every animation of it plays alone), and says what it means: while one plays, nothing else can be done, only waiting or cancelling.
- **Dances that are not exclusive** keep the robot's voice. "How you move" asks a dancer's manners: a few words at most while dancing, and a cancel first when a real answer, or a stop, is needed.

## People: `PeopleInput`

The people in front of the robot, the entries and the producer of the `people` capability (`PeopleCapability`), read from `bridge.people` (NAOqi's people perception) and `bridge.awareness` (whom the head follows). It is the Reachy input's design ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`") over another perception, with what NAOqi does not give left out:

| Entry | Kind | Wakes the agent | Rendered (examples) |
|---|---|---|---|
| `person_event` | transient (`PERSON_EVENT_TTL`, 2 s), `tuple[PersonChange, ...]` | on a change that `wakes`: the tracked person leaving, a person arriving (or present at start) while nobody is tracked | `A person came into view: person 3, about 1 m away, in front of you.` · `Person 3, whom your head was following, left your view.` |
| `people_in_view` | standing, `tuple[PersonInView, ...]` | never | `In view: person 3 (about 1 m away, in front of you).` · `Nobody is in view.` · omitted while people perception is off |
| `tracked_person` | standing, a `TrackedPerson` | never | `Your head is following person 3, as you chose.` · `Your head will turn to whoever draws your attention; it follows nobody yet.` · `You are not following anyone with your head.` |

- **The same wake rule as the Reachy**, for the same reason: only what concerns whom the robot attends to wakes the agent. An arrival while it follows someone, and a person it does not follow leaving, change `people_in_view` only.
- **Where a person is.** The side from the person's position in the robot's frame (NAOqi's y points to the robot's left): beyond 0.3 rad to a side is `to your left` / `to your right`, else `in front of you`; the distance NAOqi estimates, rounded as it is said. Relative to the robot's body, not its head.
- **No personal space.** NAOqi has engagement zones, which the bridge does not read. Deferred with them.
- **Departures.** Only `"left"` (NAOqi forgot the person) of the tracked person is an event; `"reset"` and `"stopped"` are not.
- **A person who left is no longer followed**, whatever awareness says. NAOqi may go on naming them as the one it tracks (seen on a Pepper, NAOqi 2.5.10.7), or drop them only after people perception did. So the tracked person is awareness's *among the people present*: once their departure is judged, the next arrival wakes the agent, and `tracked_person` says the head follows nobody. Departures are judged before arrivals, so when one report loses the followed person and brings another, the agent is told both, in one event.
- **A number is NAOqi's id while it perceives someone.** On a Nao a person who moves around may come back under a new one, which then reads as a departure and an arrival: with the head following them, the agent is woken for both. Open question 1.
- **The standing entries** are re-rendered on every report and once a second, and written only when the value changed. Events written within `EVENT_JOIN_S` (0.5 s) are joined. An event is written inside a perception span from the report's time ([latency-view.md](latency-view.md)).

## Touch: `TouchInput`

The entry and the producer of the `touch` capability (`TouchCapability`). A Nao's head, like a Pepper's, has three tactile sensors (front, middle, rear); the bridge re-emits each press and release on `bridge.on_touch`, on the app loop.

| Entry | Kind | Wakes the agent | Rendered |
|---|---|---|---|
| `touch_event` | transient (3 s, a hand sign's: long enough to outlive a step the agent is in), a `Touch` (`places`, `touch`, `whole_head`) | on a new touch | `Someone touched the front of your head.` · `… the front and the top of your head.` · `Someone laid a hand on your head, over all three of its sensors at once.` |

- A **press** is a touch; a release is nothing, but the input keeps which sensors are down.
- **A stroke is one touch**: presses within `TOUCH_JOIN_S` (1 s) of the previous one are appended to it and do not wake the agent again. A stroke over all three sensors names the three places: a finger sliding from front to back is not a hand laid on the head.
- **A hand laid on the head is a touch of its own** (`whole_head`): all three sensors down together. A hand lands on the three a few milliseconds apart, so a new touch is held for `HAND_HOLD_S` (0.15 s) before it is written: when the three are down within it, the one touch written is the whole head, and the agent is woken once, never first with "the front of your head". Within a stroke already written, the three coming down together is a new touch, which wakes the agent again. The latency view's perception span starts at the first press, so the hold is counted.
- **Its section, "Touch", states only what the agent feels**: where it can be touched, how a stroke and a hand laid on the head show in the entry. **What a touch means is the persona's** ("Persona" below): someone who wants the body to read a touch differently edits the persona file, which is theirs. A whole-head touch is an input like the others, not a stop the body performs: what to do with it is the agent's, from the rule and the context.
- It needs nothing of the bridge's config: the bridge subscribes to touch at no cost, on every backend.

## The page view

`robot_view(bridge, people=…)`, from `embodiments/naoqi/view.py`, one read of what the bridge already published:

- **The frame** — the top camera's newest image through `display_frame`, mirrored. No face is boxed: NAOqi's people perception gives a person's place around the robot, not a box in the image. Without the camera's stream, no frame.
- **The status** — `**Robot:** Pepper (body 1.1.0)`, from `bridge.robot_info` (the model, else NAOqi's own name for the body; nothing for a robot that does not say, or outside a session); `**Posture:** Stand` (or `moving to Sit`), from `bridge.posture`; then, when the robot sees people, a **head line** (`follows #3, pinned`, `watching`, `tracking off`) and a **people table**, one row per person present: `#id` (`●` on the one the head follows), `seen`, where.

## Entry point and template

No command of its own: `wica-interaction --config <file>` runs every body ([app.md](app.md)). The class is declared by entry point, `naoqi = "wica_interaction.embodiments.naoqi:NaoqiEmbodiment [naoqi]"` in the group `wica_interaction.embodiments`, the bracket naming the extra the loader's message asks for when the package cannot be imported.

`examples/configs/naoqi.json` is a template to copy and point at a robot: the `real` backend at a placeholder address, the microphone and the top camera streamed and activated, people perception on, awareness left to the agent, the robot left as the session had it at stop (`state.restore_at_stop: false`: putting it back, to rest when it was found resting, takes longer than the session's bound on its teardown steps, which would cut the stop short and leave the robot's audio service registered for the next start), apps played alone (`exclusive.kinds: ["app"]`: an app speaks by itself), English, the whole catalogue activated, `hearing` and `hand_signs` defined and activated. The simulator is one block away (`"backend": "sim"` and a `sim` block, with the `naoqi-sim` extra); the template cannot be it, because a `sim` config loads only where that extra is installed, and an install for a robot has no reason to hold it ([project.md](project.md), "One MuJoCo for both simulators").

## Persona

[prompts/naoqi.md](../prompts/naoqi.md), the robot's part of the persona after the shared [prompts/character.md](../prompts/character.md) ([embodiment-switch.md](embodiment-switch.md), "The persona"): the voice and mind of a humanoid robot, written for either robot, holding only what is true whatever is activated: the shared **self-knowledge rules** and the **one-body rules** (no two colliding actions in a turn; order across turns; a spoken answer to every request), worded for this body: speech collides with a reaction or a dance, a change of posture with anything else that moves it.

The persona also says **what a hand on the head means**, a rule of behaviour around the `touch` capability, which applies to nothing when it is off ([capability.md](capability.md), "Text tied to a capability"): a touch asks for attention or is affectionate, answered briefly; **a hand laid on the head usually means stop** — since the robot hears nothing while it speaks or while something plays alone, it is how a person interrupts it: the agent cancels every running Command with `cancel_command`, starts nothing new and says a short word once it sees them stopped — **unless the context says otherwise**, for one when the robot has just asked to be patted on the head.

Everything else comes with the capability that makes it true, as a prompt section of its own ([capability.md](capability.md), "Instructions"), so the persona never describes a voice, a body or people the file did not activate:

- **`speech`** — "How you speak", with **while you speak, you hear nothing** when that holds.
- **`robot_control`** — **"Your body"** (`body_prompt_section`, from the model the robot reports: a Nao's size and legs; a Pepper's size, hands, wheels and tablet it has no command for, that waking takes a while, that at rest it sees only the floor, and that it cannot sit; absent for a robot that does not say which it is), **"How you move"** (the motors off at start: `wake_up` before moving, `rest` to finish, never woken just to talk; the postures, `sit_down` named only on a robot that has it; a reaction kept for a real moment, a dance for when it is asked) and **"What you can play"**, by name.
- **`people`** — "The people around you"; **`tracking`** — "Following a person"; **`touch`** — "Touch", what the agent feels.
- "Dictation" and "Hand signs" are `hearing`'s and `hand_signs`'s, as on every body.

### The robot's state

The app neither wakes nor rests the robot, at start, at a switch or at close: the robot's state is the bridge's config, its `state` block (`naoqi-bridge/specs/state.md`). What it lists — the motors, the posture, breathing, awareness, the eyes, the language, the volume — is set when the bridge starts, the body becoming the agent's; with `restore_at_stop` (the bridge's default) the state found then is put back when it stops, the body stopping being the agent's. A field left out is left as found. Autonomous Life is not in it: the bridge turns it off while it runs, so that nothing but the agent moves the robot, and gives it back at its stop only with `restore_at_stop`. So a robot to be woken and standing whenever it is the agent's body says so there (`"awake": true`, `"posture": "Stand"`), and is rested again afterwards when it was found at rest. The templates set `restore_at_stop` to `false`: putting the state back can take longer than the app allows a stop, which would leave the robot's microphone taken for the next start, so a robot there stays as it was left. The agent wakes and rests it with its Commands in between ([embodiment-switch.md](embodiment-switch.md), "The hooks").

## Testing

`tests/embodiments/naoqi/` — the bridge's own `fake` backend (no robot, no `qi`, no Docker), whose robot records every command in NAOqi's terms, starts with its motors off, serves a fixed catalog and lets a test raise NAOqi's events:

- **Config:** the `bridge` block is the bridge's config, untouched; an empty `config` is the fake with the body's defaults; what is configured and not activated stays as written; an activated `microphone`, `camera` or `people` the bridge's config does not run is refused, naming the field; a malformed `config` is a `ValueError` naming the field; `tracking` without `people` is refused by the loader; on a sim the bridge starts, the `microphone` with the sim's audio input `"none"` (set or left out) and the `camera` with its top camera's `"none"` are each refused naming the field, and accepted on a borrowed sim (`spawn: "never"`); each preset parses with the bridge's loader, and a file activating the whole catalogue and both devices over it loads; the committed template loads.
- **Connect / what the body provides:** construction does no I/O and fills only the activated slots; the bridge is readable before the body is entered; entered again, the body keeps the capabilities it built, which another body refuses; the name is the family's before and the robot's after; entering connects the bridge, starts nothing and builds each activated capability, and only those; starting starts the bridge and sets the voice's language, stopping stops it with the connection kept; nothing wakes or rests the robot; on a fake that says it is a Pepper, the name, no `sit_down`, the body section and the page's robot line; with `people` and `tracking`, the people capability with its producer and the tracking pair; the voice is told it hears nothing only when the gate closes; the language is set on the robot; a robot that cannot be reached raises with the offline hint; exiting disconnects the bridge.
- **`say`:** a streaming output Command named `say`; the cleaned text reaches the robot and `say` answers `"OK"`; nothing sayable answers the empty error without a call; a failing voice is a readable `TTS error`; the first sentence is spoken before the tag closes; a cancel stops the robot's speech; sentences written while the robot speaks are said in one call; a sentence is cut only where it ends.
- **The microphone:** the gate closes while speaking and reopens after the delay; the device's source declares the robot's format and passes its audio on; while the robot speaks the recognizer receives silence of the same length, and the audio again after; a session that ends under the source is a `capture_error`.
- **The camera:** the device's feed forwards the bridge's feed and never stops it; a sign on the fake's frames reaches the gesture input.
- **Exclusive behaviors:** an exclusive app's `run_app` is registered with its names and marked as playing alone; while it plays, `say` and a move answer the busy reply without raising and nothing reaches the robot; the recognizer hears silence while it plays and the audio again after; an app is refused over speech; nothing is marked with the bridge's default.
- **`RobotControl`:** a Pepper has no `sit_down`, is told its body and that it cannot sit, and a `sit_down` called all the same is refused by name with nothing sent; a robot that does not say which it is keeps every Command; the Commands follow the catalog and name what it holds; a move with the motors off answers the fix and sends nothing; a posture not reached is a readable failure; playing runs the catalog's behavior, an unknown name lists the valid ones; the eyes need no motors; the tracking pair is a capability of its own requiring `people`; it starts awareness in the config's modes, pins a person present, refuses one who is not, and stops.
- **`PeopleInput`:** the three entries and which wakes; the empty room at start; an arrival with nobody tracked; someone already there; no event once someone is followed; the followed person leaving; after it, an arrival that wakes and a `tracked_person` that names nobody, awareness still naming who left, or clearing it late; a departure and an arrival on one report; one missed while stopped; a person nobody follows leaving; two arrivals joined; a move rewriting the standing entry only when its words change; perception switched off; `stop`. The wordings as pure functions.
- **`TouchInput`:** a press is one waking event, a release none; a stroke is one touch, a later press a new one; a stroke over the three sensors names them; the three down within the hold are one whole-head touch, woken once; the three coming down together within a stroke already written are a new touch; the wordings; the section holds no rule.
- **The page view:** the top camera mirrored, the posture line; no camera; the people table and the head line.

The live tier runs the real app on a naoqi-sim: a Nao on NAOqi 2.1 and 2.8, a Pepper on 2.5 ([e2e.md](e2e.md), "The NAOqi embodiment").

## Open questions

1. **A person who changes number.** NAOqi may give someone who moves a new id; with the head following them the agent is woken twice, a departure then an arrival. Joining the two (a departure followed within a second or two by an arrival at the same place is nobody leaving) needs a measure on a Nao first.
2. **Barge-in by voice.** Fed silence while it speaks, the robot cannot be interrupted out loud. What would lift it: the played audio as a canceller's reference (NAOqi does not give its synthesizer's), a voice played by the app on the robot (the bridge has no audio output), or a recognizer robust to the robot's own voice. The sounds of reactions and dances are not gated either.
3. **The latency view's effect.** The bridge has no OpenTelemetry stamps: a reply's measure stops when `say` starts, not at the robot's first sound. NAOqi raises `ALTextToSpeech/TextStarted`; a stamp there is a change for the bridge.
4. **Apps.** `run_app` hands the robot over to an installed application, and `cancel_command` takes it back. Played alone (`exclusive`), nobody is heard while it runs: what the person says to the app is lost to the agent, and a hand on the head is the way back. Whether an app's own dialogue should reach the agent waits for a measure on a robot. The templates play apps alone. Without `exclusive`, an app talks over the agent's speech, as it did before.
8. **Speech during a dance.** NAOqi's animated speech moves the arms as the robot speaks; whether those gestures disturb a dance is not measured. If they do, speech during a dance needs the plain voice, which the bridge does not offer.
9. **A start refused during speech is lost** when the agent speaks and starts an exclusive item in the same turn: nothing wakes it once the speech ends. Waiting for the speech in flight is the alternative, if it proves frequent.
5. **The language in two places.** The body's `voice.language` and the bridge's `state.language` both set the robot's speech language; the first is older. Dropping it for the bridge's waits for the templates and the docs to move.
6. **Touch elsewhere.** A Nao also has hand and foot sensors, a Pepper hand sensors and bumpers, which the bridge does not read.
7. **What a Pepper has more.** Its wheels, its tablet and its hand-to-hand gestures (a handshake, a high-five) have no verb in the bridge, so no Command here; the persona says it stays where it is. A Nao v6 on a real robot is not verified by the bridge yet.
