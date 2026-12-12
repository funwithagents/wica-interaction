---
code:
  - src/wica_interaction/computer/embodiment.py
  - src/wica_interaction/computer/config.py
  - prompts/computer.md
tests:
  - tests/computer/test_embodiment.py
  - tests/computer/test_config.py
---

# Computer embodiment

**Status:** Implemented

## Purpose

The agent embodied in **the machine the app runs on**: speech in from a local microphone, speech out through the local speakers via a `tts-engine` `TTSEngine`, optionally the mic cleaned by [audio processing](audio-processing.md) (WebRTC echo cancellation and noise suppression) and the person's hand signs read through a **webcam**. It provides one capability, `speech` ([capability.md](capability.md)), and has no actions beyond speaking. The voice is optional: a file that does not activate `speech` runs the same interaction with the agent's replies shown on the page and nothing spoken ("Without a voice", below). This is the former `vocal-interaction-wica` app, ported here as one implementation of the [Embodiment](embodiment.md) protocol; its persona is a plain voice assistant, [prompts/computer.md](../prompts/computer.md). It is the body of a definition whose `type` is `computer`, and of a file with `wica` alone ([configuration.md](configuration.md), "The shape"): `wica-interaction --config <file>`.

## Configuration

The `config` of the body's definition, under `embodiments`, parsed by `computer/config.py`'s `from_definition(name, config, *, capabilities, path) -> ComputerConfig`, which the one loader calls for a definition whose `type` is `computer`, with `capabilities` the activated ones of its catalogue (`speech`, or none):

```json
"laptop": {
  "type": "computer",
  "config": {
    "mic": {
      "type": "input-device",
      "device": null
    },
    "tts": {
      "module": {
        "type": "phonon",
        "voice": "Miles"
      },
      "player": {
        "device": null
      }
    },
    "audio_processing": {
      "echo_cancellation": {
        "enabled": true,
        "stream_delay_ms": 50
      },
      "noise_suppression": {
        "enabled": false,
        "level": 2
      }
    },
    "camera": {
      "device": 0
    }
  }
}
```

```python
@dataclass(frozen=True)
class CameraConfig:
    device: int | str = 0  # an OpenCV index or path


@dataclass
class ComputerConfig:
    name: str  # the definition's name
    capabilities: tuple[
        str, ...
    ]  # the activated ones of its catalogue: `speech`, or none
    mic: Mapping[str, Any]  # asr-engine's `audio_source` document
    tts_engine: TTSEngineConfig | None  # None: `speech` not activated, no voice
    audio_processing: AudioProcessingConfig
    camera: CameraConfig

    @property
    def audio_source(
        self,
    ) -> Mapping[str, Any]: ...  # what `hearing` gives its recognizer

    @property
    def echo_cancellation_on(
        self,
    ) -> bool: ...  # asked for, and there is a voice to cancel

    @property
    def processing_on(
        self,
    ) -> bool: ...  # a feature that runs is on: build the coordinator
```

- **`mic` (optional)**: where the microphone is, as asr-engine's `audio_source` document, verbatim (`{"type": "input-device", "device": …}`, or a file for a test). Absent: the default input device. It is here, not in the recognizer's settings, because it changes with the body. It is the body's `audio_source`, which `hearing` gives its recognizer; when the audio processing supplies the cleaned mic, the recognizer is told `custom` at build ([asr-bridge.md](asr-bridge.md), "The mic is the embodiment's").
- **`audio_processing` (optional)**: absent ⇒ every feature off; the schema and semantics are in [audio-processing.md](audio-processing.md). It needs `hearing` activated ([configuration.md](configuration.md), "Rules").
- **`camera` (optional)**: the webcam the `hand_signs` capability reads; `device` is what `cv2.VideoCapture` takes (an index, default `0`, or a path or URL). A non-object block, an unknown key, or a `device` that is neither an int nor a string raises `ValueError`, naming the file and the field.
- **`tts` (optional; required when `speech` is activated)**: the voice, a tts-engine `engine` block, verbatim, handed to `TTSEngineConfig.from_dict`: the provider (`module.type`: `elevenlabs`, `gradium`, `pocket`, …), its key reference and voice, and `player.device` (the speaker) are the engine's own schema. The provider named must have its extra installed (`tts-<name>`, [project.md](project.md), "Extras"). `speech` activated with no `tts` is refused, naming the field. A `tts` present while `speech` is not activated is checked and left unused: `tts_engine` is `None` and the body has no voice ("Without a voice").
- **The catalogue is `speech` alone**, which takes no settings: its voice is `tts`.
- Any other key of the config is refused.

## `ComputerEmbodiment`

```python
class ComputerEmbodiment:
    display_name = "computer"

    def __init__(
        self,
        config: ComputerConfig,
        *,
        tts_engine: TTSEngine | None = None,  # test seam
        coordinator_factory: Callable[[ComputerConfig], AudioProcessingCoordinator] = …,
    ) -> None: ...
```

Construction does no I/O and opens no device; everything happens in `enter()`, on the app loop:

1. **Audio processing.** When `config.processing_on` — noise suppression enabled, or echo cancellation enabled in a config that has a voice ([audio-processing.md](audio-processing.md), "Without a voice") — build the `AudioProcessingCoordinator` through `coordinator_factory` (the module's `build_coordinator`, [audio-processing.md](audio-processing.md), "Building the coordinator"). **Whatever** the factory raises is caught into `missing` as `Audio processing: …` — `ImportError` (the WebRTC binding or the resampler absent), `RuntimeError` (the ASR audio source is not an input device at the processor's 16 kHz mono linear16), or anything else a native audio dependency raises, per the protocol's rule ([embodiment.md](embodiment.md), "Degradation is per component") — and the embodiment carries on with no coordinator — the mic goes straight to ASR, the speakers straight to the player.
2. **The voice**, only with `speech` activated. `TTSEngine(config.tts_engine, sink=coordinator.sink)` when echo cancellation is on (the far-end tap), plain `TTSEngine(config.tts_engine)` otherwise; then, with a sink, `coordinator.bind_far_rate(engine.sample_rate)` — the two-step the coordinator needs (the player and the resampler are built once the module's rate is known). The engine is kept for `say`. **Any** exception from that build — tts-engine's `ConfigError` (a key unset, a misconfigured module), `ImportError` (the provider's extra not installed — the SDK import is lazy inside the module), or whatever else a provider's constructor raises (a local model that fails to load) — is caught into `missing` as `TTS: …` and kept as the reason `say` reports; the body stays up, mic and camera included ([embodiment.md](embodiment.md), "Degradation is per component").

The members:

- **`capabilities()`**: with `speech` activated, one capability, `speech`, a `SpeechCapability` ([capability.md](capability.md)), its `output` the bound `say` below, **always**: with no engine it stays wired and answers with the TTS error, the same contract as the robot's ([embodiment.md](embodiment.md), "A voice that failed to build stays wired"); its `effects` the voice's first sound ("Effects", below); its instructions "How you speak" (`speaking_prompt_section`, in `capabilities/speech.py`, [embodiment.md](embodiment.md), "Member by member"), saying the voice plays through the computer's speakers. Without `speech`, `()`: the page provides the output ("Without a voice").
- **`mic`**: `coordinator.source` when a coordinator was built (the processed mic, whatever features are on), else `None`: the ASR engine opens its own capture from the `mic` document.
- **`mic_error`**: the coordinator's `capture_error` when one was built: why the processed mic went silent (its pump failed — [audio-processing.md](audio-processing.md), "Near-end path"), `None` while healthy. Without a coordinator, always `None`: the direct capture of the device, when it dies, raises inside the engine, which reports it its own way.
- **`camera(fps=…)`**: a `StreamFeed(WebcamSource(config.camera.device, fps=fps))`: the paced webcam source below, behind the gesture module's own `StreamProvider` adapter ([gesture-input.md](gesture-input.md), "`StreamFeed`"), so the hand stage samples a latest-value slot here as it does on the robot. `open()` starts the provider (which opens the webcam), `close()` stops it; `capture_error` is the source's.
- **`view()`**: the webcam on the page: the feed `camera()` built keeps its newest frame, and `view()` returns it through `display_frame`, mirrored ([embodiment.md](embodiment.md), "`view()` is display-ready"), with no status. Before `camera()` was called (`hand_signs` not activated, so no webcam is ever opened) or before the feed's first frame, an empty `EmbodimentView()`. It reads the feed the gesture input samples: the page opens no device of its own.
- **`exit()`**: closes the coordinator's voice stream, kept open for the app's lifetime so the echo's delay stays put; stopping the ASR bridge has already stopped the injected source (capture + pump) ([audio-processing.md](audio-processing.md), "Teardown").

### `say`

```python
async def say(self, text: OutputStream) -> str:
    """Your voice: spoken aloud to the user through the machine's speakers."""
```

**It streams.** WICA calls it at the `<say>` tag's first words with an `OutputStream` of the tag's body, and `say` hands that stream to `engine.say_stream` (`tts-engine/specs/engine.md`), so synthesis and playback start while the model is still writing the rest. It hands the engine the tag's body cleaned into sayable text, from its first words (`speakable`, [embodiment.md](embodiment.md), "What reaches a TTS is sayable"): a tag that ends with nothing to say — empty, whitespace, or only punctuation, markup or emoji — returns `"TTS error: text must not be empty"` and never reaches the engine. A `TTSError` from synthesis returns `"TTS error: <message>"`; success returns `"OK"`. With no engine (the build failed in `enter()`), it waits for the tag to end and returns `"TTS error: <the build error>"` without touching anything. It returns only once the engine has played the whole utterance (the sink drained), so the output stays `running` in the World for the real duration of the speech. Cancelled (a new spoken reply, `cancel_command`), the engine stops and closes the text stream. `OutputStream.heard` is not set: after a cut the model's history keeps the whole text it wrote, not only what was heard. As a bound method its docstring is what the model sees as the voice's description ([embodiment.md](embodiment.md)).

### Without a voice

A file that does not activate `speech` is a body with no voice **by choice**: the person still talks to the agent (the mic, ASR and hand signs are unchanged) and reads its replies on the page. It is not a degraded start: nothing is added to `missing`, no banner line shows, and nothing of tts-engine is built.

- **The output is the page's.** With no capability carrying an output, the page provides a text-only `say` and the "Your replies are shown as text" section ([capability.md](capability.md), "`page`"). Nothing of it is this body's.
- **Echo cancellation is off**, whatever the file asks: nothing is played, so there is no echo. It is logged, not reported in `missing`, so leaving `speech` out of `activated` is enough. Noise suppression still runs ([audio-processing.md](audio-processing.md), "Without a voice").

The `tts_engine` test seam counts as a voice: with an engine injected, the body provides `speech` whatever the config says.

### Effects

The `speech` capability's `effects`, for `say`: the voice's first sound, for the latency view ([latency-view.md](latency-view.md), "`EffectStart`"): through the engine's own player, `tts-engine`'s `playback_started` event on its `tts_engine.utterance` span plus the `tts_engine.output_latency_seconds` the device reports; with echo cancellation, the voice plays through the coordinator's always-open `ContinuousPlayer`, which the engine does not stamp, so the effect is the utterance's `first_audio` plus that stream's reported latency (`coordinator.output_latency`, [audio-processing.md](audio-processing.md)).

### `WebcamSource`

The `CameraSource` ([gesture-input.md](gesture-input.md), "`StreamFeed`") over `vision-modules`' own `OpenCVSource` (`cv2.VideoCapture` behind the `FrameSource` protocol; OpenCV is the library's `opencv` extra, pulled by the app's `vision` extra — [project.md](project.md) — and imported only when the device is opened):

```python
class WebcamSource:
    def __init__(self, device: int | str, *, fps: float) -> None: ...
    def open(
        self,
    ) -> None: ...  # never raises: a device that cannot be opened is a capture_error
    def read(self) -> np.ndarray | None: ...  # paced at fps; None only once closed
    def close(self) -> None: ...
    def fps(
        self,
    ) -> float: ...  # the poll rate (a webcam's own rate is unknown or irrelevant)
    @property
    def capture_error(self) -> str | None: ...
```

- **It paces itself** to `fps`: the `StreamProvider` calls `read()` back-to-back, and a webcam delivering 30 fps into a 10 fps hand stage would be wasted captures. It **waits before it reads**: `read()` waits until the next poll is due, then reads the device and returns the frame at once, so the frame is fresh (the first read after `open()` is not delayed). Reading first and waiting after, as it did until 2026-11-18, aged every frame by a whole interval before the hand stage could see it. (The robot's camera is a feed at the daemon's own rate and paces nothing — [reachy-embodiment.md](reachy-embodiment.md).)
- **A device that cannot be opened is visible, not fatal.** `OpenCVSource.open()` raises when the device is missing; `WebcamSource` catches it into `capture_error` (`"camera open failed: …"`) and `read()` keeps retrying the open at the poll rate, so an unplugged webcam shows on the Vision line and heals when plugged in. A failed `read()` (the device went away) is recorded the same way and retried; only `close()` makes `read()` return `None`. The provider never `ended`s on its own.
- **A stream that ended is reopened in the same poll.** OpenCV signals the end of a stream by returning no frame, not by raising: an image file after its one frame, a video file played through, a webcam unplugged mid-stream. So a device that has delivered a frame since it was opened and then yields none is released and reopened at once, and read again: a file loops with no gap and no error (the end-to-end tier uses an image file as the webcam — [e2e.md](e2e.md)), and a webcam that went away shows its open failure on the Vision line. A device that has delivered nothing yet is a webcam still warming up, and is polled again as is.
- **An open never outlives the source.** The retry-open runs on the capture thread while `close()` runs on the main one; the opened flag flips under the source's lock, and an open that completes after `close()` is closed again rather than kept.
- No mirroring: the classifier sees the frame as captured. (The hand demo mirrors only for display.)

## Entry point

The app's one command, `wica-interaction` ([app.md](app.md), "Wiring and lifecycle"): its `embodiment_for` constructs a `ComputerEmbodiment` from a `ComputerConfig`. This package imports `tts_engine` and never `reachy_mini_bridge`, and is itself imported only for a computer file, so a `wica-interaction[computer]` install has no robot SDK to import ([project.md](project.md)).

## Persona

[prompts/computer.md](../prompts/computer.md): a friendly voice assistant in a spoken conversation; it knows it can do only what its commands do and its own state only from their results and the World (the shared self-knowledge rules: asked to open an app or set a timer, it says it cannot). It says nothing about its voice, dictation or hands: "How you speak" is the `speech` capability's, "Dictation" the `hearing` capability's and "Hand signs" the `hand_signs` capability's, each appended at startup when activated ([capability.md](capability.md), "The app's capabilities"), so the same file serves with and without them.

## Testing

`tests/computer/` — deterministic, no audio device, no camera, no provider ([testing.md](testing.md)):

- **Config:** `from_definition` and `WicaInteractionConfig.from_json_file` on a file with a `computer` definition yield its `ComputerConfig`: `mic`, `tts_engine`, `audio_processing`, `camera`, the activated `capabilities`; `speech` not activated loads with `tts_engine` `None` (a `tts` present is still checked), and echo cancellation asked for in such a file is not on while noise suppression still is; `speech` activated with no `tts` is refused; `mic` absent is the default input device, and `audio_source` is the `mic` document; a `tts` or `camera` that is not an object, a `camera` with an unknown key, an unknown key in the config: each raises `ValueError` naming the file; `camera` absent ⇒ device `0`; the `audio_processing` cases are in [audio-processing.md](audio-processing.md).
- **Voice:** with an injected fake `TTSEngine`, WICA reads the voice as a streaming output Command; a tag's pieces reach `say_stream` and `say` returns `"OK"`; the first words reach the engine before the tag closes and `say` returns only after it; an empty, `""`, whitespace-only or punctuation-only tag returns the empty-text error without calling the engine; what reaches the engine is the cleaned text; a `TTSError` maps to `"TTS error: …"`.
- **Enter:** with a fake engine, `voice` is set, `mic` is `None` with processing off; a `coordinator_factory` returning a fake coordinator makes `mic` its `source`, and with echo cancellation on the engine is built with its `sink` and `bind_far_rate` is called with the engine's rate; a factory raising `ImportError`, or an exception nobody foresaw, degrades to `Audio processing: …` in `missing` with a still-working voice; `mic_error` is the coordinator's `capture_error`, and `None` without one; a `TTSEngine` build raising `ConfigError`, `ImportError` or any other exception degrades to `TTS: …` with `speech` still returned, its `say` returning the TTS error naming the cause; `speech` has no Commands, and its instructions are "How you speak", naming the computer's speakers.
- **Webcam:** `WebcamSource` over an injected fake `OpenCVSource`-like object: `read()` paces to `fps`, the first read returning at once and a later one returning what the device holds when its interval ends (not a frame held back from its start); an `open()` that raises sets `capture_error` and a later success clears it; `close()` makes `read()` return `None` promptly; an open that completes after `close()` is released; a device whose stream ends after each frame (as an image file's does) is reopened in the same poll, delivering every poll with no `capture_error`, while a device that has delivered nothing yet is not reopened; a stream that ends and whose reopen fails sets `capture_error` (`camera open failed`), and the source heals once the device opens again. `camera(fps=…)` returns a `StreamFeed` whose `capture_error` is that webcam's (an unopenable device shows through it) and whose `open()` / `close()` open and close the device.

- **Without a voice:** a definition without `speech` builds no engine, adds no `missing` line and returns no capability; echo cancellation alone builds no coordinator (`mic` is `None`), and with noise suppression the mic is the coordinator's source with no far rate bound. The page's text-only `say` is tested with the page ([capability.md](capability.md), "Testing").
- **View:** with no camera built, `view()` has no frame; once `camera()` built a feed over the fake device and it opened, `view()`'s frame is the device's frame, RGB and mirrored.

A whole-loop live test (real mic + speakers + provider, asserting the agent replies and does not self-trigger) stays deferred to `tests-e2e/`.

## Open questions

1. **Mirroring for the webcam.** A person facing their own laptop may find the hand demo's mirrored view more natural on a future camera panel; classification does not need it. Deferred with the camera panel ([gesture-input.md](gesture-input.md), open question 3).
2. **Processing status in the UI.** "echo cancellation / noise suppression: on / degraded" on the ASR line — the coordinator handle is on the embodiment, so it is easy; nice-to-have ([audio-processing.md](audio-processing.md), open question 2).
