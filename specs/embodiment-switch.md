---
code:
  - src/wica_interaction/session.py
  - src/wica_interaction/switch.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/config.py
  - src/wica_interaction/external_agent.py
  - src/wica_interaction/capabilities/self_setup/capability.py
  - src/wica_interaction/agents/realtime/agent.py
  - src/wica_interaction/agents/realtime/engine.py
  - src/wica_interaction/agents/realtime/audio.py
  - src/wica_interaction/embodiments/reachy/embodiment.py
  - src/wica_interaction/embodiments/naoqi/embodiment.py
  - src/wica_interaction/app/check.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/ui.py
tests:
  - tests/test_switch.py
  - tests/test_session.py
  - tests/test_config.py
  - tests/test_embodiment.py
  - tests/test_external_agent.py
  - tests/capabilities/self_setup/test_self_setup.py
  - tests/app/test_check.py
  - tests/app/test_app_ui.py
---

# Embodiment switch

**Status:** Draft

## Purpose

A session has one body, chosen by the file and entered once ([embodiment.md](embodiment.md)). The agent cannot leave it: going from the computer to a robot is stopping the app and starting it with another file, and the conversation is lost.

This spec lets the agent change body while the session runs:

- a file **defines several bodies** and says which one the agent starts in;
- a body is **defined**, **ready** or **activated**: it is made ready first, while the agent is still where it was;
- a switch is **planned, checked, then applied at once**: the plan says what leaves, what arrives, what follows and what is suspended, and a plan with a problem changes nothing;
- the capabilities that read a device **follow the agent**: `hearing` on the new body's microphone, `hand_signs` on its camera;
- the persona is **a character and the body's own part**, the second replaced at a switch;
- the switch is asked from code, from the page, or by the agent (`switch_embodiment`, in `self_setup`);
- an external agent follows a switch, or refuses it.

The agent's history is untouched: it is the same conversation in another body.

It is built on activation at runtime ([activation.md](activation.md)): a switch is a set of deactivations and activations, applied together.

## Decided

- **One activated body** stays the rule. Several may be defined; one more may be ready for the time of a switch.
- **A body is entered on demand.** Only the body the agent starts in is entered at start. Another is entered when it is prepared, and exited once the agent has left it.
- **Ready comes before activated, for a body as for a capability.** A ready body is entered (connected, its devices open) and everything the agent will have in it is built. Nothing of it is on the agent.
- **The new body is ready before the old one is left.** A body that cannot be entered costs nothing: the agent is still in the old one, with its voice, and reads why.
- **A switch is a plan, checked before anything changes.** The plan is computed from what the session holds for both bodies. With a problem in it, the switch is refused with a sentence. Without one, it is applied in one go, under the session's lock.
- **A capability is built over one body's devices.** A definition that needs a slot is built once for each body that fills it, and each body keeps its own. At a switch the session exchanges one for the other under the same name. Nothing is rebound inside a capability.
- **What a capability needs decides whether it follows.** One that needs no slot and no body is untouched by a switch. One whose slot the new body does not fill, or whose kind the new body's own capability holds, is **suspended**: it stays wanted, and is on again in a body where it can run.
- **What is on is remembered per body.** A body's own capabilities come back as they were when the agent left it; the first time, as the file says.
- **The activation block names the starting body and holds each body's lists.** Today's form, one object, stays valid for a file with one body.
- **The persona is two files**: the top-level `persona_file`, the character, shared by every body; and a `persona_file` in a body's definition, that body's part. A file with one body and one persona file runs as before.
- **The agent switches through `self_setup`**: one more Command, `switch_embodiment(name)`, and the bodies listed in its section.
- **The agent is told of a switch it did not make**, by a one-shot World entry of `self_setup`.
- **A body has two hooks, `arrive` and `leave`**, apart from `connect` and `disconnect`: what it does when the agent comes in and when it goes.
- **An external agent follows or refuses.** It is asked before the switch; its answer is part of the plan.
- **A switch lasts for the run.** No file is written back.

## Words

| Word | Meaning |
|---|---|
| **defined** | The body is in the file, checked, and not entered |
| **ready** | Entered, and its set built. The agent is not in it |
| **activated** | The body the agent is in: `session.embodiment` |
| **unavailable** | Defined and cannot be entered in this run: its extra is not installed. A name and a reason |
| **a body's set** | The capabilities held for that body: its own catalogue, the definitions written for its type, and the definitions that need one of its slots, built over its devices |
| **wanted** | A capability someone turned on: the file at start, then the agent, the person or the app. It is activated when the body the agent is in lets it run |
| **suspended** | Wanted, and not activated in this body, with a reason |
| **switch** | The agent leaving one body for another: one plan, applied at once |

## The config

```json
{
  "persona_file": "../../prompts/character.md",
  "wica": { "…": "…" },
  "embodiments": {
    "laptop": {
      "type": "computer",
      "persona_file": "../../prompts/computer.md",
      "config": { "…": "…" }
    },
    "reachy": {
      "type": "reachy",
      "persona_file": "../../prompts/reachy.md",
      "config": { "…": "…" }
    }
  },
  "capabilities": {
    "self_setup": { "type": "self_setup" },
    "speech": { "type": "speech", "config": { "…": "…" } },
    "hearing": { "type": "hearing", "config": { "…": "…" } },
    "hand_signs": { "type": "hand_signs", "config": { "…": "…" } }
  },
  "activated": {
    "embodiment": "laptop",
    "embodiments": {
      "laptop": {
        "devices": [
          "microphone",
          "speaker",
          "camera"
        ],
        "capabilities": []
      },
      "reachy": {
        "devices": [
          "microphone",
          "camera"
        ],
        "capabilities": [
          "speech",
          "robot_control",
          "people",
          "tracking"
        ]
      }
    },
    "capabilities": [
      "self_setup",
      "speech",
      "hearing",
      "hand_signs"
    ]
  }
}
```

Here the agent starts in the laptop, speaking with the defined `speech`. In the robot it speaks with the robot's own voice, the defined `speech` suspended; `hearing` and `hand_signs` follow it onto the robot's microphone and camera.

### `embodiments`

- **One definition or more.** The rule "exactly one" goes.
- **A definition gains `persona_file`**, beside `type` and `config`: the body's part of the persona ("The persona"). Optional. Any other key is still refused.
- **Each body is parsed by its class**, as today, with its own activated devices and capabilities.
- **A body whose class cannot be loaded** (its extra is not installed) refuses the file when it is the starting body, as today. Another one is **unavailable**, with the reason: it cannot be switched to in this run.

### `activated`

- **`embodiment` is the name of the body the agent starts in.**
- **`embodiments` holds, per body, its `devices` and its `capabilities`**: the devices that are on in it, and which of its catalogue is on the first time the agent is in it. A body left out has nothing on. A list left out is empty.
- **Today's form stays valid**: `embodiment` as an object with `name`, `devices` and `capabilities` is that body's entry and the starting body in one. A file may use it and add `embodiments` for the other bodies. A body given both ways is refused.
- **`capabilities` is one list for every body**: the definitions that are wanted. Each is on in the bodies where it can run.
- **The activation file** ([activation.md](activation.md), "Activation in a file of its own") holds the block in either form.

### Rules

Each body is checked as the one body is today ([configuration.md](configuration.md), "Rules"). What changes:

| Rule | Why |
|---|---|
| `embodiments` holds at least one definition when it is there | Several bodies, one activated |
| `activated.embodiment` names a defined body, as a string or as today's object | Where the agent starts |
| every name in `activated.embodiments` is a defined body, once; none is also given as the object | One place per body |
| a body's devices and capabilities are checked against its own type, for every body | Each body fills only its own slots and provides only its own catalogue |
| an activated capability of a body that its config cannot serve refuses the file, whichever body it is | It would fail at the moment the agent arrives |
| an activated definition can run in the starting body, or is suspended there for one of the two reasons below | The file still says what runs at start |
| an activated definition can run in at least one defined body | Else it is on nowhere: a mistake |
| at most one activated definition per type | Unchanged |

**Can run in a body** is the three rules of [device.md](device.md), "What is active", asked of that body: each slot it needs is filled, its class is written for that body's type or for none, and the body's own list does not activate a capability of its kind. They now give a state per body instead of refusing the file:

| In a body, a wanted definition… | Is |
|---|---|
| can run | activated there |
| is of a kind the body's own list activates | suspended there: `reachy's own speech is on` |
| needs a slot the body does not fill, or is written for another body type | not held for that body: suspended there, `needs a camera; 'nao' has none activated` |

- **In the starting body**, a wanted definition that needs a slot the body does not fill, or is written for another type, is accepted when another defined body can run it. With one body defined this is today's refusal.
- **A definition that is not wanted** is, per body, ready or unavailable, as today.
- **An external agent's needs** are checked against the starting body, as today. For another body they are part of the plan of a switch ("With an external agent").

### What the loader returns

```python
@dataclass(frozen=True)
class BodyDefinition:
    name: str
    type: type[Embodiment]
    config: BodyConfig  # parsed with this body's devices and capabilities
    persona_file: str | None  # absolute; None without one
    capabilities: Sequence[CapabilityDefinition]  # wanted, and can run in it, in order
    ready: Sequence[CapabilityDefinition]  # not wanted, and can run in it
    suspended: Mapping[str, str]  # wanted, and cannot run in it: name → why
    unavailable: Mapping[str, str]  # not wanted, and cannot run in it: name → why


class WicaInteractionConfig:
    bodies: Mapping[
        str, BodyDefinition
    ]  # every body that can be loaded, in the file's order
    unavailable_bodies: Mapping[str, str]  # name → why
    start: str  # the starting body's name

    def embodiment(self, name: str | None = None) -> Embodiment: ...
```

- **`body`, `body_type`, `capabilities`, `ready`, `unavailable` and `set_aside` stay**, and are the starting body's. Code written for one body reads what it read.
- **`embodiment(name)`** constructs that body through its class, with no I/O; without a name, the starting one.
- **`config_report`** gains the bodies: each with its type, its devices, its state at start (`activated`, `defined`, `unavailable` and why), and each capability's state per body. `wica-interaction check` prints one block per body.

## The persona

- **The persona the agent has is the character, then the part of the body it is in**, joined by a blank line and set with `set_persona_prompt`. The capabilities' sections follow, as today.
- **At a switch the persona is set again**, with the new body's part. It takes effect at the agent's next step, with the rest of the switch.
- **The character says who the agent is and the rules that hold in any body**: it acts only through its Commands, it knows only what its World and its results tell it, it reasons one turn at a time. It names no body.
- **A body's part says what the agent is in**: "You are in a Reachy Mini, a small desktop robot", and the rules of that body that belong to no single capability (one body and one speaker, so never two things that collide; always answer out loud).
- **Both are optional.** A file with only the top-level `persona_file` has the persona it had: that file whole, in every body.
- **The committed prompts are split**: `prompts/character.md`, and `prompts/computer.md`, `prompts/reachy.md` and `prompts/naoqi.md` reduced to the body's part. The templates name both.

## The session

```python
# src/wica_interaction/session.py
@dataclass(frozen=True)
class HeldBody:
    name: str
    embodiment: Embodiment
    state: str  # "defined", "preparing", "ready" or "activated"
    error: str = ""  # why the last prepare failed


class Session:
    embodiment: Embodiment | None  # the activated body
    embodiment_name: str | None
    unavailable_bodies: dict[str, str]

    @property
    def bodies(self) -> tuple[HeldBody, ...]: ...  # in the order added

    def add_embodiment(
        self, name: str, embodiment: Embodiment, *, persona: str = ""
    ) -> None: ...
    def add(
        self,
        capability,
        *,
        section=None,
        activated=True,
        pinned=None,
        body: str | None = None,
    ) -> bool: ...

    def prepare_embodiment(self, name: str) -> Outcome: ...
    def plan_switch(self, name: str) -> SwitchPlan: ...
    def switch_embodiment(
        self, name: str, *, by: str = "app", force: bool = False
    ) -> Outcome: ...
    def release_embodiment(self, name: str) -> Outcome: ...

    # aprepare_embodiment, aswitch_embodiment, arelease_embodiment: the coroutines, for the loop

    def on_switch(self, callback: Callable[[Switch], None]) -> Callable[[], None]: ...


@dataclass(frozen=True)
class Switch:
    left: str
    entered: str
    by: str  # "agent", "person" or "app"
    plan: SwitchPlan
```

- **`enter(embodiment)` is unchanged**: it enters the starting body, which is activated. The session names it after `add_embodiment` when it was added first, else after its `display_name`.
- **`add_embodiment(name, embodiment, persona="")`** holds a body, defined, with its part of the persona. A name already held is refused.
- **`add(..., body=name)`** holds a capability **for that body**: it is in that body's set, and is on the agent only while the agent is in it. Without `body`, it is held for every body, as today. Two capabilities may share a name in the session when each is held for a different body: they are the same thing for the agent, over two bodies' devices, and `activate` and `deactivate` change the one state they share.
- **`Held` gains `wanted`, `body` and `suspended`**: whether it is wanted, the body it is held for (`None`: every body), and why it is not on when it is wanted and off. `held` lists what is held for every body and for the activated one.
- **`activate` and `deactivate` set `wanted`** and apply it in the body the agent is in, with the refusals of [activation.md](activation.md). A capability wanted and suspended is activated by an explicit `activate` once what suspended it is gone (the body's own `speech` turned off); nothing comes on by itself outside a switch.
- **The lock is the one of activation**: a switch and a change of capability never interleave.

### Making a body ready

`prepare_embodiment(name)`, on the loop:

1. **`before_enter`** of each definition written for this body's type, given the body ([capability.md](capability.md), "Capabilities a config can define").
2. **The body is entered**: `connect()`, its devices opened. A raise is the outcome's sentence, `could not enter reachy: <why>`; the body goes back to defined, with `error` set, and may be prepared again.
3. **Its set is built**, the first time only: its catalogue, from `capabilities()`; each definition that can run in it and needs one of its slots or is written for its type, through `from_definition` with a `BuildContext` over this body. One that raises is unavailable in this body, with its line.
4. **Each is added to the session for this body** (`add(..., body=name, activated=False)`), under the name it would have in a file of that body alone: `reachy.speech`, `hearing`.
5. The body is **ready**.

- **It does not take the session's lock while it enters**: entering a robot can take most of a minute, and the agent goes on in its body meanwhile. A second prepare of the same body waits for the first.
- **A body already ready answers at once.** A set is built once per body and kept across its exits ([capability.md](capability.md), "Capabilities bound to a body").
- **`release_embodiment(name)`** exits a ready body the agent did not move into. The activated body cannot be released.
- **`prepare`**, the class's own ([capability.md](capability.md)), still runs once at start for every definition, before any body is entered: what it does must come before any robot's SDK is loaded.

### The plan

```python
# src/wica_interaction/switch.py
@dataclass(frozen=True)
class SwitchPlan:
    source: str
    target: str
    leaves: tuple[
        str, ...
    ]  # taken off the agent: the old body's set, as far as it is on
    arrives: tuple[
        str, ...
    ]  # put on the agent: the new body's set, as far as it is wanted
    follows: tuple[str, ...]  # in both: the same name, exchanged
    stays: tuple[str, ...]  # held for every body: untouched
    suspended: Mapping[str, str]  # wanted and not on in the target: name → why
    output: (
        str | None
    )  # who carries the output Command afterwards; None: a fallback, or none
    problems: tuple[str, ...]  # why it cannot be applied, one sentence each

    @property
    def ok(self) -> bool: ...
```

`plan_switch(name)` computes it and changes nothing. It is a pure function of what the session holds, in `switch.py`.

- **What arrives**: of the target's set, each capability that is wanted, in the order of a file of that body alone: the body's own, then the definitions. A body's own is wanted as it was when the agent last left that body; the first time, as `activated.embodiments` says. A definition is wanted by its name's one state.
- **What is suspended**, with the reason the agent and the page read:
  - of a kind another arriving capability holds, the body's own winning: `reachy's own speech is on`;
  - not held for the target: `needs a camera; reachy has none`, `is for a reachy embodiment`;
  - requires a capability that is not arriving or staying: `needs robot_control`. This reaches a capability held for every body too: one that requires a capability of the old body is taken off with it, and is on again in a body that has what it requires.
- **Problems**, any of which refuses the switch:
  - the target is not held, is unavailable, or is the body the agent is in (`done` is true for the last);
  - the target is not ready, when the plan is asked for alone; `switch_embodiment` prepares it first;
  - a leaving capability refuses its deactivation (`hearing`, during a dictation), unless `force`;
  - the external agent refuses the target ("With an external agent");
  - another switch is in progress.
- **A pinned capability held for a body leaves with it**: pinning forbids turning it off, not leaving the body.

### Applying it

`switch_embodiment(name)` prepares the target when it is not ready, then takes the lock, computes the plan again and, when it has no problem, applies it:

1. **What the agent is saying is left to end**: the running execution of the output Command is awaited, for at most 5 s, then cancelled. So "I am moving to the robot" is heard in the body it is said from.
2. **What leaves is deactivated**, in reverse order: producers stopped, running Commands cancelled, sections, guards, Commands and entries removed ([activation.md](activation.md), "The session"). The output is cleared without a fallback being set in between.
3. **The persona is set**: the character and the target's part.
4. **The activated body becomes the target**: `session.embodiment`, `embodiment_name`.
5. **The external agent moves** ("With an external agent").
6. **What arrives is activated**, in order. One the agent or the World refuses is suspended, with its line: a switch never fails half-way for one capability.
7. **The output is settled once**: the arriving capability that carries one, else a fallback ([activation.md](activation.md), "The fallback output").
8. **The hooks**: the old body's `leave()`, then the new body's `arrive()` ("The hooks").
9. **The old body is exited**: its devices closed, `disconnect()`. Its set stays held, off the agent.
10. **`on_switch` callbacks** are called, once, with the plan. The `on_change` callbacks are not called for the capabilities a switch moves.

- **The outcome's sentence says where the agent is and what changed**: `You are now in reachy. You have: reachy.speech, reachy.robot_control, reachy.people, reachy.tracking, hearing, hand_signs. Not here: speech (reachy's own speech is on).`
- **Steps 2 to 7 hold the lock and await nothing that waits on a person or a network**: the agent's next step sees the new body whole.
- **A step that raises after step 2** (a hook, the old body's exit) is logged and bounded like a teardown step, 5 s; the switch is done all the same. Nothing after step 2 can refuse.
- **Before `start()`**, a switch works the same way, the producers aside.
- **`close()`** exits every body that is entered, the activated one last.

## The hooks

```python
class Embodiment:
    description: ClassVar[str] = ""  # one line: what this body is

    async def arrive(self) -> None: ...  # the agent has come into this body
    async def leave(self) -> None: ...  # the agent is going
```

- **Both do nothing by default**, run on the loop, and are bounded to 10 s each. One that raises is logged.
- **They are the body's own, not Commands**: the agent does not have to remember them, and they play when it has no voice.
- **`arrive` runs each time the agent comes in**: at the end of a switch, and once the session has started for the starting body. **`leave`** runs at a switch, before the body is exited, and at `close()`.
- **They are apart from `connect` and `disconnect`**: a body is connected when it is made ready, before the agent is in it, and what its driver does then (a robot waking up) is the sign that it is getting ready. `arrive` is the sign that the agent is there.
- **The Reachy Mini**: `arrive` plays one short welcoming emotion of its library; `leave` does nothing, the bridge putting the robot to sleep when it stops ([reachy-embodiment.md](reachy-embodiment.md)).
- **A NAOqi robot**: `arrive` wakes it up when it is at rest; `leave` puts it at rest ([naoqi-embodiment.md](naoqi-embodiment.md)).
- **The computer**: neither.
- **`description`** is what the agent's section and the page say of a body type: `A Reachy Mini, a small desktop robot`.

## `self_setup`

| Part | What |
|---|---|
| Command | `switch_embodiment(name)` |
| Entry | `embodiment_change`: a switch the agent did not make |
| Instructions | a list of the bodies, at the end of its section |

- **The Command calls `aswitch_embodiment(name, by="agent")`** and returns the outcome's sentence. It is long-running: it lasts the time the body takes to get ready, and its end wakes the agent, in its new body or with the reason it is still in the old one. It never raises.
- **Its section gains the bodies**, when the session holds more than one, rewritten after each switch:

  ```
  Where you are: laptop (the computer you run on).

  You can move to:
  - reachy: A Reachy Mini, a small desktop robot.
  ```

  with the rule: move when the person asks; say that you are going before you call it; it can take up to a minute. An unavailable body is not listed.
- **The catalog follows the body**: it lists what is held for the body the agent is in. A suspended capability is listed under its own heading, with why: `Not available in this body`.
- **`locked` may name a body**: the agent may not switch to it, nor away from it. The page and the app's code are not bound.
- **`embodiment_change`** is a one-shot entry, like `capability_change`: `The person moved you to reachy.` followed by the outcome's sentence. Written for a switch whose `by` is not `"agent"`.
- **Without `self_setup`**, the session's calls work all the same.

## With an external agent

```python
class ExternalAgent:
    def refuses_embodiment(self, embodiment: Embodiment) -> str | None: ...
    async def move(self, context: ExternalAgentContext) -> None: ...
    def stands_for_now(self) -> tuple[str, ...]: ...
```

- **`refuses_embodiment(embodiment)`** is asked when the plan is computed, with the ready target: a sentence, or `None`. By default an agent that needs no slot refuses nothing, and one that needs a slot refuses a body that does not fill it: `the agent needs a microphone; nao has none activated`. An agent that cannot move at all says so.
- **`move(context)`** is called at step 5, with the context of the new body: the agent takes its devices from it. By default it does nothing. It must not raise for a body it did not refuse; one that does is the `Agent: <why>` line, and the session goes on as with an agent that stopped by itself.
- **`stands_for_now()`** is what the agent does the job of at this moment, where `stands_for(settings)` is what the file is checked against at start. The kind rule and `requires` read it. By default it is `stands_for` of its settings.
- **The realtime agent** ([realtime-agent.md](realtime-agent.md)):
  - **its microphone follows**: the reading of the old one is stopped, the new body's source is asked for, with a resampler for its format, and reading starts again. The session on the server stays open: the history is kept;
  - **a reply in progress is cut** at step 1, as any output is;
  - **the reply mode becomes a state that is settled at each switch**, by the rule it is settled with at start. `"audio"`: the target must have its `speaker` activated, else the switch is refused. `"text"`: nothing is asked. `"auto"`: text when an arriving capability carries an output Command, else audio when the target's `speaker` is activated, else text;
  - **a change of mode is one `session.update`**: who answers the person's speech (the server by itself with audio, the agent's own request with text) and what each reply is asked as. Its player changes with it: the body's speaker, or the session's output Command. Its own "How you speak" section is added with audio and removed with text;
  - **`stands_for_now()`** follows the mode: `hearing`, and `speech` with audio. So in `"auto"` a body's own `speech` that its list activates makes the mode text, and a body with a speaker and no `speech` makes it audio: the file's lists decide per body;
  - **its tools** change as at any activation: one `session.update` once the switch is applied, not one per capability.
- **An agent with no code for it** keeps working when it needs no device, and refuses any switch to a body that lacks one it needs.

## The page

A section **"Where the agent is"** on the Interaction tab, above "What the agent can do", when the session holds more than one body.

- **One row per body**: its name, what it is (its description), and its state in plain words: "the agent is here", "ready", "not started", "getting ready…", "could not start: <reason>", "not available: <reason>".
- **A button per body the agent can move to**: "Move the agent here" (`switch_embodiment`, `by="person"`). While the body gets ready the row says so and the page stays usable.
- **A refusal is shown under the list**, as the session's sentence.
- **The page follows the body the agent is in**: its title names it, the camera view and its status are `session.embodiment.view()`, read at each tick, and the speech and vision panels read the capability held for that body.
- **"What the agent can do"** has one row per name over every body, fixed when the page is built from what the config lists. A row whose capability is not held for the body the agent is in reads "not in this body", and one that is suspended reads "off here: <reason>".
- **`AppSystem.embodiment` and `display_name`** become what the session says at the moment they are read.

## A session from a config

`Session.from_config` ([session.md](session.md), "A session from a config") changes in three places:

1. **Every body the file defines is constructed** and held (`add_embodiment`), with its part of the persona read; the unavailable ones are recorded. No I/O.
2. **The starting body is made ready and activated** as today: `before_enter`, `enter`, its set built and added `body=<name>`, what is held for every body added without. The persona is the character and its part.
3. **The others stay defined** until they are prepared.

- **`embodiment=`** still replaces the starting body with one the app changed first. **`embodiments=`**, a mapping from a name to a body, does it for any of them.
- **A file with one body** gives the session it gave: the same names, the same order, the same first prompt.

## A template

`examples/configs/computer-and-reachy.json`: the computer and a simulated Reachy Mini, `self_setup` activated, the agent starting in the computer. "Move to the robot" and "come back to the computer" by voice or typed.

## What changes in the other specs

Applied with the plan that builds this spec.

| Spec | Change |
|---|---|
| [configuration.md](configuration.md) | Several bodies, the definition's `persona_file`, `activated` in its two forms, the rules per body, `bodies`, `start`, `embodiment(name)` |
| [activation.md](activation.md) | Wanted and suspended; `Held`'s new fields; `add(body=)`; the report per body; "Later" reduced |
| [session.md](session.md) | The calls of "The session" above; `from_config`; `close()` over every entered body |
| [embodiment.md](embodiment.md) | `description`, `arrive`, `leave`; a body entered and exited more than once in a run |
| [device.md](device.md) | "What is active" as a state per body; "Later" reduced to what is left |
| [capability.md](capability.md) | A definition built once per body that fills its slot; "Later" reduced |
| [computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md), [naoqi-embodiment.md](naoqi-embodiment.md) | Each body's part of the persona, its hooks, what entering it a second time does |
| [external-agent.md](external-agent.md) | `refuses_embodiment`, `move`, `stands_for_now` |
| [realtime-agent.md](realtime-agent.md) | The microphone and the reply mode at a switch; the open question it closes |
| [app.md](app.md) | The section on the page; the title and the views following the body |
| [e2e.md](e2e.md) | The scenario below |
| [project.md](project.md), [testing.md](testing.md) | The new module; the fakes that follow |

## Later

- **A body kept ready** after the agent left it, for an instant way back, at the price of a robot held and moving. `release_embodiment` and a setting would decide.
- **One capability moved between bodies** instead of one built per body: a `rebind` of its own, for one that holds a large model. See open question 1.
- **Standalone devices**, kept across a switch, and a definition naming the slot it binds to ([device.md](device.md), "Later").
- **A fallback body**: the agent started in another body when the first cannot be entered.
- **Devices turned on and off in a running body.**
- **A switch written back** to the activation file.
- **Changing agent while running.**
- **Several bodies activated at once.**

## Testing

Fast tier, over two `FakeEmbodiment`s with different slots and catalogues, and WICA's scripted `fake` provider.

`tests/test_switch.py`, on a session built in code:

- a body added is defined and not entered; prepared, it is entered, its set is built and held, and nothing of it is on the agent: no Command offered, no section in the prompt, no producer started;
- a prepare whose `connect` raises leaves the body defined with the reason, the agent untouched in its body, and a second prepare can succeed;
- the plan, computed and nothing changed: what leaves, arrives, follows, stays and is suspended, each suspension with its reason (a kind the body's own holds, a slot not filled, a requirement that leaves), the output's holder; each problem with its sentence;
- a switch applied: the next step's prompt holds the character, the new body's part and the new sections, and none of the old body's; the old body's Commands are gone and the new one's are callable; a capability that follows has its producer stopped on the old device and started on the new one, and what it delivers lands in the World under the same key; one held for every body kept its producer running throughout; history still shows what was observed and called before;
- the output: the old voice's running execution is left to end before anything is removed, and cancelled past the bound; the new body's voice is the output afterwards; a body with no voice gets the fallback, its section added once;
- a suspended capability is not on in the target and is on again after the way back, without anyone asking; turned off while suspended, it does not come back;
- a body's own capability turned off in a body is still off when the agent comes back to it;
- a leaving capability that refuses deactivation refuses the switch, nothing changed; `force` passes it;
- an arriving capability the World refuses is suspended with its line, and the switch is done;
- the hooks in order (`leave` of the old, `arrive` of the new), the old body exited after them; a hook that raises or hangs does not undo the switch; `arrive` once at start; `close` exits every entered body;
- a switch and an activation asked together run one after the other; a second switch asked during one is refused;
- `on_switch` called once with who asked; `on_change` not called for what the switch moved;
- a switch to the body the agent is in, to an unknown or an unavailable one: each its sentence.

`tests/test_config.py`: several bodies loaded, each parsed with its own lists; `activated` in both forms, and a body given both ways refused; a name in `activated.embodiments` that is not defined; a wanted definition suspended in a body with its reason, one that runs in no body refused; a body whose class cannot be loaded unavailable when it is not the starting one, refusing the file when it is; a body's `persona_file` resolved against the file's directory; a file with one body loading as before, the old fields the starting body's; the report listing each body.

`tests/test_session.py`, `from_config`: a file with two bodies gives a session holding both, the starting one activated and the other defined and not entered; a switch on it builds the target's set through `from_definition` over the target's devices; the first prompt of a file with one body is unchanged.

`tests/capabilities/self_setup/test_self_setup.py`: the section lists where the agent is and where it can go, and is rewritten after a switch; a scripted agent calling `switch_embodiment` gets the sentence and can call the new body's Command at its next step; a failed prepare returns the reason and the agent is still in its body; a locked body refused; a switch by the person lands in `embodiment_change` and wakes the agent.

`tests/test_external_agent.py` and the realtime agent's tests, on its fake server: an agent asked before a switch, its refusal a problem of the plan; `move` called with the new body's context; the realtime agent reading the new microphone after a switch, the server's session the same one; `"auto"` going from audio to text and back with the bodies, the server told once each time, the reply said by the new body's voice; `"audio"` refusing a body without a speaker.

`tests/test_embodiment.py`: a body entered, exited and entered again holds the capabilities it built the first time. Each body's tests: its hooks, and a second `connect`.

`tests/app/test_app_ui.py`: the rows and their plain-word states, the button moving the agent, a refusal shown, the title and the camera view following the body. `tests/app/test_check.py`: one block per body.

End-to-end tier ([e2e.md](e2e.md)), in the robot's tier, from `computer-and-reachy.json` with the simulator: a spoken request to move to the robot is followed by the robot's own voice answering and one of its Commands callable; a request to come back, by a reply played through the computer's speaker; the conversation's history holds both.

## Open questions

1. **One capability built per body.** Two recognizers or two sets of hand models may be held at once when two bodies fill the same slot. They are built when a body is made ready and their producers run one at a time, so the cost is memory, for a local model above all. To be measured on the two-body template; a `rebind` on the capability ("Later") is the way out if it matters.
2. **Two bodies entered together**, for the time of a switch. A simulated robot reads the computer's own microphone, speaker and webcam, so one device may be opened twice for a moment. Seen to work or not on the end-to-end scenario; if it does not, the old body's devices are closed before the new body is entered for those bodies, at the price of a failure said by nobody.
3. **What the agent does with a switch.** Whether a model says it is leaving before it calls the Command, waits for the end, and speaks as its new body afterwards, is to be seen on real models. The wording of the section and of each body's part will follow.
4. **What each body does when the agent arrives and leaves.** The emotion a Reachy Mini plays and a NAOqi robot's wake and rest are first choices, to be judged on the robots.
5. **A history that mixes two bodies.** The agent reads calls to Commands it no longer has, and with the realtime agent a history of audio and text replies. Every provider accepts the first; how a model behaves on either is to be watched.
6. **A timeout on making a body ready.** It is the body's own today ([embodiment.md](embodiment.md), open question 2). The agent's Command waits as long.
