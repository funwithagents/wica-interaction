---
code:
  - src/wica_interaction/embodiments/computer/embodiment.py
  - src/wica_interaction/embodiments/computer/config.py
  - src/wica_interaction/embodiments/computer/microphone.py
  - src/wica_interaction/embodiments/computer/speaker.py
  - src/wica_interaction/embodiments/computer/camera.py
  - src/wica_interaction/microphone_device.py
  - src/wica_interaction/camera_device.py
  - src/wica_interaction/speaker_device.py
  - prompts/computer.md
  - src/wica_interaction/embodiments/computer/presets/laptop.json
tests:
  - tests/embodiments/computer/test_embodiment.py
  - tests/embodiments/computer/test_config.py
  - tests/embodiments/computer/test_microphone.py
  - tests/embodiments/computer/test_speaker.py
  - tests/embodiments/computer/test_camera.py
---

# Computer embodiment

**Status:** Updated

## Purpose

The agent embodied in **the machine the app runs on**. The computer is a body of **devices only** ([device.md](device.md)): a local microphone, optionally cleaned by [audio processing](audio-processing.md) (WebRTC echo cancellation and noise suppression), the local speakers, and a **webcam**. It provides no capability of its own and has no actions: what the agent hears, sees and says through it are the app's capabilities, `hearing`, `hand_signs` and `speech`, each over one of its devices. This is the former `vocal-interaction-wica` app, ported here as one [Embodiment](embodiment.md); its persona is a plain voice assistant, [prompts/computer.md](../prompts/computer.md). It is the body of a definition whose `type` is `computer`, and of a file with `wica` alone ([configuration.md](configuration.md), "The shape"): `wica-interaction --config <file>`.

## Configuration

The `config` of the body's definition, under `embodiments`, parsed by `ComputerEmbodiment.parse(name, config, *, capabilities, path) -> ComputerConfig`, which the one loader calls for a definition whose `type` is `computer`:

```json
"laptop": {
  "type": "computer",
  "config": {
    "microphone": {
      "type": "input-device",
      "device": null
    },
    "speaker": {
      "device": null
    },
    "camera": {
      "device": 0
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
    }
  }
}
```

```python
@dataclass(frozen=True)
class SpeakerConfig:
    device: int | str | None = None  # the output device; None: the default


@dataclass(frozen=True)
class CameraConfig:
    device: int | str = 0  # an OpenCV index or path


@dataclass
class ComputerConfig:
    name: str  # the definition's name
    devices: tuple[str, ...]  # the activated ones, in the order the file lists them
    capabilities: tuple[str, ...]  # always empty: its catalogue is
    microphone: MicrophoneConfig
    speaker: SpeakerConfig
    audio_processing: AudioProcessingConfig
    camera: CameraConfig

    @property
    def slots(
        self,
    ) -> Mapping[str, type[Device]]: ...  # the slots it fills, and their kinds
```

- **A block describes a device; the file activates it.** The computer has three, `microphone`, `speaker` and `camera` (`ComputerEmbodiment.fills`). Which are on is not said here but under `activated.embodiment.devices`, like the body's capabilities ([configuration.md](configuration.md), "`activated`"): `parse` is given the activated ones, and `slots` is them. None listed is none filled. A block is checked whether or not its device is activated, and an absent block is the device at its defaults.
- **`microphone` (optional)**: where the microphone is, an input device or a sound file ("The `microphone` block" below). Absent: the default input device. It is here, not in the recognizer's settings, because it changes with the body.
- **`speaker` (optional)**: `device`, the output device a voice plays on (what `sounddevice` takes; `null`, the default one).
- **`camera` (optional)**: the webcam; `device` is what `cv2.VideoCapture` takes (an index, default `0`, or a path or URL).
- **`audio_processing` (optional)**: absent ⇒ every feature off; the schema and semantics are in [audio-processing.md](audio-processing.md). It is this body's, since it couples its microphone and its speaker.
- A section that is not an object, an unknown key in one (`enabled` among them: a device is turned on in `activated`), a `device` of the wrong type: each raises `ValueError`, naming the file and the field.
- **`mic` and `tts` are refused**, each with a message naming the new place: `microphone`; a `speech` definition under `capabilities` ([device.md](device.md), "`speech`"). Any other key of the config is refused as unknown.
- **The catalogue is empty**, so a name under `activated.embodiment.capabilities` is refused.

### The `microphone` block

```json
"microphone": {
  "type": "input-device",
  "device": null,
  "audio_format": {
    "sample_rate": null,
    "channels": null,
    "encoding": null
  }
}
```

- **`type`** is `input-device` (the default) or `file`. Any other value is refused.
- **`input-device`**: `device` is the input device, by index or name; `null` is the system's default. `capture(preferred)` opens it at each `start()`, at each field of `audio_format` the block sets, else `preferred`'s: with nothing set, the listener gets its own format and converts nothing. The capture is always 16-bit; `mulaw` is encoded from it. Chunks are about 100 ms.
- **`file`**: `audio_file` is a sound file played as the microphone, at its own rate and channels, at the pace of real time, followed by `trailing_silence_s` of silence (so that a recognizer hears the end of the last sentence), then nothing more. A relative path is read from the working directory, as it was. `audio_format` is refused with a file.
- **The fields are those of asr-engine's `audio_source` document**, which the block was until 2026-12-25. asr-engine's `custom` type is refused: this body has to open something.

### Presets

One preset ([configuration.md](configuration.md), "Presets"), `computer:laptop`, in `embodiments/computer/presets/laptop.json`: the computer as the templates run it, every field of its four blocks written out.

```json
{
  "microphone": {
    "type": "input-device",
    "device": null
  },
  "speaker": {
    "device": null
  },
  "camera": {
    "device": 0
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
  }
}
```

- **The echo canceller is on**, unlike the body's default. With the laptop's speakers the microphone hears the agent's voice, and without the canceller the agent answers itself. It needs the `audio-processing` extra; without it, the microphone is raw and the banner says so ([audio-processing.md](audio-processing.md)).
- **With headphones, it goes off over the preset**: `"audio_processing": {"echo_cancellation": {"enabled": false}}` next to the `extends`. A canceller with no echo to learn from treats what the microphone hears while the voice plays as echo, so talking over the agent would not reach the recognizer. That is the one field a headphones setup changes, so it is written in the file, not in a second preset.
- **One preset, named by where it runs**: the computer the app runs on. A machine's devices (a microphone by name, another webcam) are a file of the person's own that extends it.
- **The body's own defaults do not change**: a `computer` block written without `extends` keeps the canceller off, as today.

## `ComputerEmbodiment`

```python
class ComputerEmbodiment(Embodiment):
    type_name = "computer"

    def __init__(
        self,
        config: ComputerConfig,
        *,
        coordinator_factory: Callable[[ComputerConfig], AudioProcessingCoordinator] = …,
    ) -> None: ...
```

Construction does no I/O and opens no device. It fills a slot with each of the three devices below that the file activates, and names itself `"computer"`. An app in code may then add or remove one ([device.md](device.md), "The embodiment").

**`connect()`**, on the app loop: when a processing feature is enabled, it builds the `AudioProcessingCoordinator` through `coordinator_factory` (the module's `build_coordinator`, [audio-processing.md](audio-processing.md), "Building the coordinator"). **Whatever** the factory raises is caught into `missing` as `Audio processing: …` — `ImportError` (the WebRTC binding or the resampler absent), `RuntimeError` (the microphone is not an input device at the processor's 16 kHz mono linear16), or anything else a native audio dependency raises ([embodiment.md](embodiment.md), "Degradation is per component") — and the body carries on with no coordinator: the microphone goes straight to the recognizer, a voice straight to its own player. It never raises: the computer is always there.

**`disconnect()`** closes the coordinator's voice stream, kept open for the app's lifetime so the echo's delay stays put; stopping the ASR bridge has already stopped the capture and its pump ([audio-processing.md](audio-processing.md), "Teardown").

`capabilities()` is the base class's, empty. `view()` is the base class's: the camera device's newest frame through `display_frame`, mirrored ([embodiment.md](embodiment.md), "`view()` is display-ready"), with no status; an empty view with the camera off, or before its feed's first frame. The page opens no device of its own.

### The devices

Three classes over the operating system's audio devices and OpenCV, one module each (`microphone.py`, `speaker.py`, `camera.py`), behind the `computer` extra (`sounddevice`, `soundfile`, `opencv-python`), whose libraries are imported when a device is used. They import no recognizer, voice or vision library. The blocks they are built from are parsed in `config.py`, which imports nothing of the extra, so a file is checked on an install without it.

- **`ComputerMicrophoneDevice`**, in the `microphone` slot. `capture(preferred)` is the coordinator's `source` when one was built (the processed microphone, whatever features are on, in its own 16 kHz format). Otherwise it is the configured device, opened at each start, or the sound file ("The `microphone` block" above). `error` is the coordinator's `capture_error` when one was built: why the processed microphone went silent (its pump failed — [audio-processing.md](audio-processing.md), "Near-end path"). `None` otherwise: a plain capture that fails raises in what reads it, which reports it its own way.
- **`ComputerSpeakerDevice`**, in the `speaker` slot. `played` is "through the computer's speakers" and `output_device` the configured one.
  - **With echo cancellation on and a coordinator built**, `sink` is the coordinator's (the far-end tap) and `bind_rate` its `bind_far_rate`, so a voice and a stream both play through it. `output_latency` is that coordinator stream's reported latency (`coordinator.output_latency`, [audio-processing.md](audio-processing.md)), `None` without the sink: what the voice adds to its first audio there, since the engine does not stamp a stream it did not open.
  - **Otherwise** `sink` is `None` and a voice plays through its own player on the output device. `stream_sink(rate)` is a `ContinuousPlayer` on it, one output stream that plays what is queued and silence otherwise, in blocks of 20 ms ([audio-processing.md](audio-processing.md), "Blocks of 20 ms"). It is opened at the first stream at that rate and kept until the device closes; a stream at another rate opens another. It has a `discard()`, so a cut is heard at the next block.
- **`ComputerCameraDevice`**, in the `camera` slot. `feed(fps=…)` is a reader of the device's one `SharedFeed` ([device.md](device.md), "One camera, several readers") over the paced `WebcamSource` below, so the hand stage samples a latest-value slot here as it does on the robot. The first reader to open opens the webcam and the last to close releases it: it is opened when `hand_signs` starts, never by the body, and once however many read it. `latest()` is the newest image of that feed, `error` the source's `capture_error`.

The devices read the coordinator at use, not at construction: it exists only once the body is connected.

### `WebcamSource`

The source `StreamFeed` reads, in `camera.py`, over OpenCV's `cv2.VideoCapture` directly, imported only when the device is opened. Until 2026-12-25 it went through vision-modules' `OpenCVSource`:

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
    def set_fps(self, fps: float) -> None: ...  # from the next read, from any thread
    @property
    def capture_error(self) -> str | None: ...
```

- **It paces itself** to `fps`, which `set_fps` changes while it runs (the fastest rate its readers ask for): the feed's thread calls `read()` back-to-back, and a webcam delivering 30 fps into a 10 fps hand stage would be wasted captures. It **waits before it reads**: `read()` waits until the next poll is due, then reads the device and returns the frame at once, so the frame is fresh (the first read after `open()` is not delayed). Reading first and waiting after, as it did until 2026-11-18, aged every frame by a whole interval before the hand stage could see it. (The robot's camera is a feed at the daemon's own rate and paces nothing — [reachy-embodiment.md](reachy-embodiment.md).)
- **A device that cannot be opened is visible, not fatal.** Opening a device that is missing raises; `WebcamSource` catches it into `capture_error` (`"camera open failed: …"`) and `read()` keeps retrying the open at the poll rate, so an unplugged webcam shows on the Vision line and heals when plugged in. A failed `read()` (the device went away) is recorded the same way and retried; only `close()` makes `read()` return `None`. The provider never `ended`s on its own.
- **A stream that ended is reopened in the same poll.** OpenCV signals the end of a stream by returning no frame, not by raising: an image file after its one frame, a video file played through, a webcam unplugged mid-stream. So a device that has delivered a frame since it was opened and then yields none is released and reopened at once, and read again: a file loops with no gap and no error (the end-to-end tier uses an image file as the webcam — [e2e.md](e2e.md)), and a webcam that went away shows its open failure on the Vision line. A device that has delivered nothing yet is a webcam still warming up, and is polled again as is.
- **An open never outlives the source.** The retry-open runs on the capture thread while `close()` runs on the main one; the opened flag flips under the source's lock, and an open that completes after `close()` is closed again rather than kept.
- No mirroring: the classifier sees the frame as captured. (The hand demo mirrors only for display.)

## Entry point

The app's one command, `wica-interaction` ([app.md](app.md), "Wiring and lifecycle"), builds it with `ComputerEmbodiment.from_config(config)`. The class is declared under the `wica_interaction.embodiments` entry point as `computer` ([device.md](device.md), "Bodies a config can define"). It needs the `computer` extra, which its entry point names: `computer = "wica_interaction.embodiments.computer:ComputerEmbodiment [computer]"`. This package imports no recognizer, voice or vision library ([project.md](project.md), "Layout").

## Persona

[prompts/computer.md](../prompts/computer.md), the computer's part of the persona after the shared [prompts/character.md](../prompts/character.md) ([embodiment-switch.md](embodiment-switch.md), "The persona"): a voice assistant on this computer, with no body and no hands on it (asked to open an app or set a timer, it says it cannot); the character holds the shared self-knowledge rules. The body's `description` is "the computer you run on"; it has no hooks of its own, and entering it again builds its audio-processing coordinator again. It says nothing about its voice, dictation or hands: "How you speak" is the `speech` capability's, "Dictation" the `hearing` capability's and "Hand signs" the `hand_signs` capability's, each appended at startup when activated ([capability.md](capability.md), "The app's capabilities"), so the same file serves with and without them.

## Testing

`tests/embodiments/computer/` — deterministic, no audio device, no camera, no provider ([testing.md](testing.md)):

- **Config:** `ComputerEmbodiment.parse` and `WicaInteractionConfig.from_json_file` on a file with a `computer` definition yield its `ComputerConfig`: `microphone`, `speaker`, `audio_processing`, `camera`; absent sections are the devices at their defaults; `slots` names the devices the file activates, none when it lists none; `enabled` in a device's block is refused; `mic` and `tts` are refused, each naming the new place; a section that is not an object, an unknown key in one, an unknown key in the config: each raises `ValueError` naming the file; a capability named under the body is refused; the `audio_processing` cases are in [audio-processing.md](audio-processing.md); `computer:laptop` resolves and parses to the canceller on at 50 ms and every other field at its default, and a file activating the three devices over it loads.
- **Devices:** the body is constructed with the devices the file activates, and no other; with processing off the microphone's source is a capture of the configured device at the preferred format, a field the config sets winning, and its `error` is `None`; a `coordinator_factory` returning a fake coordinator makes the source its `source` and `error` its `capture_error`; with echo cancellation on the speaker's `sink` is the coordinator's, `bind_rate` reaches `bind_far_rate` and `output_latency` is the coordinator's, and with it off the speaker has no sink and no latency to report; a factory raising `ImportError`, or an exception nobody foresaw, degrades to `Audio processing: …` in `missing` with the plain microphone and a speaker without a sink; `disconnect` closes the coordinator.
- **The plain microphone:** its stream opened at `preferred`, a field the block sets winning, `mulaw` encoded from the 16-bit capture, a named device that is absent refused with those present; a file played at its own rate and followed by its silence.
- **The plain speaker:** one player per rate, opened at the first stream, fed in order, emptied by `discard`, closed with the device; `ContinuousPlayer`'s own cases ([audio-processing.md](audio-processing.md), "Testing").
- **Webcam:** `WebcamSource` over an injected fake capture object: `read()` paces to `fps`, the first read returning at once and a later one returning what the device holds when its interval ends (not a frame held back from its start); an `open()` that raises sets `capture_error` and a later success clears it; `close()` makes `read()` return `None` promptly; an open that completes after `close()` is released; a device whose stream ends after each frame (as an image file's does) is reopened in the same poll, delivering every poll with no `capture_error`, while a device that has delivered nothing yet is not reopened; a stream that ends and whose reopen fails sets `capture_error` (`camera open failed`), and the source heals once the device opens again. The camera device's `feed(fps=…)` returns a `StreamFeed` whose `capture_error` is that webcam's (an unopenable device shows through it, and through the device's `error`) and whose `open()` / `close()` open and close the device.

- **View:** with the camera off, or before a feed was built, `view()` has no frame; once the camera device built a feed over the fake device and it opened, `view()`'s frame is the device's frame, RGB and mirrored.

The voice is tested with `speech` ([device.md](device.md), "Testing").

A whole-loop live test (real mic + speakers + provider, asserting the agent replies and does not self-trigger) stays deferred to `tests-e2e/`.

## Open questions

1. **Mirroring for the webcam.** A person facing their own laptop may find the hand demo's mirrored view more natural on a future camera panel; classification does not need it. Deferred with the camera panel ([gesture-input.md](gesture-input.md), open question 3).
2. **Processing status in the UI.** "echo cancellation / noise suppression: on / degraded" on the ASR line — the coordinator handle is on the embodiment, so it is easy; nice-to-have ([audio-processing.md](audio-processing.md), open question 2).
