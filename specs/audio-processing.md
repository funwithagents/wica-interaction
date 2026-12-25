---
code:
  - src/wica_interaction/embodiments/computer/audio_processing.py
  - src/wica_interaction/embodiments/computer/config.py
tests:
  - tests/embodiments/computer/test_audio_processing.py
---

# Audio processing

**Status:** Implemented

## Purpose

Clean the **computer embodiment**'s microphone signal before ASR sees it ([computer-embodiment.md](computer-embodiment.md)), with one coordinator that runs the mic through a WebRTC audio-processing module offering two **independent** features:

- **Echo cancellation (AEC)** — stop the app from *hearing itself*. With a live mic open during TTS playback, the speaker output travels through the air into the mic, ASR transcribes it, and it lands as a `speech_input` — the agent reacts to its own voice. AEC taps what TTS is about to play as a *reference* signal and subtracts it from the mic.
- **Noise suppression (NS)** — attenuate steady ambient noise (fans, hum, hiss); it needs no reference and works with or without AEC.

The Reachy Mini embodiment needs none of this: its XVF3800 does it in firmware ([reachy-embodiment.md](reachy-embodiment.md), "Why the robot owns audio"). This removes the self-hearing loop; it does **not** add barge-in, which stays gated by WICA's one-reasoning-call-at-a-time model. Ported verbatim from `vocal-interaction-wica`'s `audio_processing.py`.

## Where it plugs in (the seams already exist)

Both engines expose a public injection seam, and the computer's coordinator sits behind both, reached through the body's two devices ([computer-embodiment.md](computer-embodiment.md), "The devices") — a pure composition, no engine edits:

- **TTS far-end reference** — `TTSEngine(cfg, sink=<AudioSink>)`: the engine calls `sink.feed(chunk)` with every synthesized PCM chunk and `sink.drain()` at the end (`tts-engine/specs/audio-sink.md`). Our sink is the reference tap: the speaker device's `sink`, which the `speech` capability builds its engine with — set **only when echo cancellation is on**.
- **ASR cleaned input** — `ASREngine(cfg, audio_source=<AudioSource>)`: `source.start()` returns the `asyncio.Queue[bytes]` the engine drains (`asr-engine/specs/audio-source.md`). Our source runs each mic frame through the processor — it is the microphone device's source whenever **any** feature is enabled.

With every feature **disabled** (the default), the microphone device's source is a plain capture of the device and the speaker device has no sink: the engines run exactly as before, zero overhead, no new failure modes.

## Signal facts that shape the design

| | Rate | Format | Chunk |
|---|---|---|---|
| Mic capture | **16 kHz** | s16 LE mono | 100 ms / 1600 samples |
| TTS playback (ElevenLabs) | **44.1 kHz** | s16 LE mono | variable (miniaudio decode) |
| WebRTC APM | **16 kHz** | s16 LE mono | **10 ms / 160 samples**, fixed |

1. **Resample the reference, not the playback.** Playback stays at the module's rate (full fidelity); only the *reference copy* is downsampled to 16 kHz with a **stateful** `samplerate` resampler (one `Resampler` carrying filter state across chunks), so a long utterance resamples without drift or boundary artifacts — drift would de-align the reference from the mic, which AEC punishes. (`samplerate` is MIT + BSD-2 libsamplerate; `soxr` was rejected as LGPL, `scipy` as ~90 MB for one function.)
2. **Re-chunk to 10 ms frames.** A 100 ms mic chunk is ten 160-sample frames; the coordinator buffers near-end samples and processes complete frames only.
3. **Alignment from what plays (AEC).** The reference is taken as the voice's stream sends each block to the device — ahead of what the mic hears by the output buffering and the acoustic path, and by a constant amount, since the stream stays open; AEC3's own delay estimator finds and absorbs that — the reason for a WebRTC-class processor over a bare adaptive filter. `stream_delay_ms` is passed through to the module, but AEC3 on its default settings all but ignores it (it uses an external delay only with `delay.use_external_delay_estimator`, which the binding does not expose): replaying the same audio with the hint at 0 to 500 ms changes the residual by 0.1 dB. The field stays, harmless, for a backend that uses it.

## The module: `embodiments/computer/audio_processing.py`

### `FrameProcessor` — the swappable backend interface

```python
FRAME_SAMPLES = 160  # 10 ms at 16 kHz


class FrameProcessor(Protocol):
    def process(self, near: bytes, far: bytes) -> bytes:
        """One FRAME_SAMPLES frame of s16 LE mono @16 kHz (320 bytes) in, the cleaned near frame
        out; `far` is the playback reference (ignored when echo cancellation is off)."""
```

### `WebRtcAudioProcessor` — the default backend

Wraps [`aec-audio-processing`](https://pypi.org/project/aec-audio-processing/) (WebRTC APM): a binding to `libwebrtc-audio-processing-2`, the standalone packaging of WebRTC's module, whose echo canceller is **AEC3**, WebRTC's current one (`config.echo_canceller` on, `mobile_mode` off), on its default settings — the binding exposes none of AEC3's tuning. `AudioProcessor(enable_aec, enable_ns, ns_level, …)`, `process_reverse_stream` / `process_stream`, `set_stream_delay`, `get_frame_size() == 160` @16 kHz. The import is **lazy** so the package stays optional. AEC and NS are independent flags; the far-end reference is fed via `process_reverse_stream` **only when echo cancellation is enabled**. Construction asserts the 160-sample frame (fail fast on a wrong rate).

### `AudioProcessingCoordinator` — bridges TTS sink → ASR source

Holds the processor, a `Resampler` for the reference, a thread-safe **far-end ring buffer** (int16 samples @16 kHz under a lock), and builds the real audio endpoints: the speaker device's `ContinuousPlayer` and the microphone device's capture of an input device ([computer-embodiment.md](computer-embodiment.md), "The devices"; until 2026-12-25 the capture was asr-engine's `AudioCapture`). Exposes `.sink` and `.source`, `close()` for the player's stream, and `output_latency`: the player's stream's reported output latency in seconds (`None` before `bind_far_rate`, or when the stream reports none), which the latency view adds to the voice's first audio ([computer-embodiment.md](computer-embodiment.md), "`effects()`").

```python
class AudioProcessingCoordinator:
    def __init__(self, processor, *, asr_device, tts_device,
                 near_format=…, resampler_factory=…, player_factory=…, capture_factory=…): ...
    @property
    def sink(self) -> AudioSink: ...     # → TTSEngine(sink=…), echo cancellation only
    @property
    def source(self) -> AudioSource: ... # → the microphone device's source, any feature
    def bind_far_rate(self, far_rate: int) -> None: ...  # echo cancellation only; opens the player's stream, once per rate
    def close(self) -> None: ...  # closes it (the body's disconnect)
    @property
    def capture_error(self) -> str | None: ...  # why the pump died; None while healthy
```

**Far-end path (`sink`)** — the voice plays through the coordinator's own **`ContinuousPlayer`**, and the reference is taken from it as it plays:

- **One output stream for the app's lifetime.** The player opens its stream at `bind_far_rate` and keeps it running until `close()` (at the body's `disconnect()`), playing what `feed` queued and silence between utterances. The echo's delay — output buffering, the room, input buffering — then stays where the canceller learned it. Binding again at the same rate keeps the player and its stream; binding at another rate closes the old player before the new one opens, so there is never more than one stream. A speaker's `play_stream` binds before each run of audio it plays ([device.md](device.md), "A speaker plays a stream"), so the realtime agent's audio replies bind at every run of speech: a player replaced without being closed left its stream running with nothing holding it, and once Python collected it, PortAudio's thread called a freed callback and the process crashed, mid-reply. A stream per utterance (tts-engine's `AudioPlayer` opens one at the first `feed` and closes it at `drain`) moved that delay by tens of milliseconds at each reply, measured in the end-to-end tier ([e2e.md](e2e.md)); the canceller treated it as a new echo path and let the echo through for about two seconds while it relearned, and the app heard its own first words. That is what voice frameworks with echo cancellation do: the layer that owns the device keeps one stream (Pipecat's local transport, WebRTC's audio device module), while a TTS library's player opens one per call.
- **The reference is what went out.** The stream's callback hands each block of an utterance to the coordinator — from its first `feed` until its `drain` returns — which resamples it to 16 kHz and appends it to the far buffer under the lock (capping a pathological backlog by dropping the oldest). So the reference is on time by construction, whatever the size of the TTS module's chunks.
- **Blocks of 20 ms.** The stream is opened with a fixed block size, 20 ms of the voice's rate. Left to PortAudio (`blocksize=0`), a device whose own rate is not the voice's can ask the callback for far smaller blocks: a MacBook's speakers, at 48 kHz, ask a 24 kHz stream for 15 samples 1600 times a second. The callback is Python, so it waits for the interpreter whenever another thread holds it; at that pace it delivered 93 % of the audio with one thread busy 1 ms in every 10, and 53 % with 6 ms, measured on a silent stream, where 20 ms blocks delivered all of it. The voice came out in pieces, and since what the speaker then played was no longer the reference at a constant delay, the canceller let it through as well. The reported output latency on those speakers goes from 34 to 53 ms.

- **A gap inside an utterance is reference too.** When the TTS stream runs late mid-utterance the queue empties and the stream plays silence; that silence is handed over like the voice. Handing over only the blocks that carried audio dropped each such gap from the reference, so everything after it paired with the mic that much early: the canceller re-tracked a delay that crept by a few milliseconds at each gap and let the echo through meanwhile, and the app heard its own words in the end-to-end tier, in about half the CI runs, as the runner's load made the voice stutter. The silence *between* utterances is not handed over: the far buffer empties then, and each utterance starts close to the mic. (Handing over every block, between utterances too, held the reference a fixed distance ahead of the mic from the moment the mic started — its stream's opening time included, 200 ms and more — and the canceller did worse than with the gaps dropped, measured in CI.) (Taken when a chunk was fed, it ran up to a chunk late: `AudioPlayer.feed` blocks until the whole chunk is in the output buffer, and with phonon's second-long chunks the reference reached the canceller 1.1 s after its echo, which no canceller can remove.)
- **Pacing.** `feed(chunk)` queues the samples and returns once the queue is within 100 ms of the device, as a blocking write would, so a cancelled utterance stops within that much audio rather than playing all it was fed. `drain()` returns once the queue has gone out, leaving the stream open. A stream that stopped on its own (the device gone) unblocks both, dropping the queue, rather than hanging the TTS worker; the next `feed` opens another in its place, and raises when the device cannot be opened, so that `say` answers with the error instead of `OK`. `discard()` drops the queue: silence from the next block on, which is how a cut of `play_stream` is heard at once ([device.md](device.md), "A speaker plays a stream").
- The far buffer is left to empty as the pump consumes it: at drain time it still holds the reference for audio the mic has not finished hearing, so clearing it would leak the echo tail.

**Near-end path (`source`)** — the `AudioSource` handed to ASR, pumped on the app loop: `start()` starts the real capture, spawns a pump task and returns the owned output queue; the pump buffers raw mic samples and, per complete 160-sample frame, pops 160 far samples (silence when the buffer is empty — no playback), runs `processor.process(near, far)`, and re-batches to the input chunk size (preserving ASR's cadence); `stop()` stops the capture and cancels the pump. NS-only setups always see silence references, so `process` denoises the mic alone.

**The pump's health is visible, and its queue bounded** — the two rules of any capture ([device.md](device.md), "One capture, several listeners", "A stream as a microphone's capture"). A pump that fails — the processor raising, a chunk that is not int16 audio — would leave the engine reporting `running` over a queue nothing fills: the failure is logged and kept as the coordinator's `capture_error` (`mic processing failed: <cause>`), which the microphone device returns as its `error`, so the ASR line shows it; `start()` clears it. The output queue holds at most 20 chunks (2 s at the capture's 100 ms): when the engine falls behind, the oldest is dropped rather than PCM piling up.

**The construction two-step** (AEC only): `TTSEngine(sink=…)` needs the sink before the engine exists, but the sink's player/resampler need the module's `sample_rate`, known only after. So the body builds the coordinator, its speaker device exposes `coordinator.sink`, and the `speech` capability, once its engine is built, calls the device's `bind_rate(engine.sample_rate)`, which is `coordinator.bind_far_rate`. `feed` only runs during `say`, well after binding. A speaker's `play_stream` binds again before each run it plays; that keeps the player bound at that rate ("One output stream for the app's lifetime"). NS-only setups expose no sink and never bind.

### Building the coordinator: `build_coordinator(config)`

The one caught build point, called from `ComputerEmbodiment.connect()` ([computer-embodiment.md](computer-embodiment.md)) through its `coordinator_factory` seam. It checks the body's microphone first — the computer's `microphone` document ([computer-embodiment.md](computer-embodiment.md), "Configuration") must be an `"input-device"` (the microphone the coordinator opens and cleans) with no `audio_format` other than the working one, 16 kHz mono linear16, else `RuntimeError`: a file or a custom source leaves it nothing to open, and a format asked for the device is one it cannot honour and does not ignore. The ASR *module's* format is not its concern: the coordinator's `source` declares the working format (`NEAR_FORMAT`) and the engine converts ([asr-bridge.md](asr-bridge.md), "The mic is the embodiment's"). It then builds `WebRtcAudioProcessor(…)` from `config.audio_processing` (`ImportError` if the binding is absent), and — **only when echo cancellation is on** — also imports `samplerate` there, so a partial install (binding present, resampler absent) degrades at this point instead of failing later inside `bind_far_rate`. The embodiment catches `ImportError` / `RuntimeError` / `ValueError` into `missing` (`Audio processing: …`) and runs with no processing.

## Configuration

An **optional** `audio_processing` section of the computer's config — app-owned (a bridge between two engines, not an engine), so it is parsed in `embodiments/computer/config.py`, not delegated to a sibling loader:

```json
"audio_processing": {
  "echo_cancellation": { "enabled": true, "stream_delay_ms": 50 },
  "noise_suppression": { "enabled": false, "level": 2 }
}
```

```python
@dataclass(frozen=True)
class EchoCancellationConfig:
    enabled: bool = False
    stream_delay_ms: int = 0


@dataclass(frozen=True)
class NoiseSuppressionConfig:
    enabled: bool = False
    level: int = 2  # WebRTC aggressiveness 0 (mild) – 3 (max)


@dataclass(frozen=True)
class AudioProcessingConfig:
    echo_cancellation: EchoCancellationConfig
    noise_suppression: NoiseSuppressionConfig

    @property
    def any_enabled(self) -> bool: ...
```

**Without a voice.** Echo cancellation runs as the section asks, whether or not a `speech` capability is activated: the body does not know what will play through its speaker. With nothing played, the sink is never bound, so no output stream is opened and no resampler built, the far buffer stays empty, and the canceller subtracts silence from the microphone. `build_coordinator` reads the output device from the body's `speaker` section. With the speaker or the microphone not activated, echo cancellation has nothing to work with: it is off, logged at info level, and noise suppression still runs.

Absent ⇒ all defaults ⇒ disabled. **Strict, like every other app-owned section:** an unknown key — in the section or in either feature — is a `ValueError` naming it, because the costly typo here is silent (`echo_cancelation` would otherwise load as "echo cancellation off", and the assistant would answer its own voice with nothing on screen to say why); a feature that is present but not an object (`"echo_cancellation": false`) is an error too, while `null`/absent means its defaults. Field types are validated (a string where an int belongs, a bool for an int field, or an out-of-range `level` raises a clear `ValueError`). The committed `examples/configs/computer.json` turns echo cancellation on with `stream_delay_ms: 50` and leaves noise suppression off (it can hurt as often as help; enable per environment). Grouping AEC and NS under one object matches the reality that both are features of the one WebRTC processor.

## Teardown

`ASREngine.stop()` stops the injected source (capture + pump), and `ComputerEmbodiment.disconnect()` calls `coordinator.close()`, which stops and closes the player's stream — so stopping the ASR bridge and exiting the body at app teardown ([app.md](app.md), "Wiring and lifecycle") is what releases the audio devices.

## Dependencies

`aec-audio-processing` (WebRTC APM, BSD; builds from sdist — needs a C++ toolchain, hence optional + lazy) and `samplerate` (MIT, prebuilt wheels, numpy-only) form the **`audio-processing` extra** ([project.md](project.md)), pulled into the `dev` group so the default `uv sync` / `uv run pytest` loop exercises them. `pyaec` is the documented fallback backend; the `FrameProcessor` interface makes that swap local.

## Testing

`tests/embodiments/computer/test_audio_processing.py` — deterministic, no hardware ([testing.md](testing.md)):

- **Config:** an `audio_processing` block parses into `AudioProcessingConfig` (both features, partial sections, ns-level range, type errors); absent ⇒ disabled default; a misspelt feature, an unknown key inside a feature, and a non-object feature each raise, while a `null` feature keeps its defaults.
- **Processor (skips if the dependency is absent):** with echo cancellation, a delayed/attenuated copy of the far-end is cancelled from the near-end (steady-state ERLE materially positive) and near-end speech with a silent reference passes through; with noise suppression only, stationary noise is attenuated.
- **The whole path over the real canceller (skips likewise):** a `ContinuousPlayer` whose voice runs dry five times mid-utterance, a mic that hears the delayed echo of what went out and delivers it later than the reference, as a device does: the echo is removed in every half second after the gaps as well as before them.
- **Coordinator (fakes, no devices):** `sink.feed` forwards to the player, and the reference is what the player reports played, not what was fed; `close()` closes the player; binding again at the same rate keeps the player and opens no other, and binding at another rate closes the old one first; the source re-chunks a 1600-sample mic chunk into ten 160-sample `process` calls paired with the buffered far frames (silence when empty); output preserves the input chunk length; a processor that raises, or a malformed chunk, ends the pump with a `capture_error` that the next `start()` clears; an undrained output queue stays at its bound, keeping the newest chunks.
- **`ContinuousPlayer`** is the speaker device's, tested with it over a fake stream (`tests/embodiments/computer/test_speaker.py`): it plays what was fed and silence between, reporting the blocks of an utterance (a gap inside it included) and not the silence after its `drain`; `feed` blocks beyond its 100 ms lead; `drain` waits for the queue and keeps the stream open; `close` stops it; a stream that stopped on its own does not hang `drain`.
- **Wiring** — in `tests/embodiments/computer/test_embodiment.py` ([computer-embodiment.md](computer-embodiment.md)): echo cancellation on gives the speaker device the coordinator's sink and the microphone device its source, and `bind_rate` binds the far rate; NS-only gives the source but no sink; with the speaker off, echo cancellation is off and noise suppression still processes the mic; a forced `ImportError` degrades to the plain devices with a `missing` line.

## Open questions

1. **Adaptive `stream_delay_ms`.** Per-device auto-calibration (measuring the round-trip at startup) is a deferral.
2. **Processing status in the UI.** "AEC / NS: on / degraded" on the ASR line — nice-to-have ([computer-embodiment.md](computer-embodiment.md), open question 2).
3. **A better canceller.** With the reference on time and one voice stream, `aec-audio-processing` 1.0.1 still lets short bursts of the app's voice through, during and after the person talking over it, measured in the end-to-end tier ([e2e.md](e2e.md), open question 4). This canceller is already WebRTC's AEC3, on its default settings, so the candidates are AEC3 **tuned** (a binding that exposes its configuration: the residual echo suppressor, the delay estimator), a residual echo suppressor after it (a small neural model such as DTLN-aec), or another technology; each compared offline on the tier's recorded audio first. LiveKit's Python SDK ships a newer build of the same module, worth one replay. The `FrameProcessor` interface keeps the swap local.
4. **Half-duplex fallback.** For hosts without the dependency, muting capture during `say` would still break the self-hearing loop; a lightweight second backend, deferred.
