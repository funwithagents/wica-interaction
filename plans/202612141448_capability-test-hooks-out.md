# The app's test hooks out of the capability framework

**Status:** Done

Implements `specs/capability.md` ("Capabilities a config can define", "Lifecycle"): `BuildContext` holds only what any capability may need, and a class may `prepare` its definition before the body is entered. It removes `build_system`'s `asr_engine_factory` and `gesture_models` parameters, which existed only for the tests, and the `hand_signs` name the build checked to import the hand models early. Nothing changes for a user.

## Why

The two test hooks predate the capabilities. Carried on `BuildContext` as `Any`, they showed every capability two fields only `hearing` and `hand_signs` read, and the build named `hand_signs` to decide on the MediaPipe and Transformers imports. A test can fake a capability's parts with a subclass of its class instead, through the same path as any scripted class, and the early imports belong to the class that needs them.

## Scope

- `src/wica_interaction/capability.py` — `BuildContext` loses `asr_engine_factory` and `gesture_models`; `Capability.prepare(settings)`, a no-op by default
- `src/wica_interaction/capabilities/hearing.py` — `from_definition` builds the real engine
- `src/wica_interaction/capabilities/hand_signs.py` — `prepare` makes the two imports; `from_definition` passes no models
- `src/wica_interaction/system.py` — `build_system(config, embodiment)`; each activated definition prepared before the body is entered
- `tests/fakes.py` — `fake_hearing(engine, calls)`, `fake_hand_signs(models)`; `app_config` activates them, taking `asr`, `asr_calls`, `models`
- `tests/test_system.py`, `tests/test_hearing.py` — the call sites; the missing-key test names the real `HearingCapability`; a test that each definition is prepared before the body is entered
- `specs/capability.md`, `specs/app.md`, `specs/asr-bridge.md`, `specs/embodiment.md`, `specs/gesture-input.md`, `specs/session.md`, `specs/testing.md`, `docs/guides/library.md` — the hooks gone, `prepare` described

## Steps

1. `Capability.prepare`; `BuildContext` without the two fields.
2. `HandSignsCapability.prepare` calls `preload_mediapipe()` and `preload_transformers()`; `build_system` calls `prepare` for each activated definition, then enters the body.
3. The two fake subclasses in `tests/fakes.py`, each passing its fake to the real constructor; `app_config` uses them; the tests follow.
4. The specs and the library guide.

## Verification

Lint, format, type check and the fast tier pass. The new test fails without the `prepare` call in `build_system`.
