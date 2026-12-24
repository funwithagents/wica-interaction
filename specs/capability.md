---
code:
  - src/wica_interaction/capability.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/config.py
  - src/wica_interaction/capabilities/hearing/capability.py
  - src/wica_interaction/capabilities/hand_signs/capability.py
  - src/wica_interaction/capabilities/page/capability.py
  - src/wica_interaction/capabilities/speech/capability.py
  - src/wica_interaction/embodiments/reachy/robot_control.py
  - src/wica_interaction/embodiments/reachy/people.py
tests:
  - tests/test_capability.py
  - tests/app/test_system.py
  - tests/test_config.py
  - tests/capabilities/page/test_page.py
  - tests/capabilities/hearing/test_hearing.py
  - tests/capabilities/hand_signs/test_hand_signs.py
---

# Capability

**Status:** Implemented

## Purpose

What the agent can perceive and do has been wired by hand in the lifecycle: `build_system` registered `speech_input`, the hand entries and the body's inputs one after the other, `wire` registered the dictation Commands and the body's, and three places appended text to the persona. Each of these is a bundle of the same kind (World entries, Commands, and the instructions that teach the model to use them), but nothing named the bundle. So a new one, a game or a new sense, had no place to plug into and had to rewrite the lifecycle around itself.

A **capability** is that bundle, named. It groups everything the agent needs for one thing. It is the unit the config lists and the lifecycle builds, and the agent or the person activates and deactivates it while the app runs ([activation.md](activation.md)).

An **embodiment** stays what it is, the body that owns hardware ([embodiment.md](embodiment.md)), and becomes a **provider** of capabilities built on that hardware. It also **holds** capabilities others add to it: a package adds something to a robot whose code it does not own ("Capabilities bound to a body").

## Decided

- **The unit is called a capability.** It covers senses (inputs), means of action (Commands) and know-how (instructions). "Skill" names only the last, and is taken in agentic AI.
- **A capability is a package; a Command is a primitive.** A Command is one tool the model can call, which the WICA framework adds and removes like an entry or a prompt section. A capability is what is added to the agent, on top of an embodiment, as one piece. It brings everything its parts need to work: its Commands, its World entries and the producer that keeps them current, the instructions that teach them, the resource it runs on and its setup. Being able to switch something on and off does not tell the two apart, since a Command can be removed too; being self-contained does.
- **A Command never comes alone.** It comes inside a capability, and adding or removing the capability adds or removes all its members together. So the question is never "a capability or a Command?" but "which capability does this belong to, or is it one of its own?":
  - **One of its own** when it is useful without the others, and they are useful without it: `speech`, `hearing`, `people`, `tracking`, a game.
  - **Inside another** when it needs that capability's state or resource, or only makes sense with it: `start_dictation` is inside `hearing`.
  - **Bound to a body** when it acts through that body, even when a game ships it: a game's Command that celebrates a right guess with the robot's emotions is a capability of its own, bound to the robot ("Capabilities bound to a body"), reading the robot's bridge. The game stays body-agnostic: it neither calls the body nor another capability's Command, and on a body with no such capability there is nothing to celebrate with. How to celebrate is that capability's instructions; the game's rules may still say "celebrate if you can", text about behaviour that applies to nothing when it is off.
  - **Size does not matter.** A capability may hold one Command, or none: `people` holds only entries.
- **The embodiment is the base, and a capability relates to it in one of two ways.** A **generic** one is added on top: it names the slots it needs and never reads the body ([device.md](device.md)), `hearing` its microphone, `hand_signs` its camera, `speech` its speaker, a game none. A **bound** one is added to the body itself, is written for that body type and reads its public surface: the robot's `people`, its own `speech`, a package's face recognition over the robot's bridge ("Capabilities bound to a body").
- **A body holds its bound capabilities, whoever wrote them.** The body adds its own with `add_capability`, the call anyone else uses, and `capabilities()` lists them all. What is added to a body belongs to it: it will leave with it when the agent changes body.
- **The concept lives in this app.** The WICA framework keeps its primitives (entries, Commands, guards, the persona) unchanged.
- **An embodiment is not a capability.** It owns hardware, provides several capabilities that come up and fail one by one, and others depend on the devices it supplies.
- **Named definitions.** Every embodiment and every capability in the config is a definition: a name chosen by the person, holding a `type` and a `config`, the type's own document. Two capability definitions can share a type.
- **An embodiment type has a fixed catalogue of capabilities.** The file gives the body's own config and picks which of its catalogue are on; the body's capabilities take no settings, since what they need is in the body's config (the robot's is its bridge's config, untouched).
- **One `activated` block** says what is activated at start: the embodiment with its devices and the capabilities of its catalogue that are on, then the capability definitions that are.
- **A definition that is not activated is ready**: parsed when the file loads and built at start, off the agent ([activation.md](activation.md), "The config"). Several definitions of one type can wait in the file (a local and a hosted recognizer); switching is an edit of `activated`, or a change while the app runs. At most one capability of a kind is activated at a time.
- **Instructions are sections of the system prompt**, one WICA prompt section per capability (`add_prompt_section`), added at startup in the order of `activated`, the body's capabilities first; not World entries.
- **Text tied to a capability is that capability's instructions.** What states an ability the agent has (how it speaks, how it moves, how it follows a person) leaves the persona file for the capability that gives the ability, so the agent is never told of one it does not have. How to behave around a capability (be sparing with emotions, act in order) may stay in the persona: with the capability off, it applies to nothing.
- **The voice is a capability's.** A `speech` capability carries the output Command and says how to speak to be heard ("How you speak"); how the model issues it is WICA's primer's to teach; the embodiment has no `voice`.
- **`speech` is a capability a config defines**, a TTS engine over the body's speaker device, like `hearing` over its microphone ([device.md](device.md), "`speech`"). The robot keeps a `speech` of its own, in its catalogue, since its voice is its bridge's, like the rest of what it provides.
- **One capability of a type is active**, and the body's own wins over a definition; a capability whose needed slot the body does not fill is refused ([device.md](device.md), "What is active").
- **Without `speech`, the page provides the output**: a text-only `say` that plays nothing, its fallback, which the session sets while no voice is activated, so the replies show on the page, whatever the body ("`page`"; [activation.md](activation.md), "The fallback output").
- **Dictation is part of `hearing`.** It needs the recognizer `hearing` owns, and comes and goes with it.
- **Typed text is the page's own input.** `hearing` owns `speech_input` and is its only writer; `page` owns `typed_input`. A typed line is no longer told to the model as heard.
- **The config shape replaces the flat one in one change.** A file in the old shape is refused with a message naming the new one ([configuration.md](configuration.md)).
- **The persona is a character shared by every body and the body's own part** ([embodiment-switch.md](embodiment-switch.md), "The persona"), each holding who the agent is and the rules that hold whatever is on; what a capability teaches stays in the capability.

## The unit

```python
# src/wica_interaction/capability.py
class Capability:
    type_name: ClassVar[str | None] = None  # set by a capability a config can define
    needs: ClassVar[
        Mapping[str, type[Device]]
    ] = {}  # the slots it needs, and their kinds
    # the body type it is bound to, by type name
    embodiment: ClassVar[str | None] = None
    description: str = ""  # one line, what the type gives: listed without building
    requires: Sequence[str] = ()  # capabilities that must be activated for it
    pinned: bool = False  # never deactivated once added (the page, `self_setup`)

    def __init__(
        self,
        name: str,  # the definition's name: what `activated` and the page use
        description: str
        | None = None,  # one line, what it gives; the class's by default
        *,
        entries: Sequence[InputEntry] = (),  # the World entries it owns
        commands: Sequence[Command | Callable[..., Any]] = (),
        output: Voice | None = None,  # the output Command; the session keeps the first
        instructions: str = "",  # its section of the system prompt ("" for none)
        guards: Sequence[ResponseGuard] = (),
        effects: Mapping[str, EffectStart] | None = None,  # per Command name
        requires: Sequence[str] | None = None,  # the class's by default
        producer: Producer
        | None = None,  # what writes its entries while the agent runs
        fallback: Fallback | None = None,  # an output for when no voice is activated
    ) -> None: ...

    def refuses_deactivation(self) -> str | None: ...  # a sentence, or None

    @classmethod
    def parse(cls, settings: Mapping[str, Any], context: ParseContext) -> Any: ...
    @classmethod
    def prepare(cls, settings: Any) -> None: ...
    @classmethod
    async def before_enter(cls, settings: Any, embodiment: Embodiment) -> None: ...
    @classmethod
    def from_definition(
        cls, name: str, settings: Any, context: BuildContext
    ) -> Self: ...


class Producer(Protocol):
    async def start(
        self, deliver: Deliver
    ) -> None: ...  # on the app loop, the agent running
    async def stop(self) -> None: ...  # on the app loop, before the body exits
```

- **A capability is an object of the class `Capability`, or of a subclass.** A simple one is built directly: `Capability("wave", "Wave at the person", commands=(wave,))`. One with parts of its own is a subclass whose constructor builds them from typed arguments, keeps them as attributes, and passes the agent-facing ones to `Capability.__init__`: `HearingCapability(engine_config, mic=…)` builds the recognizer and holds its `bridge` and `mic`. The class name ends in `Capability`, so what an import brings is clear.
- **`entries` reuses `InputEntry`** ([embodiment.md](embodiment.md)): registration, the prompt wording and the transcript label travel together. An entry that is the capability's own state (a game's phase) is the same record with `triggers_llm_call=False`; one the model does not need at all (a drawing's points) also has `include_in_prompt=False` ([session.md](session.md), "Entries out of the prompt").
- **`producer` is the former `Input` without its entries.** `deliver(key, value)` writes only the capability's own keys (any other is logged and dropped) and only while the agent runs.
- **Everything is optional but the name and the description.** A capability with only instructions is legitimate; so is one with only entries.
- **The session never asks what kind of capability it holds.** It registers what the fields hold; a subclass's own attributes are for its UI.
- **What a UI reads of a capability is its attributes.** The app's ASR panel reads the `HearingCapability`'s `bridge` and `mic`, the Vision panel the `HandSignsCapability`'s `gesture`. An app holds the capabilities it built; a UI that did not build one finds it with `session.find(HearingCapability)` ([session.md](session.md)).
- **The description is shown to the model by `self_setup`**, in its catalog of what is on and ready ([activation.md](activation.md), "`self_setup`"); the page and `wica-interaction check` show it too. `description` and `requires` are declared on the class so a type is listed and checked without being built; `refuses_deactivation`, `pinned`, `Fallback` and `BuildContext.session` are [activation.md](activation.md)'s ("What `Capability` gains").

### Capabilities a config can define

A definition's `type` names a **capability class**: a `Capability` subclass that sets `type_name` and implements the config path, two classmethods, and may implement two more, `prepare` and `before_enter`.

```python
@dataclass(frozen=True)
class ParseContext:
    path: str  # the config file, for error messages
    body: BodyConfig  # the body's parsed config: its name, its slots


@dataclass(frozen=True)
class BuildContext:
    embodiment: Embodiment  # the entered body
    loop: asyncio.AbstractEventLoop  # the app loop
    latency: LatencyCollector | None  # the latency view's collector
    base_dir: str  # the config file's directory

    def device(self, slot: str, kind: type[D]) -> D: ...  # the body's device, checked
    def embodiment_of(self, kind: type[E]) -> E: ...  # the body, checked to be a `kind`
```

The context holds what any capability may need and nothing that only one does: a test that fakes a capability's parts hands the build a subclass of its class, whose constructor passes the fakes on, as it would any scripted class ("Testing").

- **`parse(settings, context)` runs when the file loads**, so a bad setting refuses the file before anything starts, as a bad section always has. It returns the capability's own settings object (an `ASREngineConfig`, a `HandSignsConfig`).
- **`from_definition(name, settings, context)` runs after the body is entered.** It takes what `parse` returned, gets the live objects from the context (the device in each slot it needs, with `context.device`, the latency collector), and ends in the constructor. One that raises costs that capability only: one banner line, `<name>: <why>`, the rest of the app up.
- **`prepare(settings)` runs before the body is entered**, on the main thread, before any worker thread starts, with what `parse` returned. It is for what cannot wait for the build: an import that must happen on the main thread, or before a robot's SDK loads its native libraries. None of this package's capabilities needs it (`hand_signs` did until 2026-12-23, for MediaPipe and Transformers: [gesture-input.md](gesture-input.md), "The `hand_signs` capability"). It does nothing by default and never raises.
- **`before_enter(settings, embodiment)` runs on the app loop, once the body is constructed and before it is entered**, with what `parse` returned, and again before each later entry: a body may forget on exit what it was given (the robot's bridge resets a registered face detector when it stops). It is for what a body takes only before it connects: a bound capability hands the robot's bridge a face detector there ("Capabilities bound to a body"). It does nothing by default. One that raises costs that capability only: `<name>: <why>`, and it is not built. It does not run for a body the definition is not for (its `embodiments`).
- **The two are required of a class that sets `type_name`.** `Capability.__init_subclass__` refuses, with a `TypeError` where the class is defined, a class that sets `type_name` without overriding both. The constructor's arguments are each capability's own and are not checked: no generic code calls the constructor, the config path does.
- **They are found by Python entry point**, group `wica_interaction.capabilities`, each naming its class, through the registry ([session.md](session.md), "The registry"). So a package installed next to the app adds one without the app naming it. The app declares its own three, `hearing = "wica_interaction.capabilities.hearing.capability:HearingCapability"`, `hand_signs = "wica_interaction.capabilities.hand_signs.capability:HandSignsCapability"` and `speech = "wica_interaction.capabilities.speech.capability:SpeechCapability"`, in its `pyproject.toml` the same way. An entry that is not a `Capability` subclass with that `type_name` is refused, naming it.
- **`needs` is checked when the file loads**, against the slots the body fills, and the devices are given at build ([device.md](device.md), "Needs").
- **An unknown type** refuses the file, naming the definition and the installed types.
- **The body's capabilities set no `type_name`.** They take no settings of their own: what they need is in the body's config ("The embodiment provides capabilities").

### The app's capabilities

| Capability | Class, built by | Entries | Commands | Instructions | Producer |
|---|---|---|---|---|---|
| `hearing` | `HearingCapability` (`capabilities/hearing/capability.py`), over the `microphone` device ([asr-bridge.md](asr-bridge.md)) | `speech_input` | `start_dictation`, `stop_dictation` | "Dictation" | the ASR bridge |
| `hand_signs` | `HandSignsCapability` (`capabilities/hand_signs/capability.py`), over the `camera` device ([gesture-input.md](gesture-input.md)) | `hand_gesture_1` … `hand_gesture_<max_hands>` | — | "Hand signs" | the gesture input |
| `page` | `PageCapability` (`capabilities/page/capability.py`), by the app, always ("`page`") | `typed_input` | — | "Typed text"; "Your replies are shown as text" when it provides the output | the typed text |
| `speech` | `SpeechCapability` (`capabilities/speech/capability.py`), over the `speaker` device ([device.md](device.md), "`speech`"); on the Reachy Mini, its own `RobotSpeechCapability` | — | — (it is the `output`) | "How you speak", saying where the voice comes out | — |
| `robot_control` | `RobotControlCapability` (`embodiments/reachy/robot_control.py`), by the Reachy Mini | — | `play_emotion`, `get_motors_state`, `set_motors_state` | "How you move", then "Your emotions" when the names were read | — |
| `people` | `PeopleCapability` (`embodiments/reachy/people.py`), by the Reachy Mini | `person_event`, `people_in_view`, `personal_space`, `tracked_person` | — | "The people around you" | the people input |
| `tracking` | `TrackingCapability` (`embodiments/reachy/robot_control.py`), by the Reachy Mini, requires `people` | — | `start_tracking`, `stop_tracking` | "Following a person" | — |

The instructions are the persona text that was appended at startup or written in the persona files, moved: the "Dictation" section leaves the two persona files for `hearing`; "How you speak" leaves them for `speech`; the robot's "How you move" leaves its persona for `robot_control`, its emotion names after it; the paragraph on following a person leaves "The people around you" for `tracking`; the voiceless computer's "Your replies are shown as text" moves to `page`.

### Muting: `mute`

`mute(muted)` tells a capability that the person muted the microphone, or unmuted it. It does nothing by default. One that listens to the person gives its recognizer silence while *muted* is true. The session calls it on every capability held when `Session.mute` is called, from the caller's thread, and with `True` on one it is about to start while the mute is on ([asr-bridge.md](asr-bridge.md), "Muting the microphone").

### Changing body: `rebind`

`async rebind(context)` gives a capability the devices of the body in *context*, in place of the ones it was built over, the same object under the same name: its entries, Commands, guards and section stay registered, and the session sets its section and its output again afterwards. It is optional: a class that does not implement it is built again from its definition through `from_definition` wherever it would be rebound, under the same name, what it held lost; one with neither `rebind` nor a definition cannot change body and is suspended. A definition is built once, with the first body it can run with, and rebound, or built again, from then on ([embodiment-switch.md](embodiment-switch.md), "Rebinding a capability" and "Without `rebind`: built again").

## Capabilities bound to a body

A capability is **bound** when it is added to a body: the body holds it, and it lives and leaves with that body.

```python
class Embodiment:
    def add_capability(self, capability: Capability) -> None: ...
    # all it holds, in the order added
    def capabilities(self) -> Sequence[Capability]: ...
```

- **`add_capability` is one call for everyone.** The robot adds its own `speech`, `people`, `tracking` and `robot_control` with it, in its `connect()`. An app adds one of its own with it, once the body is entered. The session adds a config's bound definition with it. Nothing a body does for its own capabilities is closed to another's.
- **`capabilities()` lists what the body holds**, in the order added: its own, then whatever was added to it.
- **A name is held once.** A second capability of a name the body already holds is refused with a `ValueError` naming it.
- **A body holds a capability for its own lifetime**, across an exit and a new entry: its own and others' alike. The body builds its own once, on its first `connect()`, and keeps them; nothing is dropped when it exits. Whether the agent has them is the session's: closing the session stops their producers, and the body switch will take them off the agent when the body is left and put them back when it is entered again ("Later").
- **Adding to a body does not reach the agent by itself.** The session takes what the body holds when it builds ([session.md](session.md), "A session from a config"), and an app in code adds each to its session. Adding to a body whose capabilities a running session already took comes with activation at runtime ("Later").

**A class says which body type it is written for** by setting `embodiment` to that type's name, the one a config's `type` uses:

```python
class FacesCapability(Capability):  # in a package of its own, not the robot's
    type_name = "acme_faces"  # what a config names it by
    embodiment = "reachy"  # the body type it is written for

    @classmethod
    # its settings; context.body is the robot's config
    def parse(cls, settings, context): ...

    @classmethod
    async def before_enter(cls, settings, embodiment):
        robot = cast(ReachyEmbodiment, embodiment)
        await robot.bridge.set_face_detector(lambda: AcmeDetector(settings))

    @classmethod
    def from_definition(cls, name, settings, context):
        robot = context.embodiment_of(ReachyEmbodiment)
        return cls(robot.bridge, settings, name=name)  # requires=("people",) inside
```

- **`embodiment` is a declaration, read without building anything.** It does two things:
  - `add_capability` refuses a capability whose class is written for another body type, with a `ValueError`: `'faces' is for a reachy embodiment; this body is a computer`. A body matches when its class, or a class it subclasses, has that `type_name`. A class that sets no `embodiment` may be added to any body.
  - it tells the config path that a definition goes onto the body (below).
- **A name and not the body's class**: the robot's own capabilities and the robot's class would otherwise import each other, and names are already what `type`, `requires` and "one capability of a type" compare.
- **Getting the body is a separate step.** `context.embodiment_of(ReachyEmbodiment)` returns the entered body, checked to be an instance of that class (a `LookupError` otherwise). What a bound capability reads is the body's public surface, which the body's spec states: for the robot, its bridge ([reachy-embodiment.md](reachy-embodiment.md), "`ReachyEmbodiment`"). A generic capability never reads the body.
- **The body's own capabilities set `embodiment` too**, so one check covers them and a third party's.

**In a config**, a package's bound capability is a definition like any other, under `capabilities` and `activated.capabilities`, with its `{type, config}`:

- **Checked when the file loads**, before `parse`: a definition whose class is written for another type than the activated body's refuses the file, `capability 'faces' is for a reachy embodiment; embodiment 'laptop' is a computer`. So `parse` may read `context.body` as that type's config.
- **Before the body connects**, its `before_enter` is given the body ("Capabilities a config can define").
- **Once built, it is added to the body**, with `add_capability`, and then to the agent like the body's own: its prompt section is named `<body>.<name>`. A refusal by the body (a name it already holds) is that capability's banner line.
- **`activated.embodiment.capabilities` stays the body type's own catalogue**: what the body itself builds, with no settings.
- **It may require a capability of the body's catalogue**, by name: the body's own are added first, so `requires=("people",)` is met when the file activates the robot's `people`, and is `<name>: needs people` otherwise.

**In code**, an app does the same by hand: what `before_enter` does before `session.enter(body)`, then `body.add_capability(FacesCapability(body.bridge, settings))` once the body is entered, then each of `body.capabilities()` added to the session ([session.md](session.md), "An app on the session").

**Its author carries the compatibility** with the body's public surface, as with any library it imports.

**Bound, or a device kind?** A bound capability is the tool for what is one body's own: what runs through this robot's bridge, its emotions, its tracks. A device kind ([device.md](device.md)) is the tool for what could run on several bodies: the capability asks for a slot, and each body fills it its own way. The first costs nothing to the body's owner; the second needs a kind two packages agree on.

## The embodiment provides capabilities

The class ([embodiment.md](embodiment.md)) keeps the body as hardware and has two members for the capabilities bound to it:

| Member | Role |
|---|---|
| `display_name`, `missing` | the page's title and banner lines |
| `enter()`, `exit()`, over the body's own `connect()`, `disconnect()` | connect and release |
| `devices`, `device(slot, kind)`, `add_device`, `remove_device` | the hardware, by slot: what `hearing`, `hand_signs` and `speech` are built over ([device.md](device.md)) |
| `view()` | what the page shows of the body |
| `add_capability(capability)` | binds one to the body: the body's own way to add what it provides, and anyone's to add theirs ("Capabilities bound to a body") |
| `capabilities()` | what the body holds for the agent: what it provides itself (its Commands, its perceptions, the robot's own voice, their instructions and effects) and what was added to it |

`voice`, `commands()`, `inputs()`, `prompt_addendum` and `effects()` are gone; each is a field of one of the body's capabilities.

- **The body is constructed from its config and the names of its activated capabilities**, and builds its whole catalogue its config can serve, activated or not: the session holds what is not activated ready ([activation.md](activation.md), "The body's catalogue"). What its config cannot serve (the robot's `people` with no face detection) is not built, and is in `unavailable` with why.
- **The body adds what it built with `add_capability`**, in its `connect()`, each capability that came up.
- **`capabilities()` is read after `enter()`**, and returns what the body holds, in the order added: the lifecycle orders the body's own by `activated.embodiment.capabilities`.
- **Degradation stays per component.** A body whose face detector failed returns no `people` capability and one `missing` line; its `speech` and `robot_control` are there.
- **A body's capability is named under `activated.embodiment`**, a definition under `activated.capabilities`, so the two may share a name: where it is listed says whose it is.
- **A body's capabilities are its type's catalogue** (`catalogue`, each name with its class; the class says what it gives, `description`, and what it needs activated, `requires`). The computer provides none; the Reachy Mini `speech`, `robot_control`, `people` and `tracking`; a NAOqi robot those four, its own, and `touch`. They are not found by entry point and take no settings: the body's config parser refuses an activated one its config cannot serve ([computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md), [naoqi-embodiment.md](naoqi-embodiment.md)).

## `page`

The page is the process's shell in this step: there is always one, so `page` is built by the app, needs no definition, and cannot be defined. It gives the agent two things.

**Typed text.** The typed-text box writes `typed_input`, a one-shot input like `speech_input` ([app.md](app.md), "Inputs are transient"): it triggers a step, its TTL is `TYPED_INPUT_TTL` (5 s, as for speech), and `None` renders nothing. A typed line renders `Someone typed: "<text>"`, and the transcript shows it as `⌨️ "<text>"`. An empty or whitespace line is ignored. The "Typed text" section tells the model that a person may type to it as well as speak, and that a typed line is answered like a spoken one. Without `hearing` there is no `speech_input` at all, and typed text is the only way in.

**The fallback output.** `PageCapability(fallback=True)`, the default, carries one as its `fallback`, which the session sets while no activated capability has an `output` ([activation.md](activation.md), "The fallback output"); the session leaves it out while an external agent plays its replies itself. It is a `say` that plays nothing, answers `"OK"` (or the empty-text error for a tag with nothing in it), and whose description says the replies are shown as text. The "Your replies are shown as text" section comes with it, as a section of its own, `page.fallback`, there only while the fallback is the output, saying how to write to be read; like "How you speak", it does not name the tag, which WICA's primer teaches. So the `<say>` tag is still taught and the replies show on the page, on any body. A body whose voice failed to build is this case too: its `speech` is unavailable ([embodiment.md](embodiment.md), "A voice that cannot be built is no voice").

## With an external agent

A capability is added the same way when the agent is an external one ([external-agent.md](external-agent.md)): its entries go to WICA's World, the rest to the agent. What the agent cannot take (a response guard, for one with none) refuses the capability, its line in `missing`. Its `requires` counts the capability types the agent does the job of.

## Lifecycle

`build_system` walks one list instead of naming each bundle, on a `Session` ([session.md](session.md)), which does the registering and the wiring as each capability is added:

What the lifecycle builds is everything the file lists; what `activated` names is put on the agent, the rest is held ready ([activation.md](activation.md), "A session from a config").

1. **Prepare**, then **enter** the activated embodiment: each definition's class that can run, activated or ready, `prepare`s it first, in order. Then, on the loop, each class's `before_enter` is given the constructed body, in the same order; one that raises is `<name>: <why>` and is not built. Then the body is entered. A raise there is "no embodiment": no body capability, and no `hearing`, `hand_signs` or `speech` (they need its devices), with the banner line as before.
2. **Build** the capabilities: the activated ones in order, each name of `activated.embodiment.capabilities` from `capabilities()`, then each definition of `activated.capabilities` through its class's `from_definition`; then the ready ones, the rest of what the body holds, then the other definitions, a definition set aside by the body's own capability of its type among them ([device.md](device.md), "What is active"). A definition whose class is written for the body's type is then added to the body, and its section is named after the body, like the body's own ("Capabilities bound to a body"). A name the body did not provide (it degraded) is skipped, its `missing` line already given.
3. **The agent**, with the config's persona file.
4. **Each capability added to the session**, in the order of step 2, the ready ones held without being activated, then `page`. Adding checks `requires` against what is already added (a miss is `<name>: needs <required>`), drops a second `output` with a banner line (only a `speech` carries one today, and one of a type is active, so this guards against a third-party capability), registers the entries, the Commands and the guards, adds the instructions as a WICA prompt section of its own, sets the output and hands the effects to the latency view. A key, Command or section name already held drops that capability with a banner line, whatever it had registered undone. So the persona reads: the persona file, then each section in the order of step 2, `page` last. A body's capability's section is named `<body>.<capability>` (`reachy.speech`), a definition's after the definition, the page's `page`.
5. **Start**: the agent, then each activated capability's producer, in order.
6. **Close**: the agent, the running producers in reverse order, then the body.

**What the model sees.** For each committed template, the Commands and the World entries are those of the flat config it replaces, the page adding `typed_input`. The persona text holds the same sections, reordered: the persona file now carries who the agent is and the rules that hold whatever is on, then come the body's capabilities' sections (the robot's "How you speak", "How you move", "The people around you", "Following a person"), then the definitions' in the order of `activated` (on the computer "How you speak" first, `speech` being listed first in its template, then "Dictation" and "Hand signs"), then the page's "Typed text".

## Later

Not built here; recorded so that nothing here has to be undone.

- ~~**Ready and activated.**~~ Built: [activation.md](activation.md).
- ~~**Switching body.**~~ Built: [embodiment-switch.md](embodiment-switch.md).
- **Variants of a voice.** Several `speech` definitions can wait in a file (a local and a hosted voice), as several `hearing` do; switching is an edit of `activated`. On the robot a defined `speech` would need the robot to fill the `speaker` slot, which its bridge allows ([device.md](device.md), "Later").
- **What the WICA framework provides for it.** Prompt sections added and removed by name, kept across a change of output Command, are used from startup already. `unregister_command` removes a Command, a call already issued running to its end; every provider accepts a history holding calls to a Command no longer offered. Each capability's own activation is the session's ([activation.md](activation.md)); hooks of its own beyond its producer's start and stop are that spec's "Later".
- **A capability in a process of its own**, a store, installing at runtime, permissions.

## Testing

`tests/test_capability.py`, `tests/app/test_system.py`, `tests/capabilities/page/test_page.py` and `tests/test_config.py`, over a `FakeEmbodiment` and scripted capability classes handed to the build in place of the entry points; the app's own run as subclasses that only fake their recognizer, their hand models and their TTS engine (`fake_hearing`, `fake_hand_signs`, `fake_speech` in `tests/fakes.py`), their `parse` and `from_definition` the real ones:

- a capability's entries render in the prompt through their `serialize_fn`, its Commands route back to it, its instructions appear in the first step's prompt, its producer starts after the agent and stops before the body exits;
- the order of `activated`, the body's capabilities first, is the order of the persona sections and of the producers' start, reversed at stop;
- a `from_definition` that raises, an entry the World refuses, a `requires` not met: one banner line each, the other capabilities up;
- each activated definition is prepared, with its settings, before the body is entered;
- a class that sets `type_name` without `parse` and `from_definition` is refused where it is defined; an entry point that is not such a class is refused, naming it;
- a body capability the body did not provide (degraded) is skipped without a second banner line;
- no capability with an `output`: the page's text-only `say` is the output Command, its section in the prompt, and a scripted reply shows in the transcript; with `speech`, neither;
- a typed line lands in `typed_input`, renders as typed and wakes the agent, with and without `hearing`; an empty line is ignored; with `hearing`, a recognizer final still lands in `speech_input`;
- the config: an unknown type, a name in `activated` that is not defined or not in the body's catalogue, two activated definitions of one type for the same body, `page` defined: each refused with its reason (the full list is in [configuration.md](configuration.md));
- capability classes found by entry point: the app's own three are found by name through the installed package's metadata;
- a need the body's slots do not fill refuses the file; a device given at build is the body's, and an empty slot costs that capability only ([device.md](device.md), "Testing");
- a body holds what is added to it: `capabilities()` lists the body's own then the added ones, in order; a name it already holds is refused; a capability written for another body type is refused, one written for the body's type or for a type it subclasses is added, and one written for none is added to any body;
- a bound definition: one written for another body type refuses the file, naming both types, before its `parse` runs; one written for the activated body's type is given the body in `before_enter` before the body's `connect` runs, built after it with `embodiment_of` handing it the body, added to the body and to the agent after the body's own, its section named after the body; `embodiment_of` with another class is a `LookupError`; a `before_enter` that raises costs that capability only, with its line, and the body is still entered;
- for each committed template, the first step's prompt (a spoken utterance) and the registered Commands, against the expected text written in the test.

## Open questions

1. **What a capability brings to the config-driven app's page.** An app with its own UI shows its capabilities on its own page, from their states ([session.md](session.md)). Only this app's page, built for a config, would need a member to show a capability it does not know (a game's board). Deferred to a page built from what is activated.
2. **`requires` on a resource** (a camera, a mic) and not only on a capability name: needed when a capability may take a camera that is not the activated body's. Deferred.
3. ~~**`requires` checked when the file loads, for a definition.**~~ Settled: `requires` is declared on the class, and an activated definition whose class requires a capability not activated refuses the file ([activation.md](activation.md), "The config").
4. ~~**Removing a capability from a body.**~~ Settled: `Embodiment.remove_capability` ([activation.md](activation.md), "The body's catalogue").
