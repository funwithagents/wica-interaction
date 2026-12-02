---
code:
  - src/wica_interaction/computer/embodiment.py
  - src/wica_interaction/computer/config.py
  - src/wica_interaction/computer/app.py
  - prompts/computer.md
tests:
  - tests/computer/test_embodiment.py
  - tests/computer/test_config.py
---

# Computer embodiment

**Status:** Implemented

## Purpose

The agent embodied in **the machine the app runs on**: speech in from a local microphone, speech out through the local speakers via a `tts-engine` `TTSEngine`, optionally the mic cleaned by [audio processing](audio-processing.md) (WebRTC echo cancellation and noise suppression) and the person's hand signs read through a **webcam**. It has no actions beyond speaking. The voice is optional: a config with no `tts` section runs the same interaction with the agent's replies shown on the page and nothing spoken ("Without a voice", below). This is the former `vocal-interaction-wica` app, ported here as one implementation of the [Embodiment](embodiment.md) protocol; its persona is a plain voice assistant, [prompts/computer.md](../prompts/computer.md). It runs as `wica-interaction-computer --config <file>`.

## Configuration

The file carries the shared sections (`wica`, `asr`, optional `vision` — [configuration.md](configuration.md)) plus this embodiment's own, parsed by `computer/config.py`'s `load_config(path) -> ComputerConfig`:

```json
{
  "wica": { "agent": { "…": "…", "system_prompt_file": "prompts/computer.md" } },
  "asr": { "engine": { "…": "…" } },
  "tts": {
    "engine": {
      "module": { "type": "phonon", "voice": "Miles" },
      "player": { "device": null }
    }
  },
  "audio_processing": {
    "echo_cancellation": { "enabled": true, "stream_delay_ms": 50 },
    "noise_suppression": { "enabled": false, "level": 2 }
  },
  "vision": { "enabled": true, "threshold": 0.55, "fps": 10, "max_hands": 2, "hold_s": 0.3, "release_hold_s": 0.5, "device": null },
  "camera": { "device": 0 }
}
```

```python
@dataclass(frozen=True)
class CameraConfig:
    device: int | str = 0  # an OpenCV index or path


@dataclass
class ComputerConfig:
    app: AppConfig  # the shared sections
    tts_engine: TTSEngineConfig | None  # None: no `tts` section, no voice
    audio_processing: AudioProcessingConfig
    camera: CameraConfig

    @property
    def echo_cancellation_on(
        self,
    ) -> bool: ...  # asked for, and there is a voice to cancel

    @property
    def processing_on(
        self,
    ) -> bool: ...  # a feature that runs is on: build the coordinator
```

- **`tts` (optional)** — absent or `null`, the body has no voice: `tts_engine` is `None` and the replies are text on the page ("Without a voice"). Present, it is a tts-engine document, and a section without an `engine` block is a `ValueError`; its `engine` block goes verbatim to `TTSEngineConfig.from_dict`, so the provider (`module.type`: `elevenlabs`, `gradium`, `pocket`, …), its key reference and voice, and the `player.device` (the speaker) are the engine's own schema. The provider named must have its extra installed (`tts-<name>`, one per tts-engine provider: `tts-elevenlabs`, `tts-gradium`, `tts-pocket`, … — [project.md](project.md), "Extras").
- **`audio_processing` (optional)** — absent ⇒ every feature off; the schema and semantics are in [audio-processing.md](audio-processing.md).
- **`camera` (optional)** — the webcam `GestureInput` reads when `vision.enabled`; `device` is what `cv2.VideoCapture` takes (an index, default `0`, or a path/URL). Absent ⇒ device `0`. A non-object section, an unknown key, or a `device` that is neither an int nor a string raises `ValueError` from `load_config`, naming the file and the field.
- The microphone is the ASR config's own `asr.engine.audio_source.device` (opened by the engine, or by the audio processing when it is on), so it needs no section here.
- Any top-level key outside `wica`/`asr`/`vision`/`tts`/`audio_processing`/`camera` is rejected — a `reachy` section in a computer config is a `ValueError`, not silently ignored ([configuration.md](configuration.md), "Each embodiment loads its own file").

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
2. **The voice**, only with a `tts` section. `TTSEngine(config.tts_engine, sink=coordinator.sink)` when echo cancellation is on (the far-end tap), plain `TTSEngine(config.tts_engine)` otherwise; then, with a sink, `coordinator.bind_far_rate(engine.sample_rate)` — the two-step the coordinator needs (the player and the resampler are built once the module's rate is known). The engine is kept for `say`. **Any** exception from that build — tts-engine's `ConfigError` (a key unset, a misconfigured module), `ImportError` (the provider's extra not installed — the SDK import is lazy inside the module), or whatever else a provider's constructor raises (a local model that fails to load) — is caught into `missing` as `TTS: …` and kept as the reason `say` reports; the body stays up, mic and camera included ([embodiment.md](embodiment.md), "Degradation is per component").

The members:

- **`voice`** — with a `tts` section, the bound `say` below, **always**: with no engine it stays wired and answers with the TTS error, the same contract as the robot's ([embodiment.md](embodiment.md), "A voice that failed to build stays wired"). With no `tts` section, the text-only `say` ("Without a voice").
- **`mic`** — `coordinator.source` when a coordinator was built (the processed mic, whatever features are on), else `None`: the ASR engine opens its default `AudioCapture` on `asr.engine.audio_source.device`.
- **`mic_error`** — the coordinator's `capture_error` when one was built: why the processed mic went silent (its pump failed — [audio-processing.md](audio-processing.md), "Near-end path"), `None` while healthy. Without a coordinator, always `None`: the direct capture of the device, when it dies, raises inside the engine, which reports it its own way.
- **`camera(fps=…)`** — a `StreamFeed(WebcamSource(config.camera.device, fps=fps))`: the paced webcam source below, behind the gesture module's own `StreamProvider` adapter ([gesture-input.md](gesture-input.md), "`StreamFeed`"), so the hand stage samples a latest-value slot here as it does on the robot. `open()` starts the provider (which opens the webcam), `close()` stops it; `capture_error` is the source's.
- **`view()`** — the webcam on the page: the feed `camera()` built keeps its newest frame, and `view()` returns it through `display_frame`, mirrored ([embodiment.md](embodiment.md), "`view()` is display-ready"), with no status. Before `camera()` was called — vision off, so no webcam is ever opened — or before the feed's first frame, an empty `EmbodimentView()`. It reads the feed the gesture input samples: the page opens no device of its own.
- **`commands()`** — `()`; the computer has nothing to act with.
- **`prompt_addendum`** — `""` with a voice; with no `tts` section, the "Your replies are shown as text" section ("Without a voice").
- **`exit()`** — closes the coordinator's voice stream, kept open for the app's lifetime so the echo's delay stays put; stopping the ASR bridge has already stopped the injected source (capture + pump) ([audio-processing.md](audio-processing.md), "Teardown").

### `say`

```python
async def say(self, text: OutputStream) -> str:
    """Your voice: spoken aloud to the user through the machine's speakers."""
```

**It streams.** WICA calls it at the `<say>` tag's first words with an `OutputStream` of the tag's body, and `say` hands that stream to `engine.say_stream` (`tts-engine/specs/engine.md`), so synthesis and playback start while the model is still writing the rest. It hands the engine the tag's body cleaned into sayable text, from its first words (`speakable`, [embodiment.md](embodiment.md), "What reaches a TTS is sayable"): a tag that ends with nothing to say — empty, whitespace, or only punctuation, markup or emoji — returns `"TTS error: text must not be empty"` and never reaches the engine. A `TTSError` from synthesis returns `"TTS error: <message>"`; success returns `"OK"`. With no engine (the build failed in `enter()`), it waits for the tag to end and returns `"TTS error: <the build error>"` without touching anything. It returns only once the engine has played the whole utterance (the sink drained), so the output stays `running` in the World for the real duration of the speech. Cancelled (a new spoken reply, `cancel_command`), the engine stops and closes the text stream. `OutputStream.heard` is not set: after a cut the model's history keeps the whole text it wrote, not only what was heard. As a bound method its docstring is what the model sees as the voice's description ([embodiment.md](embodiment.md)).

### Without a voice

A config with no `tts` section is a body with no voice **by choice**: the person still talks to the agent (the mic, ASR and hand signs are unchanged) and reads its replies on the page, which already shows what the agent set out to say from the `say` Command's own text ([app.md](app.md), "What the user sees"). It is not a degraded start: nothing is added to `missing`, no banner line shows, and nothing of tts-engine is built.

- **The output Command is still `say`.** The persona teaches the `<say>` tag, and with no output Command all the model's text would turn private ([embodiment.md](embodiment.md), "A voice that failed to build stays wired"). So `voice` is `TextVoice.say`, a separate `say` that plays nothing:

  ```python
  class TextVoice:
      async def say(self, text: OutputStream) -> str:
          """Your replies to the user: shown as text on their screen. Nothing is spoken aloud."""
  ```

  It waits for the tag to end and returns `"OK"`; a tag that is empty or only whitespace returns `"Error: text must not be empty"`. The text is not cleaned by `speakable`: nothing reaches a TTS, and the page shows what the model wrote. Its own class, because the Command's name is the tag and its docstring is what the model is taught about it, which must not say "spoken aloud".
- **The persona is told.** `prompt_addendum` is a "Your replies are shown as text" section: the person still talks out loud, the replies are read, so they are written to be read (short and plain, numbers and times the written way). [prompts/computer.md](../prompts/computer.md) stays one file, describing the spoken conversation.
- **Echo cancellation is off**, whatever the file asks: nothing is played, so there is no echo. It is logged, not reported in `missing`, so removing `tts` from the template is enough. Noise suppression still runs ([audio-processing.md](audio-processing.md), "Without a voice").
- **`effects()` declares nothing**: the reply is on the page when `say` starts, which is what the latency view takes for a Command with no declaration.

The `tts_engine` test seam counts as a voice: with an engine injected, the body speaks through it whatever the config says.

### `effects()`

The voice's first sound, for the latency view ([latency-view.md](latency-view.md), "`EffectStart`"): through the engine's own player, `tts-engine`'s `playback_started` event on its `tts_engine.utterance` span plus the `tts_engine.output_latency_seconds` the device reports; with echo cancellation, the voice plays through the coordinator's always-open `ContinuousPlayer`, which the engine does not stamp, so the effect is the utterance's `first_audio` plus that stream's reported latency (`coordinator.output_latency`, [audio-processing.md](audio-processing.md)).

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

`wica_interaction.computer.app:main` — `wica-interaction-computer` in `[project.scripts]`:

```python
def _load(path: str) -> tuple[AppConfig, Embodiment]:
    config = load_config(path)
    return config.app, ComputerEmbodiment(config)


def main() -> None:
    run_app(description="Talk to a WICA voice assistant.", load=_load)
```

`run_app` in `system.py` does the rest ([app.md](app.md), "Wiring and lifecycle"): `--config` (required), load or degrade, build, UI, wire, serve, tear down. The module imports `tts_engine` and this package only — never `reachy_mini_bridge` — so a `wica-interaction[computer]` install has no robot SDK to import ([project.md](project.md)).

## Persona

[prompts/computer.md](../prompts/computer.md): a friendly voice assistant in a spoken conversation; it speaks only through `say`, may choose not to react, knows it can do only what its commands do and its own state only from their results and the World (the shared self-knowledge rules: asked to open an app or set a timer, it says it cannot), and can switch to dictation when asked — including the sentence that an empty dictated passage means nothing came through. It says nothing about hands: the "Hand signs" section is appended at startup by the app when vision is on ([gesture-input.md](gesture-input.md), "What the agent does with it"), so the same file serves with and without a webcam. It does **not** say how a dictated passage ends: that depends on the config's `dictation_default_segmentation_mode`, so `start_dictation`'s reply says it — for the model to know, not to announce ([asr-bridge.md](asr-bridge.md), "Dictation").

## Testing

`tests/computer/` — deterministic, no audio device, no camera, no provider ([testing.md](testing.md)):

- **Config:** `load_config` on a computer file yields the shared `AppConfig` plus `tts_engine`, `audio_processing`, `camera`; `tts` missing or `null` loads with `tts_engine` `None`, and echo cancellation asked for in such a file is not on while noise suppression still is; `tts` without an `engine` block, a `camera` that is not an object or has an unknown key, a `reachy` section, each raise `ValueError` naming the file; `camera` absent ⇒ device `0`; the `audio_processing` cases are in [audio-processing.md](audio-processing.md).
- **Voice:** with an injected fake `TTSEngine`, WICA reads the voice as a streaming output Command; a tag's pieces reach `say_stream` and `say` returns `"OK"`; the first words reach the engine before the tag closes and `say` returns only after it; an empty, `""`, whitespace-only or punctuation-only tag returns the empty-text error without calling the engine; what reaches the engine is the cleaned text; a `TTSError` maps to `"TTS error: …"`.
- **Enter:** with a fake engine, `voice` is set, `mic` is `None` with processing off; a `coordinator_factory` returning a fake coordinator makes `mic` its `source`, and with echo cancellation on the engine is built with its `sink` and `bind_far_rate` is called with the engine's rate; a factory raising `ImportError`, or an exception nobody foresaw, degrades to `Audio processing: …` in `missing` with a still-working voice; `mic_error` is the coordinator's `capture_error`, and `None` without one; a `TTSEngine` build raising `ConfigError`, `ImportError` or any other exception degrades to `TTS: …` with `voice` still the `say`, which returns the TTS error naming the cause; `commands()` is empty and `prompt_addendum` is `""`.
- **Webcam:** `WebcamSource` over an injected fake `OpenCVSource`-like object: `read()` paces to `fps`, the first read returning at once and a later one returning what the device holds when its interval ends (not a frame held back from its start); an `open()` that raises sets `capture_error` and a later success clears it; `close()` makes `read()` return `None` promptly; an open that completes after `close()` is released; a device whose stream ends after each frame (as an image file's does) is reopened in the same poll, delivering every poll with no `capture_error`, while a device that has delivered nothing yet is not reopened; a stream that ends and whose reopen fails sets `capture_error` (`camera open failed`), and the source heals once the device opens again. `camera(fps=…)` returns a `StreamFeed` whose `capture_error` is that webcam's (an unopenable device shows through it) and whose `open()` / `close()` open and close the device.

- **Without a voice:** a config with no `tts` section builds no engine and adds no `missing` line; `voice` is a streaming output Command named `say` whose description does not say it is spoken, returning `"OK"`, and the empty-text error for an empty or whitespace tag; `prompt_addendum` is the text section; `effects()` is empty; echo cancellation alone builds no coordinator (`mic` is `None`), and with noise suppression the mic is the coordinator's source with no far rate bound.
- **View:** with no camera built, `view()` has no frame; once `camera()` built a feed over the fake device and it opened, `view()`'s frame is the device's frame, RGB and mirrored.

A whole-loop live test (real mic + speakers + provider, asserting the agent replies and does not self-trigger) stays deferred to `tests-e2e/`.

## Open questions

1. **Mirroring for the webcam.** A person facing their own laptop may find the hand demo's mirrored view more natural on a future camera panel; classification does not need it. Deferred with the camera panel ([gesture-input.md](gesture-input.md), open question 3).
2. **Processing status in the UI.** "echo cancellation / noise suppression: on / degraded" on the ASR line — the coordinator handle is on the embodiment, so it is easy; nice-to-have ([audio-processing.md](audio-processing.md), open question 2).
