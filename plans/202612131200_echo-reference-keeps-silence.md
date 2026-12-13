# The echo reference keeps the voice's silence

**Status:** Done

Implements `specs/audio-processing.md` ("Far-end path"): the reference the computer's echo canceller subtracts is every block the voice's stream plays, silence included, kept while the mic listens. It fixes the app hearing its own words when the TTS stream runs late mid-utterance; it changes nothing about the canceller itself (open question 3 stays open).

## Why

In the end-to-end tier's computer job, about half the CI runs, on `main` as on other branches, transcribed the app's own answer ("voice assistant.", "I don't have a special name…") and failed the spoken turn. The recorded audio showed the canceller removing the echo completely, then losing it for two to three seconds while the delay between its reference and the mic crept by 3 to 9 ms — always growing, never with a device dropout. The player handed over only blocks that carried audio: when the TTS stream ran late, the silence it played never reached the reference, and every later reference sample paired with the mic that much early. Replayed offline through the same canceller, five such gaps of 20 to 60 ms cut the echo removed from 27 dB to 10 dB; with the gaps in the reference it stays at 27 dB.

## Scope

- `src/wica_interaction/computer/audio_processing.py` — `ContinuousPlayer` reports every block; the coordinator keeps the reference only while its source listens, clearing it at the source's start and stop
- `tests/computer/test_audio_processing.py` — the player reports silence; the reference is kept only while listening; the whole path over the real canceller with a voice that runs dry; the tests that fed a reference before starting the source now start it first
- `specs/audio-processing.md` — "The reference is what went out", a new "The reference runs while the mic listens", the tests

## Steps

1. `ContinuousPlayer._callback` hands every block to `on_played`.
2. The coordinator gains a `_listening` flag under the far lock: `_source_start` clears the far buffer and sets it, `_source_stop` clears both; `_played` drops a block while not listening.
3. Tests as listed; the full-path test's mic delivers each chunk a round late, so the reference is ahead of it as on a device (with the mic in step, padding an empty buffer with silence hid the bug).
4. The spec's far-end path and test list.

## Verification

The three new or changed tests fail without the change and pass with it. Lint, format, type check and the fast tier pass. The end-to-end tier's computer job, run on CI repeatedly, no longer hears the app's own words in the spoken turn.
