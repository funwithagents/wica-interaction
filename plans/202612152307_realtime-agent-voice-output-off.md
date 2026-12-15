# The realtime agent, voice output off

**Status:** Todo

Implements `specs/realtime-agent.md` up to step 1 of its "Order of building", and step 2 as a run: the `realtime` agent type with voice output **off**, on the computer body, then on the Reachy Mini in its simulator. It leaves out voice output on (raw audio on a body's speaker), Commands taken while running, reconnection and dictation.

**Not to start before** `specs/realtime-agent.md` is `Stable` and the plan `202612152306_external-agent.md` is `Done`.

## Scope

- `src/wica_interaction/agents/__init__.py`, `agents/realtime/` — new: `agent.py`, `config.py`, `engine.py`, `connection.py`, `huggingface.py`, `playback.py`, `judge.py`, `audio.py`
- The `speech_input` entry's definition — moved from `capabilities/hearing/capability.py` to the core, shared by `hearing` and the agent (`speech_input.py`; settled in `specs/external-agent.md`)
- `pyproject.toml` — the `realtime` extra (`websockets`, `httpx`), the `realtime` entry in `wica_interaction.agents`
- `config.computer-realtime.example.json` — a computer with a `realtime` agent and `speech`; one field per line
- `tests/agents/realtime/` — the scripted server and one test module per source module
- `tests/test_layout.py` — `agents/realtime` imports only the core
- `tests-e2e/test_realtime.py` — the six live points, skipped without a server
- `specs/asr-bridge.md` (the shared entry), `specs/e2e.md` (the new live test), `specs/realtime-agent.md` (what the runs showed)
- `docs/guides/realtime-agent.md` (new), `docs/reference/configuration.md`, `docs/reference/install.md`, `docs/index.md`
- `AGENTS.md` — the map rows for the new modules

## Steps

1. `connection.py` and the scripted server: the protocol, a websocket connection, the server behaviour of "Servers" reproduced.
2. `engine.py`, on the scripted server, with no device:
   - the instructions and their refresh;
   - event items, the window, the gate, reasons;
   - tool calls as Commands, the two built-in tools;
   - replies as text handed to an output Command, each a running execution; a cut and the history's correction.
3. `playback.py`: what is being said, the heard estimate from a speaking rate and the Command's `EffectStart`.
4. `judge.py`: the question, STOP or CONTINUE, over a WICA model built from an `agent`-shaped block.
5. `audio.py`: the microphone read at 16 kHz mono and sent; muting; `mute_while_speaking`.
6. `config.py` and `agent.py`: the settings and their refusals, `needs` and `stands_for`, the `ExternalAgent` subclass over the engine, the `speech_input` capability it brings, `start` and `stop`, `error()`.
7. The Events, with WICA's records: a reaction per response, the reply as an output Command, the dropped trigger. Check the page's panels and the latency view on them.
8. `huggingface.py`: the hosted allocation, its refusal codes.
9. The example config, the docs, the specs, the map.
10. Runs, each written into `specs/realtime-agent.md` with its date:
    - on the computer, against a local server: the six live points; then a spoken exchange with the real microphone and speaker, with and without the echo canceller, barge-in off then on;
    - on the Reachy Mini in its simulator, with the robot's own voice: the first four points.

## Verification

- The fast tests `specs/realtime-agent.md` lists ("Testing").
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- `uv run pytest tests-e2e/test_realtime.py -rs` against a local server, run by hand: it is not in CI.
- The runs of step 10.
