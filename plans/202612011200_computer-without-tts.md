# The computer without a voice

**Status:** Done

Implements the settled behavior in `specs/computer-embodiment.md` ("Without a voice"): the computer's `tts` section becomes optional, and without it the interaction runs with the agent's replies shown on the page and nothing spoken. It leaves out making the `tts-engine` dependency itself optional: the `computer` extra still installs it.

## Scope

- `src/wica_interaction/computer/config.py` — `tts` optional (`tts_engine: TTSEngineConfig | None`); `echo_cancellation_on` and `processing_on` on `ComputerConfig`
- `src/wica_interaction/computer/embodiment.py` — `TextVoice` (the text-only `say`), the "Your replies are shown as text" addendum, no engine built and no effect declared without a `tts` section
- `src/wica_interaction/computer/audio_processing.py` — `build_coordinator` builds for what runs: no echo cancellation and no speaker device without a voice
- `src/wica_interaction/app_ui.py` — the banner's sentence about a voice that could not be built
- `tests/computer/test_config.py`, `tests/computer/test_embodiment.py` — functional tests for the above
- `specs/computer-embodiment.md`, `specs/embodiment.md`, `specs/audio-processing.md`, `specs/latency-view.md` — the design
- `docs/reference/configuration.md`, `docs/guides/computer.md` — `tts` optional, the "Without a voice" section

## Steps

1. Config: `load_config` accepts a missing or `null` `tts`; a present section is still handed to tts-engine's loader. Add the two properties that say which processing features run.
2. Embodiment: `voice` returns `TextVoice.say` with no `tts` section (and no injected engine); `enter()` skips the engine build, and builds the coordinator on `processing_on`; `prompt_addendum` and `effects()` follow.
3. Audio processing: `build_coordinator` reads `echo_cancellation_on` and tolerates a missing `tts_engine`.
4. Tests, specs, docs.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: all pass. The new tests: a config with no `tts` loads; the text-only `say` is a streaming output Command named `say`, answers `"OK"`, adds no `missing` line and builds no engine; the addendum, the empty effects, and echo cancellation off with noise suppression still processing the mic.
