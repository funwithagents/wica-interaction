# Capabilities bound to a body

**Status:** Todo

Implements [specs/capability.md](../specs/capability.md) ("Capabilities bound to a body") and the six specs it updates: [device.md](../specs/device.md) ("What is active"), [embodiment.md](../specs/embodiment.md), [reachy-embodiment.md](../specs/reachy-embodiment.md) ("`ReachyEmbodiment`"), [session.md](../specs/session.md), [configuration.md](../specs/configuration.md), [app.md](../specs/app.md). It delivers a body that holds its capabilities (`add_capability`, `capabilities()`), the robot adding its own through that call, and a capability another package writes for one body type, defined in a config or added in code, without touching the body's code. It leaves out any new capability (face recognition is the first expected user, in a later change), `remove_capability`, a capability added to a body a running session already holds, and the body switch.

## What changes for the agent

Nothing: for each committed template, the Commands, the World entries, the prompt and the banner lines are the same.

## Scope

The core:

- `src/wica_interaction/capability.py` — `Capability.embodiment` (the body type a class is written for, by type name), the `before_enter` classmethod, `BuildContext.embodiment_of(kind)`
- `src/wica_interaction/embodiment.py` — `add_capability`, and `capabilities()` returning what was added
- `src/wica_interaction/config.py` — a definition written for another body type refused before its `parse`
- `src/wica_interaction/session.py` — `from_config` runs each `before_enter` before the body is entered and adds a definition written for the body to the body; `add` starts the producer on a started session

The robot:

- `src/wica_interaction/embodiments/reachy/embodiment.py` — `bridge` and `config` public, the bridge built on first read; `connect()` adds each capability it built with `add_capability`; `RobotSpeechCapability` sets `embodiment`
- `src/wica_interaction/embodiments/reachy/robot_control.py`, `people.py` — the three classes set `embodiment = "reachy"`

Tests:

- `tests/fakes.py` — `FakeEmbodiment` adds its capabilities with `add_capability`; a scripted capability class written for the fake's type, recording its `before_enter` call
- `tests/test_embodiment.py`, `tests/test_capability.py`, `tests/test_config.py`, `tests/test_session.py`, `tests/app/test_system.py` — the new rules
- `tests/embodiments/reachy/test_embodiment.py` — the bridge's surface; a capability added from outside

Docs and the map:

- `docs/guides/library.md` — a capability for one body: `embodiment`, `add_capability`, `embodiment_of`, `before_enter`
- `docs/reference/configuration.md` — the rule that refuses a definition written for another body type
- `AGENTS.md` — the rows of `capability.py`, `embodiment.py`, `session.py`, `config.py` and `embodiments/reachy/embodiment.py`

## Steps

1. **The capability's new members** (`capability.py`):
   - `embodiment: ClassVar[str | None] = None`;
   - `before_enter(cls, settings, embodiment)`, an `async` classmethod doing nothing;
   - `BuildContext.embodiment_of(kind)`: the body when it is an instance of `kind`, else a `LookupError` naming the body's class and the one asked for;
   - a module-level helper `written_for(capability_type, body_type) -> bool`: no `embodiment`, or it is the `type_name` of a class in the body type's MRO. The loader and the body both use it.
2. **The body holds capabilities** (`embodiment.py`): a `_capabilities` list; `add_capability(capability)` refusing, with a `ValueError`, a name already held and a capability whose class is not `written_for` this body's class; `capabilities()` returning the list as a tuple. No restriction on when: the robot adds during `connect()`, an app once the body is entered.
3. **The loader** (`config.py`): for each activated definition, before its `parse`, refuse one that is not `written_for` the body type, with `capability '<name>' is for a <bound> embodiment; embodiment '<body>' is a <type>`.
4. **The session** (`session.py`):
   - `from_config`: after `prepare` and once the body is constructed or taken, run each definition's `before_enter(settings, body)` on the loop, in order; a raise is `<name>: <why>` and that definition is kept out of the build; then `enter`;
   - `_build`: a built definition whose class sets `embodiment` is added to the body (`add_capability`, a `ValueError` being its banner line) and its section named `<body>.<name>`;
   - `add`: track a `_started` flag set by `start()`; when it is set, start the added capability's producer on the loop exactly as `start()` does (a raise logged, the capability kept).
5. **The robot** (`embodiments/reachy/`):
   - `config` and `bridge` properties on `ReachyEmbodiment`, the bridge built on first read when none was injected (the injected one in the tests is already built outside the loop, which shows construction there is sound); `connect()` starts `self.bridge`;
   - `connect()` adds each capability it built with `self.add_capability(…)`, in place of keeping its own tuple; the class's `capabilities()` override goes;
   - `RobotSpeechCapability`, `RobotControlCapability`, `TrackingCapability` and `PeopleCapability` set `embodiment = "reachy"`.

   A robot entered twice would add its capabilities twice: `disconnect()` empties what `connect()` added. Check what the base class should own of that (clearing in `exit()`), against a capability an app added once and expects to keep.
6. **The fakes** (`tests/fakes.py`): `FakeEmbodiment` gets a `type_name`, and adds what it builds with `add_capability` in its `connect()`. A scripted class written for that type records the body its `before_enter` was given and whether the body was connected by then.
7. **The tests**, per spec "Testing" section: `capability.md` (a body holding what is added, the two refusals, the bound definition from the file's load to the agent, `embodiment_of`, a `before_enter` that raises), `device.md` (rule 3 in `test_config.py`, the base class in `test_embodiment.py`), `session.md` (the producer on a started session, `from_config`'s order and the body holding the definition), `reachy-embodiment.md` (the bridge readable before `enter()`; a capability written for `reachy` registering a face detector in `before_enter` on the `fake` backend with `detector: "custom"`). That last test is also the check that a detector registered before `start()` is the one the bridge runs.
8. **The docs and the map**: `docs/guides/library.md`, `docs/reference/configuration.md`, the `AGENTS.md` rows. `tests/test_docs.py` and `tests/test_project_map.py` pass.
9. **The statuses**: the seven specs back to `Implemented` (file and [specs/_index.md](../specs/_index.md)), this plan `Done` (file and [_index.md](_index.md)).

## Outside this repository

Nothing: `body.capabilities()` keeps its meaning and gains what is added to the body, and `Session.from_config` is unchanged for a config with no bound definition.

## Verification

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: all pass.
- The template tests of `tests/app/test_system.py` (the first step's prompt and the registered Commands, per committed template) pass unchanged: proof that the agent sees the same thing.
- `uv run pytest tests-e2e -rs` on the robot's scenarios, where the keys and the sim are available.
