# The echo reference keeps the voice's gaps

**Status:** Done

Implements `specs/audio-processing.md` ("Far-end path"): the reference the computer's echo canceller subtracts includes the silence the voice's stream plays inside an utterance, when the TTS stream runs late, and still not the silence between utterances. It fixes the app hearing its own words; it changes nothing about the canceller itself (open question 3 stays open).

## Why

In the end-to-end tier's computer job, about half the CI runs, on `main` as on other branches, transcribed the app's own answer ("voice assistant.", "I don't have a special name…") and failed the spoken turn. The recorded audio showed the canceller removing the echo completely, then losing it for two to three seconds while the delay between its reference and the mic crept by 3 to 9 ms — always growing, never with a device dropout. The player handed over only blocks that carried audio: when the TTS stream ran late, the silence it played never reached the reference, and every later reference sample paired with the mic that much early. Replayed offline through the same canceller, five such gaps of 20 to 60 ms cut the echo removed from 27 dB to 10 dB; with the gaps in the reference it stays at 27 dB.

A first version handed over every block, between utterances too, and kept the reference only while the mic listened. In CI it did worse: the reference then ran a fixed distance ahead of the mic from the mic's start, its stream's opening time included (200 ms and more), where emptying between utterances had started each one about 100 ms ahead. Only the gaps inside an utterance are added.

## Scope

- `src/wica_interaction/computer/audio_processing.py` — `ContinuousPlayer` hands over every block between an utterance's first `feed` and the end of its `drain`
- `tests/computer/test_audio_processing.py` — a gap inside an utterance is reported, the silence after `drain` is not; the whole path over the real canceller with a voice that runs dry
- `specs/audio-processing.md` — "A gap inside an utterance is reference too", the tests

## Steps

1. `ContinuousPlayer` gains `_speaking`, set by `feed`, cleared when `drain` returns; the callback reports a block that carries audio or falls inside an utterance.
2. Tests as listed; the full-path test's mic delivers each chunk a round late, so the reference is ahead of it as on a device (with the mic in step, padding an empty buffer with silence hid the bug).
3. The spec's far-end path and test list.

## Verification

The two new tests fail without the change and pass with it. Lint, format, type check and the fast tier pass. The end-to-end tier's computer job, run on CI repeatedly, no longer hears the app's own words in the spoken turn.
