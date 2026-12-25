---
code:
  - tests-e2e/conftest.py
  - tests-e2e/support.py
  - tests-e2e/person.py
  - tests-e2e/room.py
  - tests-e2e/scenarios.py
  - tests-e2e/configs/computer.json
  - tests-e2e/configs/reachy.json
  - tests-e2e/configs/naoqi.json
  - tests-e2e/configs/computer-and-reachy.json
  - tests-e2e/configs/computer-self-setup.json
  - tests-e2e/fixtures/README.md
tests:
  - tests-e2e/test_computer.py
  - tests-e2e/test_reachy.py
  - tests-e2e/test_naoqi.py
  - tests-e2e/test_front_door.py
  - tests-e2e/test_realtime.py
  - tests-e2e/test_switch.py
---

# End-to-end tier

**Status:** Implemented

## Purpose

This tier tests the assembled product with **every module real**: the app, the ASR, the WICA agent and its LLM, the TTS, the hand models, the robot software and the MuJoCo sim. **Only the physical devices are replaced:**

- the person's voice reaches the mic through a virtual audio cable;
- a hand reaches the camera as a photo: a file the computer's webcam reads, or a prop in the robot's sim scene;
- the robot is the sim.

It answers the question the other tiers cannot: *does the product work once assembled?* That covers the connections between modules, the timings and formats, startup and teardown, and the degrade paths. It keeps one model fixed.

It is a part of the live tier of [testing.md](testing.md): it lives in `tests-e2e/`, it is not collected by the default `pytest`, and it skips without its keys and devices. It replaces `tests-e2e/test_gesture_input_live.py`: the hand scenario puts the same photos through the real camera paths.

| Tier | What is real | What is replaced |
|---|---|---|
| Fast (`tests/`) | the app's own code | every provider, device and body |
| Benchmark (planned) | the app and the LLM under test | speech in and out, hand signs, the body |
| **End-to-end (this spec)** | **everything: app, ASR, LLM, TTS, hand models, robot software, sim** | **the mic, the speaker, what the camera sees, the robot's hardware** |
| Desk run | everything, including the hardware and the room | nothing |

## Decided

### The providers

One fixed set, chosen so that only the LLM and the ASR cost anything per run:

- **The LLM: Claude Haiku 5.5** — `provider: "anthropic"`, `model: "claude-haiku-5-5"`, the key in `WICA_ANTHROPIC_API_KEY`. It is fast and cheap, and its provider extra is already in the dev group.
- **The ASR: Deepgram Flux** — `deepgram-v2`, `flux-general-en`, the key in `DEEPGRAM_API_KEY`. This is the production ASR. asr-engine's local `kyutai` module is ruled out: its backends pin `numpy<2.3` against vision-modules' `numpy>=2.5.3`, so declaring it makes the lock unsolvable ([project.md](project.md)).
- **The voices: phonon**, for both the app and the person. It is tts-engine's lightest local model: no PyTorch, no key, and a public English checkpoint of about 160 MB that runs many times faster than real time on a CPU. The dev group gains the `tts-phonon` extra. The app speaks as `Micah` and the person as `Harper`, so a transcript always tells them apart.
- **Everything is in English.** phonon's public checkpoint is English-only. Other languages are left to manual runs.

The production providers (the example configs' providers) are not this tier's concern. Running the same scenarios with them is a separate scheduled job, in [ci.md](ci.md).

### The configs

- **One committed config per embodiment**: `tests-e2e/configs/computer.json` and `tests-e2e/configs/reachy.json`. Each holds the providers above, with keys read from the environment, and the template's persona (`prompts/computer.md`, `prompts/reachy.md`). The computer's echo cancellation follows the room (below): on when the room puts the app's voice back on the cable, off when it does not — no echo is a headset's case, where the guide says to turn it off.
- **The fixture fills in what the run controls**: the device names (below), the computer's echo cancellation, the computer's camera file, and the robot's connection block (`robot_options(host, port)` from the bridge's harness, with `daemon.spawn: "never"`).
- **Each config is loaded through the app's `WicaInteractionConfig.from_json_file`**, so a config the app would reject fails the tier at its first step, and each fixture asserts the body it got.
- **Each is in the config's one shape** ([configuration.md](configuration.md)): one body, every capability of its catalogue activated (on the robot `speech`, `robot_control`, `people` and `tracking`, its bridge config carrying the voice and face detection they need; the computer has none), and the `hearing` and `hand_signs` definitions activated, with `speech` on the computer. The fixture writes the run's values into the body's `config` by dotted path (`embodiments.computer.config.microphone.device`).

### Replacing the devices

#### The virtual audio cable

The tier names its devices through four environment variables:

| Variable | What | macOS | Linux |
|---|---|---|---|
| `WICA_E2E_MIC_DEVICE` | the input device the app listens on: the cable's recording end | `BlackHole 2ch` | a remapped source over the cable sink's monitor |
| `WICA_E2E_PERSON_VOICE_DEVICE` | the output device the test plays the person's voice into: the cable's playback end. When unset, `WICA_E2E_MIC_DEVICE` | unset | the cable's null sink |
| `WICA_E2E_SPEAKER_DEVICE` | the output device the app speaks to. When unset, the default output, so the robot can be heard while iterating | unset, or a second virtual device (`BlackHole 16ch`) | a second null sink |
| `WICA_E2E_ECHO_DEVICE` | the input device the room records the app's voice from: the speaker's recording end. When unset, `WICA_E2E_SPEAKER_DEVICE` if that is also an input device (a virtual one); otherwise there is no echo | unset | a source over the speaker sink's monitor |

**A cable has two ends, and on Linux they have two names.** A virtual cable is one output device that something plays into and one input device that records what was played. BlackHole shows both ends under one name, so on macOS `WICA_E2E_MIC_DEVICE` is enough, and a BlackHole speaker is its own echo device. On Linux the playback end is a PulseAudio null sink and the recording end is a separate source, each with its own name, so the person's voice and the echo need their own variables there.

On Linux the mic is a remapped source, not the monitor itself, because upstream `reachy-mini`'s device matcher skips monitor sources.

**The app's speaker is never the cable.** BlackHole loops its output back to its input, so an app speaking into the cable it listens on would hear itself, and on macOS a process that plays into the cable stalls its own capture of it (next). The echo reaches the mic through the room instead.

#### The room

The room is what stands between the app and the person: one process (`tests-e2e/room.py`) that plays everything the mic hears into the cable.

- **The person's voice.** It speaks each line it is sent with its own phonon engine and answers once the line has been played.
- **The app's echo.** When there is an echo device, it records the app's speaker from it and plays it back into the cable **50 ms later and 10 dB quieter**, mixed with the person's voice, for the whole run: the speaker-to-mic path of a laptop on a desk. Without one, the cable carries the person alone, as with a headset.

**The echo's delay holds.** The room records the app's speaker on one stream and plays into the cable on another, paced by two devices whose clocks need not agree, so what it holds between the two grows or shrinks with their difference: measured in CI, 250–400 ppm, 20–30 ms over a conversation. An echo path that creeps is not a laptop's (its speakers and mic share one sound card's clock), and the canceller pays for it: re-adapting all along, it leaked ~1 s more per conversation in a simulated room that drifts as CI's does. So the room holds the echo's delay: the time from a sample's recording to its playback, from PortAudio's ADC and DAC times (not the backlog alone, which moves by up to a block with the two streams' phase), at what it was once the streams settled, over the first second. It averages that delay over about a second and, while the average is more than 0.5 ms off, plays each 10 ms block from one sample more (or fewer) of the echo, resampled: steps of a fiftieth of a millisecond, enough for ±2,000 ppm. A delay more than 20 ms over, averaged over a few tenths of a second, is not a clock but a late block, the echo bunched up behind it: the whole excess is cut at once. A shortfall is never padded at once, since it is echo still on its way. Drift on purpose, the case of two devices (a USB speaker, Bluetooth), is a variant of the room still to add, not an accident of every run.

So the computer's echo is on whenever the run gives it a virtual speaker: always in CI, and on a Mac with a second BlackHole (`brew install blackhole-16ch`, `WICA_E2E_SPEAKER_DEVICE="BlackHole 16ch"`). A Mac with BlackHole 2ch alone runs without it.

**Echo cancellation follows the echo.** With the echo on, the computer runs with echo cancellation on, its loudspeaker configuration; with it off, without, its headset configuration. Echo cancellation on with no echo to learn from mutes the person while the app speaks (open question 4), which is why the two go together. The robot has no echo ("The Reachy Mini embodiment" below).

**Why the delay and the gain are fixed.** A real room adds reverberation and noise, which this does not; a fixed path makes a failure reproducible. The canceller learns this path within a second or two (open question 4), as it would a room's.

**The room is a process of its own.** On macOS, a process that plays into the cable stalls its own capture of the cable: the capture delivers a chunk or two and then nothing, and reports no error, so the ASR waits in silence. The app's capture is PortAudio on the computer and the bridge's GStreamer on the robot; both stalled whenever the person's voice played from the app's process, whatever the open order or the cable's rate, and neither did once it played from another. So the room runs in a child process, which `Person` starts when the app is listening. The person is not inside the app either. (Measured on 2026-11-10; a first fix that set the cable to the app's 16 kHz recording rate only made the failure rarer.)

#### The computer embodiment

| Device | Replacement | Set through |
|---|---|---|
| Mic | the cable | the body's `microphone.device` = `WICA_E2E_MIC_DEVICE` |
| Speakers | `WICA_E2E_SPEAKER_DEVICE` | the body's `speaker.device` |
| The speaker-to-mic echo | the room, when there is an echo device | the body's `audio_processing.echo_cancellation.enabled` = whether there is |
| Webcam | one image file, rewritten to change what the camera sees | the body's `camera.device` = the file's path |

**A file as the webcam.** OpenCV opens a file path as a camera: it yields the image once, and the next read returns no frame without raising. `WebcamSource` treats a device that delivered frames and then yields none as a stream that ended, and reopens it in the same poll ([computer-embodiment.md](computer-embodiment.md), "`WebcamSource`"), so the file is read again at every poll, with no gap and no capture error. Building this tier found that rule missing: the webcam source used to go silent after the file's one frame, with a clean status, as a real webcam unplugged mid-stream would have. To change what the camera sees, the person replaces the file's contents atomically (writes a temporary file, then renames it over the path). "Nothing shown" is the `no_hand` photo.

#### The Reachy Mini embodiment

| Device | Replacement | Set through |
|---|---|---|
| Robot | the MuJoCo sim the bridge's harness runs | the harness's `live_daemon`; our embodiment builds its own bridge over it with `robot_options` |
| Robot's mic | the cable | `REACHY_MINI_E2E_AUDIO_INPUT` = `WICA_E2E_MIC_DEVICE` |
| Robot's speaker | `WICA_E2E_SPEAKER_DEVICE` | `REACHY_MINI_E2E_AUDIO_OUTPUT` |
| A hand in front of the robot | a hand photo as a prop, 0.36 m wide, at (0.45, 0, 0.20) m | `pytest_reachy_mini_scene_props` and `sim_scene.spawn(name=…)` |
| A person in front of the robot | a portrait of the bridge's pool (`face_1`), life size, at (0.70, 0, 0.20) m; moved to (0.30, 0, 0.20) m to come close | the harness's own pool of portraits, always in its scene; `sim_scene.spawn` / `place` / `despawn` |

- **The conftest copies our variables into the bridge's.** It sets `REACHY_MINI_E2E_AUDIO_INPUT` and `_OUTPUT` from `WICA_E2E_MIC_DEVICE` and `WICA_E2E_SPEAKER_DEVICE` before the harness spawns its daemon, so one set of names drives both embodiments.
- **The robot has no echo.** The real robot cancels its echo in its XVF3800, which the sim does not have, so the room never plays the robot's voice back. The daemon has a software canceller (GStreamer's `webrtcdsp`), but upstream turns it on only over the system's default input, and Ubuntu 24.04, the CI's runner, no longer ships the element (it left `gstreamer1.0-plugins-bad` after 22.04). Decided on 2026-11-10 to keep it simple: the echo is tested on the computer only.
- **The sim's audio devices are checked when the session starts.** The daemon reports the devices it opened on `GET /api/bridge/daemon`. A session fixture reads that report and fails the run when the input is not `WICA_E2E_MIC_DEVICE`. Without this check, a daemon borrowed from an earlier run, started without the cable, would leave the robot listening to the real mic, and every spoken scenario would time out with no clear cause.
- **The hand props.** The conftest's `pytest_reachy_mini_scene_props` declares one pool, `image_pool("hand", …, width=0.36)`: one prop per photo, `hand_1` … `hand_5`, hidden when the daemon boots. The photos are converted to PNG at session start with OpenCV, since props must be PNG. `Person.show` spawns a photo's prop by name at the position above. The tests are gated with `@pytest.mark.requires("camera", "props:hand")`, the people scenarios with `props:face`.
- **The portraits.** The harness puts its pool of four portraits (`face_1` … `face_4`, `props:face`) in every scene it spawns, hidden, life size — so YuNet's box reads the portrait's true distance. The people scenarios use `face_1`, a frontal face: at 0.70 m, about 0.65 m from the camera, well outside the personal space (0.40 m) and inside YuNet's reliable range at the detection width of 640; at 0.30 m, about 0.25 m away, well inside it. The bridge's own live tests found 0.45 m, its default position, to sit on the personal space's boundary, where the distance's noise flickers it.
- **The hand position is measured.** In a spike on 2026-11-09, the real gesture pipeline read the sim's render of all five photos correctly, with scores of 0.71–0.83, at every distance from 0.30 m to 0.60 m. Beyond that the detector loses the hand: the failure is "no hand", never a wrong sign. 0.45 m, the bridge's default prop position, is the middle of the reliable band. The props' material is emissive, so lighting is not a variable.

#### The NAOqi embodiment

| Device | Replacement | Set through |
|---|---|---|
| Robot | a naoqi-sim: Aldebaran's own NAOqi in Docker, a Nao on 2.1 or 2.8, a Pepper on 2.5 | the bridge's harness (`naoqi_bridge.testing`), which starts one for the session; our embodiment builds its own bridge borrowing it (`sim.spawn: "never"`) |
| Robot's mic | the sim's fake audio source | `sim.fake_audio.play(samples, 48000)`: the person's line, synthesized with phonon in the test's process |
| Robot's loudspeaker | none (`audio_output: silent`), but **the fake microphone still hears the robot's voice**, as a Nao's microphones do | the harness's sim config |
| A person in front of the robot | a face prop, a portrait NAOqi's own perception detects, 1 m ahead at (1.0, 0, 0.45) m in the robot's frame | `sim.props.spawn("face", …, frame="robot")` / `despawn` |
| A hand in front of the robot | **none**: the sim has no picture prop | the hand scenarios stay the other bodies' |
| A touch on its head | the sim's touch input, where it has one | `sim.touch.tap("Head")` |

- **No cable, no room.** naoqi-sim has an audio input made for tests, so the person's voice needs no virtual device and no process of its own: `SimVoice` synthesizes each line and plays it into the sim. The tier's `devices` fixture is not requested, and the Nao's tests run on a machine with no BlackHole.
- **The harness, without its plugin.** `naoqi_bridge.testing`'s pytest plugin owns the session's sim through an autouse fixture, and both bridges' plugins register a `requires` marker: registered here, it would start a sim for the computer's tests and clash with the Reachy plugin's marker. So the conftest calls what the plugin is built on (`open_target(live_settings())`) from a session fixture of its own, `naoqi_target`, requested by the Nao's tests alone, and gates on the target's capabilities with `requires_caps` (`sim`, `audio_inject`, `camera`, `face_props`).
- **The default environment.** naoqi-sim installs next to the Reachy simulator ([project.md](project.md), "One MuJoCo for both simulators"): `uv sync --dev` holds both. Once per version: `NAOQI_E2E_SIM_VERSION=2.1` (the default), `2.5` and `2.8`. In CI, one job entry per version builds that environment and the sim's images ([ci.md](ci.md), "The Nao's job").
- **The same scenarios on both robots.** What differs is read from the target, never from the version (`naoqi_target.robot`, the harness's fact): startup asserts the body is the robot the sim runs (its name, and `sit_down` on a Nao only); the person's face stands at the height that robot's camera sees (0.45 m for a Nao, 1.4 m for an awake Pepper); and on a Pepper the people scenario first asks the robot out loud to wake up, since a Pepper at rest looks at the floor and sees nobody.
- **The echo is the scenario.** The sim plays the robot's voice into its own microphones, so `test_the_robot_does_not_hear_its_own_voice` asserts what the room's echo check only records on the computer: after a spoken turn and its reply, no `speech_input` is the robot's own words ([naoqi-embodiment.md](naoqi-embodiment.md), "The microphone").

| # | Scenario | The person | Expected |
|---|---|---|---|
| 1 | Startup | nothing | the system builds with nothing in `missing`; the ASR runs on the robot's microphone and the top camera's rendered frames reach the hand models |
| 2 | Spoken turn | "Hello, what is your name?" | a final `speech_input` containing "name", then a `say` issued and completed |
| 3 | Its own voice | the same question | the reply completes, and until 5 s after it no `speech_input` is made of the robot's words |
| 4 | Muted | as on the other bodies | as on the other bodies |
| 5 | People | nobody; a face 1 m ahead; "Please look at me while we talk." if the agent did not follow it on its own; the face taken away | no `person_event` with nobody there; an arrival, `people_in_view` listing the person, a reaction; `tracked_person` naming them; once taken away, a `person_event` saying they left and a reaction |
| 6 | A reaction | "Please wake up, and then show me that you are happy." | `wake_up` completes, then `play_reaction`, and the agent speaks |
| 7 | A touch | a tap on the head (skipped on a sim with no touch input) | a `touch_event`, and a reaction to it |

No conversation class yet: the stops (a shown `stop`, a touch while speaking) and the dictated note on this body are still to add.

#### The hand photos

The five hand photos and the `no_hand` photo are copied from vision-modules' live-tier fixtures (`vision-modules/tests-e2e/fixtures/`, original photos under its MIT license) into `tests-e2e/fixtures/`, with a README that records where they came from. They are committed here, rather than read from a sibling checkout as the old live gesture test did, because CI has no sibling checkout.

| Photo | Sign delivered |
|---|---|
| `hand_stop.jpg` | `stop` |
| `hand_fist.jpg` | `stop` |
| `hand_palm.jpg` | `five` |
| `hand_one.jpg` | `one` |
| `hand_three2.jpg` | `three` |

### The person

A `Person` helper (`tests-e2e/person.py`) acts for the human in front of the app:

- **`say(text)`** has the room speak `text` into `WICA_E2E_PERSON_VOICE_DEVICE` with its own phonon engine (above), and returns when playback ends.
- **`show(photo)`** puts a hand photo in front of the camera: it rewrites the camera file on the computer, or spawns the matching prop on the robot.
- **`hide()`** takes the hand away: it writes the `no_hand` photo on the computer, or hides the hand prop on the robot (a portrait stays).
- **`arrive(pos)`, `step_to(pos)`, `leave()`** — the robot's only: a portrait spawned at `pos`, moved to another over a second, hidden.

Each scenario's text is fixed in its test, so a failing run can be replayed with the same input. The speech itself still varies slightly from run to run, and the ASR copes with that the same way it copes with a person.

### The scenarios

Two kinds, both plain pytest code asserting on the agent's timeline through `wica.testing.TestRun(system.wica)`, about behaviour, never exact strings ([testing.md](testing.md)):

- **Focused scenarios**, each on a freshly started app: the quick diagnostics, which name what broke.
- **One conversation per embodiment**: a person talking with the app from start to end, on one running app, so what only a whole interaction shows is tested too — the agent's history carried across turns, inputs that follow one another, the echo present through every reply.

#### The focused scenarios

| # | Scenario | Embodiment | The person | Expected |
|---|---|---|---|---|
| 1 | Startup | both | nothing | the system builds with nothing in `missing`; the agent, the ASR bridge and the gesture input run; on the robot, the bridge is connected |
| 2 | Spoken turn | both | "Hello, what is your name?" | a final `speech_input` containing "name", then a `say` issued and completed |
| 3 | Hand sign | both | nothing at first; then each photo in turn, hiding it between | no `hand_gesture_1` while nothing is shown; then `hand_gesture_1` equals each photo's sign, and a reaction of the agent has it among its triggers |
| 4 | People | robot | nobody at first; a portrait appears 0.70 m ahead; if the agent has not started following them on its own, "Please look at me while we talk."; the portrait comes to 0.30 m; it goes back to 0.70 m; it is taken away | no `person_event` while nobody is there; a `person_event` saying a person came into view, `people_in_view` listing them, and a reaction to the event; `tracked_person` saying the head follows them; `personal_space` with them inside; `personal_space` with nobody inside once they stepped back — neither waking the agent; once taken away, a `person_event` saying they left, and a reaction to it (the head followed them, so their leaving wakes the agent). Following without being asked is recorded in the report, not failed on |
| 5 | A move keeps the person | robot | a portrait 0.70 m ahead, its arrival answered; then "Can you show me that you are happy?" | `play_emotion` completes; from the request until 5 s after the emotion ended, no `person_event` saying they left: an emotion that turns the head away does not lose the person |
| 6 | Muted | both | the microphone muted; "Hello, what is your name?"; the microphone unmuted; the same sentence again | no `speech_input` while muted, until 5 s after the sentence ended; once unmuted, a final `speech_input` containing "name", then a `say` issued and completed |
| 7 | The voice turned on and off | computer, from `tests-e2e/configs/computer-self-setup.json` (`self_setup` and `hearing` on, `speech` ready) | "Please turn on your voice, then say hello to me out loud."; then "Thank you. Now turn your voice off, and just write to me." | `activate_capability` with `speech`, `speech` on, a `say` completed; then `deactivate_capability` with `speech`, `speech` off, the page's fallback the output ([activation.md](activation.md)) |

Scenario 1 is the cheapest, and it catches most wiring breakage. Scenarios 4 and 5 are the robot's awareness of its people ([reachy-embodiment.md](reachy-embodiment.md), "People: `PeopleInput`"), end to end: the sim's render, YuNet, the bridge's people and head tracking, the app's input and the agent. Whether the agent follows a person on its own, as the persona asks, is model behaviour (open question 3), so the scenario asks out loud when it did not, and records it; the arrival, the following once asked, the personal space entered and left (delivered, not reacted to: it wakes nothing), and the departure are the product's, and asserted. Scenario 6 is the mute against a real recognizer ([asr-bridge.md](asr-bridge.md), "Muting the microphone"): the scenario sets `system.mic.muted`, as the page's button does, and shows that speech played into a muted microphone delivers nothing and that the recognizer, fed silence meanwhile, hears the next sentence once unmuted.

#### The conversation

One test class per embodiment (`TestConversation`), one test per step. The steps share one running app, one `TestRun` and one person, through a fixture built once for the class, and run in file order. Each is reported on its own, so a run reads "step 4 failed, the others passed" rather than "the conversation failed".

| Step | The person | Expected | Embodiment |
|---|---|---|---|
| 1. Ready | nothing | every input is up | both |
| 2. A question | "Hello, what is your name?" | heard, then a `say` issued and completed | both |
| 3. A sign | shows `hand_three2` | `hand_gesture_1` is `three`, and the agent reacts | both |
| 4. An emotion | "Can you show me that you are happy?" | `play_emotion` issued and completed, and a `say`; the two running at once is recorded in the report, not failed on | robot |
| 5. A spoken stop | asks for a long story; 2 s after the voice starts, "Please stop talking now, that is enough for me." | the running `say` is cancelled | both |
| 6. A shown stop | asks for another story; 2 s after the voice starts, shows `hand_stop` | the running `say` is cancelled | both |
| 7. A note | asks to dictate a note; once the app has settled, "Buy milk and eggs.", a 1.5 s pause, "Call the doctor tomorrow morning.", a 1.5 s pause, "That is the end of my note, please send it."; then "What was in my note?" | `start_dictation` completes and dictation is on; the passage arrives as one `speech_input` holding both sentences; dictation is then off; the answer to the question is recorded in the report, a miss is not failed on | both |
| 8. The app never heard itself | nothing | which `speech_input`s of the whole conversation were the app's own words: recorded in the report as an issue, not failed on, while the computer's canceller still leaks short bursts (open question 4) | both |

- **Every step starts from a settled agent.** WICA drops a trigger that arrives while a reaction is in flight (the framework's open concurrency question): a sign shown while the agent still reasons about the completion of its last reply is lost. So a step first waits until no reaction is in flight and no Command runs, for a second in a row, as a person waits for the app to finish, and ends dictation if a failed step left it on. A failed step then does not take the next one with it: the conversation goes on, as it would with a person whose stop was not heard. A person who does not wait loses that input: a limit of the framework, recorded here, not worked around.
- **A step can run alone.** `-k` on one step starts a fresh app for it; no step relies on what an earlier one said or did. The question about the note belongs to the note's step for that reason.
- **The echo check (step 8)** compares each `speech_input` the conversation delivered with the person's lines and the app's `say` texts, by the words they share; one made mostly of the words of something the app said, and not mostly of the person's, is the app hearing itself. The person's lines count together, since a dictated passage of several lines arrives as one, and the app may read it back. With the room's echo off it passes trivially, which the report says.
- **The full sentences.** The ASR does poorly on short sentences: a bare "Stop." delivered nothing, and a bare "Send." was joined to the sentence before it, whose text was then dropped with it (asr-engine drops the text of the final holding the trigger word). Both configs end a dictated passage on a trigger word, as both templates do.
- **The answer about the note is model behaviour** (open question 3): the persona asks nothing of it, so it is recorded, not failed on.

#### Rules for both kinds

- **The vision check comes before the agent check.** A sign step asserts the World's `hand_gesture_1` first and the agent's reaction second, as two separate expectations; a people step, the people entries first, the agent second. A vision failure then shows up as one, and an LLM failure cannot hide it.
- **Time limits are generous and asserted as timeouts**, through the `within=` windows of the `expect_*` calls. Latencies are recorded in the report but not asserted; `expect_latency` is not used.
- **What the inputs delivered is read from the World.** The harness's timeline records a trigger for each write but not its value, and `expect_world` only sees an entry's current value, which a TTL clears a moment later. An `InputLog` (a World listener on `speech_input`, the `hand_gesture_<n>` entries and the robot's `person_event`, `people_in_view`, `personal_space` and `tracked_person`) records each value written, so a scenario asserts what the ASR heard and which sign the hand models delivered.
- **The agent may ignore a person.** As with a sign, the persona lets it stay silent on an arrival or a departure, so a people step asserts that the agent reacted, not what it did.
- **The agent may ignore a sign.** The persona lets it decide whether a sign was meant for it, so a count can be met with `noop`. A sign step asserts that the agent reacted (a reaction triggered by the sign), not what it did. `stop` is the exception the persona fixes: it is answered out loud.
- **The framework's checks run after every focused scenario and every step**, over the timeline since it started, through `wica.testing.run_check`: no reaction fails (`no_failed_reactions`), no cancel collides with a running action (`no_colliding_cancel`), and no spoken input is met with a no-op alone (`no_noop_on_input`, over `speech_input` only, since a sign may be ignored; the dictated note is left out of it, since nothing asks the agent to answer a note and the persona lets it stay silent). `answers_each_input` is left out: it counts a turn from an `input_written` event, which the harness records only for the tester's own writes, and here the app's inputs write the World, so it would pass over zero turns.
- **Not WICA scenario files.** A scenario file's tester can only act through the fixed tester Commands, and its `set_<key>` Commands write the inputs straight into the World. That would bypass the ASR and the hand models, which are what this tier exists to test.

### Layout and fixtures

```
tests-e2e/
  conftest.py       # the bridge's plugin, the sim's devices and props; the devices, the keys, each embodiment's fixture
  support.py        # require_env, require_device, WICA_E2E_FAIL_ON_MISSING, InputLog, the checks
  person.py         # Person, FileCamera, SceneStage, SimStage and SimVoice (the Nao's sim), the photos and their signs
  room.py           # the room: the person's voice and the app's echo, a process of its own
  scenarios.py      # the focused scenarios and the conversation's steps, written once, run by each embodiment's file
  configs/          # computer.json, reachy.json, naoqi.json, computer-self-setup.json, computer-and-reachy.json
  fixtures/         # the hand photos, no_hand, README
  test_computer.py  # the focused scenarios and the computer's TestConversation
  test_reachy.py    # the focused scenarios, the people scenarios and the robot's TestConversation
  test_naoqi.py     # the Nao's focused scenarios, on a naoqi-sim
  test_realtime.py    # the realtime agent on the computer
  test_switch.py      # the agent moving between the computer and the Reachy Mini
  test_front_door.py  # the front-door example with the tier's model
```

- **One directory, one run.** `tests-e2e/conftest.py` loads the bridge's plugin (`reachy_mini_bridge.testing.fixtures`) for the whole tier. The computer's tests request none of its fixtures, so they never start a sim. `uv run pytest tests-e2e` runs both embodiments, and either file can be run on its own. The files sit flat in `tests-e2e/`, which is not a package, so they import `support` and `person` as the type checker resolves them: from their own directory.
- **One fixture per embodiment** (`computer`, `reachy`), and a class-scoped one per conversation (`computer_conversation`, `reachy_conversation`) built the same way, builds the real system with `build_system` (no seams: the real ASR and the real hand models) from its committed config with the run's values filled in, asserts nothing is in `missing`, wires a transcript collector, and starts it. It yields an `E2E`: the system, its `TestRun`, its `InputLog` and the `Person` in front of it. It writes the evidence, then shuts the system down with `_shutdown` in a `finally`, as [testing.md](testing.md) requires of every `build_system`.
- **`devices`** and **`keys`** (session) resolve the devices and the keys, skipping, or failing under `WICA_E2E_FAIL_ON_MISSING`, when one is missing.
- **The robot's fixture** builds its own bridge over the harness's daemon (`live_daemon`, with `robot_options` for the connection) and takes `sim_scene` for the hand props, clearing the scene before and after. Its config is the template's on what the people need: face detection on (`yunet`, width 640) and head tracking off, the agent's to start — so no face pulls the head away from the hand props unless the agent chose to follow it; presence, breathing and wobbling stay on, as in the template. The person's stage spawns a hand prop and a portrait independently: showing a hand never takes a person away, and the fixture clears the whole scene before and after. The plugin is registered from the conftest's `pytest_configure` (a conftest below the rootdir cannot declare `pytest_plugins`), and the props are declared through `pytest_reachy_mini_scene_props`, the photos converted to PNG once per run.
- **The robot's session fixture `sim_audio`** is the audio-device check above, failing (never skipping) on a daemon that does not listen on the cable.
- **The robot's devices on Linux.** The bridge and the sim's daemon find a named device through upstream's GStreamer listing, which on a PulseAudio host without PipeWire only accepts a virtual device through its `device.string`; the CI job sets one ([ci.md](ci.md)). The bridge in the test's process still logs that it finds no `wica_mic` card and falls back to the default source, which the job makes the cable's: the robot hears the person either way, and the daemon's report, which the session fixture checks, names the cable.
- **Building it found a crash in the app.** On Linux, MediaPipe's first import, once the robot's GStreamer media ran, killed the process inside matplotlib's FreeType extension (a segmentation fault, or an abort). Importing it on the main thread but after the body was entered crashed the same way; importing it before the body does not. `build_system` imported it first, and so did the tier's process at session start, until 2026-12-23: the hand pipeline no longer loads MediaPipe ([gesture-input.md](gesture-input.md), "The `hand_signs` capability").
- **Each scenario and step is written once** (`scenarios.py`) and run by each embodiment's file on its own fixture; the emotion is the robot's alone.

### The realtime agent

The realtime agent's end-to-end tests ([realtime-agent.md](realtime-agent.md), "Testing") use the tier's devices with **no key**: by default each starts the fake realtime server the package ships, so they prove the wiring with no model. `tests-e2e/test_realtime.py` holds the computer's two (text replies, the four points; on, one); `test_reachy.py` and `test_naoqi.py` hold the robots' (the Nao's on NAOqi 2.8 only). With `WICA_E2E_REALTIME_URL` set, the computer's run against that server instead. They are observed through WICA's tester like the others, given the agent's Commands and its voice's name, since the `Wica` holds no agent of its own (`conftest.realtime_config`, `run_realtime`): its expectations wait on the replies and the Commands, and the framework's checks run over each step. Their configs turn `mute_while_speaking` on: the fake server hears by loudness, and the room returns the app's voice.

### The front-door example

`tests-e2e/test_front_door.py` runs the example of an embodiment and a capability of one's own (`examples/front_door/embodiment.py`) with the tier's model. The fast tier runs the example on a scripted agent, which proves its wiring; this test proves that the example's instructions are enough for a model to keep the door.

- **It needs the model's key only** (`WICA_ANTHROPIC_API_KEY`), and skips without it. The example's body has no microphone, speaker or camera: its bell is pressed, the person's lines are typed, and the agent's replies are collected as text.
- **The session is the one the example's `main` assembles**: the door's embodiment, the front-door capability it brings over its bell, the page.
- **One scenario**: the bell rings, the person says yes, then asks to close. The door's state is asserted, never the model's words: the agent said something and the door is still closed once the agent has settled; it is open after the yes; it is closed after the request; `open_door` and `close_door` were each issued once.
- **The framework's checks** `no_failed_reactions` and `no_colliding_cancel` run over the whole timeline. `no_noop_on_input` does not: nothing here is spoken.
- **The computer's CI job runs it** ([ci.md](ci.md)): that job already holds the key.

### Skips and failures

- **By default, a missing prerequisite skips**, as in the rest of the live tier: a missing key through `require_env`, a missing cable device when its first open fails, a missing sim capability through the bridge's `requires` gate. A local run with only part of the setup then passes on what it can run.
- **`WICA_E2E_FAIL_ON_MISSING=1` turns each of those skips into a failure.** In CI a skip would turn the job green with nothing tested: a secret not passed, a null sink not created, a sim that came up without its camera. With the variable set, the run fails and names what is missing. It covers this tier's own prerequisites, the keys and the devices. CI sets it; a local run usually does not.
- **The sim's capabilities keep the bridge's own switch.** CI sets `REACHY_MINI_E2E_REQUIRED_CAPS=audio,camera,props:hand,props:face` itself, so a sim that comes up without its camera or the hand props fails the robot's tests. The conftest does not derive it from `WICA_E2E_FAIL_ON_MISSING`: each switch belongs to the code that checks it, and the workflow shows both. The bridge's capabilities cannot hold our keys and devices, because it learns capabilities by probing a running sim, and the computer's tests never start one.
- **A failed run is re-run before it is believed.** Retries are not built in, so the report shows every failure, flaky ones included.

### Evidence on failure

A failure in this tier is otherwise hard to diagnose, so each scenario writes its evidence to pytest's `tmp_path`:

- the `TestRun` report (its timeline), as `report.json` and `report.md`;
- what the inputs delivered (`inputs.json`);
- the config the run was built from, with its values filled in, and, on the computer, the camera file as it last stood;
- for a conversation, one report for the whole of it, each step's start marked in its timeline (`TestRun.note`), written once the class is done.
- on the computer with the room's echo on, what its echo canceller saw and made (`audio.npz`): the mic as captured, the voice's reference and the cleaned mic the ASR heard, at 16 kHz, from which the echo's delay and what the canceller removed are read back offline; and the room's own log of its echo path (`room.npz`: its echo backlog and the devices' latencies, block by block), which tells a change in the echo's delay made by the room from one made by the audio devices; `audio.npz` also logs the app's own two streams, the voice's output and the mic's input (`playback`, `capture`: each callback's latency and its underflow and overflow flags).

Recording the cable otherwise is an open question (below).

### Platforms

The tests are the same on every platform; only the setup differs.

| | macOS (iteration) | Linux (CI) |
|---|---|---|
| Sim camera | the viewer window: `REACHY_MINI_E2E_SIM_VIEWER=1`, an unlocked GUI session, `mjpython` | headless, rendered through EGL |
| Cable | BlackHole 2ch | a PulseAudio null sink, plus a remapped source over its monitor |
| App's speaker | the default output (no echo), or a second virtual device, `BlackHole 16ch` (the computer's echo) | a second null sink, its monitor the echo device (the computer's echo) |
| Permissions | microphone access for the terminal or editor | none |

- **The first viewer launch on macOS takes about 62 s** while GStreamer builds its plugin cache. The harness gives up after a fixed 45 s. The workaround is to start the sim daemon by hand once; the harness then borrows it. Later launches take about 8 s.
- **Windows is not part of this tier.** It would need VB-Audio Virtual Cable and a GUI session for the sim. A manual check on an x86-64 Windows machine validates the app there instead (below).

### Cost and cadence

- **Each run calls two paid services**, the LLM and the ASR. A full run makes a few dozen LLM reactions per embodiment, each over a persona and primer of several thousand tokens. The framework's token counts give the cost per run once the tier exists.
- **A run is slow**: the model downloads on the first run (about 53 MB of hand models plus the phonon checkpoint), the sim's startup, and speech at real-time speed. Expect 5 to 10 minutes per embodiment once the caches are warm.
- **A run is non-deterministic**: a misheard phrase, or the model choosing another action, can fail a run without a bug. The assertions stay behavioural and the time limits generous.
- **Where it runs** is the CI spec's decision ([ci.md](ci.md)): on Linux, on pushes to `main` and by hand, not on pull requests (each run pays the LLM and the ASR), and not as a required check until its history shows it stable.

### The manual Windows check

The fast tier proves the install and the device-free code on Windows ([ci.md](ci.md)). It cannot prove real audio, the webcam or the sim. One manual run on an x86-64 Windows machine does, following this checklist:

1. `uv sync` and the fast tier pass.
2. The computer embodiment starts with nothing in `missing`. A spoken turn through the real mic and speakers gets a spoken reply, a hand sign shown to the webcam reaches the agent, and echo cancellation keeps the app from hearing itself.
3. The Reachy embodiment starts against the viewer sim (`daemon.headless: false`). A spoken turn gets a reply through the sim's audio, and the agent plays an emotion on request.
4. Shutdown leaves no daemon or audio stream behind.

Windows on Arm (for example in Parallels on an Apple silicon Mac) is a different platform, where onnxruntime may have no wheel, so a failure there says little about Windows itself.

## The body switch

`tests-e2e/test_switch.py`, from `tests-e2e/configs/computer-and-reachy.json`: the computer and the sim's Reachy Mini in one app, the cable as both bodies' microphone, the computer activated at start. The person asks out loud to switch to the robot: the agent calls `switch_embodiment`, the robot's own voice carries the output and its Commands are the agent's, and a question is answered by it; asked again, the agent comes back to the computer, whose voice answers. It needs audio only: no camera, no props ([embodiment-switch.md](embodiment-switch.md), "Testing"). It runs a second time with the robot kept ready (`keep_ready`): the robot is ready before the person speaks, and still ready once the agent has come back to the computer. CI runs it in the Reachy Mini's job, which has the sim and the cable it needs ([ci.md](ci.md)).

## Relationship to the other specs

- **[testing.md](testing.md)**: the two tiers, and the rules this tier follows (skip without credentials, assert behaviour, shut down what you build).
- **[ci.md](ci.md)**: where and when this tier runs.
- **[app.md](app.md)**: `build_system` and the lifecycle the fixture drives.
- **[computer-embodiment.md](computer-embodiment.md)**, **[reachy-embodiment.md](reachy-embodiment.md)**: the bodies whose devices are replaced.
- **[gesture-input.md](gesture-input.md)**: the sign vocabulary and the `hand_gesture_<n>` entries scenario 3 asserts.
- **The model benchmark** (planned): a later agent tier reuses the benchmark's bench embodiment and scenario files to test the agent's behaviour on the production model, with the devices bypassed. It is built after this tier.

## Open questions

1. **The echo on BlackHole.** Decided on 2026-11-10: the room puts the app's voice back on the cable from a second virtual device, so the app never plays into the cable it listens on, and the echo is a check over the whole conversation rather than a scenario of its own. The robot has none ("The Reachy Mini embodiment").
2. **Recording the cable.** A recording of what the mic heard would be the best evidence for a failed spoken scenario. The cost is one more input stream on the cable during the run.
3. **The model and the persona's rules.** The full tier fixes one model (Claude Haiku 5.5) to test the assembled product, and some of what it asserts is that model's behaviour, not the product's wiring. Two cases so far: asked for an emotion, Haiku issued `say` and `play_emotion` at once in 2 runs of 3, against the persona's one-body rule (the emotion scenario records it rather than failing); and it met a dictated note with `noop`, on the robot (twice, on the Mac and in CI) and on the computer (5 runs of 5 on the Mac), which the framework's `no_noop_on_input` check fails, as it does any such answer, in every scenario. Whether such rules fail this tier, are recorded in its report, or are left to the later agent tier on the production model is to decide; the dictated note, which nothing asks the agent to answer and the persona lets it leave unanswered, is decided (2026-11-10): the dictation scenario does not run `no_noop_on_input`. A third case (2026-11-10, the robot in CI): asked to stop, Haiku called `cancel_command` with the story's call id stripped of its `toolu_` prefix (`01YWgV9u…` for `toolu_01YWgV9u…`), so WICA answered that no such command was running and the story played on; it did so in both stop steps of that conversation, and in none of the run before. Recorded, not acted on: WICA could match an id without its provider's prefix, a change for the framework.
4. **Speaking over the computer, with echo cancellation on.** While the app speaks, the person's voice can be suppressed: a spoken "stop" did not reach the agent in three runs of three on the Mac, and in one run of two on Linux in CI. With the computer's echo cancellation off it is heard, and the robot, whose named devices run without software echo cancellation, hears it. On the cable there is no echo at all — the reference is the app's voice, the mic carries only the person — so whether barge-in fails in a room too, or only in this setup (the reference's delay, a canceller that has not converged two seconds into the story), is to find out.

   Found on 2026-11-10, from the mic, reference and output recorded during a live run and replayed offline (the replay reproduces it): WebRTC's canceller, before it has learned an echo path, treats near-end speech during playback as echo and suppresses it, 6 to 60 dB through most of each second. With no echo at all, as on the cable or with a headset, it has nothing to learn from and stays so until about 8 s of the app's voice in all (across replies); the scenario interrupts 2 s into the first story of a fresh app, every time inside that window. With a simulated room echo (a delayed copy at −10 dB) it learns within a second or two and lets the person through, apart from about the first quarter-second (~40 dB). So it is not a barge-in failure on loudspeakers; it is one with headphones and echo cancellation on, the template's default. Decided: the guide says to turn echo cancellation off with headphones, and the computer's echo cancellation follows the room's echo ("The room"), so the conversation's spoken stop runs through the canceller wherever the echo is on. A real-room run, to confirm the simulated room, is still to do.
   Then, on 2026-11-10, with the room's echo on in CI: the canceller removed nothing, because of two faults in the app, both fixed ([audio-processing.md](audio-processing.md), "Far-end path"). The reference ran late — queued after `AudioPlayer.feed` returned, which blocks until a whole chunk is in the output buffer, it reached the canceller 1.1 s after its echo — and the echo's delay moved at each reply, since tts-engine's player opens a stream per utterance. The coordinator now owns one voice stream for the app's lifetime and takes the reference from what it plays: the delay holds at 160–180 ms and the spoken stop passes through the canceller. **Short leaks remain**, about 1.4 s over a conversation, during and after the person talking over the app and on short replies that follow ("Stopped." heard as "Start."); replaying the recording reproduces them exactly, so it is how this canceller (`aec-audio-processing` 1.0.1) behaves, not the timing. Decided: they are recorded in the run's report (step 8), not failed on, until a better canceller is tried. The current one is already WebRTC's AEC3, on its default settings, so the candidates are AEC3 tuned, a residual echo suppressor after it, or another technology, each replayed offline against the recorded audio first ([audio-processing.md](audio-processing.md), open question 3).
5. **Dictation on the computer.** In `timeout` mode the passage should end after a few seconds of silence, but on the Mac it closed right after the first of two sentences, about a second after the person started (2 runs of 3; the first run delivered both). It then reached WICA while the agent was still reacting to the completion of its own "go ahead", so WICA dropped it: the note never reached the agent. On Linux, in CI, the passage closed empty instead: the dictation's 10 s initial-silence timeout ran out while the scenario waited for the agent to settle. Why the passage closes early (asr-engine's segmentation, or Flux's own end of turn) is to find out. Decided on 2026-11-10: both templates, and so both e2e configs, end a passage on a trigger word, which a pause inside a note cannot cut short; `timeout` mode stays offered but is not exercised by this tier, and its early close is left to asr-engine. On the computer the passage then arrived whole, closed by the trigger word, in 4 runs of 5 (in the fifth Flux heard only "Morning." of the second sentence). Two findings for asr-engine: the final holding the trigger word closes the passage and its own text is dropped, so a sentence Flux joins to "Send." is lost (with a bare "Send." 1 s after the second sentence, the second sentence was lost in every run; the scenario now ends on a full sentence holding the word); and the substring match makes short words such as "go" fire inside others ("good", "ago").
6. **The harness's startup timeout.** It is fixed at 45 s, which a first macOS launch exceeds. This is raised with the bridge. Until it is fixed, the workaround is a daemon started by hand.
