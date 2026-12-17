# Embodiment switch

**Status:** Done

Implements [specs/embodiment-switch.md](../specs/embodiment-switch.md): several bodies in one file, a body defined, ready or activated, a switch planned, checked and applied at once on the session's loop (the old body deactivated, then the new one activated), the capabilities that read a device rebound to the new body's, a capability activated or suspended, the switch waiting for the Commands it would disturb, the persona as a character and a body's part, the body's `on_activation` and `on_deactivation` hooks, `switch_embodiment` in `self_setup`, the page's controls, the check's report per body, and an external agent that changes body or refuses, the realtime one rebinding its microphone and settling its reply mode again. It leaves out what the spec lists under "Later": a body kept ready, standalone devices, a fallback body, devices at runtime, a switch written back.

## Scope

Core:

- `src/wica_interaction/embodiment_switch.py` — new: `EmbodimentSwitchPlan` and the pure function that computes it from what a session holds
- `src/wica_interaction/session.py` — `HeldBody`, `EmbodimentSwitch`; `add_embodiment`, `add(body=)`, `body` and `suspended` on what is held; `prepare_embodiment`, `plan_embodiment_switch`, `switch_embodiment` (the wait, the rebinds), `release_embodiment` and their coroutines; `on_embodiment_switch`; the persona as two parts; `from_config` over several bodies; `close` over every entered body
- `src/wica_interaction/embodiment.py` — `description`, `on_activation`, `on_deactivation`; entered and exited more than once
- `src/wica_interaction/capability.py` — `rebind`; `BodyConfig` and the contexts where a body is named
- `src/wica_interaction/config.py` — several `embodiments`, a definition's `persona_file`, `activated` in its two forms, the rules per body, `BodyDefinition`, `bodies`, `start`, `unavailable_bodies`, `embodiment(name)`, the report per body
- `src/wica_interaction/external_agent.py` — `refuses_embodiment`, `change_embodiment`, `stands_for_now`
- `src/wica_interaction/__init__.py` — the new public names

Bodies, capabilities, agent:

- `src/wica_interaction/embodiments/computer/embodiment.py` — its `description`; a second entry (the audio-processing coordinator built again)
- `src/wica_interaction/embodiments/reachy/embodiment.py` — `description`, `on_activation`; a second `connect` after a `disconnect`
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — `description`, `on_activation`, `on_deactivation`; a second `connect`
- `src/wica_interaction/capabilities/hearing/capability.py`, `mic.py`, `asr_bridge.py` — `rebind`: another source behind the mutable mic, the engine built again behind the same bridge for another format
- `src/wica_interaction/capabilities/hand_signs/capability.py`, `gesture_input.py` — `rebind`: another feed, the models kept
- `src/wica_interaction/capabilities/speech/capability.py` — `rebind`: another speaker, the section and the voice's description following
- `src/wica_interaction/capabilities/self_setup/capability.py` — `switch_embodiment`, `embodiment_change`, the bodies in its section, the suspended heading in the catalog, `locked` naming a body
- `src/wica_interaction/agents/realtime/agent.py`, `engine.py`, `audio.py`, `playback.py` — the microphone rebound while running; the reply mode as a state, settled at start and at each switch; the player and the "How you speak" section following it; the tools sent once per switch
- `src/wica_interaction/agents/realtime/fake_server.py` — a `session.update` that changes who answers and the reply's form, if it does not take one already

App:

- `src/wica_interaction/app/system.py` — every body constructed; `AppSystem.embodiment` and `display_name` read from the session
- `src/wica_interaction/app/ui.py` — the "The agent's body" section; the title and the camera view showing the activated body; the rows of "What the agent can do" over every body
- `src/wica_interaction/app/check.py` — one block per body

Around the code:

- `prompts/character.md` — new; `prompts/computer.md`, `prompts/reachy.md`, `prompts/naoqi.md` reduced to the body's part
- `examples/configs/*.json` — each template naming the character and its body's part; `examples/configs/computer-and-reachy.json` new; `examples/configs/README.md`
- `AGENTS.md` — the project map: `embodiment_switch.py`, the rows that change, `prompts/`
- `specs/` — the table "What changes in the other specs" of the spec, applied; statuses and `_index.md`
- `docs/` — `reference/configuration.md`, `reference/agent.md`, `guides/personas.md`, `guides/library.md`, a guide `guides/switching-bodies.md`, `index.md`
- `tests/test_embodiment_switch.py` — new
- `tests/test_session.py`, `tests/test_config.py`, `tests/test_activation.py`, `tests/test_embodiment.py`, `tests/test_external_agent.py`, `tests/capabilities/self_setup/test_self_setup.py`, `tests/capabilities/hearing/test_hearing.py`, `tests/capabilities/hand_signs/test_hand_signs.py`, `tests/capabilities/speech/test_speech.py`, `tests/agents/realtime/`, `tests/embodiments/`, `tests/app/test_system.py`, `tests/app/test_app_ui.py`, `tests/app/test_check.py`, `tests/fakes.py`, `tests/test_docs.py`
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
- on the Mac, the computer's microphone and webcam opened while a simulated Reachy Mini is entered (open question 2 of the spec). The answer decides whether bodies that share hardware are switched one after the other;
- what a rebind takes in each library (open question 1): a recognizer's engine replaced behind one `AsrBridge` with its Commands kept; a `GestureInput` given another feed between a stop and a start, its models still loaded; a `TTSEngine` playing through another sink or device;
- the running executions of a Command read from the World on the loop, and seen to end.

What the framework does not do is fixed there first, as a plan of its own, and `uv.lock` moved.

### 3. The session: bodies, the plan, the switch

1. `embodiment.py`: `description`, `on_activation`, `on_deactivation`, no-ops; `enter` after an `exit`. `capability.py`: `rebind`.
2. `session.py`, holding:
   - `HeldBody` and the bodies by name; `add_embodiment`; `enter` naming the starting body;
   - `add(body=)`; `body` and `suspended` on `Held`; a body's own capabilities off and unavailable while another body is activated, and which of them are on kept per body;
   - `activate` refused for what cannot run with the activated body, and resuming a suspended capability whose reason is gone; `deactivate` of a suspended one;
   - the persona kept as a character and a part per body.
3. `embodiment_switch.py`: `EmbodimentSwitchPlan`, computed from plain records of what is held (names, kinds, states, needs, requires, bodies, Commands, who carries an output), so it is tested without a session.
4. `session.py`, acting:
   - `aprepare_embodiment`, outside the lock while it enters, one prepare per body at a time;
   - `plan_embodiment_switch`;
   - `aswitch_embodiment`, the five steps of "Applying it": the wait on the World's running Commands with its timeout and `force`; the old body deactivated then the new one activated with no network wait between them, `_wire` and `_unwire` reused, each rebind isolated (a raise suspends), a capability without `rebind` built again; the output settled once; the bodies' own ends bounded and side by side;
   - `arelease_embodiment`; `on_embodiment_switch`; `on_change` silent during a switch;
   - `on_activation` once started; `close` over every entered body, with `on_deactivation`.
5. `tests/fakes.py`: a `FakeEmbodiment` that can be entered twice, records its hooks, and is built with chosen slots and catalogue; a fake capability that records its rebinds.
6. Tests: `tests/test_embodiment_switch.py` whole; `tests/test_session.py`, `tests/test_activation.py`, `tests/test_embodiment.py` following.

### 4. The bodies and the capabilities

1. Each body's `description`.
2. The Reachy Mini: `on_activation`; `connect` after `disconnect`, its capabilities kept.
3. A NAOqi robot: `on_activation` and `on_deactivation`; `connect` after `disconnect`.
4. The computer: a second entry.
5. `rebind` in `hearing`, `hand_signs` and `speech`, as step 2 found each library allows.
6. Tests: each body's own; each capability rebound to a second device.

### 5. The config

1. The shape: several `embodiments`, a definition's `persona_file`, `activated.embodiment` as a name or today's object, `activated.embodiments`.
2. Each body parsed with its own lists; `BodyDefinition` with what is activated, ready, suspended and unavailable with it; the rules of the spec; the starting body's fields kept where they were.
3. `Session.from_config`: every body constructed and held, its persona part read; the starting one made ready and activated; `embodiments=`; a definition suspended with the starting body built with the first body it can run with.
4. `config_report` and `app/check.py`: the bodies, a state per body.
5. Tests: `tests/test_config.py`, `tests/test_session.py`, `tests/app/test_check.py`. The test that pins each committed template's first prompt passes unchanged at this step.

### 6. The persona

1. `prompts/character.md` written from what the three files share; each body's file reduced to its part. Nothing of a capability's own goes back into either.
2. Every template names both files.
3. The test that pins each template's first prompt: its expected text rewritten once, by hand, and read against the old one for anything lost.

### 7. `self_setup`

1. `switch_embodiment`, `embodiment_change`, the bodies in the section rewritten on `on_embodiment_switch`, the suspended heading, `locked` over bodies.
2. `examples/configs/computer-and-reachy.json`, its line in the folder's `README.md`.
3. Tests: `tests/capabilities/self_setup/test_self_setup.py`; the template loads.

### 8. The external agent and the realtime agent

1. `external_agent.py`: the three members and their defaults; the session reading `stands_for_now`. `tests/fakes.py`: the fake agent recording `change_embodiment` and able to refuse a body.
2. `agents/realtime/`: the microphone pump stopped and started on another source, with its resampler and clock; the reply mode held as a state with one function that settles it, called at start and from `change_embodiment`; the `session.update` for a change of mode; the player exchanged; the agent's own section added and removed; one tools update per switch.
3. Tests: `tests/test_external_agent.py`; `tests/agents/realtime/test_agent.py` and `test_engine.py` on the fake server.

### 9. The page

1. `app/system.py`: `AppSystem` reading the session.
2. `app/ui.py`: the section, its timer reading `session.bodies`, the button calling `switch_embodiment` off the Gradio thread's own loop, the refusal line; the title and the camera view showing the activated body; the rows over every body, a suspended one "paused".
3. Tests: `tests/app/test_app_ui.py`, `tests/app/test_system.py`.

### 10. End to end and the documentation

1. `tests-e2e/configs/computer-and-reachy.json` and the scenario in `tests-e2e/test_reachy.py`, run on the Mac with the simulator and the virtual cable.
2. The docs: the configuration reference (the new shape, the rules), the agent reference (the Command, the entry), the personas guide (the two files), the library guide (a session with two bodies in code), the new guide, the index.
3. Run the template by hand: by voice, a switch to the robot and back.

### 11. The specs brought in line

1. Each spec set to `Updated` in step 1 read against the code, corrected where the build moved, and set back to `Implemented`; `specs/embodiment-switch.md` to `Implemented`.
2. Where the spec moved while building, recorded here under "As built".
3. This plan to `Done`.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: all pass.
- `tests/test_embodiment_switch.py` covers every bullet of the spec's "Testing" for it; the realtime agent's tests cover the microphone and both changes of mode.
- A file with one body gives the first prompt and the Commands it gave before step 6, and the same sections after it.
- `uv run pytest tests-e2e/test_reachy.py -rs` on the Mac: the scenario passes, with the rest of the robot's tier. `uv run pytest tests-e2e/test_computer.py tests-e2e/test_realtime.py -rs`: nothing regressed.
- By hand, `computer-and-reachy.json`: "switch to the robot", a question answered by the robot, "come back to the computer".

Mark this plan `Done` (here and in [_index.md](_index.md)) only once all pass.

## As built

Where the build moved from the spec as reviewed on 16 December, each change recorded in the spec in the same branch:

- **What reads a body's devices must say how it changes body** (decided while building, 17 December): a `Capability` class that declares `needs` implements `rebind`, an `ExternalAgent` class that overrides `needs` implements `change_embodiment`, both checked when the class is defined. The session's fallback of building a capability again from its definition, and "cannot change body", are gone. Reversed after review the same day: both are optional, the session building a capability or an agent again from its definition without them ([202612170752_switch-fallbacks-and-naoqi-wake.md](202612170752_switch-fallbacks-and-naoqi-wake.md)).
- **A capability is rebound whenever the body it reads was entered again**, the one it was built over included: a body opens its devices anew at each entry (the computer's echo canceller is built again in `connect`). The session tracks the body and the entry a capability reads.
- **`speech`'s engine cannot change where it plays**: its `rebind` builds the engine again over the new speaker, behind the same `say`, which reads the engine at call time. `hearing` keeps its recognizer unless the format changes; `hand_signs` reads through a feed whose source changes between a stop and a start.
- **A NAOqi robot is not woken when it becomes the agent's body**: waking makes it stand, and the app never does it on its own (an existing rule of the NAOqi body). It rests when deactivated. `wake_on_activation`, off by default, was added after review ([202612170752_switch-fallbacks-and-naoqi-wake.md](202612170752_switch-fallbacks-and-naoqi-wake.md)). It was removed again the same day: a wake at start belongs to the robot's bridge's own config ([202612170848_release-on-refusal-and-no-app-wake.md](202612170848_release-on-refusal-and-no-app-wake.md)).
- **The external agent**: the session checks the slots `needs` names itself, from the agent's definition; `refuses_embodiment` adds the agent's own reasons. `stands_for_now` returns `None` by default (as at start); the realtime agent does not override it, since in `"auto"` it never stands for `speech`. `ExternalAgentContext.voice` tells `change_embodiment` whether a capability will carry the output Command. An output Command given while the realtime agent speaks in audio is kept for when a switch makes it text.
- **The plan** has `still_suspended` and `done` besides the spec's fields.
- **`add_embodiment`** takes `capabilities=`, the body's own on the first time it is activated (all of them when `None`).
- **A definition suspended with the starting body for a slot it does not fill** is not built until the first body it can run with is made ready; it is listed in `session.unavailable` meanwhile. With one body, a definition set aside for the body's own capability of its kind stays ready, as before.
- **`self_setup`** registers `switch_embodiment` and `embodiment_change` only when the session holds several bodies when it is built: a file with one body gives the same Commands and prompt.
- **The page**: a choice of bodies and one "Use this body" button rather than a button per row; the heading follows the body in use, the browser tab's title stays. `AppSystem.body_in_use` and `body_name` read the session; `embodiment` and `display_name` stay the launched body's, the system being frozen.
- **The persona**: the bodies' parts open with "What you are" (the NAOqi capabilities already have a "Your body" section).
- **Step 1's changes to the other specs** were applied with the code, at the end (step 11), so those specs went from `Implemented` to `Implemented`, never lagging their code on this branch.
- **The end-to-end scenario** is `tests-e2e/test_switch.py`, a module of its own requiring audio only: `test_reachy.py` requires the sim's camera and hand props for every test. It passed on the Mac (BlackHole, the Reachy Mini sim): asked out loud, the agent switched to the robot, whose voice answered, and back. The computer's and the simulated robot's microphones, both on the cable, were open together without trouble (the spec's open question 2).
