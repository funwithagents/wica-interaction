# Activation at runtime

**Status:** Done

Implements [specs/activation.md](../specs/activation.md): a capability held ready or activated, the session's `activate`, `deactivate` and `remove` on its loop, the body's whole catalogue built, every definition parsed and built, the `self_setup` capability, the page's controls, the activation file and the check that reports, for WICA's own agent and for the realtime one. It leaves out what the spec lists under "Later": idle deactivation, hooks, building at runtime, devices at runtime, a change written back, the body switch.

The spec was reviewed when the pull request was opened (Draft PR #61) and implemented on the same branch.

## As built

- **Step 2**: every call held on a running WICA agent from its loop (registration, removal, sections, guards, the output, `cancel_command`); nothing changed in the framework. WICA's scripted model checks its script against the tools bound at its first call, so the tests let it call a Command activated later (`allow_late_commands`).
- **The catalogue as classes** (after review): `Embodiment.catalogue`, each name with its capability class, replaced `provides`, the body-level `requires` and the planned `describes`. Each body capability declares its `description` and `requires` on its class, so the check and the built capability read the same line, written once.
- **Step 1 came last**: the other specs were brought in line once the code had settled, in the same pull request, so none was left `Updated`.
- **`fake_server.py` needed no change**: it already takes the tools of a later `session.update`.
- **Where the spec moved while building** (recorded in it): `add` takes `pinned`; `Session.update_instructions`; a robot config's `unavailable` read from its bridge's config; a definition whose extra is missing unavailable when not activated; a name in `locked` that is not a capability a banner line, not a refusal; a call to a dropped Command fails as an unknown one; `config_report` takes `source`.
- **The end-to-end scenario** passed against Claude Haiku, Deepgram and phonon on the virtual cable, and the whole computer and realtime tiers with it (17 passed). The robots' tiers were not run.

## Scope

Core:

- `src/wica_interaction/capability.py` — `description` and `requires` on the class, `pinned`, `refuses_deactivation`, `Fallback`, `BuildContext.session`
- `src/wica_interaction/session.py` — `Held`, `Outcome`, `Change`; `add(activated=)`, `activate`, `deactivate`, `remove` and their coroutines; the lock and the loop rule; the fallback output; `unavailable`, `held`, `on_change`; `from_config` building and holding everything
- `src/wica_interaction/embodiment.py` — `unavailable`, `catalogue`, `remove_capability`
- `src/wica_interaction/external_agent.py` — `cancel_command` on `ExternalAgent` and `AgentSetup`
- `src/wica_interaction/config.py` — every definition parsed, `ready` and `unavailable`, class-level `requires` checked, the activation file, `config_report`
- `src/wica_interaction/__init__.py` — the new public names

Bodies, capabilities, agent:

- `src/wica_interaction/embodiments/reachy/config.py`, `embodiment.py` — what the config cannot serve as `unavailable`; the whole servable catalogue built
- `src/wica_interaction/embodiments/naoqi/config.py`, `embodiment.py` — the same
- `src/wica_interaction/embodiments/computer/config.py` — `unavailable`, empty
- `src/wica_interaction/capabilities/self_setup/__init__.py`, `capability.py` — new: `SelfSetupCapability`
- `src/wica_interaction/capabilities/page/capability.py` — `fallback=` in place of `has_output=`
- `src/wica_interaction/capabilities/hearing/capability.py` — `refuses_deactivation` during a dictation; class `description`
- `src/wica_interaction/capabilities/hand_signs/capability.py`, `speech/capability.py` — class `description`
- `src/wica_interaction/agents/realtime/agent.py`, `engine.py`, `fake_server.py` — Commands and the output Command while running; a late call to a removed Command

App:

- `src/wica_interaction/app/system.py` — the page's capability with its fallback; `--activated`; the `check` form of the command
- `src/wica_interaction/app/check.py` — new: the report printed
- `src/wica_interaction/app/main.py` — `load` taking the activation file
- `src/wica_interaction/app/ui.py` — the "What the agent can do" section

Around the code:

- `pyproject.toml` — the `self_setup` entry point
- `examples/configs/computer-self-setup.json`, `examples/configs/README.md`
- `AGENTS.md` — the project map: the two new modules, the rows that change
- `specs/` — the table "What changes in the other specs" of the spec, applied; statuses and `_index.md`
- `docs/` — `reference/configuration.md`, `reference/agent.md`, a guide `guides/turning-capabilities-on-and-off.md`, `guides/library.md`, `index.md`
- `tests/test_activation.py`, `tests/capabilities/self_setup/test_self_setup.py`, `tests/app/test_check.py` — new
- `tests/test_session.py`, `tests/test_config.py`, `tests/test_capability.py`, `tests/test_embodiment.py`, `tests/test_external_agent.py`, `tests/app/test_system.py`, `tests/app/test_app_ui.py`, `tests/capabilities/page/test_page.py`, `tests/capabilities/hearing/test_hearing.py`, `tests/embodiments/reachy/`, `tests/embodiments/naoqi/`, `tests/agents/realtime/`, `tests/fakes.py`, `tests/test_layout.py`, `tests/test_docs.py`
- `tests-e2e/test_computer.py`, `tests-e2e/configs/` — the scenario

## Steps

Each step ends with lint, type check and the fast tier passing.

### 1. The specs

1. Set `specs/activation.md` to `Stable` once reviewed.
2. Apply its table "What changes in the other specs". Each spec edited in a way that needs code goes to `Updated`, in its file and in `specs/_index.md`.
3. Set this plan to `In progress`.

### 2. What the framework does on the loop

Before any code here: confirm, at the pinned commit of `wica`, with a throwaway test on a running `Wica`, called from its loop's thread:

- `world.register` and `world.unregister`, `register_command` and `unregister_command`, `add_prompt_section`, `update_prompt_section` and `remove_prompt_section`, `add_response_guard` and `remove_response_guard`, `set_output_command(fn)` and `set_output_command(None)`;
- a Command that registers another Command while it runs: the new one is offered at the step its completion triggers;
- `agent.cancel_command(call_id)` on a running Command, and how a running execution is read from the World (`agent:command:*`, its Command's name and its state).

What does not hold is fixed in the framework first, as a plan of its own there, and `uv.lock` moved.

### 3. The session: ready, activate, deactivate

1. `capability.py`: the class attributes, `pinned`, `refuses_deactivation`, `Fallback`, the constructor's defaults.
2. `session.py`:
   - the record of what is held (`Held`), replacing the list of `Added`; `capabilities` keeps returning the activated ones with their `deliver`;
   - the coroutines `aadd`, `aactivate`, `adeactivate`, `aremove` under one `asyncio.Lock`; `_wire` and `_unwire` cut out of today's `add` and its undo;
   - the four calls for another thread, and the `RuntimeError` on the loop's thread;
   - the refusals, each with its sentence; the kind rule; `requires` against what is activated;
   - running Commands cancelled at a deactivation, through WICA's agent or the external one;
   - the fallback output and its section;
   - `on_change`, `unavailable`, `held`;
   - `start` and `close` over the activated ones only.
3. `external_agent.py`: `cancel_command`. `tests/fakes.py`: the fake external agent takes the calls while started and can be told to refuse one.
4. `capabilities/page/capability.py`: `fallback=`. `app/system.py`: `PageCapability(fallback=<the agent does not play its own replies>)`.
5. `capabilities/hearing/capability.py`: `refuses_deactivation`.
6. Tests: `tests/test_activation.py` whole; `tests/test_session.py`, `tests/test_capability.py`, `tests/capabilities/page/test_page.py`, `tests/app/test_system.py` following.

### 4. The bodies' catalogue

1. `embodiment.py`: `unavailable`, `catalogue` (name to class), `remove_capability`.
2. `BodyConfig`: `unavailable`. The Reachy Mini's and the NAOqi robot's `parse` fill it for what is not activated and refuse what is, with the same words.
3. Each robot's `connect()` builds every servable capability; `tracking` with `people`; a failure there in `unavailable` with its `missing` line.
4. Tests: each body's own, `tests/test_embodiment.py`.

### 5. The config

1. Every definition parsed; `ready`, `unavailable`, `set_aside`; class-level `requires` checked.
2. `Session.from_config`: prepare and `before_enter` for all that can run; everything built; the order of the spec; `BuildContext.session`.
3. The activation file: `from_dict(activated=)`, `from_json_file(activated=)`.
4. `config_report`, sharing its checks with the loader so the two cannot disagree: the loader raises the first problem the report would list.
5. Tests: `tests/test_config.py`, `tests/test_session.py`. The test that pins each committed template's first prompt must pass unchanged.

### 6. `self_setup`

1. `capabilities/self_setup/`: the class, its settings, its two Commands, its entry, its section and the catalog rewritten on `on_change`.
2. `pyproject.toml`: its entry point. `AGENTS.md` and the spec's frontmatter: the module. `tests/test_layout.py`: the package imports only the core.
3. `examples/configs/computer-self-setup.json`, its line in the folder's `README.md`.
4. Tests: `tests/capabilities/self_setup/test_self_setup.py`; the template loads.

### 7. The realtime agent

1. `engine.py`: `register_command` and `unregister_command` once started, the tools resent by `session.update`; a call for a Command no longer there answered with the error output; the output Command swapped with text replies.
2. `agent.py`: the calls passed through once started; `cancel_command`.
3. `fake_server.py`: tools replaced by a later `session.update`, if it does not already.
4. Tests on the fake server, as the spec lists.

### 8. The page and the command

1. `app/ui.py`: the section, its tick boxes over `session.held` and `session.unavailable`, the refusal line, its refresh on the existing timer. The words on the page are plain; a capability's name is shown as written in the config.
2. `app/check.py` and `app/system.py`: `wica-interaction check --config … [--activated …]`; `--activated` on the running form; `app/main.py`'s `load`.
3. Tests: `tests/app/test_app_ui.py`, `tests/app/test_check.py`.

### 9. End to end, and the documentation

1. `tests-e2e/test_computer.py`: the scenario of the spec, with its config under `tests-e2e/configs/`. Run the computer's tier, and the robots' where their simulators are at hand: their catalogue is now built whole.
2. `docs/`: the config reference (listed means ready, the activation file, `self_setup`, `check`), the agent reference (the two Commands, the entry, the section), the new guide, the library guide (`activate`, `deactivate`, `remove`), the index. `tests/test_docs.py` for the tables that mirror code.
3. Try it by hand on the computer with `computer-self-setup.json`: ask for the voice, for the hand signs, turn them off from the page, read the agent's notice.

### 10. Statuses

Every spec set to `Updated` back to `Implemented`, `specs/activation.md` to `Implemented`, this plan to `Done`, in the files and in both indexes.

## Verification

```
uv run ruff check .
uv run ruff format .
uv run pyright
uv run pytest
uv run pytest tests-e2e/test_computer.py -rs
```

- The fast tier passes, the new files included, and the tests that pin each committed template's prompt and Commands pass without an edit.
- The end-to-end scenario passes with its keys set; the robots' tiers pass where their simulators run.
- `wica-interaction check --config examples/configs/<each>.json` exits with 0.
