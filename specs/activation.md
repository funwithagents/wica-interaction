---
code:
  - src/wica_interaction/session.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/config.py
  - src/wica_interaction/external_agent.py
  - src/wica_interaction/capabilities/self_setup/capability.py
  - src/wica_interaction/capabilities/self_setup/config.py
  - src/wica_interaction/capabilities/page/capability.py
  - src/wica_interaction/agents/realtime/agent.py
  - src/wica_interaction/agents/realtime/engine.py
  - src/wica_interaction/app/check.py
  - src/wica_interaction/app/main.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/ui.py
tests:
  - tests/test_activation.py
  - tests/test_session.py
  - tests/test_config.py
  - tests/capabilities/self_setup/test_self_setup.py
  - tests/app/test_check.py
  - tests/app/test_app_ui.py
---

# Activation at runtime

**Status:** Implemented

## Purpose

Everything a config activates is activated when the app starts, and stays so until it stops ([capability.md](capability.md)). A capability cannot be turned on in the middle of a conversation, and one that is on cannot be turned off.

This spec makes activation a state that changes while the session runs:

- a capability the session holds is **activated** (on the agent) or **ready** (built, off the agent);
- the session **activates** and **deactivates** one, from code, from the page, or from the agent;
- the agent does it through a capability of its own, **`self_setup`**: two Commands and a catalog of what is ready, in its prompt;
- the config says what is on **at start**, and everything else it lists is ready;
- a **check** reports every problem of a file at once, with the catalog of what it describes.

It holds for WICA's own agent and for an external one ([external-agent.md](external-agent.md)).

## Decided

- **Listed means ready.** Every definition under `capabilities` is checked when the file loads and built once the body is entered, activated or not. One not in `activated` is ready: built, off the agent, its producer not started. The earlier rule, "a definition that is not activated is kept, not loaded", ends.
- **A body builds its whole catalogue.** A body builds every capability of its catalogue that its config can serve. `activated.embodiment.capabilities` says which are on at start; the others are ready.
- **The agent's side is a capability a config activates**: `self_setup`. A file without it runs as before: nothing in the prompt changes, and nothing changes at runtime unless the page or the app's code asks.
- **The catalog is a section of the system prompt**, the `self_setup` capability's own, rewritten when a state changes. Not a World entry.
- **The agent is told of a change it did not make** by a one-shot World entry of `self_setup`.
- **A capability can refuse to be deactivated**, with a sentence. So can the session, for a capability another one requires.
- **Nothing is built, loaded or installed at runtime.** Activation takes what the session already holds. What could not be built at start is **unavailable**, with its reason, for the whole run.
- **One capability of a kind is activated at a time**, at runtime as at start. Activating a second is refused; nothing is swapped silently.
- **Every change runs on the session's loop**, one at a time. A caller on another thread waits for it; a caller on the loop awaits it.
- **A change ends whole.** It runs in a task of the session's: a caller that is cancelled while it waits (the agent cancelling the Command that asked) does not cut the change, which ends, and `on_change` is told. Only `close` cuts one, when it does not end in time; a producer cut while it starts is stopped and its capability is off, and one cut while it stops is off all the same. Nothing shows as on while it is not working.
- **The page can turn a capability on and off.**
- **Activation may come from a file of its own**, which replaces the main file's `activated` block.
- **A change lasts for the run.** No file is written back.

## Words

| Word | Meaning |
|---|---|
| **held** | The session knows the capability: it is built, and is either ready or activated |
| **activated** | Its entries, Commands, guards, section and output are on the agent, and its producer runs |
| **ready** | Held and not activated. Activating it builds nothing |
| **unavailable** | Defined, or in the body's catalogue, and not built: a name and a reason. It cannot be activated in this run |
| **pinned** | Activated and never deactivated: the page, `self_setup`, what an external agent brings |
| **kind** | What "one at a time" compares: the class's `type_name`, else the capability's name. The robot's own `speech` and a `speech` definition are one kind |

These are the "installed", "ready" and "activated" of the design this follows, for capabilities that all run in the app's process: built is ready.

## The session

```python
# src/wica_interaction/session.py
@dataclass(frozen=True)
class Held:
    name: str  # its name in the session: its section's name
    capability: Capability
    activated: bool
    pinned: bool


@dataclass(frozen=True)
class Outcome:
    done: bool
    message: str  # what happened, or why not: one sentence


@dataclass(frozen=True)
class Change:
    name: str
    activated: bool
    by: str  # "agent", "person" or "app"
    at_start: bool = (
        False  # it came with the session's start: a state to show, not news
    )
    held_only: bool = False  # added off, or removed while off: nothing went on or off


class Session:
    unavailable: dict[str, str]  # name → why it could not be built

    def add(
        self,
        capability: Capability,
        *,
        section: str | None = None,
        activated: bool = True,
        pinned: bool | None = None,
    ) -> bool: ...
    def activate(self, name: str, *, by: str = "app") -> Outcome: ...
    def deactivate(
        self, name: str, *, by: str = "app", force: bool = False
    ) -> Outcome: ...
    def remove(self, name: str) -> bool: ...

    async def aadd(self, capability, *, section=None, activated=True) -> bool: ...
    async def aactivate(self, name: str, *, by: str = "app") -> Outcome: ...
    async def adeactivate(self, name, *, by="app", force=False) -> Outcome: ...
    async def aremove(self, name: str) -> bool: ...

    @property
    def held(self) -> tuple[Held, ...]: ...  # in the order added
    def on_change(self, callback: Callable[[Change], None]) -> Callable[[], None]: ...
    def update_instructions(self, name: str, text: str) -> None: ...  # on the loop
```

- **A capability's name in the session is its section's name**: `section`, else the capability's own name. It is unique in the session, where a capability's own name is not: the robot's `speech` is `reachy.speech`, a definition named `speech` is `speech`. `activate`, `deactivate`, `remove`, the catalog and the page use it. `requires` still names a capability by its own name ([capability.md](capability.md), "The unit").
- **`add(..., activated=False)`** holds a capability ready: nothing is registered. `add` as it was, `activated=True`, holds it and activates it; one whose activation is refused is not held, its line in `missing`, as before. A name the session already holds is refused, with its line in `missing`. `pinned` overrides the capability's own: what an external agent brings is added pinned.
- **`activate(name)`** puts a ready capability on the agent: what `add` did, steps 1 to 9 of [session.md](session.md), "The session". It is refused, with a sentence, when:
  - the name is not held, or is unavailable (the sentence gives the reason it could not be built);
  - it is already activated (`done` is true: nothing to do);
  - a capability it requires is not activated: `tracking needs people; turn people on first`;
  - another of its kind is activated: `hearing_cloud is on and is a hearing too; turn it off first`;
  - the external agent does the job of its kind: `the agent hears by itself`;
  - the agent or the World refuses a part of it (a key, a Command or a section name already held, a call the agent does not support): the sentence is the refusal's, and whatever was registered is undone.
- **`deactivate(name)`** takes an activated capability off the agent. It is refused, with a sentence, when:
  - the name is not held;
  - it is not activated (`done` is true);
  - it is pinned: `page cannot be turned off`;
  - an activated capability requires it: `tracking needs people; turn tracking off first`;
  - the capability itself refuses (`refuses_deactivation()`, below), unless `force` is set.
- **Deactivating**, in order:
  1. its producer is stopped, bounded like a teardown step;
  2. its running Commands are cancelled: each execution in the World whose Command is one of its own, its output Command's speech included;
  3. its section is removed, then its guards, its Commands and its entries. History keeps what was observed and the calls that were made;
  4. when it carried the output, the output is cleared, and a fallback takes its place when one is held ("The fallback output");
  5. its effects leave the latency view. Its entries' labels stay, since the transcript still shows what was observed.
- **`remove(name)`** deactivates a capability, with `force`, and forgets it. A pinned one can be removed: it is the app's own decision. It returns whether the session held it.
- **`unavailable`** is filled by whoever builds: `Session.from_config` records there each definition and each capability of the body's catalogue that was not built. An app in code may record its own.
- **A capability whose producer cannot start** is not turned on: the refusal says why, its state on the page is "off, could not start: <why>", and it can be tried again ([session.md](session.md), "`start()`").
- **`on_change(callback)`** is called on the loop after each activation and deactivation, with who asked. On a started session it is also told of a capability added or removed: with `activated` when it was added on or removed while on, and with `held_only` when only what is held changed (added off, removed while off), which `self_setup` puts in its catalog without telling the agent. It returns the call that unsubscribes. `by` is `"agent"` for the agent's Commands, `"person"` for the page, `"app"` for code.
- **`update_instructions(name, text)`**, on the loop, replaces a held capability's instructions and, when it is activated, its section in place: how `self_setup` rewrites its catalog.
- **Before `start()`**, `activate` and `deactivate` work the same way, the producer aside: it starts with the session.
- **Without an agent**, a capability is marked activated or ready and nothing is registered, as `add` does today.

### One loop, one change at a time

- **Every change runs on the session's loop**: `aadd`, `aactivate`, `adeactivate` and `aremove` are coroutines for a caller on the loop, a Command above all. They take one lock, so two changes never interleave.
- **`add`, `activate`, `deactivate` and `remove`** are the same calls for another thread: they run the coroutine on the loop and wait. Called from the loop's own thread they raise a `RuntimeError` naming the coroutine to await: waiting there would block the loop.
- **Registration is therefore always on the loop's thread**, at start and at runtime, where the agent reads what is registered.
- **A change takes effect at the agent's next step**, as a change of output Command already does.

### What `Capability` gains

```python
class Capability:
    description: ClassVar[str] = ""  # one line: what the type gives the agent
    requires: ClassVar[Sequence[str]] = ()  # capabilities that must be activated for it
    pinned: bool = False  # set by a capability that is never deactivated

    def __init__(self, name, description=None, *, requires=None, fallback=None, ...): ...
    def refuses_deactivation(self) -> str | None: ...  # a sentence, or None


@dataclass(frozen=True)
class Fallback:
    output: Voice  # the output Command when no activated capability carries one
    instructions: str = ""  # its own section, there only while it is the output


@dataclass(frozen=True)
class BuildContext:
    session: Session  # the session being built; its agent comes after the capabilities
    ...
```

- **`description` and `requires` are declared on the class**, so a type is listed and checked without being built. The constructor's `description` and `requires` default to the class's; a capability built directly still passes its own. A class a config can define should set `description`; the check reports one that does not.
- **`refuses_deactivation()`** returns a sentence the agent or the person reads, or `None`. It is asked on the loop, and must not block. `hearing` refuses while a dictation runs: `a dictation is in progress; stop it first`.
- **`pinned`** is read when the capability is added.
- **`BuildContext.session`** is what `self_setup` is built over. A capability built from a definition may keep it and use it once the session runs.

### The fallback output

The page provides a text-only `say` when no capability has a voice ([capability.md](capability.md), "`page`"). That was decided once, at build. It now follows what is activated.

- **A capability may carry a fallback**: an output Command for when no activated capability carries one, with its own instructions.
- **The session keeps one output**: the activated capability's that carries one; without one, the fallback of the first activated capability that has a fallback.
- **No fallback while an external agent says the replies itself** (`current_reply_mode` is `"audio"`): neither its Command nor its instructions are given to the agent. Settled again at each switch of body, once the agent has changed body.
- **When the voice is deactivated**, the fallback's output is set and its instructions are added as a section named `<name>.fallback`. **When a voice is activated**, the section is removed and the voice's output set.
- **`PageCapability(fallback=True)`** replaces `PageCapability(has_output=…)`: it always carries the text-only `say` as its fallback, "Your replies are shown as text" as the fallback's instructions, and "Typed text" as its own. The session leaves it out while an external agent plays its replies itself.
- **A second output is still not used**: activating a capability that carries an output while another does leaves its output unused, with its line, as `add` does today. In practice the kind rule refuses a second `speech` first.

### With several bodies

`Held` gains `body`, the body a capability belongs to (`None`: none), and `suspended`, why it is suspended (`None`: it is not). `add(..., body=name)` holds a body's own capability, `add(..., embodiments=names)` one that is for those bodies only. `activate` refuses what cannot run with the activated body, with the reason, and puts a suspended capability back on once its reason is gone; `deactivate` of a suspended one makes it ready. The catalog of `self_setup` lists what is suspended, and the bodies ([embodiment-switch.md](embodiment-switch.md), "The session", "``self_setup``").

## The body's catalogue

- **A body builds every capability of its catalogue its config can serve**, on its first `connect()`, and holds them for its lifetime ([capability.md](capability.md), "Capabilities bound to a body").
- **Its config says which it can serve.** `BodyConfig` gains `unavailable`, a mapping from a catalogue name to why the config cannot serve it: the robot's `speech` with no `tts`, its `people` with face detection off, a NAOqi robot's `people` with people perception off, and `tracking` with them. The robots' configs read it from their bridge's config (a property), so a config built in code says the same as one the loader built.
- **An activated capability the config cannot serve still refuses the file**, as today. One that is not activated is unavailable, with the same words.
- **`tracking` is built when `people` is**, and requires it at runtime: it is activated only while `people` is.
- **A capability that fails while the body connects** (the people input that raises) is unavailable, with its `missing` line as today.
- **Nothing is switched on in the robot for a capability that is ready.** What runs in the robot is its bridge's config: face detection runs when that config enables it, whether `people` is activated or not. The body's switches stay the bridge's.
- **`Embodiment.unavailable`** holds the names it did not build and why, read after `enter()`.
- **`Embodiment.remove_capability(name)`** is the other half of `add_capability`: the body stops holding it, and returns it. A `KeyError` for a name it does not hold. Taking it off the agent is the session's `remove`, done first.
- **`Embodiment.catalogue`** maps each name of the catalogue to its capability class, replacing `provides` and the body-level `requires`. The check lists a body's catalogue without building it from the classes: each one's `description` and `requires` are class attributes, the same ones the built capability carries, so a description is written once, on its class.

## The config

```json
{
  "capabilities": {
    "self_setup": {
      "type": "self_setup",
      "config": {
        "locked": ["hearing"]
      }
    },
    "hearing": { "type": "hearing", "config": { "…": "…" } },
    "speech": { "type": "speech", "config": { "…": "…" } },
    "hand_signs": { "type": "hand_signs", "config": { "…": "…" } }
  },
  "activated": {
    "embodiment": {
      "name": "laptop",
      "devices": ["microphone", "speaker", "camera"],
      "capabilities": []
    },
    "capabilities": ["self_setup", "hearing"]
  }
}
```

Here `hearing` is on at start, and `speech` and `hand_signs` are ready: the agent answers in text until it is asked to speak.

- **`activated` is the state at start.** Its shape does not change.
- **Every definition is parsed when the file loads.** A broken `config` refuses the file whether the definition is activated or not, and so does a `type` nothing installed provides. At launch and in `check`, a definition the check found wrong is taken out first and is only unavailable ([setup.md](setup.md), "The check at launch"); so is one whose class cannot be loaded (its extra not installed), activated or not.
- **A definition that is not activated and cannot run in this file is unavailable, not refused**:
  - it needs a slot the body does not fill, or fills with another kind of device: `needs a camera; embodiment 'laptop' has none activated`;
  - its class is written for another body type: `is for a reachy embodiment`. Its `parse` is not called, since it may read the body's config as that type's;
  - the external agent does the job of its type: `agent 'realtime' does the job of 'hearing' itself`.

  The same definition, activated, refuses the file, as today. The difference is deliberate: a file may hold definitions for several bodies or agents, and only what it turns on must be able to run.
- **A definition of the type of a capability the body's own list activates** is no longer set aside for the run: it is not activated at start, and is ready. It can be activated once the body's own is off. `set_aside` keeps their names, for the log.
- **At most one activated definition of a type for each body**, at start: two of a type, each for bodies of its own, may both be activated ([embodiment-switch.md](embodiment-switch.md), "A definition for some bodies only").
- **A required capability must be activated**: an activated definition whose class requires a capability the file does not activate refuses the file, `'faces' needs 'people' activated`. This closes open question 3 of [capability.md](capability.md).
- **`WicaInteractionConfig`** keeps `capabilities`, the activated definitions in order, and gains `ready`, the other definitions that can run, in the file's order, and `unavailable`, a name and its reason for each that cannot.

### Activation in a file of its own

```
wica-interaction --config my.json --activated on.json
```

- **The file holds what the `activated` block holds**: one object with `embodiment` and `capabilities`.
- **It replaces the main file's block whole.** Nothing is merged: the main file's `activated`, when there is one, is ignored, and may be left out.
- **The rules are the same**, checked against the main file's definitions; a message names the activation file.
- **The loaders take it**: `from_json_file(path, activated=<path>)`, and `from_dict(data, activated=<mapping>)` for a document already read.
- **It is read once, at start.** A change made while running is not written to it.

### The check that reports

```python
# src/wica_interaction/config.py
@dataclass(frozen=True)
class Problem:
    where: str  # a dotted path: "activated.capabilities.hand_signs"
    message: str


@dataclass(frozen=True)
class Listed:
    name: str  # as the session will name it: "hearing", "reachy.people"
    kind: str
    description: str
    needs: tuple[str, ...]  # slots
    requires: tuple[str, ...]
    state: str  # "activated", "ready" or "unavailable"
    reason: str = ""  # why it is unavailable


@dataclass(frozen=True)
class ConfigReport:
    body: str | None  # the body's name and type, None when it could not be read
    devices: Mapping[str, bool]  # each device the body type has, and whether it is on
    capabilities: tuple[Listed, ...]  # the body's catalogue, then the definitions
    problems: tuple[Problem, ...]
    # Each definition whose config extends, by place ("embodiments.naoqi"): its chain, nearest
    # first (specs/configuration.md, "`extends`").
    extends: Mapping[str, tuple[str, ...]] = {}


def config_report(
    data, *, registry=None, activated=None, base_dir=None, source=None
) -> ConfigReport: ...
```

- **It reads what the loader reads and raises nothing**: every problem is collected, each tied to the part of the file it comes from (`file`, `wica`, `agent`, `embodiments.<name>`, `capabilities.<name>`, `activated…`). The loader and the report share one reading of the file, so they cannot disagree: the loader raises the first problem the report would list. The loader stops at the first; `config_problems` keeps returning the shape's problems as sentences.
- **It goes further than the shape**: each definition's `parse` is run, and the body's, so a wrong setting is one more problem and not a stop.
- **It builds nothing and enters no body.** A state is what the file says: a definition that will fail to build (a key unset) is still listed as ready.
- **A body or a capability whose extra is not installed** is a problem naming the extra, not a failure of the check.
- **It reads the resolved file** ([configuration.md](configuration.md), "`extends`"): an `extends` that cannot be resolved is a problem at `<place>.config.extends`, and the only one of that definition, which is not read further: it lacks what the preset was to supply. The rest of the file is still checked.
- **The command**: `wica-interaction check --config my.json [--activated on.json]` prints the body with its devices, then one line per capability (its state, its kind, its description, what it needs, why it is unavailable), then the problems. It exits with 1 when there is a problem, else 0. `wica-interaction --config my.json` keeps running the app.
  - **A block that extends says so**: `Extends: presets/my-mac.json, then naoqi:sim-desktop` under its body, an indented `extends …` under a capability's line, `Agent extends: …` for the agent.
  - **The Machine block**, run first on the resolved file whatever is wrong in it, lists each part's setup items (the extras, the keys, Docker, the images, the models), one line each with its status; a blocker is one more problem ([setup.md](setup.md), "The command"). **`--prepare`** prepares every preparable item first.
  - **`--resolved`** prints the file with every `extends` merged and removed, as indented JSON, instead of the report: what the app will read. It exits with 1, printing the problems instead, when an `extends` cannot be resolved.

## `self_setup`

A capability a config defines, of type `self_setup`, in `capabilities/self_setup/`. It gives the agent the means to change what it has.

| Part | What |
|---|---|
| Commands | `activate_capability(name)`, `deactivate_capability(name)` |
| Entry | `capability_change`: a change the agent did not make |
| Instructions | "What you can turn on and off": the rule, then the catalog |
| Producer | listens to the session's changes |
| Settings | `locked`: names the agent may not change. Empty by default |

- **It is pinned.**
- **The Commands call the session** (`aactivate`, `adeactivate`, `by="agent"`) and return the outcome's sentence. On success the sentence says what the agent now has, from the capability's description: `hand_signs is on: See the hand signs people show.` A refusal is the session's sentence. Neither raises.
- **A locked name is refused by the Command**: `hearing is not yours to turn on or off; the person does it on the page`. The page and the app's code are not bound by `locked`.
- **A name in `locked` that is not a capability of the session**, held or unavailable, is a banner line once the session starts: `locked` names capabilities by their names in the session (`reachy.speech`), which the loader does not know.
- **The catalog** is the end of its section, rewritten with `update_prompt_section` after every change:

  ```
  ## What you can turn on and off

  <the rule: turn one on when the person asks for what it gives; do not turn one off unless asked>

  On, and you can turn them off:
  - hearing: Hear what people say, and take dictation.

  Off, ready to turn on:
  - speech: Speak out loud.
  - hand_signs: See the hand signs people show.
  ```

  A pinned capability, a locked one and an unavailable one are not listed. A list with nothing in it is left out.
- **`capability_change`** is a one-shot entry, like `typed_input`: it wakes the agent, has a time-to-live of 5 s, and `None` renders nothing. It is written for a change whose `by` is not `"agent"`: `The person turned hand_signs off.`, `hand_signs was turned off.` for the app's code. The section asks the agent to take note and stay silent unless there is something to say.
- **Without `self_setup` activated**, the session's calls work all the same: the page's controls, an app's code.

## With an external agent

- **An external agent takes and drops Commands, sections, guards and the output Command while it runs, or refuses.** A call it cannot serve once started raises a `ValueError` saying why, and the activation is refused with that sentence, undone. No type is required to support all of them.
- **`ExternalAgent` gains `cancel_command(call_id)`**, what the session calls to cancel a deactivated capability's running Commands. WICA's own agent has it. The base class does nothing: an agent with no Command of its own running has nothing to cancel.
- **A kind the agent stands for is never activated** ("The session").
- **What the agent brings is pinned**: its own capabilities, added under `agent.<name>`.
- **The realtime agent** ([realtime-agent.md](realtime-agent.md)):
  - a Command registered or removed while it runs is sent as one `session.update` with the tools as they now are;
  - a tool call the server makes for a Command that was removed in between fails as an unknown Command (`failed: unknown command '<name>'`), and the conversation goes on;
  - with text replies, the output Command can be set while it runs: the next reply is said by the new one. With audio replies it still takes none;
  - the reply mode stays settled at start: a voice activated later on an agent that plays its own audio is refused by the kind rule.

## The page

A section **"What the agent can do"** on the Interaction tab, above the debug toggle.

- **One row per capability the session holds or could not build**: its name, what it gives (its description), and its state in plain words: "on", "off", "always on" for a pinned one, "not available: <reason>" for an unavailable one.
- **A tick box per capability that can change**, ticked when it is on. Ticking it turns the capability on, unticking it turns it off (`session.activate` and `deactivate`, `by="person"`).
- **A refusal is shown under the list**, as the session's sentence, and the box goes back to what the state is.
- **The list follows the session**: a change made by the agent or by another tab shows within a tick of the page's timer.
- **The set of rows is fixed when the page is built**: nothing is added to a session from a config after it starts.
- **The other panels follow by themselves**: with `hearing` off its status reads stopped, with `hand_signs` off the Vision readout stops. Their places stay.

## A session from a config

`Session.from_config` ([session.md](session.md), "A session from a config") changes in four places:

1. **Prepare and `before_enter`** run for every definition that can run, activated or ready.
2. **The capabilities built**: the body's whole servable catalogue, from `capabilities()`; every definition that can run, through `from_definition`. One that raises is its line in `missing` and its name in `unavailable`.
3. **Added in this order**: the external agent's own, pinned; the body's activated ones, then the activated definitions, in the order of `activated`; then everything else, ready: the rest of the body's catalogue, then the other definitions.
4. **`unavailable`** is filled from the config's, the body's and the build's.

The prompt of a file that activates everything it defines is the prompt it had: a ready capability adds nothing to it, and `self_setup` is in no committed template but its own.

## A template

`examples/configs/computer-self-setup.json`: the computer, `self_setup` and `hearing` activated, `speech` and `hand_signs` ready. Typed and spoken requests turn the voice and the hand signs on and off.

## What changes in the other specs

Applied with the plan that builds this spec.

| Spec | Change |
|---|---|
| [capability.md](capability.md) | `description` and `requires` on the class, `pinned`, `refuses_deactivation`, `Fallback`, `BuildContext.session`; "`page`" on its fallback; "a definition that is not activated is kept, not loaded" replaced; "Later" and open questions 3 and 4 reduced to what is left |
| [session.md](session.md) | `Held`, `Outcome`, `Change`, the calls of "The session" above, the loop rule; `from_config`; open question 2 closed |
| [configuration.md](configuration.md) | Every definition parsed; `ready` and `unavailable`; the activation file; `config_report`; the rules that change |
| [device.md](device.md) | "What is active": the three rules at runtime, set aside becoming ready |
| [embodiment.md](embodiment.md) | The whole catalogue built, `unavailable`, `catalogue` (name to class), `remove_capability` |
| [reachy-embodiment.md](reachy-embodiment.md), [naoqi-embodiment.md](naoqi-embodiment.md) | What each builds, and what its config cannot serve as unavailable |
| [external-agent.md](external-agent.md) | The calls while running, `cancel_command`, what the agent brings pinned |
| [realtime-agent.md](realtime-agent.md) | Commands and the output Command while running; the two open questions it closes |
| [asr-bridge.md](asr-bridge.md) | `hearing` refuses deactivation during a dictation |
| [app.md](app.md) | The section on the page; `check`; `--activated`; the page's fallback |
| [project.md](project.md) | The `self_setup` entry point; the command's two forms |
| [e2e.md](e2e.md) | The scenario below |
| [testing.md](testing.md) | The fakes that follow |

## Later

- **Idle deactivation**: a capability at rest and unused for a while turned off by the session.
- **Activation and deactivation hooks** on a capability, beyond its producer's start and stop: a view shown and hidden.
- **Building at runtime**: a capability whose key was entered since the start, a definition added to a running session, a setting changed and the capability rebuilt.
- **Devices at runtime**: a device of the body turned on or off, and what was unavailable for want of it becoming ready.
- **A change written back**: to the activation file, or to the main one.
- **The agent asking what exists**: a Command listing what is unavailable and why.
- **A capability that needs the World when built** (a game): the agent built before the capabilities.
- ~~**The body switch**~~. Built: [embodiment-switch.md](embodiment-switch.md). A capability turned on that cannot run with the body in use is **suspended**, with its reason, and back on at the switch that removes the reason; a body's own capabilities are on only while their body is the activated one.

## Testing

Fast tier, over a `FakeEmbodiment` and WICA's scripted `fake` provider.

`tests/test_activation.py`, on a session built in code:

- a capability added ready registers nothing: its Command is not offered, its section is not in the prompt, its producer is not started;
- activated on a running session, its Command is callable at the next step, its section is in the prompt, its producer delivers; deactivated, all three are gone, a later step's prompt has no trace of its section, and history still shows what it observed;
- a Command of its own still running when it is deactivated ends cancelled;
- each refusal with its sentence: an unknown name, an unavailable one, a requirement not activated, a second of a kind, a pinned one, one another requires, one that refuses by itself; `force` passes the last and only the last;
- an activation the World refuses (a key already held) leaves the capability ready, with nothing of it registered;
- the fallback: with the voice deactivated the fallback's `say` is the output and its section is in the prompt; with the voice activated again, neither;
- `activate` from another thread waits for the change; from the loop's thread it raises, and `aactivate` works there; two changes asked at once run one after the other;
- `on_change` is called once per change, with who asked; `remove` forgets a capability, pinned or not; on a started session `on_change` is told of an `add` and of a `remove`, with `held_only` for one that was off;
- an activation whose caller is cancelled ends whole: on, its producer running, `on_change` told; `close` waits for an activation in progress, whose caller gets its answer and whose producer is stopped; one that does not end is cut, its half-started producer stopped, the capability off; a delivery after a capability was turned off is dropped;
- with a fake external agent: its Commands and sections follow; a call it refuses once started refuses the activation with its sentence; a kind it stands for is refused; what it brings is pinned.

`tests/capabilities/self_setup/test_self_setup.py`:

- the catalog lists what is on and what is ready, and neither a pinned, a locked nor an unavailable one; it is rewritten after a change, and the next step's prompt holds the new one;
- a scripted agent calling `activate_capability` gets the sentence, and its next step can call the new Command; `deactivate_capability` the reverse; a locked or unknown name returns the refusal and changes nothing;
- a change made with `by="person"` lands in `capability_change` and wakes the agent; one made by the agent's own Command does not.

`tests/test_config.py`:

- an unactivated definition is parsed: a broken one refuses the file; one that needs a slot the body does not fill, is written for another body type, or is of a type the agent stands for is unavailable with its reason, and the same definition activated refuses the file;
- a definition of the type of an activated body capability is ready, and named in `set_aside`;
- an activated definition whose class requires a capability that is not activated refuses the file;
- the activation file replaces the block, the main file's ignored or absent; its problems name it;
- `config_report`: several problems of one file all reported, each with its place; the catalogue and the definitions listed with their states; a missing extra as a problem.

`tests/test_session.py`, `from_config`: a file with a ready definition gives a session that holds it ready, built, off the agent; a ready definition that fails to build is unavailable with its line; the body's unactivated catalogue is held ready; a file that activates everything gives the first step's prompt it gave before.

Each body's tests: its whole servable catalogue built; what its config cannot serve unavailable with its reason.

`tests/app/test_check.py`: the command's output and exit code for a good file and a file with two problems; a body over a file that extends a preset shows its chain; an `extends` that cannot be resolved is one problem and the definition's other problems are still listed; `--resolved` prints the merged document, and the problem with exit code 1 when it cannot. `tests/app/test_app_ui.py`: the rows and their plain-word states, a tick turning one on, a refusal shown and the box restored.

The realtime agent's tests, on its fake server: a Command registered while running reaches the server's tools and can be called; one removed is gone from them, and a late call to it is answered with the error; the output Command swapped with text replies.

End-to-end tier ([e2e.md](e2e.md)): on the computer, from `computer-self-setup.json`, a typed request to speak is followed by the `speech` capability on and a reply played; a typed request to stop is followed by a reply shown as text.

## Open questions

These are deferrals.

1. **What the agent does with the catalog.** Whether a model turns the right capability on at the right moment, and leaves the others alone, is to be measured on real models, with the framework's benchmark. The rule's wording in the section will follow.
2. **A trigger lost to a deactivation.** A capability deactivated while a step it triggered is in flight leaves that step with an entry that is no longer registered. History renders it from what was captured; whether a step should be dropped instead is left until it is seen.
3. **`locked` for the page.** A capability the person should not turn off from the page either (the voice of a robot on a stand) would need a pin set in the config. Not asked for yet.
4. **The catalog's size.** With many ready capabilities the section grows; a limit, or a search, comes with a store.
