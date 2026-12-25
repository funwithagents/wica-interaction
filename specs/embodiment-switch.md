---
code:
  - src/wica_interaction/session.py
  - src/wica_interaction/embodiment_switch.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/config.py
  - src/wica_interaction/external_agent.py
  - src/wica_interaction/capabilities/hearing/capability.py
  - src/wica_interaction/capabilities/hearing/asr_bridge.py
  - src/wica_interaction/capabilities/hand_signs/capability.py
  - src/wica_interaction/capabilities/speech/capability.py
  - src/wica_interaction/capabilities/self_setup/capability.py
  - src/wica_interaction/agents/realtime/agent.py
  - src/wica_interaction/agents/realtime/engine.py
  - src/wica_interaction/embodiments/computer/embodiment.py
  - src/wica_interaction/embodiments/reachy/embodiment.py
  - src/wica_interaction/embodiments/naoqi/embodiment.py
  - src/wica_interaction/app/check.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/ui.py
tests:
  - tests/test_embodiment_switch.py
  - tests/test_switch_failures.py
  - tests/test_after_a_switch.py
  - tests/test_session.py
  - tests/test_config.py
  - tests/capabilities/hearing/test_hearing.py
  - tests/capabilities/hand_signs/test_hand_signs.py
  - tests/capabilities/speech/test_speech.py
  - tests/capabilities/self_setup/test_self_setup.py
  - tests/agents/realtime/test_agent.py
  - tests/embodiments/reachy/test_embodiment.py
  - tests/embodiments/naoqi/test_embodiment.py
  - tests/app/test_check.py
  - tests/app/test_app_ui.py
---

# Embodiment switch

**Status:** Updated

## Purpose

A session has one body, chosen by the file and entered once ([embodiment.md](embodiment.md)). It cannot be changed: going from the computer to a robot is stopping the app and starting it with another file, and the conversation is lost.

This spec lets the agent's body be changed while the session runs:

- a file **defines several bodies** and says which one is activated at start;
- a body is **defined**, **ready** or **activated**: the next body is made ready first, while the current one is still activated;
- a switch is **planned, checked, then applied at once**: the plan says what is deactivated with the old body, activated with the new one, suspended, resumed and rebound, and a plan with a problem changes nothing;
- applying it is **the old body deactivated, then the new one activated**, back to back;
- a capability that reads a device is **one object, rebound** to the new body's device: `hearing` to its microphone, `hand_signs` to its camera;
- a capability definition may say **which bodies it is for** (`embodiments`): with another body it is suspended, so each body can have its own of a kind (a voice, a recognizer);
- the persona is **a character and the body's own part**, the second replaced at a switch;
- the switch is asked from code, from the page, or by the agent (`switch_embodiment`, in `self_setup`);
- a body slow to come up (a robot, a simulator) may be **kept ready**: connected at start and still connected once switched away from, so a switch to it only starts it; the page can also get a body ready ahead, or release it;
- an external agent changes body with the session, or refuses the switch.

The agent's history is untouched: it is the same conversation with another body.

It is built on activation at runtime ([activation.md](activation.md)).

## Decided

- **One activated body** stays the rule. Several may be defined, and ready: a body is ready between its preparation and the switch, and a body kept ready stays ready for the run ("A body kept ready"), as does one made ready from the page.
- **A body is entered on demand.** Only the starting body is entered at start. Another is entered when it is made ready, and exited once it has been deactivated, unless it is kept ready.
- **A body kept ready is entered at start and stays entered.** `keep_ready` on a body's definition: it is made ready in the background when the session starts, and once deactivated it is stopped and stays ready. Connecting a robot or starting a simulator can take most of a minute; kept ready, it is paid once, at start, as a real robot is switched on once. No new state: ready is already connected and not started.
- **Ready comes before activated, for a body as for a capability.** A ready body is entered: connected, its devices open, its own capabilities built. Nothing of it is on the agent.
- **The new body is ready before the plan is computed.** A body that cannot be entered costs nothing: the current one is still activated, with its voice, and the agent reads why. The plan is computed on the body as it really is: a device that failed to open is known.
- **A switch is a plan, checked before anything changes.** With a problem in it, the switch is refused with a sentence. Without one, it is applied in one go, under the session's lock.
- **Applying it is deactivating the old body, then activating the new one**, with nothing in between. Nothing in it can refuse: what could was in the plan.
- **A capability that reads a device is rebound, or else built again.** One whose class implements `Capability.rebind` stays one object and is given the new body's device at a switch: the recognizer, the settings and the Commands are kept. One whose class does not is built again from its definition over the new body, under the same name: what it held is lost, and nothing else changes for the agent. The four capabilities of the library that read a device implement `rebind`.
- **How a capability or an external agent changes body is its own choice, and optional.** `rebind` and `change_embodiment` are what a class implements to do it better than being built again; nothing obliges it to. A capability with neither `rebind` nor a definition (added in code) cannot change body: it is suspended, with that reason. A body has nothing to implement: its hooks are optional, and being entered again after an exit is pinned by each body's tests.
- **A capability is activated or suspended.** Suspended is turned on and not able to run with the activated body, with the reason: a slot the body does not fill, a kind the body's own capability holds, a body its definition is not for. It is on again, by itself, at the switch that removes the reason.
- **A body's own capabilities are activated and deactivated with it.** With a body that is not the activated one they are not activated at all, and not suspended: suspended is for a capability that stays turned on and does not fit the body. Which of them are on is kept per body: as the file says the first time, as they were when the body was last deactivated afterwards.
- **The switch waits for the Commands it would disturb**, those of the capabilities it deactivates, suspends or rebinds, and for the output Command when it changes. It waits until none is running, up to a timeout, then is refused.
- **A definition says which bodies it is for**, in its own block: `embodiments`, a list of body names beside `type` and `config`. Without it, it is for every body. Which bodies a definition is for is part of what it is, not of what is on: `activated` stays the list of what is turned on.
- **One definition of a type is activated per body**, not per file: two of a type may both be activated when no body is in both their `embodiments`.
- **The activation block names the starting body and holds each body's lists.** Today's form, one object, stays valid for a file with one body.
- **The persona is two files**: the top-level `persona_file`, the character, shared by every body; and a `persona_file` in a body's definition, that body's part. A file with one body and one persona file runs as before.
- **The agent switches through `self_setup`**: one more Command, `switch_embodiment(name)`, and the bodies listed in its section.
- **The agent is told of a switch it did not make**, by a one-shot World entry of `self_setup`.
- **A body has two hooks, `on_activation` and `on_deactivation`**, apart from `connect` and `disconnect`.
- **A ready body is connected and not started.** Its driver has done everything slow or fallible, and runs nothing: a robot made ready acts on nothing and moves nothing. The switch starts it (`start()`), the last step that can refuse, and stops it (`stop()`) before its exit.
- **An external agent is asked before the switch**; its answer is part of the plan.
- **A switch is the session's, not its asker's.** It runs in a task of its own. Cancelled before anything has changed on the agent, it is undone like a refusal; past that point it is done whole ("Cancelling a switch").
- **A ready body that does not start is connected again, once.** Ready says it was connected when it was made ready, not that its link still holds ("Applying it", step 1).
- **Of two definitions of a type that could both be on, the most specific is**: a switch keeps one and suspends the other ("The plan").
- **A switch lasts for the run.** No file is written back.

## Words

For a body:

| Word | Meaning |
|---|---|
| **defined** | In the file, checked, and not entered |
| **ready** | Entered (connected, not started), its own capabilities built and held. Not the agent's body |
| **activated** | The agent's body: `session.embodiment` |
| **unavailable** | Defined and cannot be entered in this run: its extra is not installed. A name and a reason |

For a capability, next to **ready** and **unavailable** of [activation.md](activation.md):

| Word | Meaning |
|---|---|
| **activated** | On the agent |
| **suspended** | Activated, and off the agent because something of it does not fit the activated body. A reason goes with it. A switch that removes the reason puts it back on. Never said of a body's own capability |
| **rebound** | Given the devices of another body, while it stays the same object under the same name |

**A switch** is one body deactivated and another activated: one plan, applied at once.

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

Here the laptop is activated at start, and the agent speaks with the defined `speech`. With the robot activated it speaks with the robot's own voice, the defined `speech` suspended; `hearing` and `hand_signs` are rebound to the robot's microphone and camera.

### `embodiments`

- **One definition or more.** The rule "exactly one" goes.
- **A definition gains `persona_file`**, beside `type` and `config`: the body's part of the persona ("The persona"). Optional.
- **And `keep_ready`**, `true` or `false` (the default): the body is made ready at start and kept ready once switched away from ("A body kept ready"). Any other key is still refused.
- **Each body is parsed by its class**, as today, with its own activated devices and capabilities.
- **A body that cannot start** (its extra not installed, its block wrong) is **unavailable**, with the reason, the starting one too: it cannot be switched to in this run ([setup.md](setup.md), "The check at launch"). A starting body that was tried and failed stays defined, and can be tried again.

### `activated`

- **`embodiment` is the name of the body activated at start.**
- **`embodiments` holds, per body, its `devices` and its `capabilities`**: the devices that are on in it, and which of its own catalogue is activated. A body left out has nothing on. A list left out is empty.
- **Today's form stays valid**: `embodiment` as an object with `name`, `devices` and `capabilities` is that body's entry and the starting body in one. A file may use it and add `embodiments` for the other bodies. A body given both ways is refused.
- **`capabilities` is one list for every body**: the definitions that are activated. With a body where one cannot run, it is suspended.
- **The activation file** ([activation.md](activation.md), "Activation in a file of its own") holds the block in either form.

### A definition for some bodies only

```json
"capabilities": {
  "hearing": {
    "type": "hearing",
    "embodiments": [
      "laptop"
    ],
    "config": { "…": "a recognizer on the computer" }
  },
  "robot_hearing": {
    "type": "hearing",
    "embodiments": [
      "reachy"
    ],
    "config": { "…": "another recognizer, for the robot's microphone" }
  }
},
"activated": {
  "embodiment": "laptop",
  "capabilities": [
    "hearing",
    "robot_hearing"
  ]
}
```

- **`embodiments` names the bodies the definition is for**, by their names in `embodiments`, each once. Left out, or `null`, the definition is for every body, limited only by what it needs.
- **With a body it is not for, an activated definition is suspended**: `is for laptop`. At the switch back it is resumed, like any suspended capability. Here the laptop hears with `hearing`, the robot with `robot_hearing`, and each is suspended while the other body is activated.
- **Not activated, it is ready with its bodies and unavailable with the others**, with the same reason. Once built, with one of its bodies made ready, it stays unavailable while another body is activated: `Held.unavailable` gives the reason, the catalog leaves it out and the page shows "not available: is for reachy", and turning it on is refused with it.
- **It is built with the first of its bodies that is made ready**, never with another: the starting body when it is one of them, else the first of them prepared.
- **A definition's `before_enter` runs only for the bodies it is for** ([capability.md](capability.md)): a robot's own recognizer is not asked to prepare for the laptop.
- **It is the definition's, not the class's**: a class says what it needs (`needs`) and which body type it is written for (`embodiment`); a definition narrows that to some bodies of the file. Two definitions of one class may be for different bodies.
- **Two definitions of one type overlap by their lists, not by what can run.** `hearing` with no key and `robot_hearing` for `[reachy]` are refused together, even when `hearing` could never run with the robot: a definition for every body and an override for one is written as two lists, `hearing` for the other bodies ("Later").
- **One reason for one state.** With several bodies, a definition that is not for a body, or cannot run with it, has that reason before "the body's own of its kind is on", at start as at a switch.
- **The agent's job is checked against every activated definition**, whichever bodies it is for: one of a type the external agent does the job of would be suspended with every body, and refuses the file.
- **`Session.add(..., embodiments=)`** checks the names: an empty list or a body the session does not hold is a `missing` line, and nothing is added.

### Rules

Each body is checked as the one body is today ([configuration.md](configuration.md), "Rules"). What changes:

| Rule | Why |
|---|---|
| `embodiments` holds at least one definition when it is there | Several bodies, one activated |
| `activated.embodiment` names a defined body, as a string or as today's object | The starting body |
| every name in `activated.embodiments` is a defined body, once; none is also given as the object | One place per body |
| a body's devices and capabilities are checked against its own type, for every body | Each body fills only its own slots and provides only its own catalogue |
| an activated capability of a body that its config cannot serve refuses the file, whichever body it is | It would fail at the moment the body is activated |
| an activated definition can run with the starting body, or is suspended with it | The file still says what runs at start |
| an activated definition can run with at least one defined body | Else it is on nowhere: a mistake |
| `embodiments` in a capability definition is a non-empty list of defined bodies, each once | It names the bodies the definition is for |
| at most one activated definition of a type with each body: two of a type are refused when they can be on with the same body (one of them has no `embodiments`, or a body is in both) | One capability of a kind on the agent at a time; a voice per body is allowed |

**Can run with a body** is the three rules of [device.md](device.md), "What is active", asked of that body: each slot it needs is filled, its class is written for that body's type or for none, and the body's own list does not activate a capability of its kind; and a fourth: the body is one its definition is for. They now give a state per body instead of refusing the file:

| With a body, an activated definition… | Is |
|---|---|
| can run | activated |
| is of a kind the body's own list activates | suspended: `reachy's own speech is on` |
| needs a slot the body does not fill | suspended: `needs a camera; nao has none activated` |
| is written for another body type | suspended: `is for a reachy embodiment` |
| is for other bodies (its `embodiments`) | suspended: `is for laptop` |

- **With one body defined** a definition that cannot run with it refuses the file, as today; not when a body was taken out by the check, which is then the reason it waits.
- **A definition that is not activated** is, per body, ready or unavailable, as today.
- **An external agent's needs** are checked against the starting body, as today. For another body they are part of the plan of a switch ("With an external agent").

### What the loader returns

```python
@dataclass(frozen=True)
class BodyDefinition:
    name: str
    type: type[Embodiment]
    config: BodyConfig  # parsed with this body's devices and capabilities
    persona_file: str | None  # absolute; None without one
    capabilities: Sequence[
        CapabilityDefinition
    ]  # activated, and can run with it, in order
    ready: Sequence[CapabilityDefinition]  # not activated, and can run with it
    suspended: Mapping[str, str]  # activated, and cannot run with it: name → why
    unavailable: Mapping[str, str]  # not activated, and cannot run with it: name → why
    keep_ready: bool  # made ready at start, kept ready once switched away from


class WicaInteractionConfig:
    bodies: Mapping[
        str, BodyDefinition
    ]  # every body that can be loaded, in the file's order
    unavailable_bodies: Mapping[str, str]  # name → why
    start: str  # the starting body's name

    def embodiment(self, name: str | None = None) -> Embodiment: ...
```

- **`CapabilityDefinition` gains `embodiments`**: the bodies it is for, as the file names them, or `None` for every body.
- **`body`, `body_type`, `capabilities`, `ready`, `unavailable` and `set_aside` stay**, and are the starting body's. Code written for one body reads what it read.
- **`embodiment(name)`** constructs that body through its class, with no I/O; without a name, the starting one.
- **`config_report`** gains the bodies: each with its type, its devices, its state at start (`activated`, `defined`, `unavailable` and why), whether it is kept ready, and each capability's state per body. `wica-interaction check` prints one block per body; a body kept ready reads "kept ready (connected at start, while another body is the agent's)".

## The persona

- **The persona is the character, then the activated body's part**, joined by a blank line and set with `set_persona_prompt`. The capabilities' sections follow, as today.
- **At a switch the persona is set again**, with the new body's part. It takes effect at the agent's next step, with the rest of the switch.
- **The character says who the agent is and the rules that hold with any body**: it acts only through its Commands, it knows only what its World and its results tell it, it reasons one turn at a time. It names no body.
- **A body's part says what the agent's body is**: "Your body is a Reachy Mini, a small desktop robot", and the rules of that body that belong to no single capability (one body and one speaker, so never two things that collide; always answer out loud).
- **Both are optional.** A file with only the top-level `persona_file` has the persona it had: that file whole, with every body.
- **The committed prompts are split**: `prompts/character.md`, and `prompts/computer.md`, `prompts/reachy.md` and `prompts/naoqi.md` reduced to the body's part. The templates name both.

## Rebinding a capability

```python
class Capability:
    async def rebind(self, context: BuildContext) -> None: ...
```

- **`rebind(context)` gives the capability the devices of the body in *context***, in place of the ones it was built over: the same call on the context as in `from_definition` (`context.device("microphone", MicrophoneDevice)`).
- **The session calls it during a switch**, on the loop, with the capability's producer stopped and none of its Commands running. Its entries, Commands, guards and section stay registered: for the agent nothing happened but where the capability reads or plays.
- **What it changed in what the agent reads is applied after it**: the session sets the section again from `instructions`, and the output Command again when the capability carries it (a voice's description says where it comes out).
- **A capability that needs no slot is never rebound.** Neither is a body's own capability: it is its body's.
- **A capability is rebound whenever the body it reads was entered again since**, even the one it was built over: a body's devices are opened anew at each entry (the computer's echo canceller is built again in `connect`).
- **A raise suspends the capability**, with its line: `hearing: could not read reachy's microphone: <why>`. The next switch tries again.
- **A definition is built once**, with the first body it can run with: the starting body, or else the first body made ready that fills its slot. From then on it is rebound, or built again when its class has no `rebind`.

### Without `rebind`: built again

`rebind` is optional. A capability whose class does not implement it is **built again** wherever it would be rebound:

1. Its producer is stopped and, when it is on, it is taken off the agent: its section, guards, Commands and entries removed, as at a deactivation. Its running Commands were waited for, as a rebind's are.
2. Its definition's class builds it again through `from_definition`, under the same name, with the new body's context.
3. The new object takes its place in the session, and is put on the agent again when the old one was on: its entries registered anew, empty, its Commands and its section added, its output set again when it carried it, its producer started.

- **It is the fallback, not a lesser mode**: for the agent the capability is the same name with the same Commands; what it held is lost (a value of its entries, a state of its own, models loaded again).
- **An app that kept the old object holds a stale one**: `Session.find` and `Session.held` give the new one. The page reads them again; a library user does the same, or implements `rebind`.
- **A capability with no definition** (added in code with `Session.add`) and no `rebind` cannot be built again: in a plan it is suspended, `cannot change body: it has no rebind and no definition to build it from`; turned on with another body than its own, it is refused with the same reason. It stays suspended for the rest of the run, even back with the body it was built over: that body's devices were opened anew when it was entered again, and the capability still holds the closed ones.
- **A build that raises** suspends it, with its line, as a `rebind` that raises does. The old object is not put back: it reads the old body's devices, which are closed.
- **`Capability.rebind` keeps its default**, which raises `NotImplementedError`: the session reads whether a class overrides it to choose between rebinding and building again.
The three capabilities that read a device:

| Capability | What `rebind` does | What is kept |
|---|---|---|
| `hearing` | Asks the new microphone for a source at the recognizer's format and gives it to the recognizer's relay. A source that declares another format has the engine built again, behind the same bridge | The bridge and its dictation Commands, the recognizer when the format is the same |
| `hand_signs` | Gives the gesture input the new camera's feed | The settings, the entries (its models are loaded again, from the cache) |
| `speech` | Plays through the new speaker: its sink when it has one, else the engine's own player on its output device. The "How you speak" section and the voice's description say the new place | The engine when it can change where it plays; else it is built again |

## The session

```python
# src/wica_interaction/session.py
@dataclass(frozen=True)
class HeldBody:
    name: str
    embodiment: Embodiment
    state: str  # "defined", "preparing", "ready" or "activated"
    error: str = ""  # why the last prepare failed
    keep_ready: bool = False


class Session:
    embodiment: Embodiment | None  # the activated body
    embodiment_name: str | None
    unavailable_bodies: dict[str, str]

    @property
    def bodies(self) -> tuple[HeldBody, ...]: ...  # in the order added

    def add_embodiment(
        self,
        name: str,
        embodiment: Embodiment,
        *,
        persona: str = "",
        capabilities: Sequence[str] | None = None,
        keep_ready: bool = False,
    ) -> None: ...
    def add(
        self,
        capability,
        *,
        section=None,
        activated=True,
        pinned=None,
        body: str | None = None,
        embodiments: Sequence[str] | None = None,
    ) -> bool: ...

    def prepare_embodiment(self, name: str) -> Outcome: ...
    def plan_embodiment_switch(self, name: str) -> EmbodimentSwitchPlan: ...
    def switch_embodiment(
        self, name: str, *, by: str = "app", force: bool = False, wait_s: float = 10.0
    ) -> Outcome: ...
    def release_embodiment(self, name: str) -> Outcome: ...

    # aprepare_embodiment, aswitch_embodiment, arelease_embodiment: the coroutines, for the loop;
    # aswitch_embodiment also takes `command`, the name of the Command that asks

    def on_embodiment_switch(
        self, callback: Callable[[EmbodimentSwitch], None]
    ) -> Callable[[], None]: ...


@dataclass(frozen=True)
class EmbodimentSwitch:
    source: str
    target: str
    by: str  # "agent", "person" or "app"
    plan: EmbodimentSwitchPlan
    message: str  # the outcome's sentence
    cancelled: bool  # by who asked for it, too late to be undone
```

- **`enter(embodiment)` is unchanged**: it enters the starting body, which is activated. The session names it after `add_embodiment` when it was added first, else after its `display_name`.
- **`add_embodiment(name, embodiment, persona="", capabilities=None, keep_ready=False)`** holds a body, defined, with its part of the persona. *capabilities* names, in its catalogue, its own that are on the first time it is activated: all of them when `None` (a body built in code), the file's `activated.embodiments` list for a body a file defines. *keep_ready* is the definition's ("A body kept ready"). A name already held is refused.
- **`add(..., body=name)`** holds a capability as **that body's own**: it can be on the agent only while that body is activated. Without `body`, it belongs to no body, as today.
- **`add(..., embodiments=names)`** holds a capability that belongs to no body and is **for those bodies only**, as a definition's `embodiments` makes it: with another body it is suspended, `is for laptop`. A capability built from a definition takes the definition's. `Held` gains `embodiments` (`None`: every body).
- **`Held` gains `body` and `suspended`**: the body it belongs to (`None`: none), and the reason it is suspended (`None` when it is not). `activated` stays "on the agent": a suspended capability has `activated` false and a reason.
- **A body's own capability is unavailable while its body is not the activated one**, with the reason: `reachy is not the activated body`. `Held.activated` is false for it; whether it comes on with its body is the session's own record, per body.
- **`activate`** of a capability that cannot run with the activated body is refused with the reason it would be suspended for, and of another body's own with the reason above. Of a suspended one whose reason is gone (the body's own `speech` was turned off), it puts it on. Nothing comes on by itself outside a switch.
- **`deactivate`** of a suspended capability makes it ready: it does not come back at a switch.
- **The lock is the one of activation**: a switch and a change of capability never interleave. A switch holds it from the target's start to the end of step 4: up to the start's bound (30 s) and the wait (`wait_s`). A capability turned on or off meanwhile, from the page or by the agent's `self_setup`, waits for the switch.

### Making a body ready

`prepare_embodiment(name)`, on the loop:

1. **`before_enter`** of each definition written for this body's type, given the body ([capability.md](capability.md), "Capabilities a config can define").
2. **The body is entered**: `connect()`, its devices opened. It is not started: a robot's bridge is connected, its behaviours and its feeds are not running. A raise is the outcome's sentence, `could not start reachy: <why>`; the body goes back to defined, with `error` set, and may be prepared again.
3. **What is the body's is built**, the first time only: its catalogue, from `capabilities()`; each definition written for its type; each definition that was never built and can run with it. One that raises is unavailable, with its line.
4. **Each is held by the session**, off the agent: the body's own with `add(..., body=name, activated=False)`, under the name it has in a file of that body alone (`reachy.speech`); a definition under its own name.
5. The body is **ready**.

- **It does not take the session's lock while it enters**: entering a robot can take most of a minute, and the agent goes on with its body meanwhile. A second prepare of the same body waits for the first.
- **A body already ready answers at once.** What was built is kept across the body's exits ([capability.md](capability.md), "Capabilities bound to a body").
- **A body entered again tries its devices again**, one that failed to open the last time included ([embodiment.md](embodiment.md), "A body that can be switched to"). A definition never built because that device was missing is built then, one written for the body's type included.
- **`release_embodiment(name)`** exits a ready body that was not switched to. The activated body cannot be released. Nor can a body while it is getting ready (`cannot release reachy: it is getting ready`), nor any body while a switch is in progress (`cannot release reachy: a switch is in progress`): the switch may be starting it.
- **A switch that refuses, or is cancelled, releases the body it prepared**, unless it is kept ready ("A body kept ready"). When `switch_embodiment` made the target ready itself and then refuses (a problem in the plan, Commands still running past `wait_s`, the external agent), it stops the target when it started it, then exits it, before it answers: a robot is not left connected while it is not the agent's body. A body that was ready before the switch was asked for stays ready. A refusal that would pass a moment later costs a new preparation. A body stopped by a refusal is in the state its driver leaves it in at a stop: a NAOqi robot's state is put back only when its bridge's `restore_at_stop` says so, and the templates leave it as it is ([naoqi-embodiment.md](naoqi-embodiment.md), "The robot's state").
- **`prepare`**, the class's own ([capability.md](capability.md)), still runs once at start for every definition, before any body is entered: what it does must come before any robot's SDK is loaded.

### A body kept ready

A body whose definition says `"keep_ready": true` (or added with `keep_ready=True`):

- **is made ready when the session starts** (`start()`), after the starting body is activated: `prepare_embodiment` runs in the background, not awaited. The session runs meanwhile, as during any preparation; the page's row says "getting ready…". It is made ready all the same when the session has no agent, or when the agent fails to start: the session still runs, and can switch.
- **asked for while it is still getting ready**, by a switch or from the page, it is waited for, not connected twice: the request takes the background preparation's outcome, ready or its failure, rather than trying again at once. While it hangs, the request waits as long (open question 6).
- **that cannot be entered stays defined**, with `error` set and a warning logged, as a preparation that fails: the app goes on with its body, and a switch to it tries again.
- **once switched away from, is stopped and stays ready**: `on_deactivation`, then `stop()`, and no exit. A switch back starts it, with no new connection. Its own capabilities stay held, off the agent, as with any ready body.
- **stays ready when a switch to it refuses**, even one that made it ready itself. One that did not start is not ready: it goes back to defined, with its error ("Applying it", step 1).
- **does nothing while it is ready**: ready is connected and not started, so a robot kept ready runs none of its behaviours; a Reachy Mini stays as it was, awake once it has been, since it sleeps at the disconnection.
- **can still be shut down** with `release_embodiment`: it is exited and defined; a switch or a `prepare_embodiment` makes it ready again.
- **still getting ready when the session closes**: its preparation is cancelled at once, without the wait a switch in progress gets, and the body is exited, bounded to 30 s, so what came up (a simulator, a daemon) is taken down ("Closing during a switch").

The cost is the robot connection or the simulator held for the whole run, and the two bodies' devices open together while another body is the agent's (open question 2). Without `keep_ready`, a body is made ready on demand, at its switch or from the page, and exited when switched away from.

### The plan

```python
# src/wica_interaction/embodiment_switch.py
@dataclass(frozen=True)
class EmbodimentSwitchPlan:
    source: str
    target: str
    deactivated: tuple[str, ...]  # the source's own that are on: off with their body
    activated: tuple[str, ...]  # the target's own that come on with it
    suspended: Mapping[str, str]  # on now, suspended by the switch: name → why
    resumed: tuple[str, ...]  # suspended now, on afterwards
    rebound: tuple[str, ...]  # on now and afterwards, given the target's devices
    kept: tuple[str, ...]  # on now and afterwards, untouched
    commands: tuple[str, ...]  # the Commands the switch waits for
    output: (
        str | None
    )  # who carries the output Command afterwards; None: a fallback, or none
    problems: tuple[str, ...]  # why it cannot be applied, one sentence each
    still_suspended: Mapping[
        str, str
    ]  # suspended now and afterwards: name → why with the target

    @property
    def ok(self) -> bool: ...

    @property
    def done(self) -> bool: ...  # the target is already the activated body
```

`plan_embodiment_switch(name)` computes it and changes nothing. It is a pure function of what the session holds, in `embodiment_switch.py`.

- **What is deactivated**: the source's own capabilities that are on. The session records which, for the next time this body is activated.
- **What is activated**: the target's own capabilities, as the file's `activated.embodiments` says the first time, and as they were when the body was last deactivated afterwards.
- **What is suspended**, among the capabilities that belong to no body, with the reason the agent and the page read:
  - a capability whose slot the target does not fill: `needs a camera; reachy has none`;
  - a capability written for another body type: `is for a reachy embodiment`;
  - a capability whose definition is for other bodies: `is for laptop`;
  - a capability of a kind one of the target's own holds, the body's own winning: `reachy's own speech is on`;
  - one of two of the same kind that would both be on, which turning them on and off with different bodies can lead to. One whose definition names the target wins over one for every body, suspended with `robot_voice is for reachy`. When both name it, or neither does, the one that is on stays: `voice is on`. The other is on again at the next switch to a body where they do not clash; it does not come back by itself when the winner is turned off; One that would lack what it requires is suspended for that, and takes no other's place;
  - a capability that requires one that is deactivated or suspended: `needs robot_control`;
  - a capability that would be rebound and cannot change body: neither `rebind` nor a definition (`cannot change body: it has no rebind and no definition to build it from`).
- **What is resumed**: each suspended capability whose reason the switch removes. One that needs a slot is rebound first.
- **What is rebound**: each capability that is on, stays on, and needs a slot. The plan does not say whether it is rebound or built again: the session chooses when it applies it, from the class.
- **The Commands waited for**: those of the capabilities that are deactivated, suspended or rebound, and the output Command when its holder changes. The Command that asked for the switch is not waited for, nor cancelled when its capability goes with the switch: it could not end before the switch does. A Command names itself with `command=` when it calls `aswitch_embodiment`.
- **Problems**, any of which refuses the switch:
  - the target is not held, is unavailable, or is already the activated body (`done` is true for the last);
  - the target is not ready, when the plan is asked for alone; `switch_embodiment` prepares it first;
  - a capability that is deactivated, suspended or rebound refuses its deactivation (`hearing`, during a dictation), unless `force`;
  - the external agent refuses the target ("With an external agent");
  - another switch is in progress.
- **A pinned capability of a body is deactivated with it**: pinning forbids turning it off, not changing body.

### Applying it

`switch_embodiment(name)` prepares the target when it is not ready, then takes the lock, computes the plan and, when it has no problem, applies it:

1. **The target is started** (`start()`): a robot's bridge starts its feeds and its behaviours, and its driver's config sets the robot's state (a NAOqi robot woken, standing). It is bounded to 30 s. A raise or a timeout refuses the switch, `could not start reachy: <why>`, and nothing has changed on the agent. What the start brought up before it raised or was cut is stopped (`stop()`), so that no half-started bridge is left. **A target that was ready before the switch was asked for is then connected again**, once: it is exited, entered and started, the plan computed again over it, since a robot that rebooted or left the Wi-Fi fails here and nowhere earlier. A target that does not start is not left ready: it is exited and goes back to defined, with its error, kept ready or not, so that a preparation asked for next really connects. It comes before the wait, so that what starts during a slow start is still waited for.
2. **It waits until none of the plan's Commands is running**, read from the World. Past `wait_s`, the switch is refused, the target stopped again, and nothing has changed: `still running: say, play_emotion`. With `force`, it does not wait: they are cancelled. So "I am switching to the robot" is said whole, by the voice it started with. The plan is computed again over what is held then.
3. **The old body is deactivated**:
   - the producers of what is deactivated, suspended or rebound are stopped;
   - what is deactivated or suspended is taken off the agent, in reverse order: sections, guards, Commands and entries removed ([activation.md](activation.md), "The session"). The output is cleared without a fallback being set in between.
4. **The new body is activated**:
   - the persona is set: the character and the target's part;
   - `session.embodiment` and `embodiment_name` become the target;
   - the external agent changes body ("With an external agent");
   - what is rebound is rebound, or built again without `rebind` ("Without `rebind`: built again"), and its producer started. One whose start fails is off, not suspended, with only what requires it;
   - what is activated and what is resumed is put on the agent, in order: the body's own, then the others. One the agent or the World refuses is left off, with its line;
   - what comes on hears silence when the person has muted the microphone, since the target's was muted before it was entered ([device.md](device.md), "Muting the microphone");
   - the output is settled once: the capability that carries one, else a fallback ([activation.md](activation.md), "The fallback output").
5. **The bodies' own ends**, side by side: the old body's `on_deactivation()`, then `stop()`, then its exit (devices closed, `disconnect()`); the new body's `on_activation()` ("The hooks").
6. **`on_embodiment_switch` callbacks** are called, once, with the plan. The `on_change` callbacks are not called for what a switch deactivates, activates, suspends and resumes.

- **The target runs before anything reads it.** A capability rebound in step 4 reads a microphone and a camera that are streaming: a NAOqi robot's microphone takes no reader before its bridge runs.
- **Steps 3 and 4 are back to back**, under the lock, and wait on no network and no person: the agent's next step has the new body whole.
- **The old body's disconnection comes after them, not between them.** The agent cannot be paused: a robot takes seconds to disconnect, and a step taken in that time would find no body at all. Deactivated, the old body has nothing on the agent and nothing reading its devices; step 5 is what is left of it.
- **Nothing after step 2 can refuse.** A `rebind` or a build that raises suspends that capability; a hook, a stop or an exit that raises or hangs is logged and bounded like a teardown step. The switch is done all the same.
- **The outcome's sentence says the body and what changed**: `Your body is now reachy. On: reachy.speech, reachy.robot_control, reachy.people, reachy.tracking, hearing, hand_signs. Suspended: speech (reachy's own speech is on).` The old body's own capabilities are not named: they went with it.
- **Before `start()`**, a switch works the same way, the producers and the hooks aside: no body has been the agent's yet, and `start()` runs `on_activation` of the body activated then.
- **`close()`** exits every body that is entered, the activated one last, after its `on_deactivation()` and its `stop()`. Each body's stop and exit is bounded as in a switch, 30 s.

### Cancelling a switch

The person says "no, stay" while the robot gets ready, and the agent cancels its Command; or a caller of `aswitch_embodiment` is cancelled. The switch runs in a task the session owns, so what the cancel does depends only on how far the switch is:

| Cancelled during | What happens |
|---|---|
| The preparation | It is cut, and the body exited |
| The target's start | It is cut, the target stopped, then released when the switch had made it ready |
| The wait for running Commands | The target is stopped, then released when the switch had made it ready |
| Step 3 or later | Nothing is cut: the switch ends whole |

- **Undone, nothing has changed on the agent**, and the body is as it was before the switch was asked for, as after a refusal. `on_embodiment_switch` is not called.
- **Undoing takes a moment** (a robot stopped, a daemon taken down): another switch asked meanwhile is refused, `another switch is in progress`.
- **The one who cancelled does not wait**: its call ends cancelled at once. When the switch ends whole all the same, the `on_embodiment_switch` callbacks are called, and `self_setup` tells the agent, whose Command says "cancelled": `The switch you cancelled was already being made.` followed by the outcome's sentence, in `embodiment_change`.

### Closing during a switch

- **A preparation, a switch or a release in progress ends before `close()` tears anything down**, so that no body is entered behind the teardown and none is exited in the middle of a switch.
- **`close()` waits for it up to 30 s**, then cancels it; a body kept ready that is still getting ready in the background is cancelled at once, nobody waiting for it ("A body kept ready"). A preparation cancelled while its body enters exits the body, bounded to 30 s: what a cut connection opened is closed. Whether a driver cancelled inside its own `connect()` leaves nothing behind is that driver's ([embodiment.md](embodiment.md), "A body that can be switched to"): the Reachy Mini's and the NAOqi robots' drivers each unwind what their `connect()` brought up when it is cancelled, then let the cancel through.
- **A body whose entry ends once `close()` has begun is exited again**, and the preparation answers `the session is closed`.
- **Once closed**, a preparation, a switch and a release are refused with `the session is closed`; a call that `close()` cancelled answers the same.

## The hooks

```python
class Embodiment:
    description: ClassVar[str] = ""  # one line: what this body is

    async def on_activation(self) -> None: ...  # this body was just activated
    async def on_deactivation(self) -> None: ...  # this body was just deactivated
```

- **Both do nothing by default**, run on the loop, and are bounded to 10 s each. One that raises is logged.
- **They are the body's own, not Commands**: the agent does not have to remember them, and they play when it has no voice.
- **`on_activation` runs each time the body is activated**: in a switch, and once the session has started for the starting body. **`on_deactivation`** runs in a switch, before the body is exited, and at `close()`.
- **They are apart from `start` and `stop`**: `start()` runs what the body runs while it is the agent's, and can refuse the switch; the hooks are signs, and cannot. `on_activation` is the sign that it is the agent's body now.
- **The Reachy Mini**: `on_activation` plays one short welcoming emotion of its library; `on_deactivation` does nothing, the robot being put to sleep when its bridge disconnects ([reachy-embodiment.md](reachy-embodiment.md)).
- **A NAOqi robot**: neither. Its state when it starts (woken, standing, breathing, awareness) and when it stops (the state it was found in) is its bridge's config, `state` ([naoqi-embodiment.md](naoqi-embodiment.md), "The robot's state"): the app neither wakes nor rests it.
- **The computer**: neither.
- **`description`** is what the agent's section and the page say of a body type: `A Reachy Mini, a small desktop robot`.

## `self_setup`

| Part | What |
|---|---|
| Command | `switch_embodiment(name)` |
| Entry | `embodiment_change`: a switch the agent did not make |
| Instructions | a list of the bodies, at the end of its section |

- **The Command calls `aswitch_embodiment(name, by="agent")`** and returns the outcome's sentence. It is long-running: it lasts the time the body takes to get ready, and its end wakes the agent, with its new body or with the reason it still has the old one. It never raises.
- **The Command, the entry and the bodies are there only when the session holds more than one body** when `self_setup` is built: a file with one body gives the agent the Commands and the prompt it gave.
- **Its section gains the bodies**, rewritten after each switch:

  ```
  Your body now: laptop (the computer you run on).

  You can switch to:
  - reachy: A Reachy Mini, a small desktop robot.
  ```

  with the rule: switch when the person asks; say that you are switching before you call it; it can take up to a minute. An unavailable body is not listed.
- **The catalog gains a heading for what is suspended**, with why: `Suspended with this body`. Another body's own capabilities are not in the catalog: the agent has them by switching.
- **`locked` may name a body**: the agent may not switch to it, nor from it. The page and the app's code are not bound.
- **`embodiment_change`** is a one-shot entry, like `capability_change`: `The person switched your body to reachy.` followed by the outcome's sentence. Written for a switch whose `by` is not `"agent"`, and for one the agent cancelled too late ("Cancelling a switch").
- **Without `self_setup`**, the session's calls work all the same.

## With an external agent

```python
class ExternalAgent:
    def refuses_embodiment(self, embodiment: Embodiment) -> str | None: ...
    async def change_embodiment(self, context: ExternalAgentContext) -> None: ...
    def stands_for_now(self) -> tuple[str, ...]: ...
```

- **`refuses_embodiment(embodiment)`** is asked when the plan is computed, with the ready target: a sentence, or `None`. The session itself refuses a body that does not fill a slot the agent's `needs` names, from the agent's definition: `the agent needs a microphone; nao has none activated`. `refuses_embodiment` adds what only the agent knows; it refuses nothing by default. An agent that cannot change body at all says so there.
- **`change_embodiment(context)`** is called in step 4, with the context of the new body: the agent takes its devices from it, as a capability does in `rebind`. It is optional. It must not raise for a body it did not refuse; one that does is the `Agent: <why>` line, and the session goes on as with an agent that stopped by itself.
- **Without `change_embodiment`, an agent that reads a device is built again** in step 4, the fallback, as a capability without `rebind` is:
  1. the producers of its own capabilities (what it brings, `capabilities()`) are stopped and they are taken off it; then it is stopped (`stop()`);
  2. its definition's class builds it again through `from_definition`, with the context of the new body, over the same `Wica`: the World and its values, the agent Events and the latency collector are kept;
  3. the persona is set on it, and every capability that is on is wired into it again: its Commands, guards and section, and the output Command;
  4. its own capabilities are replaced by those of the new object, under the same names, and put on again;
  5. it is started (`start()`) when the session was. When the first one had failed to start with the session, nothing ran: this one's start is the agent's first, and the producers of every capability left on start with it.

  What the agent held itself is lost: a server's session and its history, for one that has one. One that fails to build or to start is the `Agent: could not change body: <why>` line, and the session runs on without an agent, as when one stops by itself. An agent whose `needs` is empty reads no device: without `change_embodiment` nothing is done for it.
- **`stands_for_now()`** is what the agent does the job of at this moment, where `stands_for(settings)` is what the file is checked against at start. The kind rule and `requires` read it after `change_embodiment`. `None`, the default, keeps what `stands_for` said at start.
- **While the agent says the replies itself, no fallback is the output Command**: the session leaves the page's out, with its section ("You have no voice here"), and settles it again at each switch once the agent has changed body. A switch to a body where the replies are text gives it back.
- **`context.voice`** (`ExternalAgentContext.voice`) says whether a capability, not a fallback, will carry the output Command once the switch is applied: what `"auto"` settles the reply mode on.
- **The realtime agent** ([realtime-agent.md](realtime-agent.md)):
  - **its microphone is rebound**: the reading of the old one is stopped, the new body's source is asked for, with a resampler for its format, and reading starts again. The session on the server stays open: the history is kept;
  - **a reply in progress is waited for** in step 2, as any running output is. While the replies are audio no capability holds the voice: the agent's own `say` is waited for at every switch, since the speaker it plays on is the old body's, closed at its exit;
  - **the reply mode becomes a state that is settled at each switch**, by the rule it is settled with at start. `"audio"`: the target must have its `speaker` activated, else the switch is refused. `"text"`: nothing is asked. `"auto"`: text when a capability that will be on carries an output Command, else audio when the target's `speaker` is activated, else text;
  - **a change of mode is one `session.update`**: who answers the person's speech (the server by itself with audio, the agent's own request with text) and what each reply is asked as. Its player changes with it: the body's speaker, or the session's output Command. Its own "How you speak" section is added with audio and removed with text;
  - **what it does the job of does not change**: `hearing`, and `speech` only when `reply_mode` is `"audio"`. In `"auto"` an activated `speech` is what speaks, so a body's own `speech` that its list activates makes the mode text, and a body with a speaker and no `speech` makes it audio: the file's lists decide per body;
  - **an output Command given while it says the replies in audio** (`"auto"`) is kept for when a switch makes them text, not refused;
  - **its tools** change as at any activation: one `session.update` once the switch is applied, not one per capability.
- **An agent with no code for it** keeps working when it needs no device, is built again when it needs one, and refuses any switch to a body that lacks one it needs.

## The page

A section **"The agent's body"** on the Interaction tab, above "What the agent can do", when the session holds more than one body, or one that did not start.

- **One row per body**: its name, what it is (its description), and its state in plain words: "in use", "ready", "not ready", "getting ready…", "could not start: <reason>", "not available: <reason>".
- **A choice of the bodies that can be switched to and one button**, "Use this body" (`switch_embodiment`, `by="person"`). The switch runs in the button's own worker: while the body gets ready the row says so and the page stays usable.
- **A body that did not start with the session is tried again by the same button.** There is no body to leave, so nothing is turned off: what belongs to no body (the page, `self_setup`) stays on. What the file turns on with that body comes on, and its line leaves the banner. A body the check blocked is not a choice: its row says why.
- **Two more buttons on the body chosen**: "Get ready" (`prepare_embodiment`), so that the switch to it is quick, and "Release" (`release_embodiment`), which disconnects it, a simulator stopped. The body in use cannot be released, nor a body while a switch is in progress or while it is getting ready: each with its sentence. A body kept ready reads "ready, kept ready".
- **A refusal is shown under the list**, as the session's sentence.
- **The page shows the activated body**: its heading names it, the camera view and its status are `session.embodiment.view()`, read at each tick; the browser tab's title stays the launched body's. The speech and vision panels, the mute button and "Stop dictation" act on what is on at that moment, looked up at each use: with a recognizer per body, the one in use ([app.md](app.md), "The mute button"). So do the transcript's labels.
- **"What the agent can do"** has one row per capability the session holds, read at each tick: a body's own appear once that body was made ready. A suspended one reads "paused: <reason>" and is ticked (turned on), and one of a body that is not the activated one reads "comes with <body>" and cannot be ticked.
- **`AppSystem.body_in_use` and `body_name`** are what the session says at the moment they are read; `embodiment` and `display_name` stay the launched body's, the system being a frozen record.

## A session from a config

`Session.from_config` ([session.md](session.md), "A session from a config") changes in three places:

1. **Every body the file defines is constructed** and held (`add_embodiment`), with its part of the persona read; the unavailable ones are recorded. No I/O.
2. **The starting body is made ready and activated** as today: `before_enter`, `enter`, its own capabilities added `body=<name>`, the definitions that can run with it built and added. The persona is the character and its part.
3. **The others stay defined** until they are prepared. A definition suspended with the starting body for a slot it does not fill is not built: it is listed in `session.unavailable` with its reason, and built, held suspended, when the first body it can run with is made ready; the switch to that body resumes it. One suspended for a kind the body's own holds can run over the body's devices: it is built and held suspended.
- **With one body defined**, a definition set aside for the body's own capability of its kind is held ready, as before: nothing is suspended in a file with one body.

- **`embodiment=`** still replaces the starting body with one the app changed first. **`embodiments=`**, a mapping from a name to a body, does it for any of them.
- **A file with one body** gives the session it gave: the same names, the same order, the same first prompt.

## A template

`examples/configs/computer-and-reachy.json`: the computer and a simulated Reachy Mini, `self_setup` activated, the computer activated at start. "Switch to the robot" and "come back to the computer" by voice or typed.

## What changes in the other specs

Applied with the plan that builds this spec.

| Spec | Change |
|---|---|
| [configuration.md](configuration.md) | Several bodies, the definition's `persona_file`, `activated` in its two forms, the rules per body, `bodies`, `start`, `embodiment(name)` |
| [activation.md](activation.md) | Suspended; `Held`'s new fields; `add(body=)`; the report per body; "Later" reduced |
| [session.md](session.md) | The calls of "The session" above; `from_config`; `close()` over every entered body |
| [embodiment.md](embodiment.md) | `description`, `on_activation`, `on_deactivation`; a body entered and exited more than once in a run |
| [device.md](device.md) | "What is active" as a state per body; "Later" reduced to what is left |
| [capability.md](capability.md) | `rebind`; a definition built with the first body it can run with; "Later" reduced |
| [asr-bridge.md](asr-bridge.md), [gesture-input.md](gesture-input.md) | What `rebind` does for `hearing` and for `hand_signs` |
| [computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md), [naoqi-embodiment.md](naoqi-embodiment.md) | Each body's part of the persona, its hooks, what entering it a second time does |
| [external-agent.md](external-agent.md) | `refuses_embodiment`, `change_embodiment`, `stands_for_now` |
| [realtime-agent.md](realtime-agent.md) | The microphone and the reply mode at a switch; the open question it closes |
| [app.md](app.md) | The section on the page; the title and the views showing the activated body |
| [e2e.md](e2e.md) | The scenario below |
| [project.md](project.md), [testing.md](testing.md) | The new module; the fakes that follow |

## Later

- **Standalone devices**, kept across a switch, and a definition naming the slot it binds to ([device.md](device.md), "Later").
- **A fallback body**: another body activated at start when the first cannot be entered.
- **Devices turned on and off in a running body.**
- **A switch written back** to the activation file.
- **Changing agent while running.**
- **Several bodies activated at once.**
- **A default and an override for one body.** A definition that names a body would win over one without `embodiments` on that body, the latter suspended there (`nao_hearing is for nao`); two lists that name the same body would still be refused. It only accepts files that are refused today ("A definition for some bodies only"), so no file that loads now changes meaning and the API stays as it is. To settle then: whether the default comes back on that body when the override is turned off while it runs.

## Testing

Fast tier, over two `FakeEmbodiment`s with different slots and catalogues, and WICA's scripted `fake` provider.

`tests/test_embodiment_switch.py`, with `tests/test_switch_failures.py` (a switch that fails or is cut short) and `tests/test_after_a_switch.py` (the mute, the page, the fallback, two definitions of a type), on a session built in code:

- a body added is defined and not entered; prepared, it is entered, its own capabilities are built and held, and nothing of it is on the agent: no Command offered, no section in the prompt, no producer started;
- a prepare whose `connect` raises leaves the body defined with the reason, the agent untouched with its body, and a second prepare can succeed;
- the plan, computed and nothing changed: what is deactivated with the old body and activated with the new one, what is suspended, each with its reason (a slot not filled, a kind the body's own holds, a requirement that went), what is resumed, rebound and kept, the Commands waited for, the output's holder; each problem with its sentence;
- a switch applied: the next step's prompt holds the character, the new body's part and the new sections, and none of the old body's; the old body's Commands are gone and the new one's are callable; history still shows what was observed and called before;
- a rebound capability is the same object before and after; its producer was stopped, `rebind` called with the new body's context, its producer started; what it delivers lands in the World under the same key; its Commands were never unregistered; a kept one had its producer running throughout;
- a `rebind` that raises suspends that capability with its line and the switch is done; the next switch rebinds it;
- a capability that needs a slot and has no `rebind` is built again over the new body, under its name; one built in code is suspended;
- the wait: a switch asked while a Command of a rebound capability runs applies only once it has ended; the output Command is waited for when its holder changes, and not when it stays; a reply the external agent says itself is waited for at every switch; a Command of a kept capability is not waited for; past the timeout the switch is refused, naming what runs, and nothing has changed; `force` cancels and applies;
- the output: the new body's voice is the output afterwards; a body with no voice gets the fallback, its section added once;
- a suspended capability is on again after the switch back, without anyone asking; turned off while suspended, it does not come back; `activate` of one that cannot run with the activated body is refused with the reason; a body's own capability is never suspended: off and unavailable while another body is activated, `activate` refused;
- a body's own capability turned off is still off when its body is activated again;
- a definition suspended with the starting body is built when the first body that fills its slot is made ready, and on after the switch;
- a capability that refuses deactivation refuses the switch, nothing changed; `force` passes it;
- the start: a ready body is not started; the switch starts the target before it waits, and before anything is rebound; a start that raises refuses the switch, nothing changed, what it started stopped, the target released when the switch prepared it; a wait that refuses stops the target it started; before the session starts, a switch runs no hook and `start()` runs the new body's `on_activation` once;
- the order: the old body's capabilities off before the new one's are on, with no step of the agent in between; `on_deactivation` of the old, then its stop, then its exit, `on_activation` of the new; a hook that raises or hangs does not undo the switch; `on_activation` once at start; `close` exits every entered body;
- a switch and an activation asked together run one after the other; a second switch asked during one is refused; a release asked during a switch, or while the body gets ready, is refused;
- a switch cancelled during the preparation, the start and the wait: undone, the target stopped and released, the agent untouched, and the next switch goes through; cancelled while it is applied or during the ends: done whole, the callbacks called;
- a ready body whose link dropped: the switch connects it again and is done; one that still does not start is defined with its error, and preparing it connects anew;
- a device that failed to open, tried again at the next entry: its slot filled, its line gone, the capability that needs it on after the switch;
- two definitions of a type turned on with different bodies: the one that names the body is on, the other suspended with its reason, then on again with the other body;
- the Command that asks for the switch belongs to a capability the switch suspends: not waited for, not cancelled, its result written;
- the mute: set with one body, what comes on with the next one hears silence from its first chunk;
- closing: during a preparation or a release, `close()` waits for it and the body is exited; a preparation that does not end is cancelled and its body exited; during a switch, the switch ends whole before the teardown; once closed, a switch and a preparation are refused;
- `on_embodiment_switch` called once with who asked; `on_change` not called for what the switch changed;
- a switch to the activated body, to an unknown or an unavailable one: each its sentence;
- a body kept ready: made ready when the session starts, connected and not started, nothing of it on the agent; the session usable while it is still getting ready; switched away from, stopped and not exited, and switched back to with no new connection; one that cannot connect stays defined with its reason; a switch to it that refuses leaves it ready; the session closing while it gets ready cancels it and exits it; shut down, then made ready again.

`tests/capabilities/hearing/test_hearing.py`, `hand_signs/test_hand_signs.py`, `speech/test_speech.py`: each capability rebound to a second device reads or plays there and no longer on the first; `hearing` keeps its bridge, and has its engine built again only for another format; `hand_signs` keeps its settings and entries; `speech` says the new place in its section.

`tests/test_config.py`: several bodies loaded, each parsed with its own lists; `activated` in both forms, and a body given both ways refused; a name in `activated.embodiments` that is not defined; an activated definition suspended with a body, with its reason, one that runs with no body refused; a body whose class cannot be loaded unavailable, the starting one too; a body's `persona_file` resolved against the file's directory; a file with one body loading as before, the old fields the starting body's; the report listing each body.

`tests/test_session.py`, `from_config`: a file with two bodies gives a session holding both, the starting one activated and the other defined and not entered; a switch on it rebinds the definitions that read a device and builds none of them twice; the first prompt of a file with one body is unchanged.

`tests/capabilities/self_setup/test_self_setup.py`: the section lists the body and the ones that can be switched to, and is rewritten after a switch; a scripted agent calling `switch_embodiment` gets the sentence and can call the new body's Command at its next step; a failed prepare returns the reason and the body is unchanged; a locked body refused; a switch by the person lands in `embodiment_change` and wakes the agent.

`tests/test_embodiment_switch.py` and the realtime agent's tests, on its fake server: an agent asked before a switch, its refusal a problem of the plan; `change_embodiment` called with the new body's context; the realtime agent reading the new microphone after a switch, the server's session the same one; `"auto"` going from audio to text and back with the bodies, the server told once each time, the reply said by the new body's voice; `"audio"` refusing a body without a speaker, and waiting for the reply it is saying.

`tests/test_session.py`: a body entered, exited and entered again holds the capabilities it built the first time, its own and others. Each body's tests: its hooks, and a second `connect`.

`tests/app/test_app_ui.py`: the rows and their plain-word states, the button switching the body, a refusal shown, the title and the camera view showing the activated body; a body got ready and shut down from the page, the body in use refused, a body kept ready said so. `tests/app/test_check.py`: one block per body, a body kept ready said so. `tests/test_config.py`: `keep_ready` read into the definition and the report, a value that is not a boolean refused.

End-to-end tier ([e2e.md](e2e.md)), in the robot's tier, from `computer-and-reachy.json` with the simulator: a spoken request to switch to the robot is followed by the robot's own voice answering and one of its Commands callable; a request to come back, by a reply played through the computer's speaker; the conversation's history holds both. Again with the robot kept ready: ready before the person speaks, and still ready at the end.

## Open questions

1. ~~**What a rebind takes in each capability.**~~ Settled while building: the recognizer is kept behind its bridge unless the format changes; the gesture input reads through a feed whose source changes, its models loaded again when it starts; a voice's engine cannot change where it plays, so `speech` builds it again behind the same `say`.
2. **Two bodies entered together.** Seen to work on the end-to-end scenario on macOS: the computer's microphone and the simulated Reachy Mini's, both on the cable, open together between the moment the robot is ready and the end of the switch. On macOS a webcam shared by two simulated bodies (a Reachy Mini and a Nao) works during a switch between them, as long as both read it at the same size: a webcam has one mode for all its readers, and a reader opening it at another size changed the other's picture (the NAOqi simulator, before it asked for a size). With a body kept ready the devices are held together for the whole run, not only for a switch. Not seen on Linux, where a webcam often takes one reader only.
3. **What the agent does with a switch.** Whether a model says it is switching before it calls the Command, waits for the end, and speaks as its new body afterwards, is to be seen on real models. The wording of the section and of each body's part will follow.
4. **What each body does when it is activated and deactivated.** The emotion a Reachy Mini plays and a NAOqi robot's wake and rest are first choices, to be judged on the robots.
5. **A history that mixes two bodies.** The agent reads calls to Commands it no longer has, and with the realtime agent a history of audio and text replies. Every provider accepts the first; how a model behaves on either is to be watched.
6. **A timeout on making a body ready.** It is the body's own today ([embodiment.md](embodiment.md), open question 2). The agent's Command waits as long.
7. **The wait's timeout.** 10 s by default, refusing past it. Whether a long reply or a long dance makes the agent's own switch fail too often is to be seen; the answer may be a longer default, or the agent told to switch again.
