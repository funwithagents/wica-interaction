# Device kinds that import no engine, the computer's own device code, one span for an input

**Status:** Done

Implements `specs/device.md` ("What a device carries", "A camera that is read, as a feed"), `specs/project.md` ("Layout", "Extras") and `specs/latency-view.md` ("The perception span"), with what follows from them in `computer-embodiment.md`, `asr-bridge.md`, `gesture-input.md`, `audio-processing.md` and `setup.md`. It delivers a core that imports no recognizer, voice, vision or audio library, the computer's microphone, speaker and webcam driven with no recognizer or vision library between, and a latency collector that reads one span for any input. It leaves out running the base install in a container and a CI job for it (the next piece of work), and moving any type to the framework.

## Scope

New:

- `src/wica_interaction/microphone_device.py`, `camera_device.py`, `speaker_device.py` — the three kinds out of `device.py`, each with the types it carries and what its devices share
- `src/wica_interaction/embodiments/computer/microphone.py` — `ComputerMicrophoneDevice`, the capture of an input device, a sound file as a microphone
- `src/wica_interaction/embodiments/computer/speaker.py` — `ComputerSpeakerDevice`, `ContinuousPlayer` (moved from `audio_processing.py`)
- `src/wica_interaction/embodiments/computer/camera.py` — `ComputerCameraDevice`, `WebcamSource` (moved from `embodiment.py`)
- `src/wica_interaction/capabilities/hearing/timing.py` — the steps of a spoken input, from a segment's timing (moved from `latency.py`)
- `tests/embodiments/computer/test_microphone.py`, `test_speaker.py`, `test_camera.py`; `tests/capabilities/hearing/test_timing.py`

Changed:

- `src/wica_interaction/device.py` — `Device` alone; in the kinds' modules, `AudioFormat`, `AudioSource`, `AudioSink`, `Frame`, `stream_sink`, no import of asr-engine, tts-engine or vision-modules, `StreamFeed` on a thread of its own
- `src/wica_interaction/latency.py` — `PerceptionStep`'s lane, detail and context; `perception(…, origin_measured=, under_current=)`; the collector reads perception spans only; no import of asr-engine
- `src/wica_interaction/embodiments/computer/{config,embodiment,audio_processing,setup}.py` — the `microphone` block's own parser, the body over its three device modules, its setup's extra
- `src/wica_interaction/embodiments/reachy/embodiment.py`, `embodiments/naoqi/embodiment.py`, `agents/realtime/audio.py` — the core's audio types
- `src/wica_interaction/capabilities/hearing/{mic,capability,asr_bridge,setup}.py` — the relay's format, the perception span, asr-engine's presence
- `src/wica_interaction/capabilities/speech/capability.py`, `capabilities/hand_signs/gesture_input.py` — the core's `AudioSink` and `Frame` in their annotations
- `pyproject.toml`, `uv.lock` — the base, the `computer` extra, the body's entry point, `all`, the `dev` group
- `tests/test_layout.py`, `tests/test_device.py` (now with `test_microphone_device.py`, `test_camera_device.py`, `test_speaker_device.py`), `tests/test_latency.py`, `tests/fakes.py`, the computer's, the hearing's and the setup's tests
- `AGENTS.md`, `docs/`, `examples/`, and the wording of the specs listed in step 10

## Steps

Each step leaves the fast tier passing.

1. **The core's types.** Leave `Device` alone in `device.py` and give each kind a module, `microphone_device.py`, `camera_device.py`, `speaker_device.py`, which imports `device.py` and no other kind (`tests/test_layout.py` checks it). In the module of the kind that carries it, write `AudioFormat` (frozen, validating its encoding, rate and channels), `AudioSource`, `AudioSink`, `Frame`; type the three kinds and `CameraFeed` with them. Add `SpeakerDevice.stream_sink(rate)` (the sink after `bind_rate`, else `NotImplementedError`) and have `play_stream` feed it; the piece size and the cut are unchanged. `StreamFeed` runs its own thread over a `CameraSource`, with a frame class of its own, in place of vision-modules' provider. Remove the three library imports. Tests: `AudioFormat`'s refusals; `play_stream` over a recording sink, with and without `discard`; a speaker with no sink refusing a stream; the feed over a scripted source.
2. **The computer's devices**, in `embodiments/computer/`.
   - `config.py`: the three blocks. `MicrophoneConfig` takes `type` (`input-device`, `file`), `device`, `audio_file`, `trailing_silence_s`, `audio_format` (`sample_rate`, `channels`, `encoding`, each optional); an unknown key or type, `audio_format` with a file and a file with no `audio_file` are refused. Compare, in a test, with what asr-engine's `audio_source` parser accepts on every `microphone` block of `examples/configs/` and `tests-e2e/`: each must load to the same values.
   - `microphone.py`: the capture over `sounddevice` (an input stream at the format asked, 16-bit, chunks of about 100 ms put on the loop's queue, `mulaw` encoded from them), the file source over `soundfile` (paced, then its silence), `ComputerMicrophoneDevice.capture`. Port asr-engine's behaviour, read from the installed library, and its `mulaw` encoder; the stream is injected in tests.
   - `speaker.py`: move `ContinuousPlayer` and its 20 ms block size here, `on_played` optional; `ComputerSpeakerDevice` with one player per rate, closed in `close()`.
   - `camera.py`: move `WebcamSource` here, over `cv2.VideoCapture` directly (the lock around read and release that vision-modules' source had); `ComputerCameraDevice`.
   - Move the matching tests from `test_embodiment.py` to a file per module.
3. **The body over them.** `ComputerConfig.microphone` is a `MicrophoneConfig`; `config.py` imports no asr-engine. The microphone and the speaker take the coordinator, read at use: with it, its source and its sink; without, their own. `audio_processing.py` takes its capture and its player from their modules. `setup.py`: `required_extras` and `check_setup` give the `computer` extra (`extra_item`, importing `sounddevice`, `soundfile`, `cv2`), the `microphone` block described field by field in the schema, the camera probe through `camera.py`.
4. **The robots and the realtime agent.** `AudioFormat` and `AudioSource` from the core in `reachy/embodiment.py`, `naoqi/embodiment.py` and `agents/realtime/audio.py`. The realtime agent's `isinstance(fmt, AudioFormat)` then tests the core's class.
5. **`hearing`.** `MicRelay.audio_format` gives asr-engine's class from the wrapped source's values; `_take` asks the device with the module's format as the core's. `setup.py`: asr-engine's presence as an item, as `speech` does for tts-engine, naming `uv sync --extra asr-<provider>`.
6. **`speech`, `hand_signs`.** Their annotations name the core's `AudioSink`, `Frame` and `CameraFeed`; pyright must accept the core's sink where tts-engine's is asked and the core's feed as a stage's upstream. If it does not, cast at that one call, in the capability.
7. **One span for an input.**
   - `latency.py`: `PerceptionStep` gains `lane`, `detail`, `context`; `perception` gains `origin_measured` and `under_current` and writes the two new attributes; the collector's head is a perception span only (`_head_span`, `_head`, `_running`, which now shows the head of any running reaction); `speech()` loses `partial_at`; `asr_names` goes, `to_ns` written here.
   - `capabilities/hearing/timing.py`: `_speech_head`'s logic, taking a segment's timing, its `end_reason`, the gate's silence and the dictation timer, returning the origin, whether it was measured and the steps.
   - `asr_bridge.py`: remember the first partial per start of speech (bounded); open the span around `on_final_segment` for a final; `on_speech(started_at, ended_at)`. `HearingCapability` passes the two configured durations.
   - Tests: `test_timing.py` (the cases of `asr-bridge.md`, "Testing"); in `test_latency.py`, the speech cases rebuilt on perception spans, the context step out of the shares, `origin unknown` from the attribute; one case through the real `ASREngine` over a fake module, to check the span is current when the World is written.
8. **The install.** `pyproject.toml`: `asr-engine` and `vision-modules` out of `dependencies`; `computer = ["sounddevice", "soundfile", "opencv-python"]` with the bounds the lock has today; the computer's entry point with `[computer]`; `all` and the `dev` group gain it; the comments that say the computer needs no extra, and the note on asr-engine's `kyutai` extras ("the base's vision-modules"), reworded. `uv lock`, `uv sync --dev`.
9. **The rules, tested.** `tests/test_layout.py`: the table of which area may name which library, read from each module's imports; one subprocess test that imports the core modules, `wica_interaction.agents.realtime` and enters an empty `Embodiment`, with the six libraries made unimportable by a meta-path finder. `tests/test_project_map.py` already requires a row and a spec for each new module.
10. **What follows.**
    - `AGENTS.md`: the rows of `device.py`, the three kinds, `latency.py`, `hearing/timing.py`, the computer's modules.
    - Specs, wording only: `reachy-embodiment.md` and `naoqi-embodiment.md` (their sources are the core's `AudioSource`, their frames a `Frame`), `ci.md` (what loads `libportaudio2`), `embodiment.md` (the fakes), `realtime-agent.md` if it names the type, `_overview.md`, `session.md` and `capability.md` where they name an import.
    - `docs/`: `reference/install.md` (the base, `computer`, the recipes: its extras table is checked against `pyproject.toml` by `tests/test_docs.py`), `getting-started.md`, `guides/embodiments/computer.md`, `guides/library.md` and `guides/extending/` (a body's microphone returns the core's source; `StreamFeed` for a camera that is read), `reference/configuration.md` (the `microphone` block), `guides/troubleshooting.md`, `README.md`.
    - `examples/configs/README.md` and `examples/front_door/`: the install line of each template; any import of an engine's type for a device.
11. **Statuses.** The eight specs back to `Implemented`, this plan `Done`, in both indexes.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The new tests of steps 1, 2, 5, 7 and 9. For step 9's table, break it once (an `asr_engine` import in `microphone_device.py`) and see it fail.
- By hand, in a fresh environment: `uv sync --no-dev` then `python -c "import wica_interaction, wica_interaction.agents.realtime"` with no extra but `realtime`, and `uv pip list` showing neither `asr-engine`, `vision-modules`, `tts-engine`, `sounddevice` nor `opencv-python`.
- `wica-interaction check` on every template of `examples/configs/`: no problem with the `dev` group; with `computer` left out, one problem on the computer, naming the extra.
- Live, on macOS: `tests-e2e/test_computer.py`, `test_realtime.py`, `test_front_door.py`, and `test_switch.py` (the computer to the simulated Reachy Mini). They cover the new capture, the new player under the realtime agent's audio replies, the webcam feed and the speech steps of the latency view.
- By ear, once: a conversation on the computer template with echo cancellation off, then on; a cut reply with the realtime agent on the computer, echo cancellation off, which now plays through the computer's own player.
- Not covered here: a Linux machine with no PortAudio, and Windows beyond CI's fast tier.
