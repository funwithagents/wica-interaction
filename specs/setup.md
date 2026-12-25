---
code:
  - src/wica_interaction/setup.py
  - pyproject.toml
  - src/wica_interaction/registry.py
  - src/wica_interaction/session.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/check.py
  - src/wica_interaction/embodiments/computer/setup.py
  - src/wica_interaction/embodiments/reachy/setup.py
  - src/wica_interaction/embodiments/naoqi/setup.py
  - src/wica_interaction/capabilities/hearing/setup.py
  - src/wica_interaction/capabilities/speech/setup.py
  - src/wica_interaction/capabilities/hand_signs/setup.py
  - src/wica_interaction/capabilities/self_setup/setup.py
  - src/wica_interaction/capabilities/hand_signs/config.py
  - src/wica_interaction/capabilities/self_setup/config.py
  - src/wica_interaction/agents/realtime/setup.py
tests:
  - tests/test_setup.py
  - tests/app/test_check.py
  - tests/app/test_system.py
  - tests/app/test_problem_table.py
---

# Setup per type, and the check at launch

**Status:** Implemented

## Purpose

A file can be right and still not run on this machine: an extra not installed, a key variable unset, Docker stopped, a simulator's images never built. Until now each of these was found by trying, after the slow steps: a robot's simulator takes a minute to come up before the agent's missing key shows in the banner, and a simulator whose images are missing fails at the end of its wait.

This spec gives each body, capability and agent type a **setup**: what its config looks like, what it needs, what this machine is missing to run it, and how to prepare it. The app runs every setup **before it builds anything**, and a part that cannot run is not started, with its reason, while the rest comes up.

## Decided

- **The setup is app-setup's module contract, version 1**: seven functions over the type's `config` block, plain data in and out. The libraries already implement it (naoqi-bridge, reachy-mini-bridge, tts-engine, asr-engine, WICA); the app's types implement it the same way, and like them import nothing from app-setup.
- **A setup is a module of its own, found by the type's name**, never part of the class: it must import, and say what is missing, on an install without the type's extra.
- **A type without one gets defaults**: nothing needed, nothing to prepare. The app's own types each have a real one, defining all seven functions, which a test requires.
- **app-setup is a dev dependency**, as it is of every library that implements its contract: the tests run its `check_contract` and `parse_description` on every setup of the app. Nothing under `src/` imports it; `CONTRACT_VERSION` is written here, and a test checks it is app-setup's. `config_schema()` returns app-setup's **description format**, each field with its description, bounds, enum and flags (`x-secret-env`, `x-advanced`), which its Setup page draws as a form. app-setup becomes a run-time dependency of the layer that draws that page, when it exists (its `ui` extra).
- **The helpers live here, one implementation**: the items, the probe's result, the problems re-rooted, and `compose` (a type's contract built from its own part and the libraries' contracts it embeds). They move to app-setup's base when a second user needs them, a store item's setup for one.
- **Setups are checked before any class is loaded**, on the resolved file: a class whose extra is missing cannot be imported, and the setup is what says so.
- **One rule, whichever step finds the problem**: a problem turns off the smallest named part that cannot work without the thing at fault, and the rest runs. A part is a body, one of a body's own capabilities (`reachy.speech`), a capability, or the agent. The check, the load, the build and the start follow it alike, so a key unset costs the same whether the check found it or the start did.
- **What the file turns on is remembered.** What waits for a body that did not start comes on with the first body it can run with. Nothing shows as on while it is not working.
- **The file is refused only when the app cannot tell what its parts are**: a shape that does not hold, a `type` nothing installed provides. Never because a part was blocked: what requires it waits or is unavailable, with the reason, unless another part that is on provides the same thing. What a blocked external agent did the job of is not known, its block being unread, so any capability left without what it requires is then unavailable, not a problem of the file.
- **`check` is about everything the file defines**: it exits with 1 for a part that is wrong and not turned on, which at launch is only unavailable, with no banner line.

## The contract

A setup module has up to seven functions, each taking the type's `config` block as it is after `extends` ([configuration.md](configuration.md), "`extends`"):

| Function | Returns |
|---|---|
| `config_schema()` | the block's description in app-setup's format: `{"contract": 1, "distribution", "title", "schema"}`, the schema an object whose every field has a `description` |
| `required_extras(config)` | the extras this config needs, as requirements (`wica-interaction[naoqi]`) |
| `check_config(config)` | what is wrong in it: `[{"path": <JSON Pointer>, "message": …}]` |
| `check_setup(config, *, base_dir=None)` | what this machine has and lacks: `[{"id", "title", "status", "detail", "preparable", "required"}]` |
| `prepare(config, item, *, on_progress=None, base_dir=None)` | makes one preparable item ready; `ValueError` for another id |
| `options(name, config, *, base_dir=None)` | the choices a field takes from the machine: `[{"value", "label"}]` |
| `probe(config, *, base_dir=None)` | one light, real run: `{"ok", "message", "duration_s"}`, never raising |

An item's `status` is `ready`, `missing` or `unknown` (it could not be looked up); `preparable` says whether `prepare` can make a missing one ready (a model, a simulator's images), else only the person can (an extra, a key, Docker); `required` says whether the part runs without it.

### Found by name

```toml
[project.entry-points."wica_interaction.setup"]
computer = "wica_interaction.embodiments.computer.setup"
reachy = "wica_interaction.embodiments.reachy.setup"
naoqi = "wica_interaction.embodiments.naoqi.setup"
hearing = "wica_interaction.capabilities.hearing.setup"
speech = "wica_interaction.capabilities.speech.setup"
hand_signs = "wica_interaction.capabilities.hand_signs.setup"
self_setup = "wica_interaction.capabilities.self_setup.setup"
realtime = "wica_interaction.agents.realtime.setup"
```

- **One group for every kind**, keyed by type name: a body type and a capability type cannot share a name and both have a setup. The app's own names do not collide.
- **`Registry.setup(name)`** loads the module and returns a `TypeSetup`: the module's functions, each missing one replaced by its default. Loading it imports the module and its parent packages, and nothing of the type's class.
- **A package imports nothing when it is imported.** Each body, capability and agent package's `__init__.py` gives its names on first access (PEP 562 `__getattr__`), so importing `wica_interaction.embodiments.naoqi.setup` does not import naoqi-bridge. `from wica_interaction.embodiments.naoqi import NaoqiEmbodiment` and the entry points still work.
- **A class added from code** (`registry.add_embodiment`) has a setup when its module's package has a `setup` module; else the defaults.

### The defaults

| Function | Default |
|---|---|
| `config_schema` | a free-form block: an object schema with `additionalProperties: true`, in app-setup's format |
| `required_extras` | `[]` |
| `check_config` | `[]`: the class's `parse`, which the loader runs, says what is wrong |
| `check_setup` | `[]` |
| `prepare` | `ValueError` for every item |
| `options` | `[]` |
| `probe` | `{"ok": true, "message": "Nothing to test for this type.", "duration_s": 0}` |

### The app's types

| Type | `check_setup` | Forwards to |
|---|---|---|
| `computer` | the `computer` extra (`sounddevice`, `soundfile`, `cv2`), required: on a machine with no PortAudio, `sounddevice` fails to import and the body is blocked with that reason. Echo cancellation and noise suppression without their extra still degrade at run time (a raw microphone, a banner line), since the contract has no optional extra | — |
| `reachy` | the `reachy` extra (`reachy_mini_bridge`), required; then the bridge's items | reachy-mini-bridge, the whole block |
| `naoqi` | the `naoqi` extra (`naoqi_bridge`), required; then the bridge's items (libqi, the `sim` extra, Docker, the simulator's images for its version) | naoqi-bridge, the `bridge` block, problems' paths under `/bridge` |
| `hearing` | the `asr-engine` package, required (installed with any `asr-*` extra); then the recognizer's items (its extra, its key variable, its model) | asr-engine, the whole block; its schema without `audio_source`, the body's |
| `speech` | the `tts-engine` package, required (installed with any `tts-*` extra); then the voice's items | tts-engine, the whole block; its schema without `player`, the body's |
| `hand_signs` | the `vision` extra (`cv2`, `onnxruntime`, `PIL`), required; the hand detector's two models (about 8 MB) and the HaGRID gesture classifier (about 45 MB), files of `vision-modules`' cache looked up and fetched under the library's own names, URLs and checksums, each item `missing` until downloaded, preparable and **not required** (the first run downloads them) | — |
| `self_setup` | nothing | — |
| `realtime` | the `realtime` extra (`websockets`, `httpx`), required; the variables `server.token_env` and `interrupt_judge.api_key_env` name, each required when named | — |

- **An extra's item tries the imports** of its modules, as the contract asks, so a broken install shows too. What it imports stays loaded for the build that follows, which would import it anyway.
- **A setup never imports its type's class.** The settings a parser reads live in a module of their own (`capabilities/hand_signs/config.py`, `capabilities/self_setup/config.py`), so reading a block imports nothing of the capability. When a part's extra is missing, its `check_config` is not called: its parser may need that extra, and the missing extra is the reason (the libraries' setups return no problem then either).
- **`check_config` is the type's own parser**: `computer`'s config, `HandSignsConfig`, `self_setup`'s `parse`, the realtime agent's `parse_settings`; what it refuses is a problem at `""`. A test checks each schema's defaults are its parser's.
- **Every item is one the contract accepts**: `ready`, `missing` or `unknown`; one not required is preparable. `item` refuses the others, and a test checks every item of every setup on every template.
- **`probe`**: forwarded by the wrapping types; `hand_signs` loads the detector and the classifier and releases them; `computer` reads one frame from its camera when one is configured; `realtime` resolves its server's address and says which (`ok` when it has one). Nothing at launch calls `probe`.

**WICA's own agent** is checked through WICA's setup on the `wica` block: its key variable, its provider's extra.

### A body's own capabilities

A body runs without some of its own capabilities, and one block of its config may be about one of them only: the Reachy Mini's `tts` is its voice. Such a body's setup module names them, beside the contract's functions:

```python
MEMBERS = {"speech": Member(at="tts", library="tts_engine.setup")}
```

The check takes the block at `at` out of the body's, asks the body's setup about the rest, and asks the library's setup about the block as a part of its own, `<body>.<capability>`, its problems' paths under `at`. While the body's extra is missing the member is not checked: its library comes with it. `--prepare` prepares its items like any other's.

### Composing a type's contract

A type that wraps a library builds its contract with `compose(title, own=…, embedded=[Embedded(…)])`, as app-setup's contract describes composition:

| `Embedded` field | What it is |
|---|---|
| `at` | the key of the library's block in the type's; `None` when the type's block is the library's, whole |
| `library` | the library's setup module, by name, imported on first use |
| `extra`, `imports` | the app's extra that brings the library, and its modules: its item comes first, and while it is missing the library's setup is not imported |
| `presence` | the item of what brings the library, when it is not one of the app's extras (`speech`: tts-engine installed with any `tts-*` extra) |
| `drop` | properties of the library's schema the type does not take (the body's microphone in a recognizer's block) |
| `description` | the block's description in the type's schema; required with `at` |

The composed contract places the library's schema at `at`, re-roots its problems there, lists its items after the gate's, hands an id the library's `check_setup` returned to the library's `prepare`, and asks the own part first for options and the probe. `reachy`, `hearing` and `speech` embed a library whole; `naoqi` has its own part (`voice`, `microphone`) and embeds naoqi-bridge's at `bridge`.

## The check at launch

```python
# src/wica_interaction/setup.py
@dataclass(frozen=True)
class ComponentCheck:
    component: str  # "laptop", "hearing", "agent"
    type: str
    problems: tuple[dict[str, Any], ...]  # check_config's
    items: tuple[dict[str, Any], ...]  # check_setup's, and the persona file's
    notes: tuple[
        str, ...
    ]  # what the app notes beside: a body's part of the persona unreadable

    @property
    def blocker(self) -> str | None: ...  # why the part cannot start, or None
    @property
    def warnings(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class MachineCheck:
    components: tuple[ComponentCheck, ...]

    @property
    def blocked(self) -> Mapping[str, str]: ...  # component -> why


def check_machine(
    document, *, base_dir, registry=None, source=None
) -> MachineCheck: ...  # the resolved file; source named in the hint
```

**A setup that cannot be loaded** (its module raises on import, two packages declare its name) blocks its part, the reason naming it; the check goes on with the others. So does a `config` that is no object.

**The block is read before the machine.** `check_config` is asked first, and what it says is the reason even when `check_setup` then raises on a block it cannot read. A missing extra comes before both: the parser may need it.

**What is checked**, on the file read and its `extends` resolved, **before any class is loaded**: every body the file defines, every capability definition, and the agent: the external agent's type, else WICA's setup on the `wica` block, plus the persona file, which must exist and be readable, as UTF-8 text to its end (an item, required). A body's own part of the persona that cannot be read is a note on that body, a warning: the session goes on without it. Each through its type's setup, on its block, `base_dir` the config file's folder. A setup that raises is a blocker for its part, naming the setup.

**A blocker**, for one part:
- a problem from `check_config`;
- a **required** item that is `missing`. The reason is the item's `title` and `detail`; for a preparable one (a simulator's images: the part cannot start until they are built), it adds `run: wica-interaction check --prepare --config <the file>`.

**A warning**: an item not required that is `missing` (a model the first run downloads), an `unknown` one, and a note. `wica-interaction check` lists them with each part, and still exits 0.

**A class that cannot load is blocked too.** Before reading the file, the loader tries each installed type it names: one whose class fails to import (a broken install the setup did not see, a type with no setup) is blocked like the others, its import error the reason, and `check` lists it as a problem (`load.<name>`). Only an unknown type, or one two packages declare, refuses the file.

**A blocked part the file does not turn on**, a body other than the starting one included, is unavailable with its reason, and has no line: the page lists it folded under the banner ([app.md](app.md), "The banner").

**What follows**: the file is loaded with the blocked parts taken out (`WicaInteractionConfig.from_json_file(..., blocked=…)`, [configuration.md](configuration.md)), so no blocked class is ever looked up; then the session ([session.md](session.md)):

| Part blocked | What happens |
|---|---|
| the starting body | not held: the session runs with no body, nothing switches to it, and its row gives the reason; what needs nothing of a body (the page, `self_setup`) is on; what the file turns on and needs a body waits, with the reason (`needs a device of reachy, which cannot start: …`), and comes on with another body that can run it; an external agent, which takes its microphone, is blocked with it; its line `<body>: <reason>` |
| another body | unavailable for the run, with the reason; a switch to it is refused with it. What only it could run is unavailable, naming it |
| a body's own capability (`reachy.speech`) | its block and its place in the body's list taken out: the body runs without it, the page showing the replies when it was the voice; unavailable, with the reason; its line `<body>.<capability>: <reason>` |
| a capability definition | not built: unavailable, with the reason; its line `<name>: <reason>` |
| the agent | not built, its block not read: `Agent: <reason>`; the page opens with no agent |

- **Logged before any slow step**: each blocker at ERROR, each warning at WARNING, under the part's component ([logging.md](logging.md)), then `Machine checked in 0.4 s: 1 part blocked, 2 warnings`.
- **The banner** carries each blocker line, as it carries a build failure.
- **What only trying finds** stays where it was: a robot that does not answer, a key set but wrong, a server that refuses. A capability whose start fails is turned off with its reason ([session.md](session.md)). A recognizer that retries its server in the background reports no failure to the app, and still shows as on. A body or a capability that did not start this way can be tried again from the page ([embodiment-switch.md](embodiment-switch.md), "The page"); one the check blocked needs its cause fixed and a restart.

## The command

`wica-interaction check --config my.json` adds, after the capabilities, a **Machine** block: each part with its items, one line each: `ready`, `missing` or `unknown`.

```
Machine:
  naoqi (naoqi)
    ready      the naoqi extra
    ready      libqi (qi)
    missing    NAOqi 2.1 images — not built yet: run wica-interaction check --prepare
  hand_signs (hand_signs)
    ready      the vision extra
    missing    Gesture classifier model — not downloaded yet: the first session downloads it (optional)
```

- **The machine first**, on the resolved file, whatever is wrong in it: the report then reads each blocked part as unavailable, so a missing extra is a line saying what to install, not the file refused.
- A blocker is listed with the problems (`machine.naoqi: …`), and makes the exit code 1.
- **`--prepare`** runs `prepare` for every preparable item of the parts the file defines, required or not, printing each progress message as it comes, then the report. A part whose block is wrong is not prepared. It exits with 1 when an item could not be prepared.
- `--resolved` is unchanged.

## Testing

`tests/test_setup.py`:
- **conformance**: `check_contract` on the setup of each type this package declares (its own entry points, not a list), over the templates' blocks and an example per voice and recognizer whose required fields have no default; every item of every setup on every template as the contract has it; `CONTRACT_VERSION` app-setup's; each schema's defaults its parser's;
- **a setup that cannot load** blocking its part, the check and `prepare_machine` going on; **a missing extra** as the reason when the parser would fail without it; **reading a block** (`config_schema`, `check_config`) importing no capability module, in a subprocess; the starting body's reason given to what needs it;
- **before the classes**: a capability and a starting body whose classes raise on import, each blocked by its setup, the file loading with the rest (the body stood in for), the check's report reading them as unavailable; and without a setup saying so, the class's import error blocking its part all the same, for a capability, a body and an external agent;
- the lookup: a type's setup found by name without importing its class (a fake package whose class module raises on import); a type with none gets every default; a module with some functions keeps them and gets defaults for the others;
- each app type has a setup module listed in the group, and every function of the contract answers on its committed template block;
- importing each body, capability and agent package imports none of its libraries (`sys.modules` checked in a subprocess);
- the forwarding: `naoqi`'s problems under `/bridge`, the extra checked first and the library not imported while it is missing; `hand_signs`'s models preparable and not required, the extra required, and `prepare` fetching exactly the files the detector and the classifier load; `realtime`'s variables required only when named; `computer` needing nothing to start (its audio processing degrades at run time) and its parser as `check_config`;
- `check_machine`: a required missing item blocks its part only; a missing required one that is preparable blocks with the `--prepare` hint; a non-required one warns; a setup that raises blocks its part; the persona file missing blocks the agent.

`tests/app/test_system.py`: `build_system` with a blocked capability, a blocked body and a blocked agent: each absent with its line, the rest up; the starting body not entered.

`tests/app/test_problem_table.py`: one file per problem (a body's, its voice's, a capability's, the agent's: an unknown field, a wrong value, a block of the wrong shape, an unknown provider, a key unset), each through `check` (one problem, naming the part), the launch (that part off with its reason, everything else on, one line) and a switch to another body; the same faults found at start, with no check, turning off the same part; a body unreachable at launch started from the page, everything the file turns on back and its line gone; each part of each template blocked in turn, no file refused.

`tests/app/test_check.py`: the Machine block, a blocker as a problem and exit code 1; `--prepare` calling `prepare` for each preparable item.

## Later

- **The page showing each part's items**, with Prepare and Test buttons: the page-first step, over the same `MachineCheck`.
- **A setup run in another environment** (a store item's), through a runner that takes the config as JSON and returns the items as JSON.
- **The editor schema** of the whole file, assembled from each type's `config_schema`.
- **A problem's full place.** A setup's problem paths are relative to its part's block (`/bridge/backend`); the page will name the place in the file (`embodiments.naoqi.config.bridge.backend`), prefixing them with the part's.

## Open questions

1. **Preparing at launch.** A required preparable item blocks its part and asks for `--prepare`. Preparing it at launch instead (a simulator's images take minutes to build) is left until the page can show the progress.
