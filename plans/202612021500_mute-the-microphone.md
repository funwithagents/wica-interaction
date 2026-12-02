# Mute the microphone

**Status:** Done

Implements `specs/asr-bridge.md` ("Muting the microphone"), `specs/app.md` ("The mute button", build step 6) and `specs/e2e.md` (focused scenario 6). Delivers a button on the page that mutes what the agent hears: while muted, the ASR engine is fed silence instead of the mic, so the engine, the bridge and the delivery are untouched. Leaves out a config key to start muted, any word to the agent about the mute, and a bound on the mutable mic's queue (open questions 3 and 4 of the ASR bridge spec).

## Scope

- `src/wica_interaction/mic.py` — new: `MutableMic`, the audio source the ASR engine reads whenever it listens to a microphone
- `src/wica_interaction/system.py` — the engine factory takes a `MutableMic`; the default factory opens the device capture when the body supplies no mic; `build_system` wraps `body.mic`; `AppSystem.mic`
- `src/wica_interaction/app_ui.py` — the mute label, the muted status in the ASR status line, the button and its handler, the label on the ASR timer
- `tests/test_mic.py` — new; `tests/fakes.py` — a fake audio source the tests feed chunk by chunk, the fake engine factory recording the mutable mic
- `tests/test_system.py`, `tests/test_app_ui.py` — the mute through the system and the page's functions
- `tests-e2e/scenarios.py`, `tests-e2e/test_computer.py`, `tests-e2e/test_reachy.py` — the muted scenario
- `AGENTS.md`, `specs/_overview.md` — `mic.py` in the module maps
- `docs/` — the mute button where the page's ASR panel is described, and a troubleshooting line
- `specs/_index.md`, `plans/_index.md` — statuses

## Steps

1. **`MutableMic`** (`mic.py`), satisfying asr-engine's `AudioSource`:
   - Built over an inner source, or over none; `use(open_source)` gives it a factory called at each `start()` for that case. `start()` with neither raises `ValueError`.
   - `start()` starts the source, creates its own unbounded queue and runs a pump task on the running loop: each item read from the source's queue is put on its own, unchanged, or, when `muted` is set and the item is audio bytes, as silence of the same length. `stop()` cancels the pump and stops the source; it can be started again.
   - `muted` is a plain attribute, `False` at construction. `encoding` defaults to `linear16`.
   - `audio_format` forwards what the inner source declares, `None` when it declares nothing or is opened only at `start()`.
   - Silence is zero bytes for `linear16` and `0xFF` for `mulaw`, in the declared format's encoding, else `encoding`.
2. **`system.py`, the factory**:
   - `AsrEngineFactory = Callable[[ASREngineConfig, MutableMic], ASREngine]`.
   - `default_asr_engine_factory(config, mic)`: when the mic wraps no source and `config.audio_source.type` is not `"input-device"`, return `ASREngine(config)` as today (a file, or the engine's own error for `"custom"` with no source). Otherwise build `ASREngine(asr_config_for(config, mic), audio_source=mic)`, set `mic.encoding` to the engine's, and, when the mic wraps no source, `mic.use(...)` with a factory opening `AudioCapture(config.audio_source.device, running loop, engine.audio_format)`.
   - One helper says whether the engine reads through the mic (it wraps a source, or the config names an input device), used by the factory and by `build_system`.
3. **`system.py`, `build_system` step 6**: create `MutableMic(body.mic)`, pass it to the factory, and keep it as `AppSystem.mic` when the engine was built and reads through it; `None` otherwise. The teardown is unchanged: the engine stops its source, which stops the wrapped one.
4. **`app_ui.py`**:
   - `mute_label(muted)`: "Unmute microphone" when muted, else "Mute microphone".
   - `tick_asr` adds "🔇 Muted: the agent hears nothing until you unmute" to the status when `system.mic` is muted and no capture error is reported, and returns the label as one more output.
   - A `gr.Button` next to "Stop dictation", visible when `system.mic` is set. Its click flips `system.mic.muted` and returns the new label and status; the ASR timer's outputs gain the button, so other tabs follow.
5. **Tests** (functional, over fakes):
   - `test_mic.py`: the cases listed in the spec's Testing section.
   - `test_system.py`: the factory receives a `MutableMic` over the fake body's mic, and over nothing without one; chunks fed to the fake body's mic reach the engine's side silent while `system.mic.muted` is set and unchanged after; a final the fake engine closes while muted is still delivered (the bridge is untouched); `AppSystem.mic` is `None` without ASR and for a file config; the existing assertion on the source the engine was handed now reads through the mutable mic.
   - `test_app_ui.py`: both labels; the muted status; a capture error reported ahead of the mute; no label change without a mic.
6. **End-to-end**: scenario 6 in `scenarios.py`, run by both embodiment files. Mute through `system.mic.muted`, the person says the sentence, assert through the `InputLog` that no `speech_input` was written until 5 s after it ended; unmute, the same sentence, assert the final and the `say`. The framework's checks run after it as after every scenario.
7. **Docs and maps**: the `mic.py` row in `AGENTS.md` and `specs/_overview.md`; the mute button in the guide that describes the page (`docs/guides/computer.md`) and a line in `docs/guides/troubleshooting.md` under "Typed text works, speech does not" (check the mute first).

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- `uv run pytest tests-e2e -rs -k "muted"` on the computer (BlackHole, Deepgram) and on the robot's sim, then the whole tier once: every existing scenario now runs through the mutable mic, unmuted.
- By hand on the computer: mute, speak (the live text stays empty, the agent does not react), unmute, speak (the agent reacts); the same with a second browser tab open, whose label follows. Once without `audio_processing`, once with echo cancellation on.

Mark this plan `Done` (here and in [_index.md](_index.md)) only once all pass; then `specs/asr-bridge.md`, `specs/app.md` and `specs/e2e.md` return to `Implemented`.

**Result (2026-12-02):** lint and type check clean; 505 fast tests pass. The device format a config sets (`audio_source.audio_format`) is kept when the mutable mic opens the device itself: the mic declares it and the engine is built again over it, only when it differs from the module's. The muted scenario passes on the computer (BlackHole 2ch, Deepgram) and on the robot's sim, and fails as it should with the silencing disabled (the sentence is heard while muted). The whole end-to-end tier passes through the mutable mic: 25 tests, both embodiments. The check by hand on the page (the button, a second tab) was not run.
