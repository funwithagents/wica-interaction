# The Reachy Mini embodiment

The agent in a [Reachy Mini](https://github.com/pollen-robotics/reachy_mini): it speaks out of the robot's speaker, listens through the robot's microphone, sees through the robot's camera, plays emotions and manages its motors, all through [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge). The design is [specs/reachy-embodiment.md](../../../specs/reachy-embodiment.md).

## What it is

One `ReachyMiniBridge` session backs everything: the voice, the microphone stream, the camera feed and the action commands. Audio on the robot is a daemon-owned pipeline with an XVF3800 voice processor doing echo cancellation, noise suppression and beamforming in firmware, which only works when playback goes through that pipeline and capture is read from it. That is why this body plays and listens through the bridge and needs none of the computer's [audio processing](computer.md#echo-cancellation). The simulator delivers a clean signal too.

The robot's side of the config file is its definition under `embodiments`: `type` `reachy`, and a `config` that is a bridge config, whole and untouched ([reference](../../reference/configuration.md#reachy-the-robot)); the bridge's own fields are documented in its [configuration reference](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/reference/configuration.md). The robot fills three device slots, `microphone`, `camera` and `speaker` (the last only for the realtime agent's audio replies), over which `hearing` and `hand_signs` run as on the computer ([the Reachy Mini as an embodiment](../../architecture/embodiments.md#example-the-reachy-mini)). It comes with four capabilities, `speech`, `robot_control`, `people` and `tracking`, which take no settings: `activated.embodiment.capabilities` says which are on, and each uses what the bridge's config sets ([reference](../../reference/configuration.md#robot_control-people-tracking-what-the-robot-gives-the-agent)). The persona is [prompts/reachy.md](../../../prompts/reachy.md) ([personas.md](../personas.md)). What each way of running the robot needs and gives, and how far the bridge has validated it, is one table: [backends and capabilities](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/reference/backends-and-capabilities.md).

## The simulator

The committed template, [examples/configs/reachy.json](../../../examples/configs/reachy.json), targets the MuJoCo simulator: its block extends the `reachy:sim-desktop` preset, which sets `backend` to `sim` and the `daemon` block's `spawn: "auto"` and `headless: false`, so the bridge starts a simulator daemon itself and opens the MuJoCo viewer window. The preset writes the whole setup out, in `src/wica_interaction/embodiments/reachy/presets/sim-desktop.json`; what the template writes next to `extends` (the voice, the face detector's thresholds) wins over it ([presets](../../reference/configuration.md#extends-presets-and-shared-files)). The viewer needs an unlocked GUI session and, on macOS, `mjpython` on the `PATH`, which the MuJoCo wheel installs. The simulator is the `reachy-sim` extra, next to `reachy`: part of `uv sync --dev`, added by name to an install of your own ([install.md](../../reference/install.md#recipes)).

The template makes your **webcam** the simulated robot's camera (`daemon.camera.source: "webcam"`), shown in the corner of the viewer window with the `sim_displays` overlays on: the face detector then sees you and the simulated head turns to follow you, and your hand signs reach the agent through the same picture. Set `camera.source` to `"sim"` for the rendered scene instead; nothing is in it to detect unless the bridge's test scene puts a portrait there.

For a simulator with no window, extend `reachy:sim-headless` instead: `headless: true`, the rendered camera, no `sim_displays`, which need the viewer. The webcam source works headless on every platform; the rendered camera renders offscreen on Linux only, and a headless simulator on macOS has no camera at all. The bridge's [daemon guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/running-daemons.md) has every launch mode, and its [Linux guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/linux.md) what a daemon on a Linux machine needs installed.

## A Reachy Mini Lite over USB

Extend `reachy:robot` instead of `reachy:sim-desktop`: `backend` `"real"` and `daemon.spawn: "auto"`, so the bridge spawns the hardware daemon of the robot plugged in over USB, wakes the robot, and puts it to sleep when the app closes. On macOS the process needs camera and microphone permission. The daemon's bring-up is bounded by `daemon.startup_timeout` (120 s by default); the app adds no timeout of its own, so a daemon that never becomes ready fails after that long, and the page opens with the robot missing ([troubleshooting.md](../troubleshooting.md#the-robot-does-not-start)). The recorded-moves library the emotions play from is downloaded into the Hugging Face cache on first use, preloaded at daemon start with `daemon.preload_datasets` ([first-run downloads](../../reference/install.md#first-run-downloads)). This is the setup the app has been run on, with the simulator ([platforms](../../reference/install.md#platforms)).

## A wireless Reachy Mini

A wireless robot runs its own daemon: over `reachy:robot`, set `robot.host` to the robot's address and `daemon.spawn` to `"never"`. Neither this app nor the bridge has been run against one; the bridge's author has no wireless robot, and its documentation lists what differs on it. If you try, an issue saying what happened is welcome.

## Offline: the fake backend

To develop with no robot and no simulator, change two things in the body's `config`:

```json
"backend": "fake",
"daemon": {
  "spawn": "never"
}
```

The fake has no daemon, and the loader rejects a `spawn` other than `"never"` there, which the presets set. The fake records every command and returns synthetic audio and frames, so the whole app runs, the agent reasons, `say` takes the time the speech would take, and nothing is heard or moves.

When a `real` or `sim` connection fails, the banner's `Reachy Mini:` line carries the error and this hint, appended by the embodiment: `(to develop with no robot, set "backend" to "fake" and "daemon" to {"spawn": "never"} in the body's config, or "backend" to "sim" for the simulator)`. The agent still runs on typed text with nothing to speak or move through.

## The voice

The robot has a voice of its own: the bridge config's `tts`, a tts-engine engine block the bridge builds the synthesizer from, the same shape as the `config` of a `speech` definition on the computer; the robot's `speech` capability gives it to the agent. The template selects the local `phonon` voice `Micah` (the computer template's is `Miles`, another of the same catalog): no key, no network once it is downloaded. Any tts-engine provider works with its `tts-<type>` extra installed ([extras](../../reference/install.md#extras)); the bridge's [audio guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/audio.md) covers choosing and tuning a voice on the robot, and head wobbling, which sways the head with the audio while it speaks.

Without `speech` activated the robot has no voice for the agent, by choice: no banner line, and its replies show on the page instead, as on the computer without one. A voice that failed to build (its extra missing, its key unset) shows a `reachy.speech:` or `TTS:` line with the cause: the replies show on the page the same way, and everything else about the body works ([troubleshooting.md](../troubleshooting.md#no-voice-or-a-quiet-one)).

## The people in front of the robot

The template runs the bridge's shipped detector, `"yunet"` (`face_detection`, enabled), and activates `people`; its weights are downloaded on the first detection. With `people`, the robot **sees the people in front of it and tells the agent**: who comes into view and who leaves, who is in view right now, who is inside its personal space, and whom its head follows, each person under a number while they stay in view ([agent.md](../../reference/agent.md#the-world)). A person is someone the bridge holds present: a number that lasts while they are perceived, not someone it knows. The bridge decides who is present: a face counts once it has been seen for a third of a second, a person the robot's own emotion turned the head away from is still there, and someone is gone once missing for two seconds where the camera looks. `people` needs that detection running for the whole session, since the people exist only while it runs: activated with no detector or with detection off, the file is refused.

**Following a person is the agent's**, through the `tracking` capability. The template starts with head tracking off (`motion.tracking.enabled: false`); the agent starts it with `start_tracking`, on whoever is in front of it or on one person by number, and stops it with `stop_tracking`. Its "Following a person" section asks it to follow someone who comes into view, the person it talks with when several are there, another person in view when the one it follows leaves, and to stop when nobody is left. Its people wake the agent only on that: someone arriving while the head follows nobody, and the person it follows leaving. Other comings and goings, such as faces the camera catches while an emotion turns the head, change only who the World lists in view: they wake nothing and are not announced as events. The bridge's `motion.tracking` keeps the posture the bridge gives the head while it follows someone (mirroring their head roll, leaning toward them, stepping back from someone too close), each with the bridge's defaults: the config says how the head follows, the agent whether and whom. The personal space is judged for the person the head follows, so with tracking off it is not known at all; while tracking runs, the entry says who is very close, and for a moment what just changed, without waking the agent. `motion.tracking.enabled: true` still works: the session then starts following the bridge's automatic choice, until the agent says otherwise.

**On the page.** The **camera**, beside the Conversation, shows the robot's camera, mirrored like a selfie, with a green square on each face the detector finds and its number, `#4`, the same number the agent is told; the square of the person the head follows is thicker. In the **Vision** section, the head line (`follows #4`, `, pinned` when the agent chose them; `watching`; `tracking off`) and one row per person present: seen on the last frame, in the camera's view, how long missing, and where, as the agent is told it (the robot's own left and right, not the mirrored picture's). The faces on the picture are who is in frame; the table is who is present, so during an emotion that turns the head away a person stays in the table, out of view, under the same number.

Without `people` the agent sees nobody: no people in the World, no "The people around you" section in the persona; the head does not follow anyone unless the bridge's config starts tracking itself. With face detection left on in the bridge's config, the camera still boxes the faces on the page. `tracking` needs `people`: a file activating one without the other is rejected at load.

The bridge's `face_detection` settings tune the detector. `score_threshold` sets who counts as a face: the confidence the detector keeps one from, strictly between 0 and 1. The template states `0.6`, upstream's own default, so it is there to tune: raise it (say `0.75`) when posters, reflections or profiles are taken for people, lower it (say `0.45`) to catch faces farther away or in dim light, at the price of more false detections. `null` follows upstream's default. `max_distance_m` sets how far a face may be to count, in metres (the template's `2.0`; `null` for no limit): a face beyond it is not a person, is not boxed on the camera and is never followed, so people passing at the back of a room neither wake the agent nor draw the head. Someone already present is kept until an eighth of the limit beyond it, so a person standing at the limit does not come and go; past that they leave like anyone walking away. The distance is estimated from the face's size, so the limit cuts at about that value. The detector's cost knobs are `width`, the width each frame is subsampled to before detection (`640`, the template's and the bridge's default), and `target_fps`, a ceiling on detections per second (`null` runs once per camera frame). Hand signs are read from the same camera feed the detector samples: the bridge reads the robot's camera once and every consumer samples it ([hand-signs.md](../hand-signs.md)). The bridge's [perception guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/perception-and-tracking.md) has the rest: what the head does while it follows someone, and what the report says.

## What the agent can do with the body

Beyond `say`, the robot registers three commands, and two more when it sees people ([agent.md](../../reference/agent.md)):

| Command | What it does |
|---|---|
| `play_emotion(name)` | plays a short recorded motion. The names are fetched from the robot once at startup and seeded into the persona and into the command's description, so the model never has to ask |
| `set_motors_state(state)` | `enabled`, `disabled`, or `gravity_compensation`, a gentle rest that still holds the head up |
| `get_motors_state()` | reads the state back |
| `start_tracking(person=None)` | with a detector: follow a person with the head, the one given by number, or whoever is in front of the robot; a person no longer in view is answered, not raised |
| `stop_tracking()` | with a detector: stop following; the head goes back to its idle movement |

The motors are assumed enabled: the model is told to just move, and to call `set_motors_state("enabled")` only after a move comes back saying the motors are off, then play it again. Because the robot has one body and one speaker, the persona forbids colliding actions in one turn, speaking together with `play_emotion` among them, and asks for a spoken confirmation after every action ([the action rules](../personas.md#the-action-rules)).

Presence, breathing and wobbling are the bridge's own aliveness between actions, driven by the `motion` block; none of it is agent-facing, and the persona does not mention it. Following a person is the one exception, framed for the model as whom it pays attention to. If the emotion library cannot be read at startup, the banner shows `Robot: emotions unavailable:` with the cause, the persona carries no emotion names, and `play_emotion` keeps its plain description.

## Running it

```
uv run wica-interaction --config examples/configs/reachy.json
```

The template needs `WICA_HF_TOKEN` for the agent; the speech recognizer (`mlx-audio`, Apple silicon) and the `phonon` voice run on this machine and need no key ([keys](../../reference/configuration.md#keys-stay-in-the-environment)). The `reachy` section keeps to the fields that matter here, every motion switch shown, and leaves the rest at the bridge's defaults; another provider, or another machine, is in [configuration.md](../../reference/configuration.md#what-the-templates-run-and-the-other-choices). The page is titled `WICA Interaction — Reachy Mini` and laid out as the computer's ([computer.md](computer.md#running-it)); the speech recognizer listens through the robot's microphone, which the app hands the engine itself.
