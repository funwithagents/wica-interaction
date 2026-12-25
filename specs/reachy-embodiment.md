---
code:
  - src/wica_interaction/embodiments/reachy/embodiment.py
  - src/wica_interaction/embodiments/reachy/robot_control.py
  - src/wica_interaction/embodiments/reachy/people.py
  - src/wica_interaction/embodiments/reachy/view.py
  - src/wica_interaction/embodiments/reachy/config.py
  - prompts/reachy.md
  - src/wica_interaction/embodiments/reachy/presets/robot.json
  - src/wica_interaction/embodiments/reachy/presets/sim-desktop.json
  - src/wica_interaction/embodiments/reachy/presets/sim-headless.json
tests:
  - tests/embodiments/reachy/test_embodiment.py
  - tests/embodiments/reachy/test_robot_control.py
  - tests/embodiments/reachy/test_people.py
  - tests/embodiments/reachy/test_view.py
  - tests/embodiments/reachy/test_config.py
---

# Reachy Mini embodiment

**Status:** Implemented

## Purpose

The agent embodied in a **[Reachy Mini](https://github.com/pollen-robotics/reachy_mini)**: it speaks out of the robot's speaker, listens through the robot's echo-cancelled microphone, sees through the robot's camera, and acts — plays emotions, manages its motors, follows a person with its head — through `reachy-mini-bridge`'s `ReachyMiniBridge`. With a face detector configured it also **perceives the people in front of it** — who arrives, who leaves, who is present, who is inside its personal space, whom it follows — and tells the agent through an input of its own ("People: `PeopleInput`"). One [Embodiment](embodiment.md), gathering what used to be spread over `tts_output.py`, `robot_control.py`, the `RobotMicSource` in `capabilities/hearing/asr_bridge.py` and the `RobotCameraSource` in `capabilities/hand_signs/gesture_input.py`. Its persona is the robot, [prompts/reachy.md](../prompts/reachy.md). It has two devices of its own, `microphone` and `camera`, each filling its slot when the file activates it ([device.md](device.md)), and provides four capabilities ([capability.md](capability.md)): `speech`, `robot_control`, `people` and `tracking`. It is the body of a definition whose `type` is `reachy` ([configuration.md](configuration.md), "`embodiments`"): `wica-interaction --config <file>`.

## Why the robot owns audio

Audio on Reachy Mini is not a pair of laptop `sounddevice` streams: it is a daemon-owned pipeline with an XMOS **XVF3800** voice processor doing echo cancellation, noise suppression, AGC and beamforming in firmware. Echo cancellation works only if playback goes **through** that pipeline, so speech must be played through the robot, and the mic must be read **from** it (the post-processed stream). That is why this embodiment plays and listens through the bridge and needs none of the computer embodiment's [audio processing](audio-processing.md) — the hardware (and the simulator) deliver a clean signal. See `reachy-mini-bridge/specs/audio/audio.md`.

## Configuration

The `config` of the body's definition, under `embodiments`, parsed by `ReachyEmbodiment.parse(name, config, *, capabilities, path) -> ReachyConfig`, which the one loader calls for a definition whose `type` is `reachy`, with `capabilities` the activated ones of its catalogue:

```json
"reachy-sim": {
  "type": "reachy",
  "config": {
    "extends": "reachy:sim-desktop",
    "tts": {
      "module": {
        "type": "phonon",
        "voice": "Micah"
      },
      "gain_db": 6.0
    },
    "face_detection": {
      "detector": "yunet",
      "enabled": true,
      "width": 1280,
      "score_threshold": 0.6,
      "max_distance_m": 2.0
    },
    "motion": {
      "presence": true,
      "wobbling": true,
      "tracking": {
        "enabled": false,
        "mirroring": {
          "enabled": true
        }
      }
    }
  }
}
```

```python
@dataclass
class ReachyConfig:
    name: str  # the definition's name
    reachy: ReachyMiniConfig  # the bridge's config, the definition's `config` untouched
    capabilities: tuple[str, ...]  # the activated ones of its catalogue, in order
    devices: tuple[str, ...]  # the activated ones of `microphone`, `camera`

    @property
    def slots(self) -> Mapping[str, type[Device]]: ...  # its activated devices
```

**The `config` is a bridge config, whole and untouched**: every field, default and validation rule the bridge's own (`reachy-mini-bridge/specs/core/config.md`), handed as written to `ReachyMiniConfig.from_dict`, once its `extends` is merged ("Presets" below; [configuration.md](configuration.md), "`extends`"). The app never splits it or writes into it, so the bridge's own documentation describes it as it is written, and a field the bridge adds needs no change here:

- `backend`: `"real"` (default), `"sim"` (the upstream MuJoCo mockup), or `"fake"` (the bridge's in-package stand-in: no daemon, no hardware; the offline and test path).
- `robot`: upstream `ReachyMini(...)` kwargs, forwarded verbatim.
- `daemon`: how the bridge brings up the daemon it talks to (`spawn`, `headless`, `scene`, `camera`, `preload_datasets`, `startup_timeout`). Only `fake` has no daemon, so `spawn` other than `"never"` is rejected there.
- `tts`: the voice, a tts-engine `engine` block plus the bridge's `gain_db`.
- `audio.xvf3800`: the tuned XVF3800 profile; `null` or absent keeps the firmware defaults.
- `face_detection`: the detector and whether it runs from the session's start.
- `motion`: presence, the idle mode (`"breathing"` by default, else `"hold"` / `"custom"`), wobbling, base following — the bridge's own aliveness, none of it agent-facing — and `tracking`, the head tracking's posture and whether it follows someone from the start.

### Presets

Three presets, by where the robot runs ([configuration.md](configuration.md), "Presets"), in `embodiments/reachy/presets/`. Each says where the robot is and switches on face detection, which `people` and `tracking` need. Each writes out every field of `backend`, `daemon` and `face_detection`, at the bridge's default unless the table says otherwise (`reachy:robot` leaves out the daemon's simulator settings, `headless`, `scene`, `camera`, `audio` and `sim_displays`): the detector's `score_threshold`, `width`, `target_fps` and `max_distance_m` appear at their defaults, for the file to set. Nothing else: the voice (`tts`), `audio` and the motion are the file's.

| Preset | Where | What it sets |
|---|---|---|
| `reachy:robot` | a Reachy Mini Lite over USB | `backend: "real"`; `daemon.spawn: "auto"`: the bridge spawns the hardware daemon of the robot plugged in. A wireless robot runs its own daemon: `robot.host` and `daemon.spawn: "never"` over this preset |
| `reachy:sim-desktop` | the MuJoCo simulator on this computer, with a window | `backend: "sim"`; `daemon`: `spawn: "auto"`, `headless: false`, the webcam as the robot's camera (`camera.source: "webcam"`), and the viewer's three overlays (`sim_displays`: `camera_overlay`, `robot_gaze`, `face_markers`) |
| `reachy:sim-headless` | the simulator with no window: Linux, a server, CI | `backend: "sim"`; `daemon`: `spawn: "auto"`, `headless: true`, the simulated scene as the camera (`camera.source: "sim"`) |

All three add `face_detection: {"detector": "yunet", "enabled": true}`. On macOS a headless simulator renders no camera, so `sim-desktop` is the one to use there ([e2e.md](e2e.md), "Platforms").

**The catalogue takes no settings.** Each capability is on at start when `activated.embodiment.capabilities` names it, and finds what it needs in the bridge's config. The robot builds every one the bridge's config can serve, activated or not, and the session holds the others ready ([activation.md](activation.md), "The body's catalogue"). The loader refuses an activated one the bridge's config cannot serve, naming the field to set; not activated, it is unavailable with the same words (`ReachyConfig.unavailable`, read from the bridge's config):

| Capability | What it needs in the bridge's config | Refused when | What the agent gets |
|---|---|---|---|
| `speech` | `tts` | `tts` is absent | the voice ("`say`"), the "How you speak" section |
| `robot_control` | nothing | — | the emotion and motor Commands, the "How you move" section with the emotion names ("`RobotControl`") |
| `people` | `face_detection`, a `detector` named and `enabled: true` | no detector, or detection off | the people entries, the "The people around you" section ("People: `PeopleInput`") |
| `tracking` | `motion.tracking`'s posture (the bridge's defaults when absent) | `people` is not activated | `start_tracking`, `stop_tracking`, the "Following a person" section |

- **What is configured but not activated stays in the bridge's config.** A `tts` with `speech` off still builds the bridge's voice, unused by the agent (the page provides the output, [capability.md](capability.md), "`page`"); face detection on with `people` off still boxes the faces on the page, and the agent is told nothing of them. Activation decides what the agent gets, never what the bridge runs.
- **The face detection's own settings** are named as the bridge names them (`reachy-mini-bridge/specs/vision/perception.md`): `detector` names what finds the faces (`"yunet"`, the bridge's shipped detector, upstream's own model, its weights a Hugging Face download on first use; `"custom"`, a detector registered from code, used by the tests); `score_threshold` (the confidence the shipped detector keeps a face from, strictly between 0 and 1; raised against posters and reflections, lowered to catch faces farther away); `max_distance_m`, **the distance gate on the people**: a face beyond it is in no report, is never one of the people present, is not boxed on the page and is never followed, and a person already present is kept through a margin of an eighth of the limit beyond it, then leaves as `"left"`; the committed template states `2.0`, so that people passing at the back of a room neither wake the agent nor draw the head; and the detector's cost knobs, `width` (default `640`; `null` the full frame) and `target_fps` (default `null`, once per new camera frame).
- **Tracking is the agent's: whom it attends to.** The posture (`mirroring`, `approach`, `personal_space`) stays the config's: the agent says *whether* and *whom*, the config *how*. `motion.tracking.enabled` is the bridge's start state, not the capability: `false` in the template, so the agent starts following; `true` starts the session tracking the bridge's automatic choice, until the agent says otherwise.

Its validation errors are the bridge's `ConfigError`, a `ValueError` subclass, so the loader's one error type holds. The block is the one place that imports `reachy_mini` at load (lazily, to validate `robot` keys against upstream's signature). No local device is opened: the microphone is the robot's device, and the ASR module needs no matching rate, since its source declares `bridge.mic_sample_rate` and the engine converts. The config has no `microphone`, `speaker`, `audio_processing` or `camera`: the robot has its own microphone and camera, and cancels its own echo; such a key is refused as unknown, by the bridge. It fills no `speaker` slot: its voice is its bridge's own, built from the bridge config's `tts`, so a `speech` a config defines cannot run in it ([device.md](device.md), "What is active").

## `ReachyEmbodiment`

```python
class ReachyEmbodiment(Embodiment):
    type_name = "reachy"
    catalogue = {
        "speech": RobotSpeechCapability,
        "robot_control": RobotControlCapability,
        "people": PeopleCapability,
        "tracking": TrackingCapability,  # requires ("people",)
    }

    def __init__(
        self,
        config: ReachyConfig,
        *,
        bridge: ReachyMiniBridge | None = None,  # test seam
    ) -> None: ...

    @property
    def config(self) -> ReachyConfig: ...
    @property
    def bridge(self) -> ReachyMiniBridge: ...  # the one bridge, built on first read
```

Construction keeps the config (and the injected fake, if any), names the body `"Reachy Mini"` and fills its two slots with devices not yet opened ("The devices"). The base class's `enter()` runs `connect()` and then opens them ([device.md](device.md), "The embodiment"); the session then runs `start()` when the robot is the agent's body ([embodiment.md](embodiment.md), "A body that can be switched to").

**The body's public surface is its bridge.** `bridge` is the one `ReachyMiniBridge` behind the voice, the microphone stream, the camera and every Command: one robot connection, one media session. It is what a capability written for the robot reads, the body's own four and another package's alike ([capability.md](capability.md), "Capabilities bound to a body"). The bridge is a library with its own documented interface, and it arbitrates everything that moves the robot, so a capability that goes through it cannot fight the body's own motion.

- **Built on first read**, as `ReachyMiniBridge(config.reachy)`, unless one was injected. The bridge builds the voice from its `tts` block at construction (degrading to no voice rather than raising), so it is not built in the body's constructor, which does no I/O. The first read is a capability's `before_enter`, or `connect()`.
- **Readable before the body is entered**, which is what `before_enter` is for: what the bridge takes only before it connects is given to it there, such as a face detector of one's own for `face_detection.detector: "custom"` (`await robot.bridge.set_face_detector(factory)`). The bridge refuses to connect in that mode with none registered, which is "no embodiment".
- **`config`** is the body's parsed config, whose `reachy` is the bridge's.

`connect()`, awaited on the app loop:

1. **The one `ReachyMiniBridge`, connected.** `await self.bridge.connect()` — the daemon (when configured), the robot connection, the media session, one check of each part, the emotions library and the face detector the config asks for come up; nothing runs and nothing moves until `start()`. The bridge has two pairs, `connect()` / `disconnect()` around the connection and `start()` / `stop()` around its session (`reachy-mini-bridge/specs/core/bridge.md`, "Lifecycle"); this body drives both, its `connect` / `disconnect` the first, its `start` / `stop` the second. Construction never connects, so **any** exception here (an upstream `reachy_mini` error, the bridge's `DaemonError`/`BridgeError`) propagates out of `connect()`, and so out of `enter()` — that is the "no embodiment" degrade in [embodiment.md](embodiment.md): the banner reads `Reachy Mini: …`, the agent runs on typed text with nothing to speak or move through. **The offline hint rides that message**: on a backend that needs something outside the process (`real`, `sim`), the failure is re-raised as a `RuntimeError` whose text is the original message plus how to develop with no robot (`reachy.backend` `"fake"` with no `daemon` block, or `"sim"`) — the banner shows it verbatim, and only this embodiment knows its backends, so the shared page carries no robot wording. On `fake` the error propagates untouched. A failed `connect()` has already unwound whatever it brought up, so there is nothing to disconnect. The enter is awaited without an app-side timeout, so a `sim` daemon that never becomes ready fails only after the bridge's `daemon.startup_timeout` (45 s by default). This single instance backs `say`, the mic stream, the camera and the action commands: one robot connection, one media session.
2. **The voice's health**, when the config can serve `speech` (it has a `tts`). After a successful enter (and only when no `bridge` was injected — a fake carries its own `say`): `bridge.synthesizer_error` set ⇒ `missing` gets `TTS: <error>`. The robot is up either way; `speech` is then unavailable with that reason, not returned, and the page's `say` shows the replies ([embodiment.md](embodiment.md)). The check at launch finds most of these first (a key unset, an unknown provider) and blocks `<body>.speech` alone, the bridge then built with no `tts` ([setup.md](setup.md), "A body's own capabilities").
3. **The emotion names**, always: `robot_control` is always built. `await bridge.list_emotions()` once, on the connected bridge — a snapshot the body keeps (the bridge loads its library once per connection, so nothing changes mid-session). A failure (on the real backend, the library is a HuggingFace dataset read) degrades to `missing` `Robot: emotions unavailable: …` and no names: "How you move" then lists none and `play_emotion` keeps its plain docstring.
4. **The people**, when the config runs face detection: `PeopleInput(bridge)` built, not started (the lifecycle starts its producer once the agent runs); detection runs once the bridge starts, since `people` needs `face_detection.enabled` in the bridge's config (an injected bridge built from another config gets it turned on at each `start()`). A failure here — the detector's build failing — degrades to `missing` `People: …` with no `people` capability, and so no `tracking` ([capability.md](capability.md), "Lifecycle", `requires`); the rest of the robot is up.
5. **The capabilities**, on the first `connect()` only, each one its config can serve, activated or not, built from what came up and added with `add_capability`, the call another package's capability is added with ([capability.md](capability.md), "Capabilities bound to a body"). Each of the four classes sets `embodiment = "reachy"`. A robot entered again keeps what it holds, its own four and what was added to it, over the same bridge. Whoever registers a face detector from code does it before each entry (a capability's `before_enter` runs before each).

`start()`, awaited on the app loop when the robot is the agent's body: `await bridge.start()` — the mic feed, the camera feed, wobbling, the detection loop and the motion loop come up, and every async verb binds to this loop. Then, with `people` and a bridge whose config does not run detection (an injected one), `set_face_detection(True)`, since the bridge resets that switch when it stops; a failure is logged and costs the people's updates, never the robot. A raise from `bridge.start()` propagates: the robot cannot be the agent's body ([embodiment-switch.md](embodiment-switch.md), "Applying it"). `stop()` is `await bridge.stop()`: the session's workers stop (the head eased to neutral), the connection stays, so the next `start()` is quick.

The members:

- **`capabilities()`**: what the body holds: each capability of its own that came up, activated or not, then whatever was added to it. Its own:
  - `speech`, a `RobotSpeechCapability` ([capability.md](capability.md)): `output` the bound `say` below, always once the robot came up; `effects` its first push to the speaker ("Effects"); `instructions` "How you speak" (`speaking_prompt_section`, in `capabilities/speech/capability.py`, [embodiment.md](embodiment.md), "Member by member"), the voice played out of the robot's speaker.
  - `robot_control`, a `RobotControlCapability` holding its `control`: `commands` `play_emotion`, `get_motors_state`, `set_motors_state` ("`RobotControl`"); `instructions` `moving_prompt_section(names)`: "How you move" (the emotions kept for a real moment, the motors assumed on, no narrating), then "Your emotions" naming every emotion when the names were fetched; `effects` an emotion's first motion.
  - `people`, a `PeopleCapability` holding its `PeopleInput` as `people` (for a UI to read who is present): `entries` and `producer` the `PeopleInput`; `instructions` `people_prompt_section()`.
  - `tracking`, a `TrackingCapability`: `commands` `start_tracking`, `stop_tracking`; `instructions` `tracking_prompt_section()`, "Following a person"; `requires` `("people",)`.
- **The devices**, two, in the `microphone` and `camera` slots, each when `activated.embodiment.devices` lists it:
  - `RobotMicrophoneDevice` (`MicrophoneDevice`): `capture(preferred)` is the `RobotMicSource` below, built once the bridge is connected (it reads the bridge's rate, known from `connect()`), `preferred` ignored since the robot's stream has its own format; `error` its `capture_error`.
  - `RobotCameraDevice` (`CameraDevice`): `feed(fps=…)` is the `RobotCameraFeed` below, `fps` ignored (the feed runs at the daemon's rate, the gesture stages pace themselves); `latest()` the bridge's newest image; `error` always `None`.

  Their `open` and `close` do nothing: `bridge.mic` and `bridge.camera` are the bridge's own, started with its session and alive until it stops — a consumer subscribes to them, never starts or stops them.
- **`view()`**: `robot_view(bridge)`: the camera with the faces, the head line and the people ("The page view", below).
- **`disconnect()`**: `await bridge.disconnect()`: stops the session if it still runs — the motion loop, the camera feed (its `latest()` reads `None` from then on), the mic feed (ending every `audio_input()` subscriber) — then the media session, the robot connection and the managed daemon; a no-op on a bridge that never connected. The lifecycle stops the body, then exits it, after every capability's producer is stopped, so the mic pump is cancelled and the hand stage joined while the feeds are still live ([app.md](app.md), "Wiring and lifecycle").

### `say`

```python
async def say(self, text: OutputStream) -> str:
    """Your voice: spoken aloud to the person, out of the robot's speaker."""
```

A thin, non-raising wrapper over `bridge.say_stream` (`reachy-mini-bridge/specs/audio/audio.md`, "`say_stream`"). WICA calls it at the `<say>` tag's first words with an `OutputStream` of the tag's body, and the bridge's tts-engine synthesizer speaks from those first words while the model is still writing. It hands the bridge the tag's body cleaned into sayable text, from its first words (`speakable`, [embodiment.md](embodiment.md), "What reaches a TTS is sayable"): a tag that ends with nothing to say — empty, whitespace, or only punctuation, markup or emoji — returns `"TTS error: text must not be empty"` without touching the robot. Any exception from `bridge.say_stream` (no synthesizer, a synthesis or media failure) maps to `"TTS error: <message>"`; success returns `"OK"`. `say_stream` completes when the utterance has been heard on the robot, so the output stays `running` for the real duration of the speech. Cancelling the output's task is how speech stops: the bridge flushes the speaker and closes the text stream. Like `say`, one utterance plays at a time and the newest wins. `OutputStream.heard` is not set: after a cut the model's history keeps the whole text it wrote.

### `RobotMicSource`

The `AudioSource` (`asr-engine/specs/audio-source.md`) the ASR engine drains — **one subscriber** of the bridge's mic feed, `bridge.mic` (`reachy-mini-bridge/specs/audio/microphone.md`). The feed is the **one reader** of the robot's microphone: a thread the session owns, looping upstream's one-shot `get_audio_sample()` into a 2 s ring, and every `audio_input()` call is an independent subscriber with its own cursor, receiving every chunk in order. So this source never splits the capture with another consumer — a wake-word detector or a level meter added later subscribes beside it and both hear everything — and nothing in this app calls `get_audio_sample()`:

```python
class RobotMicSource:
    def __init__(self, bridge: ReachyMiniBridge, *, maxsize: int = 200) -> None: ...
    def start(
        self,
    ) -> asyncio.Queue[
        bytes
    ]: ...  # cancel any live pump, spawn a fresh one, return its queue
    def stop(self) -> None: ...  # cancel the pump task
    @property
    def capture_error(self) -> str | None: ...
```

- `start()`/`stop()` are **synchronous** — the protocol the engine drives its source through: it calls `start()` (not awaited) from inside its start coroutine to obtain the queue and `stop()` on teardown. `start()` grabs the running loop and `create_task`s the pump (the `async for chunk in bridge.audio_input()` loop lives there), returning the queue immediately. It must be **restartable**: each `start()` resets its queue, task and `capture_error`, and first cancels any pump still live from a `start()` with no intervening `stop()`, so no pump is orphaned.
- `bridge.audio_input()` (the defaults: `mono=True`, `preroll_s=0.0` — the capture from the pump's start on) yields **int16 LE mono PCM at 16 kHz**, so the pump is "iterate and enqueue", no resampling. The source declares that as its `audio_format` (mono linear16 at `bridge.mic_sample_rate`, read at construction — the source is built once the bridge runs), and the ASR engine converts it for a module fed another rate. The audio is already echo-cancelled by the XVF3800.
- **Bounded, drop-oldest queue.** At most `maxsize` chunks (200 ≈ 2 s of the robot's 10 ms blocks); when the engine falls behind, the oldest chunk is dropped — stale speech is useless, memory stays bounded. This queue, not the bridge's ring, is where the engine's lag is absorbed: the pump only enqueues, so it always keeps up with its subscription and the bridge's lapped-subscriber gap warning never fires for it.
- **A dead stream is visible, not silent.** If `audio_input()` raises, or ends on its own (the media session closed under it), the pump logs it and records `capture_error` (`"mic stream failed: …"` / `"mic stream ended"`); the engine would otherwise keep reporting `running` while hearing nothing. A deliberate `stop()` records nothing.

### `RobotCameraFeed`

The `CameraFeed` ([gesture-input.md](gesture-input.md), "Frames come from the embodiment") over the bridge's camera feed, `bridge.camera` (`reachy-mini-bridge/specs/vision/camera.md`) — the **one reader** of the robot's camera: a thread the session owns, looping upstream's one-shot `get_frame()` and publishing the newest `CameraFrame` (`frame_id`, `ts`, the BGR `HxWx3` `uint8` `image`, `head_pose`) for any number of consumers — the bridge's face-detection loop, this app's hand stage — to sample without stealing frames from one another. `CameraFrame` is a `FrameLike` by shape, so the hand stage consumes it as it stands:

```python
class RobotCameraFeed:
    def __init__(self, bridge: ReachyMiniBridge) -> None: ...
    def open(self) -> None: ...  # nothing: the feed is the session's, started at enter
    def close(self) -> None: ...  # nothing: never stops the bridge's feed
    def latest(self) -> CameraFrame | None: ...  # bridge.camera.latest()
    @property
    def published_count(self) -> int: ...  # bridge.camera.published_count
    @property
    def capture_error(self) -> str | None: ...  # always None (below)
```

- **A thin adapter, deliberately.** `latest()` and `published_count` forward to `bridge.camera`; nothing is copied, paced or re-numbered — the frame the hand stage reads is the very object the bridge's detector read, at the daemon's rate (10 fps on a local daemon; the stages sample at `vision.fps`). Reading the feed is an instant, thread-safe call from the hand stage's own thread: no hop to the app loop, no timeout, nothing async — the loop the bridge was entered on is not needed here.
- **`open()` / `close()` are no-ops.** The feed's lifecycle is the session's: the bridge's `start()` starts it after the media session, its `stop()` stops it and resets `latest()` to `None`. The adapter never calls `bridge.camera.start()` / `stop()` — stopping it would blind the bridge's own face detection and head tracking, which sample the same feed. (The adapter exists for exactly this reason: the bridge's feed has `start`/`stop`, and the gesture module's protocol has `open`/`close`, so it cannot be handed over by accident.)
- **`capture_error` is always `None`.** The feed has no failure of its own to report — a read that keeps failing is logged by the bridge and the last frame stays published; "no frame" is simply `latest()` not advancing. The gesture module's stall detection covers that (`no camera frame for 3 s` on the Vision line — the headless sim's absent camera, a daemon with no camera, the macOS camera draw the bridge's launcher works around), so a dead camera is visible without the adapter inventing an error.
- No mirroring: the robot's view is not a selfie. The frame is shared and read-only by the feed's rule; the hand stage only reads it (the crop it publishes is a copy, the library's rule too).

### The speaker

`RobotSpeakerDevice`, in a `speaker` slot the file may activate (`activated.embodiment.devices`): audio already made, played through the bridge's `play_audio_stream`, which goes through the robot's own echo cancellation and sways its head as speech does. The robot's own voice does not use it: it speaks through the bridge's synthesizer. Its user is the realtime agent with audio replies ([realtime-agent.md](realtime-agent.md), "The Reachy Mini's speaker"). A file that does not list it fills no `speaker` slot, as before.

## Effects

What the latency view takes as each Command's effect, declared by the capability that holds the Command ([latency-view.md](latency-view.md), "`EffectStart`"): `say` ends at `first_push` on the bridge's `reachy_mini_bridge.say` span — the first audio handed to the robot's speaker; the bridge does not measure the delay from there to the sound — and `play_emotion` at `motion_started` on `reachy_mini_bridge.play_emotion`, the robot beginning to move. The names are the constants `reachy_mini_bridge.tracing` exports.

## People: `PeopleInput`

The robot's own perception, delivered to the agent as the `people` capability's entries and producer ([embodiment.md](embodiment.md), "The body describes, the lifecycle connects"): the **people in front of it**, read from the bridge's people present and head tracking (`reachy-mini-bridge/specs/vision/perception.md` "The people present", `specs/motion/head_tracking.md`). The word is the bridge's: a *person* is someone the bridge holds present — present, not known: their number lasts while they are perceived; the bridge keeps *user* for an identity that would persist across visits, which nothing models yet. The bridge decides who that is — a face confirmed over 0.3 s, kept while a move of the robot's own looks away, dropped after 2 s missing where the camera looks or 20 s unseen — so this module only *words* it: it owns which changes wake the agent, what each says, and the standing picture of who is there.

**Only what concerns whom the robot attends to wakes the agent.** Two changes, no other (2026-11-18): **the tracked person leaving** — the person the head follows, or the one the agent pinned — and **a person arriving while nobody is tracked**. Everything else — another person arriving while the head follows someone, a person it does not follow leaving, the personal space — wakes nothing and is **not an event**: it changes only the standing entries (`people_in_view`, `personal_space`), where the next step, whatever wakes it, reads who is there as background. Writing it to `person_event` as well would hand it, for the entry's 2 s, to any step another input woke — a finished command — as something that just happened, and the model, told it may greet an arrival, greets someone it never meant to address (observed 2026-11-18). Why: every wake is a model call, and one that lands mid-sentence or mid-emotion can derail what the robot is doing; on the real robot, an emotion sweeps the camera across the room, and each face it catches on the way is a genuine arrival to the bridge, which woke the agent for people the person in front of it never saw. Telling the model to ignore those in the persona would keep every call and leave the choice to the model's compliance; the gate is in the code, and the persona says what the two wakes mean.

```python
Side = Literal["left", "front", "right"]


@dataclass(frozen=True)
class PersonChange:  # one of person_event's: what just happened to a person
    kind: Literal["arrived", "present", "left"]  # present: already in view at start
    person: int
    side: Side | None = None
    distance_m: float | None = None
    # wakes the agent: the tracked person leaving, or an arrival with nobody tracked
    wakes: bool = False


@dataclass(frozen=True)
class PersonInView:  # one of people_in_view's
    person: int
    side: Side
    distance_m: float | None
    in_view: bool = True  # False: the camera is not framing where they were


@dataclass(frozen=True)
class PersonalSpace:  # personal_space's value while judged
    person: int | None  # the person inside; None: nobody
    distance_m: float | None = None
    # what just happened, for SPACE_CHANGE_S: "came_in" (person entered) or "stepped_out" (`left` left)
    change: Literal["came_in", "stepped_out"] | None = None
    left: int | None = None


@dataclass(frozen=True)
class TrackedPerson:  # tracked_person's value
    active: bool  # tracking on
    person: int | None = None  # the person followed
    pinned: int | None = None  # the person the agent chose; None: the automatic target
    pinned_present: bool = False


class PeopleInput:  # an `Input` (embodiment.py)
    def __init__(
        self,
        bridge: ReachyMiniBridge,
        *,
        clock: Callable[[], float] = time.monotonic,
        refresh_s: float = STANDING_REFRESH_S,
    ) -> None: ...
    @property
    def entries(
        self,
    ) -> Sequence[
        InputEntry
    ]: ...  # person_event, people_in_view, personal_space, tracked_person
    async def start(
        self, deliver: Deliver
    ) -> None: ...  # the start-up snapshot, then the watchers
    async def stop(self) -> None: ...  # cancels the watchers


def people_prompt_section() -> (
    str
): ...  # "## The people around you …", appended to the persona
```

**One entry per concept, each holding what was perceived.** The World holds objects — `person_event` a tuple of `PersonChange`, `people_in_view` a tuple of `PersonInView`, `personal_space` a `PersonalSpace`, `tracked_person` a `TrackedPerson` — and each entry's `serialize_fn` words them for the prompt, its `display_fn` for the transcript, as `speech_input` holds the transcript and its serializer says *heard*. So the World panel shows the objects, the prompt the words. Positions are kept as coarsely as they are said — a side, a distance to 0.1 m (0.5 m past a metre) — so a person swaying changes no value and writes nothing.

| Entry | Kind | Wakes the agent | Rendered (examples) | In the transcript |
|---|---|---|---|---|
| `person_event` | transient, `tuple[PersonChange, ...]`: `ttl` `PERSON_EVENT_TTL` (2 s), `None` renders nothing — like `speech_input` | when a write brings a change that `wakes` (`person_event_wakes`): the tracked person leaving, a person arriving (or present at start) while nobody is tracked; other changes are not written to it (only the standing entries change) | `A person came into view: person 3, about 0.7 m away, in front of you.` · `Person 3, whom your head was following, left your view.` · `A person is in view as you start: person 3, …` | `👤 <the event>` |
| `people_in_view` | **standing**, `tuple[PersonInView, ...]`: no TTL | never | `In view: person 3 (about 0.7 m away, in front of you), person 5 (about 1.5 m away, to your left; out of your sight right now).` · `Nobody is in view.` · omitted while detection is not running | `👥 <who is present>` |
| `personal_space` | **standing**, a `PersonalSpace`, judged only while the head follows someone (the bridge judges it for the followed person); omitted with tracking off | never (2026-11-18: it did, on who is inside changing; the bridge judges it from the face's size, which a move of the robot's own blurs and skews) | just changed: `Person 3 just came into your personal space: they are very close to you (about 0.3 m away).` · `Person 3 just stepped back out of your personal space; nobody is in it now.` — settled: `Person 3 is in your personal space, very close to you (about 0.3 m away).` · `Nobody is in your personal space.` | `📏 <the line>` |
| `tracked_person` | **standing**, a `TrackedPerson` | never | `Your head is following person 3, as you chose.` · `Your head is following person 3.` (the automatic target) · `Your head is turning to follow person 3, as you chose.` (between a pin and that person's next sighting: the bridge reports the pin from the call, the follow from the sighting) · `You chose to follow person 3, who is not in view; your head is waiting for them.` · `Your head will follow whoever comes in front of you; it follows nobody yet.` · `You are not following anyone with your head.` | `🎯 <the line>` |

The standing entries — `people_in_view`, `tracked_person` and `personal_space` — are the app's exception to "no mirrored embodiment state" ([app.md](app.md), "World, Commands, persona"): the agent holds the tracking Commands, and to follow person 3 it must know, in the step where it decides, that person 3 is present and whom it follows already.

**What each bridge change becomes.** Two watchers on the app loop, each reading every published report in order (`changes(every=True)`, so a busy loop misses no arrival):

| Bridge change | `person_event` | The standing entries |
|---|---|---|
| `bridge.people`: `arrived` | while nobody else is tracked, one line per person: `A person came into view: person <n>, <where>.`, waking; otherwise nothing | re-rendered |
| `bridge.people`: `left`, reason `"left"` (missing where the camera looked) | the tracked person: `Person <n>, whom your head was following, left your view.`, waking; anyone else: nothing | re-rendered |
| `bridge.people`: `left`, reason `"unseen"` (the 20 s net) or `"stopped"` (detection stopped) | nothing: nobody was seen walking away | re-rendered |
| `bridge.people`: `identified`, `active` | nothing (no recognising detector yet) | re-rendered |
| `bridge.head_tracking`: any change (tracking on or off, the followed person, the pin, the personal space) | nothing | re-rendered; the tracked people noted (below) |

- **Where a person is, in words.** The side from the face's `x` at its last sighting — `to your left` below −⅓, `to your right` above ⅓, `in front of you` between (the robot's camera is not mirrored: the image's right is the robot's right) — and the distance from its `distance_m`, `about 0.7 m away` (to 0.1 m below 1 m, to 0.5 m from there; left out when the bridge has none). Both are relative to where the head looked: good for "look at the person on your left" in the moment, not a map.
- **The standing entries are kept current, cheaply.** They are re-rendered on every change above and once a second (`STANDING_REFRESH_S`), and each is written only when its value changed — so a person moving a little rewrites nothing, and one stepping from one side to the other is seen within a second.
- **Who is tracked, as the module last saw it.** *Tracked* is the person the head follows (`track_id`) and the person the agent pinned (`pinned_track_id`), while tracking is on. The two watchers are separate tasks, so the head tracking report that drops a departed person may be read before the people report saying they left — and, with the automatic target, the one that grabs a newcomer before the report saying they arrived. So the module keeps its own set of tracked people, refreshed from `bridge.head_tracking` on every re-render, where a person dropped from tracking **because they are no longer present** stays until their departure has been judged. A departure wakes when the person was in that set; an arrival wakes when the set holds nobody but the people arriving in that same report (a newcomer the tracker grabbed first is not *somebody tracked*). The start-up snapshot follows the arrival rule.
- **A wake is judged per change, not per write.** Each `PersonChange` carries `wakes`, decided when it is produced; `person_event_wakes(old, new)` wakes on a write bringing a change that wakes and was not in the previous value — so a non-waking change appended to a waking one (below) does not wake twice.
- **The personal space says what just changed.** A change is written with what happened (`change`: `came_in`, or `stepped_out` with the person who `left`) and rewritten settled `SPACE_CHANGE_S` (2 s) later, so a step that happens to run within those seconds reads that it just happened. It wakes no one: the persona no longer asks for a reaction to it.
- **Events that land together are written together.** A `person_event` write within `EVENT_JOIN_S` (0.5 s) of the previous one appends its changes to it rather than replacing them, so two arrivals on one coalescing window both reach the step they wake; later, a write starts afresh. Whether the joined write wakes is judged on the changes it adds (above).
- **An event is written inside a perception span** ([latency-view.md](latency-view.md), "The perception span"): a root span from the event's origin — for an arrival, the first sighting of the arriving person's track (`Person.first_seen_ts`), with the bridge's confirmation as a wait step (`confirming the person`); otherwise the report's frame — so the reaction it wakes is measured from it. The bridge's stamps are converted with its `tracing.wall_clock`.
- **The start-up snapshot.** The bridge's detection starts with the session, before the agent runs, and a subscription sees only what is published after it. So `start` reads who is already present first, in the same loop step as subscribing, delivers the standing entries, and — when someone is there — one `person_event`, `A person is in view as you start: …`, so the robot greets whoever stands in front of it at launch (waking, unless tracking already follows someone else).
- **What it never claims.** A number is a track, not an identity: the same person coming back after a break gets a new one, and the wording never says *the same person* or a name.
- **A non-raising producer.** A watcher that fails is logged and ends; the robot keeps running, the entries stop changing. `stop` cancels both watchers and the refresher and waits for them.

## The page view

What the page's camera and Vision section show of the robot ([app.md](app.md), "What the user sees"), from `embodiments/reachy/view.py`. One read of the bridge's published reports per tick, no round trip to the robot:

```python
def robot_view(bridge: ReachyMiniBridge) -> EmbodimentView: ...
def draw_faces(
    frame: np.ndarray,  # RGB
    positions: Sequence[tuple[float, float]],  # normalised, [-1, 1], x right, y down
    target: int | None = None,  # the index drawn thicker: the face the head follows
    *,
    labels: Sequence[str] = (),  # per face, "#<id>"
    mirror: bool = False,
) -> np.ndarray: ...
def people_markdown(people: PeopleReport, tracking: HeadTrackingReport) -> str: ...
```

- **The frame** — `bridge.camera.latest()` through `display_frame`, then `draw_faces` with the faces of `bridge.faces.value`: a green square on each (side 15 % of the frame's height), the one whose `track_id` the head follows (`bridge.head_tracking.value.track_id`) drawn thicker, the frame flipped (`mirror=True`), and each face's `#<track_id>` stamped above its square — below it when there is no room above — in green on a black plate, **after** the flip, so it reads the right way round; a 3×5 bitmap font of the digits and `#`, scaled with the frame's height. Plain numpy, no vision code. No frame (before the first, after the session) ⇒ none.
- **The status** — `people_markdown`, under a `People` subheading: a **head line** — `**Head:** follows #4` (`, pinned` when the agent pinned them), `watching` (`, waiting for #3` while a pinned person is not followed), or `tracking off` — then a **people table**, one row per person present (`bridge.people.value`, in `track_id` order): `#id` (`●` on the one the head follows), `seen`, `in view`, `missing` (s), where (the side and distance as the agent is told them, `PeopleInput`'s wording — the camera's own left and right, not the mirrored picture's), with `_No detector is looking._` while detection is not running and `_Nobody present._` when it is and nobody is. The faces on the frame are who is in the picture; the people are who is present — through an emotion that turns the head away, a person stays in the table, `in view` no, under the same number.
- **No detector configured** ⇒ the frame without faces and no status.

## `RobotControl` — the action commands

The agent does not just talk, it *acts through the robot*: a small set of WICA **Commands** wrapping `ReachyMiniBridge` verbs, the same first-class, observable, cancellable mechanism `say` uses. The bridge holds all robot state and orchestration; this is a thin, **non-raising** adapter.

```python
def emotions_prompt_section(
    names: Sequence[str],
) -> str: ...  # "## Your emotions …", appended to the persona


class RobotControl:
    def __init__(
        self,
        bridge: ReachyMiniBridge,
        *,
        emotions: Sequence[str] | None = None,
        tracking: bool = False,
    ) -> None: ...

    def commands(self) -> tuple[Command | Callable[..., Any], ...]:
        """play_emotion (a Command whose description names the valid emotions, when known),
        get_motors_state, set_motors_state, and — with `tracking` — start_tracking, stop_tracking."""

    async def play_emotion(self, name: str) -> str:
        """Play a physical emotion on the robot — a short recorded motion, e.g. "happy" or
        "curious". The motors are on by default: just play it — only if the reply says they are
        off, enable them and play it again."""

    async def get_motors_state(self) -> str:
        """Report whether the motors are enabled, disabled, or in gravity-compensation
        (limp-but-held). Assume they are enabled; only read them back when a move has just
        reported them off or moved in an unexpected way."""

    async def set_motors_state(self, state: str) -> str:
        """Set the motors: "enabled" (ready to move), "disabled" (limp), or "gravity_compensation"
        (a gentle rest — the head holds position). They are enabled by default, so call this only
        to recover after a move reported them off, or to rest them."""

    async def start_tracking(self, person: int | None = None) -> str:
        """Follow a person with your head, to show whom you are paying attention to. Give their
        number from the people in view to follow that person only; leave it out to follow whoever is
        in front of you. Your head keeps following until you call stop_tracking."""

    async def stop_tracking(self) -> str:
        """Stop following people with your head; it goes back to its idle movement."""
```

- **Registered as Commands** when the session adds the `robot_control` and `tracking` capabilities ([session.md](session.md)) (`RobotControl.commands()` builds both sets): a bound method's name/signature/docstring is what the model sees, except `play_emotion`, which — when the names are known — is wrapped as `Command(play_emotion, description=…)` listing the valid names right where the model picks the tool. With no names the docstring is used unchanged.
- **Non-raising, like every Command.** `play_emotion` **moves the robot**, so the bridge raises `MotorsNotEnabledError` when the motors are not `"enabled"`: caught and returned as `"Can't do that: the motors are off. Call set_motors_state('enabled') first."` — the agent decides to enable and retry; the app never silently auto-enables (the bridge's fail-fast stance). An unknown emotion name or motor state (`ValueError`), or any other `BridgeError`/connection error, returns `"<verb> failed: <message>"` — for emotions followed by `Valid names: …` when known. Success returns a short confirmation or the state read back.
- **The motors are assumed enabled; their state is checked only on failure.** Enabled is the normal state of a running robot, and a state check before every move costs a turn (and, under the no-collision rule below, a whole extra step) to learn what is almost always already true. So every description — the two motor docstrings, `play_emotion`'s, and `robot_control`'s "How you move" — tells the model to just move, and to reach for `set_motors_state("enabled")` **only** after a move has come back with the motor-precondition message, then retry. `get_motors_state` stays registered, as the read-back for that recovery (and for an unexpected move), not as a pre-flight check. This is prompt/description guidance, not a guard: the bridge's precondition is unchanged and still the thing that reports the truth.
- **No `list_emotions` command.** The names are known at startup and given to the model up front (the prompt section as `robot_control`'s instructions, the tool description through its Commands), both in the model's cached prefix; a round-trip command would spend a turn on information that never changes during a session.
- **Tracking is the agent's: whom it attends to.** `start_tracking(person)` is `bridge.start_head_tracking(track_id=person)` — that person alone, pinned (`person` left out: the bridge's automatic choice, the biggest face in view) — and `stop_tracking()` is `bridge.stop_head_tracking()`. Registered only as the `tracking` capability, which requires `people`, since the numbers come from `people_in_view`. Non-raising: a person no longer present (the bridge's `ValueError`) answers `"Can't follow person <n>: they are not in view."`, any other failure `"<verb> failed: <message>"`, success `"OK — your head now follows person <n>."` / `"… whoever is in front of you."` / `"OK — your head no longer follows anyone."`. A pinned person who leaves leaves the head waiting on them (the bridge keeps the pin): the agent hears the departure and pins someone else, returns to automatic or stops. Tracking moves the head through the motion loop's gaze layer, not as a primary — an emotion plays over it and the gaze blends back — so it collides with neither `say` nor `play_emotion`.
- **Presence, breathing, wobbling are not agent-facing.** Observed behaviour showed the model treating idle aliveness as its responsibility when tracking was exposed as a switch (plan 202609161700 removed it); it is not — the bridge's motion loop keeps the robot alive between verbs, driven by the `motion` config, and the persona stays silent about all of it. Tracking came back as *whom to attend to*, worded so in the descriptions and in `tracking`'s instructions, with the people to choose from in front of the model.
- **Not independent of `say`.** `play_emotion` plays a sidecar sound and moves the head, so it collides with a `say` in flight; WICA runs a response's Commands concurrently, so the persona's action rules (below) sequence them across steps. No lock in v1 (open question 1).

## Entry point

The app's one command, `wica-interaction` ([app.md](app.md), "Wiring and lifecycle"): it builds the body with `ReachyEmbodiment.from_config(config)`. The class is declared under the `wica_interaction.embodiments` entry point as `reachy`, its entry naming the `reachy` extra ([device.md](device.md), "Bodies a config can define"). This package, and the bridge with it, is imported only for a file whose body is a `reachy` definition; without the `reachy` extra such a file opens the page with a banner line naming it ([configuration.md](configuration.md), "Loading").

`run_app` ([app.md](app.md)) requires `--config`: the committed `examples/configs/reachy.json` is a template (the Hugging Face Hub agent, the local `mlx-audio` recognizer and `phonon` voice, a simulator daemon the bridge spawns itself with the webcam as its camera, its voice, the shipped `yunet` face detector running and head tracking off at start (the agent's to start), its four capabilities, `hearing` and `hand_signs` activated; the bridge's config keeps to the fields that matter here and leaves the rest at the bridge's defaults) to copy and point at what you drive — `"real"` for the physical robot, `"sim"` for the MuJoCo simulator, `"fake"` (with no `daemon` block) for offline development.

## Persona

[prompts/reachy.md](../prompts/reachy.md), the robot's part of the persona after the shared [prompts/character.md](../prompts/character.md) ([embodiment-switch.md](embodiment-switch.md), "The persona"): the voice and mind of a Reachy Mini in a spoken, physical interaction. When the robot becomes the agent's body (`on_activation`), it plays one short welcoming emotion of its library, the first whose name says cheerful, welcoming, enthusiastic, happy or hello; it does nothing when deactivated, the bridge putting it to sleep when it stops. What states an ability is its capability's instructions, appended when it is activated ([capability.md](capability.md), "Decided"): how it speaks (`speech`), how it moves (`robot_control`'s "How you move" — `play_emotion` kept for a real moment, a few times in a conversation at most, most replies having none (the tool description repeats it); the emotion names listed below it; the motors assumed on with `set_motors_state("enabled")` kept for recovering from a move that reported them off, resting in `gravity_compensation`; never narrating movements; presence, breathing and wobbling its own, with no command), the people it sees (`people`) and following them (`tracking`); dictation is the `hearing` capability's section ([asr-bridge.md](asr-bridge.md)). It carries the shared **self-knowledge rules** ("What you can do, and what you know" — [app.md](app.md), "World, Commands, persona"): the robot can do only what its commands do — no command looks left or nods, so a request for one is declined out loud, never pretended — and it knows its own state only from the commands it called, their results, and the World: it is not following anyone unless `start_tracking` succeeded or `tracked_person` says so. It carries the three **action rules** WICA's generic primer cannot know, because these Commands share one body and one speaker:

1. **No colliding actions in one turn.** Speaking (a `<say>` tag) with `play_emotion` (the emotion's sidecar sound plays over the speech and its motion fights the talking head), two emotions, a move with a motor-state change, a `cancel_command` with the action replacing what it cancels: do the first, then the next in a later step once the first is observed complete. Things touching different parts may go together. A prompt rule, not a guard.
2. **Order matters.** Dependent actions (enable → move; stop one thing → start the next) are done in that order across turns. The end of speech wakes no step by itself (WICA's output wakes only through the model's `<next>` note), so speak → then act (stop following, an emotion already decided on) is one response: the tag, and a `<next>` note naming what remains. The example is deliberately not "the emotion that goes with it": worded that way, a first session showed the model treating every reply as speech plus an emotion; most replies carry no `<next>` note.
3. **Spoken feedback for every request.** Acting is not answering: when asked to start, stop, change or cancel something, do it, then say what was done once it is observed done — a request never ends in a silent action. This rides WICA's completion re-trigger: an action Command's completion, `cancel_command`'s included, wakes a step.

Like the computer persona, it says nothing about hands: the "Hand signs" section (with the `stop` rule) is the `hand_signs` capability's ([gesture-input.md](gesture-input.md)). Nor does it describe the people it sees: `people_prompt_section()` is the `people` capability's instructions — what the four entries say; that a number is a label, never said aloud, and the same person may come back under another; that it is woken by its people only twice — someone arriving while it follows nobody, and the person it follows leaving — and that other comings and goings show only in who is in view, and who is very close in the personal space, for it to know, not to react to; that an arrival may be greeted and the followed person seen off — or neither, without breaking off a conversation; and `tracking_prompt_section()` is `tracking`'s, how to attend: follow a person who comes into view when the head follows nobody, the one it talks with when several are there; when the followed person leaves, follow another person in view if there is one (automatic tracking may already have turned to them: `tracked_person` says), stop when nobody is left — tracking going together with speech in one turn, since it collides with nothing. These rules are persona text, verified by reading; the tests drive the scripted `fake` provider and never exercise the model's compliance.

## Testing

`tests/embodiments/reachy/` — the bridge's `fake` backend or a fake `ReachyMiniBridge` (no daemon, no hardware, no cloud):

- **Config:** `WicaInteractionConfig.from_json_file` on a file with a `reachy` definition yields its `ReachyConfig`; its `reachy` is `ReachyMiniConfig.from_dict` of the `config` as written; an empty `config` ⇒ the bridge's defaults; a bridge validation error surfaces as `ValueError` (which fields and values it refuses is the bridge's own to test); what is configured but not activated stays in the bridge's config; `speech` activated with no `tts`, `people` activated with no detector or detection off: each refused naming the field; a `microphone`, `speaker`, `audio_processing` or `camera` key is refused; `slots` names the devices the file activates, a `speaker` is refused as a device the robot does not have, and a `speech` definition activated without the robot's own is refused for want of a speaker; `tracking` without `people` is refused; each preset parses with the bridge's loader, and a file activating the whole catalogue over it (with a `tts` of its own) loads; **the committed reachy template loads**.
- **Enter / members:** with a fake bridge, `enter()` connects it and does not start it, `start()` starts it once (`running` reads `True`) and `stop()` stops it with the connection kept, `speech`'s output is the `say`, the microphone device's source is a `RobotMicSource` over it, `robot_control` has the three actions with `play_emotion` described by the fetched names and instructions "How you move" naming every emotion and the `play_emotion` command; a `connect()` that raises propagates out of `enter()`, carrying the offline hint on a non-`fake` backend and untouched on `fake`; a failing `list_emotions` degrades to `Robot: emotions unavailable` with the plain docstring and "How you move" naming no emotion; `synthesizer_error` yields the `TTS:` line, `speech` unavailable with it and not returned; a capability not activated is not returned, and without `robot_control` no emotion fetch is made; `bridge` is the injected one, and without one is built on first read, once, and is readable before `enter()`; `exit()` disconnects the bridge.
- **Added from outside:** a capability added to an entered robot with `add_capability` is listed by `capabilities()` after the robot's own (one written for another body type is refused by the base class, tested with it). Through a session built from a config: a scripted capability class written for `reachy`, defined in the test, registers a face detector with `bridge.set_face_detector` in its `before_enter`; over the `fake` backend with `detector: "custom"`, the body then enters, the bridge runs that detector, and the capability is held by the body and added to the agent.
- **`say`:** WICA reads the voice as a streaming output Command; a tag's pieces reach `bridge.say_stream` and `say` returns `"OK"`; the first words reach the bridge before the tag closes and `say` returns only after it; a tag with no text, or with nothing sayable in it, returns the empty-text error without calling it; an exception maps to `"TTS error: …"`.
- **`RobotMicSource`:** `start()` returns a queue receiving the bridge's chunks in order; `stop()` cancels the pump; a raising or ending stream sets `capture_error`, a restart clears it; undrained, only the newest `maxsize` chunks are kept; a second `start()` without `stop()` leaves one stream open.
- **`RobotCameraFeed`:** over a fake bridge carrying a fake `camera` (a settable frame published under an advancing `frame_id`, `start`/`stop` calls recorded): `latest()` is the bridge's frame object itself and `published_count` its count; `open()` / `close()` call neither `start()` nor `stop()` on the bridge's feed; `capture_error` is `None`; the camera device of an entered embodiment returns one over its bridge. Through `GestureInput` with the scripted detector/classifier, a sign on the fake feed's frame is delivered — the robot path end to end, no `StreamProvider` involved.
- **`PeopleInput`:** over a real `ReachyMiniBridge` on the `fake` backend, its detector a scripted `FaceDetector` registered through `face_detection.face_detector` (`custom`) — faces shown and hidden as `PixelFace` boxes on the fake's frames, so the bridge's own confirmation, tracks, departures, pin and personal space run unmodified: the four entries and which wake; a face shown → one `person_event` naming its number, side and distance, and `people_in_view` listing it; the face hidden, nobody following it → no event, `people_in_view` empty once the bridge drops it; a person replacing another nobody follows → only the arrival is an event; a face at start-up → the start-up event; two faces at once → one write carrying both lines; detection stopping → no event, `people_in_view` omitted; `tracked_person` through the pin, the automatic target and tracking off; `personal_space` omitted with tracking off, nobody once tracking starts, the followed person inside when their face fills the frame and nobody again when it shrinks — the World woken by neither; which events wake, through a real World: an arrival with nobody tracked wakes, a second arrival while the head follows the first and a person not followed leaving are no event at all (only `people_in_view` changes), the followed (or pinned) person leaving does, with the following wording; no write for a face that merely moves; `stop` ending the watchers. The wordings, `personal_space` and `person_event_wakes` on their own, as pure functions.
- **The page view:** over the `fake` bridge with a scripted face: the frame is the fake's camera frame, mirrored, with the face's square in green where the mirrored face is and its `#<id>` label, read the right way round; the people table lists that person, `●` once the head follows them and the head line `follows #<id>, pinned` after a pin; `_Nobody present._` before the face; `draw_faces` marking a face's pixels, the followed one thicker, and stamping a label below its square at the frame's top edge, as a pure function.
- **Enter with `people` and `tracking`:** `people`'s entries and producer the people input, its instructions the people section, which does not teach following; `tracking` the two tracking Commands and the "Following a person" section, requiring `people`; a detector that fails to build: `People: …` in `missing`, neither capability returned.
- **`RobotControl`:** `play_emotion(<known>)` records the move; `<unknown>` returns a non-raising failure naming the valid names; with motors disabled the motor-precondition message (pinned on the `fake`, which honours it — the sim daemon ignores motor-state changes); `get_motors_state()` reflects `set_motors_state(...)`; `commands()` yields no `list_emotions`, and the tracking pair only with `tracking=True`; over the `fake` bridge with a scripted face, `start_tracking(<present>)` pins it (the head tracking report's `pinned_track_id`), `start_tracking()` returns to the automatic target, `start_tracking(<gone>)` answers the not-in-view reply without raising, `stop_tracking()` turns tracking off.

A live test (the `sim` or a real robot actually moving and speaking) belongs in `tests-e2e/`.

## Open questions

1. **Enforcing the no-collision rule.** If the model keeps issuing `say` + `play_emotion` together, the enforcement is a shared `asyncio.Lock` held by `say` and `play_emotion` (the two speaker/head-spanning verbs) so the second waits for the first, both still `running` in the World. Deferred until observed.
2. **Compact-intent → emotion resolution.** The bridge keeps `play_emotion(name)` literal; friendlier intent mapping ("be happy" → a curated move) stays out.
3. **Motors: agent-facing or lifecycle.** `set_motors_state`/`get_motors_state` stay exposed, with the agent told to assume them enabled and check only on failure; whether real hardware honours motor-state changes, and whether the *lifecycle* should enable them at `enter()` (making the assumption true by construction rather than by convention), is deferred to hardware validation.
4. **Robot state in the UI.** Connection / motor state on a panel of the embodiment's own ([embodiment.md](embodiment.md), open question 1).
5. ~~**Faces as an agent input.**~~ Answered on 2026-11-13 by "People: `PeopleInput`", over the bridge's people present (`bridge.people`), which its count-based face report could not be: a person replacing another was invisible to it, and a move of the robot's own read as a departure. The study is in `analysis/` (local).
6. **A busy room.** Partly answered on 2026-11-18: only the tracked person leaving and an arrival with nobody tracked wake the agent, so once it follows someone the comings and goings around them are silent. With nobody followed every arrival still wakes it; the far ones, observed spamming the agent on 2026-12-01, are cut by the bridge's `face_detection.max_distance_m` ("Configuration"), `2.0` in the template: a face beyond it is never a person. Arrivals within the range still each wake it while nobody is followed.
7. **People on the page.** Who is present, followed and very close, as a line on the ASR + Vision panel, needs the per-embodiment UI member ([embodiment.md](embodiment.md), open question 1). Deferred: the World panel already shows both entries.
8. **Recognition.** With a recognising detector, the bridge's `Person.identity` and `PeopleReport.identified` would let the agent greet someone by name and keep them across a broken track; the wording then may say who, where today it only says *a person*.
