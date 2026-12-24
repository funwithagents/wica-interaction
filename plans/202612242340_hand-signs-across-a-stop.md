# Hand signs across a stop

**Status:** In progress

Implements [specs/gesture-input.md](../specs/gesture-input.md). Turned off and on while a model loaded, hand signs were on and saw nothing; a sign could be delivered at the next start with nobody showing it; an error stayed on the page once it was over, and missing packages were logged at each frame.

## Scope

- `src/wica_interaction/capabilities/hand_signs/gesture_input.py`: new stages and holds for each run; a bounded stop; an error that ends.
- `tests/capabilities/hand_signs/test_gesture_input.py`.

## Steps

1. A run's own state built at each `start`.
2. The stop bounded, the next run waiting for a load still going.
3. The error's end; the packages checked once.

## Verification

- The tests above, each failing on the code before this plan where it fixes a behaviour.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
