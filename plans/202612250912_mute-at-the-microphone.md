# The mute at the microphone

**Status:** Done

Implements [specs/device.md](../specs/device.md) ("Muting the microphone") and what follows from it in the other specs it is named in. The mute moves from what listens to the microphone to the microphone itself, so a capability from another package is muted with nothing to implement, and the page's button no longer looks for `HearingCapability`. Deliberately left out: the ASR and Vision panels, which still know `hearing` and `hand_signs`.

## Scope

- `src/wica_interaction/device.py`: `MicrophoneDevice.muted`, `source` in the base class over `capture`, the wrapper giving silence, a subclass overriding `source` refused.
- `src/wica_interaction/embodiments/{computer,reachy,naoqi}/embodiment.py`: `source` becomes `capture`.
- `src/wica_interaction/session.py`: `mute` sets every body's microphones, and a body's again once it is entered; `can_mute`; what muted each capability and the agent goes.
- `src/wica_interaction/capability.py`, `external_agent.py`: `mute` removed.
- `src/wica_interaction/capabilities/hearing/`: `MutableMic` becomes `MicRelay`; `mic` and `mute` leave the capability.
- `src/wica_interaction/agents/realtime/`: `MuteSwitch`, `mic` and `mute` removed; `mute_while_speaking` stays.
- `src/wica_interaction/app/system.py`, `ui.py`: `AppSystem.mic` removed; the button and the status read the session.
- `specs/_overview.md`, `AGENTS.md`, `docs/guides/library.md`, `docs/guides/extending/`: the names that change.
- `tests/`, `tests-e2e/scenarios.py`: the mute tested on the device and through the session, the tests of the removed parts gone.

## Steps

1. The device: `capture`, the wrapper, the refusal; the three bodies and the tests' fakes.
2. The session: the state on the bodies' microphones, `can_mute`.
3. The listeners' own mutes removed: `hearing`, the realtime agent, the two base classes.
4. The page.
5. The docs and the map; the specs back to `Implemented`.

## Verification

- Muted, a capability defined in a test that reads the `microphone` slot and knows nothing of the mute hears silence, before and after a switch.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- Live: the "Muted" scenario on the computer, the Reachy Mini and the NAOqi simulator, and the realtime agent's tests.
