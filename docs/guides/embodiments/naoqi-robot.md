# The Nao and Pepper embodiment

The agent in a Nao or a Pepper, the humanoid robots that run Aldebaran's NAOqi: it speaks in the robot's own voice, listens through its microphone, sees through its top camera, wakes its motors, stands, sits (a Nao only) and plays what the robot has installed, and is told about the people in front of it and a touch on its head, all through [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge). It runs as `wica-interaction --config <file>`, with a config whose body is a `naoqi` definition. The design, with its rationale, is in [specs/naoqi-embodiment.md](../../../specs/naoqi-embodiment.md).

> **Status.** Run on a physical Nao and a physical Pepper, from macOS (Apple silicon). Run on naoqi-sim too, on macOS and in CI on Linux: a Nao on NAOqi 2.1 and 2.8, a Pepper on NAOqi 2.5. The bridge under it is verified on a Nao v5 (NAOqi 2.1.4.13) and a Pepper 1.8a (NAOqi 2.5.10.7). On another model or NAOqi version, an issue saying what happened is the most useful thing you can send.

## What it is

**One embodiment for both robots.** The same command, config file and persona drive a Nao and a Pepper: the app asks the robot which one it is when the session starts, and follows the answer. Nothing in the config names the model. [A Pepper](#a-pepper) below says what differs.

One `NaoqiBridge` session backs everything: the voice, the microphone stream, the camera feed, the action commands and what the robot perceives. In the config file the robot is the `naoqi` definition under `embodiments`: its `config` holds the bridge's own config under `bridge`, and two small blocks of the body's, `voice` and `microphone` ([reference](../../reference/configuration.md#naoqi-the-nao-and-the-pepper)). What of the robot is on is listed under `activated.embodiment`: its devices (`microphone`, `camera`) and its capabilities (`speech`, `robot_control`, `people`, `tracking`, `touch`); `hearing` and `hand_signs`, defined next to it, run over its microphone and its camera ([embodiments](../../architecture/embodiments.md)).

Install it with the `naoqi` extra and the providers your config selects:

```
uv sync --no-dev --extra naoqi --extra wica-huggingface-hub --extra asr-mlx-audio --extra asr-silero --extra vision
```

No voice extra: the voice is the robot's.

## A robot on the network

Copy [examples/configs/naoqi.json](../../../examples/configs/naoqi.json), set `robot.ip`, in the body's `bridge` block, to the robot's address (it says it when you press its chest button), and run:

```
uv run wica-interaction --config examples/configs/naoqi.local.json
```

The robot starts at rest, its motors off. It listens and answers at once; it moves only once the agent has woken it up, which it does when you ask it to stand, sit or play something. **Clear the space around it first**: waking a Nao makes it stand, and a Pepper straightens to its full height.

Over Wi-Fi a Nao's camera delivers a few frames a second at `qvga`; hand signs then take longer to be seen. A wired robot holds 10 frames a second.

## The simulator

[naoqi-sim](https://github.com/funwithagents/naoqi-sim) runs Aldebaran's own NAOqi in a Docker container (a Nao on 2.1 or 2.8, a Pepper on 2.5), with a window showing the robot and your machine's loudspeaker, microphone and webcam as its devices. It needs Docker, the `naoqi-sim` extra, and its images built, once and again when an update of this app moves naoqi-sim:

```
uv sync --no-dev --extra naoqi --extra naoqi-sim --extra wica-huggingface-hub --extra asr-mlx-audio --extra asr-silero --extra vision
uv run naoqi-sim fetch-and-build-images --naoqi 2.1 2.5 2.8
```

`naoqi-sim` and `reachy-sim` install together: both simulators run on one MuJoCo, 3.15 or later and below 4. The development install, `uv sync --dev`, has both.

Then, in your copy of the template, change the body's `extends` from `"naoqi:robot"` to `"naoqi:sim-desktop"` and delete its `robot` block:

```json
"config": {
  "extends": "naoqi:sim-desktop",
  "bridge": {
    "state": { "…": "as in the template" }
  }
}
```

The preset, `src/wica_interaction/embodiments/naoqi/presets/sim-desktop.json`, writes out the whole simulator setup: a Nao on NAOqi 2.1 with the viewer's window, your microphone as the robot's (`audio_input.source: "mic"`), your webcam as its top camera (`video_input.top`), its voice on your speakers. Anything you write next to `extends` wins over it: `"bridge": {"sim": {"config": {"naoqi": {"version": "2.5"}}}}` for a Pepper. `naoqi:sim-headless` is the same with no window, the microphone fed by code and the rendered camera, for a server or CI ([presets](../../reference/configuration.md#extends-presets-and-shared-files)).

`audio_input` and `video_input` are what the simulated robot hears and sees; both are `"none"` unless set, so a file that activates the `microphone` or the `camera` without them is refused at load, naming the field, rather than running with a robot that hears nothing. `sim.config` is a naoqi-sim config as it stands; the bridge's [simulator guide](https://github.com/funwithagents/naoqi-bridge/blob/main/docs/guides/simulator.md) says what each block sets and what to do when the sim does not start. With your webcam as the robot's top camera, your hand signs reach the agent; with the rendered camera (`"source": "render"`) the robot sees the simulated scene instead.

`"version": "2.5"` runs a Pepper. A simulated robot has the expressive reactions and nothing else installed: no dance, no arm, hand or head movement. The agent is given no command for what the robot cannot play.

## Offline: the fake backend

`"backend": "fake"` (the bridge's default) is the bridge's in-process stand-in: no robot, no Docker. It records every command, pushes silent audio and a test pattern, so the whole app runs and the agent reasons and acts on typed text. When a `real` or `sim` connection fails, the banner's `NAOqi robot:` line carries the bridge's error and this hint.

## The voice, and why the robot does not hear you while it speaks

The voice is NAOqi's own text-to-speech, in the language `voice.language` names. NAOqi speaks whole texts, so a reply reaches the robot one or more sentences at a time: the first as soon as the model has written it, the following ones as the robot finishes.

A Nao's microphones hear its own loudspeakers, and nothing on the robot cancels that echo. So **while the robot speaks, the recognizer is fed silence**, until half a second after its last word (`microphone.resume_after_s`). What you say meanwhile is lost: wait for it to finish, or interrupt it another way:

- show the `stop` hand sign ([hand-signs.md](../hand-signs.md)), with `hand_signs` on;
- touch its head.

`microphone.while_speaking: true` keeps the recognizer listening, for a robot whose voice is muted. With a voice it can hear, the robot answers itself.

## What it can do

| Command | What happens |
|---|---|
| `wake_up`, `rest` | the motors on (the robot gets up from rest), or a safe crouch and the motors off |
| `stand_up`, `sit_down` | a change of posture, several seconds; they need the motors on. A Pepper has no `sit_down` |
| `play_reaction(name)` | one of the robot's expressive reactions (`Happy`, `Proud`, `Laugh`, `Sad`, `Surprised`, `Excited`, … as installed), a short animation with its sound |
| `dance(name)`, `body_action(name)` | a dance, or an arm, hand or head movement, when the robot has some installed |
| `run_app(name)` | an app installed on the robot, which takes it over (speaking, listening, moving) until it ends or the agent cancels it |
| `set_eyes_color(color)` | the colour of the eyes; needs no motors |
| `start_tracking(person)`, `stop_tracking` | follow a person with the head, with `tracking` (which needs `people`) |

What a robot can play is read from it when the session starts and given to the model by name, in each command's description and in `robot_control`'s section of the persona. A command asked with the motors off answers `Can't do that: the motors are off. Call wake_up first.`, which the agent acts on; the app never wakes the robot by itself. The full list, with what the model reads, is in [reference/agent.md](../../reference/agent.md#the-commands).

## What plays alone

An app speaks by itself, and often listens. Anything the agent says or does on top of it collides with it. Name what plays alone in the body's `bridge` block:

```json
"exclusive": {
  "kinds": ["app"],
  "behaviors": ["taichi-dance-free", "my-company-demo"]
}
```

`kinds` takes whole kinds (`app`, `dance`, `reaction`, `body_action`). `behaviors` adds behaviors by the names NAOqi gives them, as you installed them: a package's name covers every behavior in it, and `package/path` names one, for the one dance that talks. Nothing plays alone unless the block says so; the templates in `examples/configs/` play apps alone.

While such an item plays:

- the robot does nothing else: a command that speaks or moves answers why it cannot, and nothing reaches the robot;
- the agent can wait for it to end, or cancel it;
- the microphone hears nothing, so the app's voice is not taken for yours: lay a hand on the robot's head, or show a stop sign, to interrupt it.

An item that plays alone is also refused while the robot speaks or moves: the agent starts it in a later turn, after it has spoken. Its section of the persona marks such items "(plays alone)".

A dance that does not play alone keeps the robot's voice: the agent is asked to say only a few words while it dances, and to cancel the dance first when you need a real answer.

## A Pepper

What changes when the robot is a Pepper, all of it read from the robot:

- **No `sit_down`.** A Pepper has no sitting posture, so the agent is given no command for it and is told it cannot sit.
- **It sees nobody until it is awake.** At rest a Pepper leans forward with its head down: its camera sees the floor. No person is announced and no hand sign is seen until the agent calls `wake_up`, which it does when asked; the app never wakes a robot by itself. So speak to a resting Pepper first ("wake up"), or have the bridge wake it when it starts: `"state": {"awake": true}` in the `bridge` block ([configuration](../../reference/configuration.md#naoqi-the-nao-and-the-pepper)).
- **Waking takes longer.** `wake_up` straightens the robot to its full height: about 16 seconds on the simulator.
- **It stays where it is.** The wheels and the tablet have no command; the agent is told so, and says so when asked to come closer.
- **The page** names the robot: the panel is titled "Pepper", and its status line reads `Robot: Pepper (body 1.1.0)`.

The voice, the microphone and why it is closed while the robot speaks, the reactions, the eyes, the people and the touch on the head work as on a Nao.

## The people in front of the robot

With `people` activated (and `perception.people.enabled` set in the body's `bridge` block, which it needs), NAOqi's own people perception runs on the robot and the agent is told what it sees:

- `person_event`: someone came into view, or the person the head follows left. These two wake the agent, which may greet or see them off.
- `people_in_view`: who is there now, each with a number, a side and a distance.
- `tracked_person`: whom the head follows.

Following a person is the agent's choice (`start_tracking`, with `tracking` activated), through NAOqi's basic awareness; the head moves only while the motors are on. A number is NAOqi's label for someone while it sees them: a person who walks around may come back under another.

## A touch on its head

With `touch` activated, a touch on the head's sensors is a `touch_event` that wakes the agent: it is how you get its attention. A hand laid flat on the head, over its three sensors at once, is a touch of its own, and the persona (`prompts/naoqi.md`) says what it means: usually stop. Since the robot hears nothing while it speaks or while something plays alone, it is how you interrupt it. The agent cancels what is running and says so, unless it had just asked to be patted on the head. To read touches differently, edit your copy of the persona.

## The page

The Camera panel shows the top camera, mirrored, when the `camera` device is on; under it, the robot's posture and, when it sees people, whom its head follows and who is present.
