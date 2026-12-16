# Embodiment switch

**Status:** Todo

Implements [specs/embodiment-switch.md](../specs/embodiment-switch.md): several bodies in one file, a body defined, ready or activated, a switch planned, checked and applied at once on the session's loop, the capabilities that read a device built once per body and exchanged, the persona as a character and a body's part, the body's `arrive` and `leave` hooks, `switch_embodiment` in `self_setup`, the page's controls, the check's report per body, and an external agent that follows or refuses, the realtime one moving its microphone and its reply mode. It leaves out what the spec lists under "Later": a body kept ready, a capability's own `rebind`, standalone devices, a fallback body, devices at runtime, a switch written back.

The spec is a Draft: it is reviewed before step 2.

## Scope

Core:

- `src/wica_interaction/switch.py` — new: `SwitchPlan` and the pure function that computes it from what a session holds
- `src/wica_interaction/session.py` — `HeldBody`, `Switch`; `add_embodiment`, `add(body=)`, wanted and suspended on what is held; `prepare_embodiment`, `plan_switch`, `switch_embodiment`, `release_embodiment` and their coroutines; `on_switch`; the persona as two parts; `from_config` over several bodies; `close` over every entered body
- `src/wica_interaction/embodiment.py` — `description`, `arrive`, `leave`; entered and exited more than once
- `src/wica_interaction/capability.py` — `BodyConfig` and the contexts where a body is named
- `src/wica_interaction/config.py` — several `embodiments`, a definition's `persona_file`, `activated` in its two forms, the rules per body, `BodyDefinition`, `bodies`, `start`, `unavailable_bodies`, `embodiment(name)`, the report per body
- `src/wica_interaction/external_agent.py` — `refuses_embodiment`, `move`, `stands_for_now`
- `src/wica_interaction/__init__.py` — the new public names

Bodies, capabilities, agent:

- `src/wica_interaction/embodiments/computer/embodiment.py` — its `description`; a second entry (the audio-processing coordinator built again)
- `src/wica_interaction/embodiments/reachy/embodiment.py` — `description`, `arrive`; a second `connect` after a `disconnect`
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — `description`, `arrive`, `leave`; a second `connect`
- `src/wica_interaction/capabilities/self_setup/capability.py` — `switch_embodiment`, `embodiment_change`, the bodies in its section, the suspended heading in the catalog, `locked` naming a body
- `src/wica_interaction/agents/realtime/agent.py`, `engine.py`, `audio.py`, `playback.py` — the microphone exchanged while running; the reply mode as a state, settled at start and at each switch; the player and the "How you speak" section following it; the tools sent once per switch
- `src/wica_interaction/agents/realtime/fake_server.py` — a `session.update` that changes who answers and the reply's form, if it does not take one already

App:

- `src/wica_interaction/app/system.py` — every body constructed; `AppSystem.embodiment` and `display_name` read from the session
- `src/wica_interaction/app/ui.py` — the "Where the agent is" section; the title, the camera view and the panels following the body; the rows of "What the agent can do" over every body
- `src/wica_interaction/app/check.py` — one block per body

Around the code:

- `prompts/character.md` — new; `prompts/computer.md`, `prompts/reachy.md`, `prompts/naoqi.md` reduced to the body's part
- `examples/configs/*.json` — each template naming the character and its body's part; `examples/configs/computer-and-reachy.json` new; `examples/configs/README.md`
- `AGENTS.md` — the project map: `switch.py`, the rows that change, `prompts/`
- `specs/` — the table "What changes in the other specs" of the spec, applied; statuses and `_index.md`
- `docs/` — `reference/configuration.md`, `reference/agent.md`, `guides/personas.md`, `guides/library.md`, a guide `guides/moving-between-bodies.md`, `index.md`
- `tests/test_switch.py` — new
- `tests/test_session.py`, `tests/test_config.py`, `tests/test_activation.py`, `tests/test_embodiment.py`, `tests/test_external_agent.py`, `tests/capabilities/self_setup/test_self_setup.py`, `tests/agents/realtime/`, `tests/embodiments/`, `tests/app/test_system.py`, `tests/app/test_app_ui.py`, `tests/app/test_check.py`, `tests/fakes.py`, `tests/test_docs.py`
- `tests-e2e/test_reachy.py`, `tests-e2e/configs/computer-and-reachy.json` — the scenario

## Steps

Each step ends with lint, type check and the fast tier passing.

### 1. The specs

1. Set `specs/embodiment-switch.md` to `Stable` once reviewed.
2. Apply its table "What changes in the other specs". Each spec edited in a way that needs code goes to `Updated`, in its file and in `specs/_index.md`.
3. Set this plan to `In progress`.

### 2. What is assumed, checked first

Throwaway checks, before any code here:

- on a running `Wica`, from its loop's thread: `set_persona_prompt` takes effect at the next step, and the sections keep their order;
- each body, against its fakes: `enter`, `exit`, `enter` again on one object. What a body cannot do twice (a bridge that does not start a second time) is fixed in step 4, in the body, by building its driver again;
- on the Mac, the computer's microphone and webcam opened while a simulated Reachy Mini is entered (open question 2 of the spec). The answer decides whether step 3's prepare closes the old body's devices first for bodies that share hardware.

What the framework does not do is fixed there first, as a plan of its own, and `uv.lock` moved.

### 3. The session: bodies, the plan, the switch

1. `embodiment.py`: `description`, `arrive`, `leave`, no-ops; `enter` after an `exit`.
2. `session.py`, holding:
   - `HeldBody` and the bodies by name; `add_embodiment`; `enter` naming the starting body;
   - `add(body=)`; a name shared by capabilities held for different bodies; `wanted`, `body` and `suspended` on `Held`; `held` for every body and the activated one;
   - `activate` and `deactivate` setting `wanted`, applied in the activated body;
   - the persona kept as a character and a part per body.
3. `switch.py`: `SwitchPlan`, computed from plain records of what is held (names, kinds, wanted, requires, bodies, who carries an output), so it is tested without a session.
4. `session.py`, acting:
   - `aprepare_embodiment`, outside the lock while it enters, one prepare per body at a time;
   - `plan_switch`;
   - `aswitch_embodiment`, the ten steps of "Applying it", `_wire` and `_unwire` reused, the output settled once, each step after the second bounded and isolated;
   - `arelease_embodiment`; `on_switch`; `on_change` silent during a switch;
   - `arrive` once started; `close` over every entered body, with `leave`.
5. `tests/fakes.py`: a `FakeEmbodiment` that can be entered twice, records its hooks, and is built with chosen slots and catalogue.
6. Tests: `tests/test_switch.py` whole; `tests/test_session.py`, `tests/test_activation.py`, `tests/test_embodiment.py` following.

### 4. The bodies

1. Each body's `description`.
2. The Reachy Mini: `arrive`; `connect` after `disconnect`, its capabilities kept.
3. A NAOqi robot: `arrive` and `leave`; `connect` after `disconnect`.
4. The computer: a second entry.
5. Tests: each body's own.

### 5. The config

1. The shape: several `embodiments`, a definition's `persona_file`, `activated.embodiment` as a name or today's object, `activated.embodiments`.
2. Each body parsed with its own lists; `BodyDefinition` with what is wanted, ready, suspended and unavailable in it; the rules of the spec; the starting body's fields kept where they were.
3. `Session.from_config`: every body constructed and held, its persona part read; the starting one made ready and activated; `embodiments=`. A switch then builds the target's set through `from_definition`.
4. `config_report` and `app/check.py`: the bodies, a state per body.
5. Tests: `tests/test_config.py`, `tests/test_session.py`, `tests/app/test_check.py`. The test that pins each committed template's first prompt passes unchanged at this step.

### 6. The persona

1. `prompts/character.md` written from what the three files share; each body's file reduced to its part. Nothing of a capability's own goes back into either.
2. Every template names both files.
3. The test that pins each template's first prompt: its expected text rewritten once, by hand, and read against the old one for anything lost.

### 7. `self_setup`

1. `switch_embodiment`, `embodiment_change`, the bodies in the section rewritten on `on_switch`, the suspended heading, `locked` over bodies.
2. `examples/configs/computer-and-reachy.json`, its line in the folder's `README.md`.
3. Tests: `tests/capabilities/self_setup/test_self_setup.py`; the template loads.

### 8. The external agent and the realtime agent

1. `external_agent.py`: the three members and their defaults; the session reading `stands_for_now`. `tests/fakes.py`: the fake agent recording `move` and able to refuse a body.
2. `agents/realtime/`: the microphone pump stopped and started on another source, with its resampler and clock; the reply mode held as a state with one function that settles it, called at start and from `move`; the `session.update` for a change of mode; the player exchanged; the agent's own section added and removed; one tools update per switch.
3. Tests: `tests/test_external_agent.py`; `tests/agents/realtime/test_agent.py` and `test_engine.py` on the fake server.

### 9. The page

1. `app/system.py`: `AppSystem` reading the session.
2. `app/ui.py`: the section, its timer reading `session.bodies`, the button calling `switch_embodiment` off the Gradio thread's own loop, the refusal line; the title and views following; the rows over every body.
3. Tests: `tests/app/test_app_ui.py`, `tests/app/test_system.py`.

### 10. End to end and the documentation

1. `tests-e2e/configs/computer-and-reachy.json` and the scenario in `tests-e2e/test_reachy.py`, run on the Mac with the simulator and the virtual cable.
2. The docs: the configuration reference (the new shape, the rules), the agent reference (the Command, the entry), the personas guide (the two files), the library guide (a session with two bodies in code), the new guide, the index.
3. Run the template by hand: by voice, to the robot and back.

### 11. The specs brought in line

1. Each spec set to `Updated` in step 1 read against the code, corrected where the build moved, and set back to `Implemented`; `specs/embodiment-switch.md` to `Implemented`.
2. Where the spec moved while building, recorded here under "As built".
3. This plan to `Done`.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: all pass.
- `tests/test_switch.py` covers every bullet of the spec's "Testing" for it; the realtime agent's tests cover the microphone and both changes of mode.
- A file with one body gives the first prompt and the Commands it gave before step 6, and the same sections after it.
- `uv run pytest tests-e2e/test_reachy.py -rs` on the Mac: the scenario passes, with the rest of the robot's tier. `uv run pytest tests-e2e/test_computer.py tests-e2e/test_realtime.py -rs`: nothing regressed.
- By hand, `computer-and-reachy.json`: "move to the robot", a question answered by the robot, "come back to the computer".

Mark this plan `Done` (here and in [_index.md](_index.md)) only once all pass.
