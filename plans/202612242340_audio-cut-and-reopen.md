# Audio: a cut heard at once, a dead output opened again

**Status:** In progress

Implements [specs/device.md](../specs/device.md) ("A speaker plays a stream") and [specs/audio-processing.md](../specs/audio-processing.md). With echo cancellation, a cut audio reply played on for 100 to 350 ms and a kept one repeated that much; an output stream that stopped on its own left the voice silent for the rest of the run, `say` answering `OK`.

## Scope

- `src/wica_interaction/device.py`: `play_stream` feeds pieces of 20 ms and discards the queue when it is cancelled.
- `src/wica_interaction/embodiments/computer/audio_processing.py`: `discard`; a stopped stream opened again.
- `src/wica_interaction/agents/realtime/playback.py`: a new run of speech waits for the cut one to let go.
- `tests/agents/realtime/test_speaker_cut.py` (new), `tests/embodiments/computer/test_audio_processing.py`.

## Steps

1. The player's `discard` and its reopening.
2. The cut in `play_stream`, then the order of two calls in `SpeakerPlayer`.
3. The 20 ms block held by a test.

## Verification

- The tests above, each failing on the code before this plan where it fixes a behaviour.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
