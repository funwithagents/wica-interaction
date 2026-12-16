# The realtime agent

**Status:** Done

Implements `specs/realtime-agent.md`: the `realtime` agent type, an external agent in a package of its own, with voice output **off** (replies through the session's voice) and **on** (the server's audio through the agent's player); a speaker device on the Reachy Mini; the fake server; the end-to-end tests of both modes. It leaves out Commands taken while running, reconnection and dictation.

**Not to start before** `specs/realtime-agent.md` is `Stable`. The plan `202612152306_external-agent.md` is `Done`, on the same branch: both go in one pull request, which merges after the framework's (WICA back on `main` first).

## Scope

New, the package (`src/wica_interaction/agents/__init__.py`, `agents/realtime/`), importing only the core:

- `connection.py` — `Connection`, the websocket one
- `fake_server.py` — the scripted server: in-process behind `Connection`, and as a websocket server run with `python -m`; text, tool-call and audio replies
- `engine.py` — the session logic, with no device
- `playback.py` — what is being said: the heard estimate for a voice; the player and its clock for audio
- `judge.py` — the interrupt judge and its Chat Completions client
- `audio.py` — the microphone read, resampled and sent; muting; `mute_while_speaking`
- `config.py`, `agent.py` — the settings, `RealtimeAgent`
- `huggingface.py` — the hosted allocation, that server's refusal codes

In the core, the bodies and the app:

- `src/wica_interaction/speech_input.py` — new: the `speech_input` entry's key, time-to-live and label, moved from `capabilities/hearing/capability.py`, which imports them back
- `src/wica_interaction/latency.py` — the names of WICA's reaction and Command spans and their attributes made public, for the agent to open the same ones
- `src/wica_interaction/embodiments/reachy/` — `RobotSpeakerDevice` in a `speaker` slot, its sink over the bridge's raw-audio playback; `speaker` among the devices a file may activate
- `src/wica_interaction/app/system.py`, `app/ui.py` — the mute button drives `hearing`'s microphone or the agent's; the agent's `error()` shown with the banner lines
- `pyproject.toml` — the `realtime` extra (`websockets`, `httpx`), the `realtime` entry in `wica_interaction.agents`

Tests:

- `tests/agents/realtime/` — one module per source module, on the fake server in-process; `test_fake_server.py` over a real websocket on a free local port
- `tests/embodiments/reachy/` — the speaker device
- `tests/test_layout.py` — `agents/realtime` imports only the core
- `tests/test_config.py` — the three templates load
- `tests-e2e/test_realtime.py` — the computer: voice output off (points 1 to 4), voice output on (point 1); with `WICA_E2E_REALTIME_URL`, the same and points 5 and 6 on that server
- `tests-e2e/test_reachy.py` — the robot in its simulator: voice output off (point 1, and point 4 with one of the robot's Commands), voice output on (point 1)
- `tests-e2e/test_naoqi.py` — a Nao, voice output off (point 1), on one NAOqi version
- `.github/workflows/ci.yml` — the computer's end-to-end job also runs `test_realtime.py`; the robot's and the Nao's jobs already run the file that holds their new tests. The Nao's test runs on one NAOqi version and skips on the two others (`NAOQI_E2E_SIM_VERSION`)

Configs, specs, docs:

- `config.computer-realtime.example.json` (voice output on), `config.reachy-realtime.example.json` (voice output on), `config.naoqi-realtime.example.json` (voice output off, the robot's own voice) — one field per line; reviewed before they are committed
- `specs/reachy-embodiment.md` (the speaker device), `asr-bridge.md` (the shared entry), `app.md` (the mute button, the agent's error), `latency-view.md` (an external agent's spans and the person's speech as origin), `project.md` (the `agents/` area and its import rule, the extra, the entry), `e2e.md` and `ci.md` (the new tests, the fake server, the variable), `testing.md` (the fake server), `configuration.md` (the robot's `speaker`), `realtime-agent.md` (what the runs showed)
- `docs/guides/realtime-agent.md` (new), `docs/reference/configuration.md`, `docs/reference/install.md`, `docs/guides/embodiments/reachy-mini.md`, `docs/index.md`
- `AGENTS.md` — the map rows for the new modules, the Reachy's row

## Steps

1. **The core moves**: `speech_input.py`; the span names public in `latency.py`. No behaviour change: the fast tier passes unchanged.
2. **`connection.py` and `fake_server.py`**: the protocol, the websocket connection, the fake server in-process with the behaviour of the spec's "Servers" (one response at a time, a refused second request, a cancel, a truncate, tool calls, text-only and audio replies, a cancelled text reply dropped, an injected assistant message), then its websocket form and its loudness-based turns.
3. **`engine.py`**, on the fake server, with no device:
   - the instructions and their refresh;
   - event items, `person_entries` as plain user messages, the window, the gate, reasons;
   - tool calls as Commands, the two built-in tools;
   - a reply as a running execution inside a Command span, said by whatever speaks (next step);
   - the Events and the reaction and Command spans, from the first reply on, not added afterwards.
4. **`playback.py`, voice output off**: the reply's text handed to the output Command, complete when the call returns; a cut cancels the call; the heard estimate (a speaking rate after a fixed lead); the history's correction.
5. **`judge.py`**: the question, STOP or CONTINUE, its client.
6. **`audio.py`**: the resampler; the microphone read and sent; the perception span from "speech stopped" to the transcript's write; muting; `mute_while_speaking`.
7. **`config.py` and `agent.py`**: the settings and their refusals, `needs` and `stands_for` for both modes, `RealtimeAgent` over the engine, the `speech_input` capability it brings, `start` and `stop`, `error()`.
8. **The latency view on it**: a test that the collector builds a record from the agent's spans, the person's speech as origin; and a check that a World event's reaction joins its perception span (the spec's point to verify), fixed in the agent if it does not.
9. **`playback.py`, voice output on**: the player (the speaker's sink, else its output device), real-time playback by reply and its clock; complete when all was played; a cut and its truncate; late audio dropped; the output Command refused.
10. **The Reachy Mini's speaker device**, and its spec.
11. **`huggingface.py`**: the hosted allocation, its refusal codes.
12. **The app**: the mute button, the agent's error on the page.
13. **The end-to-end tests** on the fake server, in the order of the spec's table: the computer's two, the robot's two, the Nao's one. Each config keeps the body's own voice from being heard as a turn.
14. **The three templates, the docs, the specs, the map.**
15. **Runs by hand**, each written into `specs/realtime-agent.md` with its date:
    - on the computer, against a local speech-to-speech server (`WICA_E2E_REALTIME_URL`): the six points with voice output off, then a spoken exchange in each mode with the real microphone and speaker, with and without the echo canceller, barge-in off then on; the same speech transcribed at the device's rate and resampled.

## Verification

- The fast tests `specs/realtime-agent.md` lists ("Testing").
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The end-to-end tests on the fake server run **in CI**, not locally: the robot's need its simulator, which is asked for before any local run, and the Nao's needs the other environment.
- The runs of step 15, by hand: they need a local server.

## Risks

- **The fake server proves the wiring, not the behaviour.** What a model does with the instructions, the event items and the tools, and whether resampled audio is transcribed well, are seen only in the runs of step 15.
- **The end-to-end tests and each body's echo.** The fake server hears by loudness. The computer's room returns the app's voice to the microphone; the simulated robots have their own audio paths. Where a body's voice would be heard as a turn, the test's config uses `mute_while_speaking`.
- **Voice output on was never run on a computer's speaker.** The prototype played it on a simulated robot only.
- **The Reachy's sink sits on the bridge's raw-audio playback**, whose exact call is read from the bridge when step 10 starts; if it does not fit a sink (a stream it wants whole, say), the device adapts it.
- **Spans copied from WICA.** The agent opens spans under WICA's names. A change of those names in the framework breaks the latency view for both agents at the core's one list, where a test pins them.
- **The size.** One package, a body device, five end-to-end tests and three templates in one pull request with the external agent's seam: large to review. The steps are ordered so that it can be cut after step 8 (voice output off, on the computer) if it has to be.

## As built (16 December)

- Steps 1 to 14 are built. Step 15, the runs by hand on a real speech-to-speech server, is not: no local server was at hand. A first run against OpenAI's own Realtime service follows as a spike (the spec's open question).
- Speaker playback is a method of the core's `SpeakerDevice` (`play_stream`), which the Reachy Mini's speaker overrides, rather than the agent's own sink adapter: it is device behaviour, and any body can give it.
- The realtime end-to-end tests are observed through WICA's tester, given the agent's Commands and its voice's name: first written around it, since the tester refused a `Wica` without an agent of its own, then moved onto it once the framework's PR #44 let it follow one. For the tester to see a reaction in flight, the agent emits one prompt per reaction and a record for every reaction, a stand-in trigger for one that has none.
- The computer's end-to-end tests ran on a Mac with one BlackHole cable for microphone and speaker and the room's echo off; CI's runs, with the echo on and the robots' simulators, come with the pull request.
