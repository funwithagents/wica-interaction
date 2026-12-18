# One speaker stream per rate

**Status:** Done

Implements the settled behavior in `specs/audio-processing.md` ("One output stream for the app's lifetime"): `bind_far_rate` keeps the player it has at the same rate and closes it before opening another at a new rate. It fixes the crash of the realtime agent's audio replies on the computer with echo cancellation on, where every run of speech bound the speaker again and left the previous stream running until Python collected it. It leaves `play_stream` as it is: binding before each run stays the speaker's rule ([specs/device.md](../specs/device.md)).

## Scope

- `src/wica_interaction/embodiments/computer/audio_processing.py`: `AudioProcessingCoordinator.bind_far_rate` remembers its rate; the same rate is a no-op, another closes the old player first; `close()` forgets the rate.
- `tests/embodiments/computer/test_audio_processing.py`: binding twice at one rate builds one player; binding at another rate closes the first; a bind after `close()` opens a new one.

## Steps

1. In `AudioProcessingCoordinator`, keep `_far_rate: int | None`. In `bind_far_rate`, return when a player is bound at that rate; else close the bound player, if any, then build the resampler and player and record the rate.
2. In `close()`, clear `_far_rate` with the player.
3. Add the tests, over a player factory that counts what it builds and closes.

## Verification

The new tests, then `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`. By hand: the repro that bound twice and collected the orphan (exit 139 before) runs clean. Then the plan `Done` and `specs/audio-processing.md` back to `Implemented`, here and in the indexes.
