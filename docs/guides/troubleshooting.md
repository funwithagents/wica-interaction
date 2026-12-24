# Troubleshooting

The checks for each symptom, in the order to make them, each pointing at the page that owns the explanation. The app's own signals come first: the **banner** at the top of the page, the **ASR** status line, the **Vision** line, and the result of each Command in the transcript (a ❌ item shows the reply the model got, a `TTS error: …` among them). The terminal is the other signal: it says what the app is doing while the page is not up yet ([What the terminal says](#what-the-terminal-says)).

## What the terminal says

While the app starts, the terminal says each step with the time it took: the file loaded, the body connecting and starting, each capability built, the agent. A robot or a simulator says where it is during the minute it can take to come up. Every line the banner will carry is also printed, as a `WARNING`, at the moment the part fails:

```
12:56:35.123 INFO    [app]        wica_interaction.app: Loaded examples/configs/computer.json: body computer, 3 capabilities activated, 0 ready
12:56:35.124 INFO    [computer]   wica_interaction.session: Entering computer
12:56:35.141 INFO    [computer]   wica_interaction.session: computer connected (0.0 s)
12:56:35.150 INFO    [speech]     wica_interaction.session: Building speech (speech)
12:56:38.252 INFO    [speech]     wica_interaction.session: Built speech (3.1 s)
12:56:38.996 INFO    [agent]      wica_interaction.session: Building the agent (huggingface-hub, openai/gpt-oss-120b)
12:56:38.997 WARNING [agent]      wica_interaction.session: Agent: environment variable 'WICA_HF_TOKEN' is not set
12:56:39.134 INFO    [app]        wica_interaction.app: Built in 4.0 s
```

`--log-level` changes what is shown, and so does the `WICA_INTERACTION_LOG` variable when the option is not given ([the option's reference](../reference/configuration.md#what-the-terminal-shows---log-level)):

- `--log-level DEBUG` for the detail of the app and of what it drives: WICA's triggers, steps, Commands and cancellations, the bridges' calls;
- `--log-level WARNING` for a quiet terminal: only what failed;
- `--log-level naoqi_sim=DEBUG` for one part alone, by its logger's name, as each line shows it; items combine with commas, a later one winning.

What people say is in the recognizer's lines at `DEBUG` only, so `--log-level DEBUG` shows it, and `asr_engine=DEBUG` for it alone. The page shows the transcripts at any level.

**The part in brackets** is the body, capability or agent the line belongs to; what a body or the agent brings is named after it (`[reachy.people]`, `[agent.hearing]`). A noisy part can go to a file of its own instead of the terminal: `"logs": {"to": ["file"]}` on its definition, `"level": "DEBUG"` for its detail. The files are in `logs/<the run's start time>/`, next to the config file, with `main.log` holding what the terminal showed ([reference](../reference/configuration.md#logs-and-logging-where-the-lines-go)). Lines a native library writes straight to the terminal (GStreamer, NAOqi's `qi`) carry no bracket; `"logging": {"native": true}` brings them in, as `[native]`.

## The banner

The page opens even when something could not be built, saying what is on and not working, by kind of part: the agent first (without one, nothing answers), then the body, then the capabilities. Each line ends with what to do: fix it and restart, or try again from the page. Problems of parts that are not turned on, and of bodies not in use, are folded under it: they change nothing for this session. The terminal shows the same problems, one line each, as below; on the page the group's title stands for `Agent:` and for the body's name. What each line means, and what to do:

| Line | Cause | Fix |
|---|---|---|
| `Agent: environment variable 'X' is not set` | the agent's key variable is unset in the shell that ran the command | export it and restart; a non-interactive shell does not read your `~/.zshrc` |
| `Agent: …` (any other message) | WICA rejected the config, or the persona file could not be read, or the provider's extra is not installed (`ImportError` naming it) | the message is WICA's: an unknown `agent` key, a bad `system_prompt_file` path (relative to the config file), `uv sync --extra wica-<provider>` ([../reference/configuration.md](../reference/configuration.md#wica-the-agent)) |
| `hearing: …` | the speech recognizer could not be built: its key variable unset, a bad `module`, or an extra absent (the recognizer's, or `asr-silero` for the `vad` gate) | export the key, check `hearing.module`, `uv sync --extra asr-deepgram --extra asr-silero`; meanwhile the text box drives the agent ([../reference/configuration.md](../reference/configuration.md#hearing-speech-in)) |
| `speech: …` | the voice could not be built: its key unset, its `tts-<type>` extra absent, a local model that failed to load | fix the `speech` definition or install the extra. Meanwhile the replies show as text on the page |
| `TTS: …` | the robot's own voice could not be built, for the same reasons | fix the `tts` block of the robot's config or install the extra. The body is up without `speech`, and the replies show as text on the page ([embodiments/computer.md](embodiments/computer.md), [embodiments/reachy-mini.md](embodiments/reachy-mini.md#the-voice)) |
| `<capability>: could not start: …` | it was built, and its start failed (a model that did not load, a device refused). It is off, and what needs it too | fix the cause, then tick it again under "What the agent can do": no restart is needed |
| `Audio processing: …` | the computer's echo canceller could not be built: `aec-audio-processing` or `samplerate` absent (`uv sync --extra audio-processing`, a C++ toolchain on Linux), or the computer's `microphone` is not an `input-device` left at its default format (the echo canceller opens the microphone itself, at 16 kHz) | the mic goes straight to the recognizer, so the agent may hear itself until it is fixed ([embodiments/computer.md](embodiments/computer.md#echo-cancellation)) |
| `Reachy Mini: …` | the robot could not be connected: no daemon reachable, a simulator that did not come up in time, the robot not on USB, a bridge or upstream error | the line carries the original message plus the offline hint: `"backend": "fake"` with `"daemon": {"spawn": "never"}`, or `"backend": "sim"`. See [The robot does not start](#the-robot-does-not-start). With no body the agent still answers typed text, on the page. Once the robot is there, press **Use this body** under "The agent's body": no restart is needed |
| `Robot: emotions unavailable: …` | the robot is up, but the recorded-moves library could not be read (no network on first run) | the prompt carries no emotion names and `play_emotion` keeps its plain description; connect once so the library downloads ([../reference/install.md](../reference/install.md#first-run-downloads)) |
| `People: …` | the robot is up, but its face detection could not be set up (the detector's build failed) | the robot speaks, plays emotions and manages its motors, but sees nobody: no person entries in the World, no `start_tracking` / `stop_tracking`, no "The people around you" section; check the bridge config's `face_detection` ([embodiments/reachy-mini.md](embodiments/reachy-mini.md#the-people-in-front-of-the-robot)) |
| `hand_signs: …` | the hand-sign input could not be constructed | a config or programming error at build time; a model that fails to load after start shows on the Vision line instead ([../guides/hand-signs.md](../guides/hand-signs.md#the-vision-line)) |
| `<part>: <what is missing or wrong>` logged at the very start, before the body enters (`reachy.speech: …` is the robot's voice) | the check at launch found this part cannot run on this machine: an extra not installed, a key variable unset, Docker stopped, a simulator's images not built, the persona file missing, a field its type does not know. That part is not started; the rest is up | do what the line says, or run `uv run wica-interaction check --config <file>` for every part at once; `--prepare` builds or downloads what can be ([../reference/configuration.md](../reference/configuration.md#checking-a-file)) |
| a message with no prefix, and no agent at all | the config file itself did not load: missing, not JSON, `wica` absent, a key that is not one of the four, a file in the old flat shape, a capability activated but not defined or not the body's, capabilities that do not go together, a body capability its config cannot serve, an unknown type, a field a library rejected (a body's or a capability's extra not installed is not here: only that part is blocked, with its line) | the message names the file and the field ([../reference/configuration.md](../reference/configuration.md#what-a-loader-rejects)) |

## Nothing happens after I speak

- **Is the microphone muted?** The ASR status then says `🔇 Muted`, and the button reads `Unmute microphone`: the recognizer is fed silence until you click it. The mute is the app's, so another open tab may have set it.
- **Does the ASR line say `running`?** `stopped`, or `ASR unavailable`, means the recognizer was not built: see the banner. A `⚠️ capture:` tail means the engine runs but its microphone stream died (`mic stream failed: …` on the robot, `mic processing failed: …` on the computer with echo cancellation or noise suppression on): restart the app.
- **Does the voice activity line turn 🟢 while you speak?** With a local recognizer and its VAD (`hearing.vad`), it says whether your voice reaches the recognizer at all: `⚪ no speech` while you talk means the mic is silent or too quiet, or the VAD's `threshold` too high. `⚠️ VAD failed` means it broke and everything goes through. `— no VAD` is normal for a cloud recognizer that ends utterances itself.
- **Do your words appear in the live speech box?** If not, the recognizer hears nothing: the wrong device in the computer's `mic.device` (`null` is the system default), no microphone permission for the terminal (macOS), the robot's mic on another media session. With a device listed and still nothing, check the level with another application.
- **They appear and clear, but no 🗣️ shows on the left.** The utterance never closed into a final segment, or it did while the agent was busy for longer than the utterance lasts in the World (5 s). A trigger arriving while a reasoning step is in flight waits for it, and lapses if the step outlasts it ([limits.md](limits.md#one-reasoning-step-at-a-time)): say it again once the previous reaction has finished.
- **A 🗣️ shows, a reaction opens, but there is no 🗣️ say.** Open the reaction: a **🚫 noop** means the model chose not to answer (ask directly); a 🦾 item alone means it acted without answering, which the persona forbids and which a weaker model does anyway ([personas.md](personas.md)); a 💭 item is its private reasoning, never heard (a reply written with no tag at all is spoken whole, so missing tags do not silence it); a ❌ say shows the `TTS error: …` the voice returned.
- **The say runs but you hear nothing.** The computer: the speaker in the computer's `speaker.device`, the system volume, a voice whose `gain_db` is too low. The robot: the robot's speaker and the media session; on the `fake` backend nothing is heard by design.
- **Typed text works, speech does not.** Then the agent is fine and the problem is upstream of it: the microphone, the recognizer's key, or echo cancellation cleaning too much (with headphones it mutes you while the agent speaks: turn it off, [embodiments/computer.md](embodiments/computer.md#echo-cancellation)).

## The agent hears itself

The transcript shows the agent's own sentences coming back as 🗣️ input, and it answers them.

- **On the computer**, echo cancellation must be on: `audio_processing.echo_cancellation.enabled`, the `audio-processing` extra installed, and no `Audio processing:` banner line ([embodiments/computer.md](embodiments/computer.md#echo-cancellation)). Short bursts can still leak through, mostly right after you talk over the agent: a known limit of the current canceller. Headphones remove the loop outright: with them, turn echo cancellation off, since with no echo to learn from it mutes you while the agent speaks.
- **On the robot**, the XVF3800 cancels the echo in hardware only when the voice plays through the robot's own media session, which is how the app plays it. The robot's voice plays through its own speaker, whatever `player` says; the robot's volume still matters at the extremes.

## No camera frame, or no sign

- **Is vision on?** `_Vision off_` on the Vision line means `hand_signs` is not activated, or there is no body. With it on, the line reads `running` and the hand-stage and classifier rates climb once the models are loaded ([hand-signs.md](hand-signs.md#the-vision-line)).
- **`⚠️ error:` on the line.** A model failed to load: no network on the first run (the download is about 53 MB). The app keeps running and tries again at the next frame; the line goes once it is loaded. Without the `vision` extra, `hand_signs` does not start and the banner says so.
- **`⚠️ camera: no camera frame for 3 s`.** The camera publishes nothing. The computer: the wrong `camera.device`, no camera permission for the terminal (macOS), the webcam held by another application; a `camera open failed: …` tail says which, and the source retries so plugging the camera in heals it. The robot: a headless simulator on macOS has no camera (no GL context without a window), a daemon that has not delivered its first frame yet, a Lite whose camera is held by another process; the bridge's [troubleshooting page](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/troubleshooting.md) has the robot's camera checks.
- **Hands are seen, no sign is delivered.** The label is `below threshold`: lower the `hand_signs` `threshold`, or improve the light. The sign flickers between two classes: the hold filter needs it unbroken for `hold_s`; hold it steadier, or lower `hold_s`. A sign arrives late: see the tuning notes in [hand-signs.md](hand-signs.md#tuning). `no crop` means the hand is at the frame's edge.
- **A sign is delivered and the agent does nothing.** Only `stop` carries an instruction; the agent decides what the others mean from context. A sign shown while the model is still reasoning is lost ([limits.md](limits.md#one-reasoning-step-at-a-time)).
- **Hand 1 took hand 2's sign.** Hands are slots in order of appearance, and the remaining hand shifts to slot 1 when the other leaves ([hand-signs.md](hand-signs.md#limits)).

## The robot does not start

The banner reads `Reachy Mini: …`. The message is the bridge's or upstream's, with the offline hint appended.

- **The simulator never becomes ready.** `DaemonError` after `startup_timeout` (120 s): the `reachy-sim` extra is not installed (`uv sync --extra reachy-sim`, or `uv sync --dev`), the viewer needs an unlocked GUI session (and `mjpython` on macOS, which MuJoCo's wheel provides), or on Linux the GStreamer webrtc plugin is missing. The bridge's [running-daemons guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/running-daemons.md) and [Linux guide](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/guides/linux.md) cover each.
- **The robot is not found on USB.** The hardware daemon needs the serial port, which the bridge auto-detects; check the cable and that no other daemon or application holds the robot. One media daemon per machine: stop a simulator before plugging the robot.
- **`daemon.spawn` on the `fake` backend.** The loader rejects it: set `"daemon": {"spawn": "never"}` with the fake ([../reference/configuration.md](../reference/configuration.md#reachy-the-robot)).
- **`tracking` without `people`.** Refused at load: the head follows the people the detector sees, so activate `people` too, or remove `tracking`.
- **`tracking` is an object, not a boolean.** Write `"tracking": { "enabled": true }`, not `"tracking": true`.
- **The viewer opens but the page says the body is absent.** The daemon answered too late: raise `startup_timeout`, or start the app again while the daemon the bridge spawned is still up (`spawn: "auto"` reuses a daemon already serving at the address).

## No voice, or a quiet one

- **`TTS:` or `reachy.speech:` in the banner.** The voice could not be built: see the banner table. The robot without `speech` has no voice at all, by choice: its replies show on the page.
- **`say` items fail with `TTS error: …`.** The reply names the cause: an empty text (the model called `say` with nothing), a provider error, a key rejected, a local model that failed to load after start.
- **The first `say` takes long.** A local voice downloads its weights on first use ([../reference/install.md](../reference/install.md#first-run-downloads)); a hosted one needs the network.
- **One voice is much louder or quieter than another.** Each voice speaks at its own level; `gain_db` in the engine block levels it, and tts-engine ships a tool to find the value ([tts-engine's configuration page](https://github.com/funwithagents/tts-engine/blob/main/docs/configuration.md#output-gain)).
- **On the robot, the head does not sway while it speaks.** `motion.wobbling` is off, or paused for an emotion.

## The model misbehaves

- **It plays an emotion and talks at the same time, and the sound collides.** The no-collision rule is a prompt rule, not a guard; a model that ignores it needs a stronger one, or a better model ([personas.md](personas.md#the-action-rules)). Compare models on exactly this with the [benchmark](benchmarking.md).
- **It checks the motors before every move.** The persona and the tool descriptions tell it not to; some models do anyway. It costs a turn, nothing else.
- **It answers a stop sign with a cancel and nothing spoken.** The persona asks for the confirmation in the next turn, after the cancellation is observed; a model that stays silent breaks "Always answer out loud" ([personas.md](personas.md#the-action-rules)).
- **It replies to an utterance from two turns ago.** An input is cleared a few seconds after it lands (5 s for speech and typed text) and omitted from later prompts; a model answering it later is reading its history, not a current input ([../reference/agent.md](../reference/agent.md#inputs-are-transient)).
- **Gemini is slow on every turn.** It thinks by default: `model_kwargs: {"thinking_level": "low"}` ([WICA's configuration reference](https://github.com/funwithagents/wica-framework/blob/main/docs/reference/configuration.md#providers)).

## The page

- **Typing raises `World is not running`.** The agent was not built (see the banner) or the app is shutting down.
- **The World panel shows a note instead of a table.** No agent: the banner says why.
- **The Vision section says `No camera frame yet`.** On the computer the webcam opens only with `hand_signs` activated; with it on, the Vision line's `⚠️ camera:` tail says why no frame came. On the robot, the session has not published a frame yet, or the body is absent (the banner says why).
- **Closing.** Stop the command with Ctrl-C: the app closes the agent, stops vision and the recognizer, exits the body (the robot goes to sleep, a daemon the bridge spawned is stopped) and ends. A step that hangs is given five seconds and skipped, so a stuck device cannot strand the process; a model still loading ends with it.
