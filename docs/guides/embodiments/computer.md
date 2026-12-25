# The computer embodiment

The agent on the machine the app runs on. The computer is three devices: a microphone, speakers and a webcam. The agent listens through the first (`hearing`), speaks through the second with a [tts-engine](https://github.com/funwithagents/tts-engine) voice (`speech`), and sees the person's hand signs through the third (`hand_signs`). It has no actions beyond speaking, and no capability of its own: everything it runs is defined in the config, over its devices ([embodiments](../../architecture/embodiments.md)). The design is [specs/computer-embodiment.md](../../../specs/computer-embodiment.md), with the microphone processing in [specs/audio-processing.md](../../../specs/audio-processing.md).

## What it is

A plain voice assistant. Speech in goes through the speech recognizer, the agent reasons over what was said, and its reply is played through the voice. The persona is [prompts/computer.md](../../../prompts/computer.md): a friendly assistant in a spoken conversation, taught to speak through `say` by its `speech` capability and to take dictation by `hearing` ([personas.md](../personas.md)). Everything is stood up from the computer template, [examples/configs/computer.json](../../../examples/configs/computer.json), whose parts are in the [configuration reference](../../reference/configuration.md#one-file-one-body).

Compared with the robot, the computer has to solve one problem the robot's hardware solves for it: with a live microphone open while the speakers play, the agent would hear its own voice. That is what [echo cancellation](#echo-cancellation) is for.

## Devices

Three devices, each named in the computer's `config`, under `embodiments`:

| Device | Field | Value |
|---|---|---|
| the microphone | `microphone.device` ([reference](../../reference/configuration.md#microphone-the-computers-microphone)) | a device name, an index, or `null` for the system default |
| the speaker | `speaker.device` ([reference](../../reference/configuration.md#speaker-the-computers-speaker)) | a device name, an index, or `null` for the system default |
| the webcam | `camera.device` ([reference](../../reference/configuration.md#camera-the-computers-webcam)) | an OpenCV index (`0` by default), or a path or URL |

They need the `computer` extra ([install.md](../../reference/install.md#extras)), part of `uv sync --dev`. Each is on when the file lists it under `activated.embodiment.devices`, next to the body's name. Leave one out for a computer without it: no `camera`, or no `speaker`. A capability that needs a device that is not on cannot be activated, and the file says so when it loads.

To list the audio devices and their indices:

```
uv run python -c "import sounddevice; print(sounddevice.query_devices())"
```

On macOS, the first run asks for microphone access, and camera access when `hand_signs` is activated, for the application the command runs in: your terminal, or your editor. Deny it and the recognizer hears nothing and the webcam fails to open; the latter shows on the Vision line ([the webcam](#the-webcam)). On Linux the microphone and speakers need PortAudio from the system ([install.md](../../reference/install.md#system-packages)).

## Without a voice

The voice is optional. Remove `speech` from `activated.capabilities`, and the app runs the same interaction with nothing spoken: you still talk to the agent and show it hand signs, and its replies appear in the conversation on the page. The `speech` definition may stay in the file, unused, or go; no voice provider, key or `tts-<name>` extra is needed, and the page shows no warning, since this is a choice and not a failure.

The agent is then told that its replies are read, so it writes them for the screen. [Echo cancellation](#echo-cancellation) stays as the file sets it: with nothing played it has nothing to remove, and does no harm.

A voice that cannot be built (its key unset, its extra not installed) ends the same way, with a `speech:` line in the banner saying why.

## Echo cancellation

The microphone stays open while the voice plays, so the speaker's output travels through the air back into the microphone, the speech recognizer transcribes it, and it lands as something the person said: the agent reacts to its own voice. Echo cancellation taps what the voice is about to play as a reference signal and subtracts it from the microphone, in a WebRTC audio processor placed between the voice and the speech recognizer. It is on in `computer:laptop`, the preset every template's computer block extends (`src/wica_interaction/embodiments/computer/presets/laptop.json`, all four blocks written out), and needs the `audio-processing` extra ([install.md](../../reference/install.md#extras)).

The fields are `echo_cancellation.enabled` and `echo_cancellation.stream_delay_ms` ([reference](../../reference/configuration.md#audio_processing-the-computers-mic-processing)). You rarely need to touch the delay: the reference is captured as the voice plays, ahead of what the microphone hears by the output buffer plus the acoustic path, and the canceller measures that gap itself. The current canceller (WebRTC's AEC3) all but ignores `stream_delay_ms`; the template's `50` does no harm.

When the extra is not installed, or the WebRTC binding failed to build, the app still opens: the banner carries an `Audio processing:` line with the reason, and the microphone goes to the speech recognizer raw ([troubleshooting.md](../troubleshooting.md#the-agent-hears-itself)). The speech recognizer must be configured for 16 kHz mono, the default, which is the processor's working rate; another format is reported on the same banner line.

**With headphones, turn it off**, next to the preset: `"config": {"extends": "computer:laptop", "audio_processing": {"echo_cancellation": {"enabled": false}}}`. Headphones remove the loop outright, and a canceller with no echo to learn from mutes you instead: until it has heard a few seconds of its own voice come back, it treats anything the microphone picks up while the voice plays as echo and suppresses it, so talking over the agent's first replies does not reach the speech recognizer. On loudspeakers it learns the echo within a second or two and lets your voice through, apart from the first fraction of a second of speaking over it.

Echo cancellation removes the self-hearing loop. It does not add barge-in: talking over the agent is still not supported ([limits.md](../limits.md)).

## Noise suppression

The same processor can attenuate steady ambient noise, a fan, a hum, a hiss. It needs no reference signal and works with or without echo cancellation: `noise_suppression.enabled` and `noise_suppression.level`, WebRTC's aggressiveness from `0` (mild) to `3` (max), `2` by default ([reference](../../reference/configuration.md#audio_processing-the-computers-mic-processing)). The template leaves it off: suppression can hurt recognition as often as it helps, so enable it per environment and listen to the result in the transcript.

With every feature off, the block can be dropped: the microphone and the speakers run exactly as the engines open them, with nothing in between.

## The webcam

With `hand_signs` activated ([hand-signs.md](../hand-signs.md)), the app opens the camera named by `camera.device` through OpenCV and reads it at the `hand_signs` `fps`: a webcam delivering thirty frames a second into a ten-frame-a-second hand stage would be wasted captures, so the source paces itself and nothing downstream runs faster than the configured rate.

A camera that cannot be opened is visible, not fatal. The app opens and the Vision line shows `⚠️ camera: camera open failed: …`; the source keeps retrying at its poll rate, so a camera plugged in later heals the line without a restart. A camera that goes away mid-run is reported and retried the same way ([troubleshooting.md](../troubleshooting.md#no-camera-frame-or-no-sign)).

The frame is classified as captured, not mirrored. The classifier does not care which way a hand faces, and only a display would.

## Running it

```
uv run wica-interaction --config examples/configs/computer.json
```

The template needs one variable in the shell that runs the command, `WICA_HF_TOKEN` for the agent ([keys](../../reference/configuration.md#keys-stay-in-the-environment)): the speech recognizer (`mlx-audio`, Apple silicon) and the voice (`phonon`) run on your machine. On another machine, or for another provider, [configuration.md](../../reference/configuration.md#what-the-templates-run-and-the-other-choices) says what to change and where each provider is documented. Echo cancellation and hand signs are on as committed; remove `hand_signs` from `capabilities` and `activated` to run without a camera.

The page opens at the address Gradio prints, titled `WICA Interaction — computer`. On the left, the Conversation: what you said, and each of the agent's reactions with its `🗣️ say` and its private `💭` thinking. On the right, the ASR panel: the live transcript of what you are saying, the recognizer's status and mode, the Stop dictation button, the Mute microphone button (while muted, nothing you say reaches the agent; typing still works), the text box to type a turn instead of speaking it, and the Vision line. A `Show debug panels` checkbox reveals the live World state and every reaction's prompt and timing. If a key is unset or an extra missing, a banner at the top says which part did not start and the rest still runs ([troubleshooting.md](../troubleshooting.md#the-banner)).
