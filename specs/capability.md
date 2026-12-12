---
code:
  - src/wica_interaction/capability.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/system.py
  - src/wica_interaction/config.py
  - src/wica_interaction/hearing.py
  - src/wica_interaction/hand_signs.py
  - src/wica_interaction/page.py
tests:
  - tests/test_capability.py
  - tests/test_system.py
  - tests/test_config.py
  - tests/test_page.py
  - tests/test_hearing.py
  - tests/test_hand_signs.py
---

# Capability

**Status:** Implemented

## Purpose

What the agent can perceive and do has been wired by hand in the lifecycle: `build_system` registered `speech_input`, the hand entries and the body's inputs one after the other, `wire` registered the dictation Commands and the body's, and three places appended text to the persona. Each of these is a bundle of the same kind (World entries, Commands, and the instructions that teach the model to use them), but nothing named the bundle. So a new one, a game or a new sense, had no place to plug into and had to rewrite the lifecycle around itself.

A **capability** is that bundle, named. It groups everything the agent needs for one thing. It is the unit the config lists and the lifecycle builds; later, the agent or the person will activate and deactivate it while the app runs ("Later").

An **embodiment** stays what it is, the body that owns hardware ([embodiment.md](embodiment.md)), and becomes a **provider** of capabilities built on that hardware.

## Decided

- **The unit is called a capability.** It covers senses (inputs), means of action (Commands) and know-how (instructions). "Skill" names only the last, and is taken in agentic AI.
- **A capability is a package; a Command is a primitive.** A Command is one tool the model can call, which the WICA framework adds and removes like an entry or a prompt section. A capability is what is added to the agent, on top of an embodiment, as one piece. It brings everything its parts need to work: its Commands, its World entries and the producer that keeps them current, the instructions that teach them, the resource it runs on and its setup. Being able to switch something on and off does not tell the two apart, since a Command can be removed too; being self-contained does.
- **A Command never comes alone.** It comes inside a capability, and adding or removing the capability adds or removes all its members together. So the question is never "a capability or a Command?" but "which capability does this belong to, or is it one of its own?":
  - **One of its own** when it is useful without the others, and they are useful without it: `speech`, `hearing`, `people`, `tracking`, a game.
  - **Inside another** when it needs that capability's state or resource, or only makes sense with it: `start_dictation` is inside `hearing`. A game's Command that celebrates with the body's emotions is inside the game, which then depends on the capability that plays them.
  - **Size does not matter.** A capability may hold one Command, or none: `people` holds only entries.
- **The embodiment is the base, and capabilities come from two places.** Some are provided by the body and built on its hardware (`speech`, `people`). Others are added on top: they use the body's resources (`hearing` its mic, `hand_signs` its camera) or none (a game).
- **The concept lives in this app.** The WICA framework keeps its primitives (entries, Commands, guards, the persona) unchanged.
- **An embodiment is not a capability.** It owns hardware, provides several capabilities that come up and fail one by one, and others depend on what it supplies (its mic, its camera).
- **Named definitions.** Every embodiment and every capability in the config is a definition: a name chosen by the person, holding a `type` and a `config`, the type's own document. Two capability definitions can share a type.
- **An embodiment type has a fixed catalogue of capabilities.** The file gives the body's own config and picks which of its catalogue are on; the body's capabilities take no settings, since what they need is in the body's config (the robot's is its bridge's config, untouched).
- **One `activated` block** says what is activated at start: the embodiment with the capabilities of its catalogue that are on, then the capability definitions that are.
- **A definition that is not activated is kept, not loaded.** Several definitions of one type can wait in the file (a local and a hosted recognizer); switching is an edit of `activated`. At most one definition of a type is activated at a time.
- **Instructions are sections of the system prompt**, one WICA prompt section per capability (`add_prompt_section`), added at startup in the order of `activated`, the body's capabilities first; not World entries.
- **Text tied to a capability is that capability's instructions.** What states an ability the agent has (how it speaks, how it moves, how it follows a person) leaves the persona file for the capability that gives the ability, so the agent is never told of one it does not have. How to behave around a capability (be sparing with emotions, act in order) may stay in the persona: with the capability off, it applies to nothing.
- **The voice is a capability's.** The body's `speech` capability carries the output Command and teaches it ("How you speak"), and `voice` leaves the embodiment protocol.
- **The voice is configured in its body's config.** Each body speaks its own way (a TTS engine through the machine's speakers, tied to its echo canceller; the robot's own speaker), so each builds its own `speech`.
- **Without `speech`, the page provides the output**: a text-only `say` that plays nothing, so the replies show on the page, whatever the body ("`page`").
- **Dictation is part of `hearing`.** It needs the recognizer `hearing` owns, and comes and goes with it.
- **Typed text is the page's own input.** `hearing` owns `speech_input` and is its only writer; `page` owns `typed_input`. A typed line is no longer told to the model as heard.
- **The config shape replaces the flat one in one change.** A file in the old shape is refused with a message naming the new one ([configuration.md](configuration.md)).
- **The persona file stays one per body** in this step, holding who the agent is and the rules that hold whatever is on. Splitting it into a character shared by every body and the body's own part comes with switching body ("Later").

## The unit

```python
# src/wica_interaction/capability.py
@dataclass(frozen=True)
class Capability:
    name: str  # the definition's name: what `activated` and the page use
    description: str  # one line, what it gives the agent
    entries: Sequence[InputEntry] = ()  # the World entries it owns
    commands: Sequence[Command | Callable[..., Any]] = ()
    output: Voice | None = None  # the output Command; at most one capability has one
    instructions: str = ""  # its section of the system prompt ("" for none)
    guards: Sequence[ResponseGuard] = ()
    effects: Mapping[str, EffectStart] = field(default_factory=dict)  # per Command name
    requires: Sequence[str] = ()  # names of capabilities that must be activated with it
    producer: Producer | None = None  # what writes its entries while the agent runs
    state: object | None = None  # what the app's own page reads of it (below)


class Producer(Protocol):
    async def start(
        self, deliver: Deliver
    ) -> None: ...  # on the app loop, the agent running
    async def stop(self) -> None: ...  # on the app loop, before the body exits
```

- **`entries` reuses `InputEntry`** ([embodiment.md](embodiment.md)): registration, the prompt wording and the transcript label travel together. An entry that is the capability's own state (a game's phase) is the same record with `triggers_llm_call=False`; one the model does not need at all (a drawing's points) also has `include_in_prompt=False` ([session.md](session.md), "Entries out of the prompt").
- **`producer` is the former `Input` without its entries.** `deliver(key, value)` writes only the capability's own keys (any other is logged and dropped) and only while the agent runs.
- **Everything is optional but the name and the description.** A capability with only instructions is legitimate; so is one with only entries.
- **A capability is data.** The lifecycle never asks what kind it is: it registers what the record holds.
- **`state` is what a UI reads of it**, a public type ([session.md](session.md), "Public states"). The app's ASR panel reads the `hearing` capability's `AsrBridge` and mic, the Vision panel the `hand_signs` capability's `GestureInput`. Each app builds its own page from the states of the capabilities it holds.
- **The description is not yet shown to the model.** It is what the catalog of ready capabilities will list ("Later").

### Capability types

A definition's `type` names a **capability type**: what checks the definition's settings when the file loads, and builds the `Capability` once the body is entered.

```python
class CapabilityType(Protocol):
    type_name: str  # what a definition's `type` says

    def parse(
        self, settings: Mapping[str, Any], context: ParseContext
    ) -> Any: ...  # ValueError on bad settings
    def build(self, name: str, settings: Any, context: BuildContext) -> Capability: ...


@dataclass(frozen=True)
class ParseContext:
    path: str  # the config file, for error messages
    body: ComputerConfig | ReachyConfig  # the body's parsed config


@dataclass(frozen=True)
class BuildContext:
    embodiment: Embodiment  # the entered body: its mic, its camera
    loop: asyncio.AbstractEventLoop  # the app loop
    latency: LatencyCollector | None  # the latency view's collector
    base_dir: str  # the config file's directory
    asr_engine_factory: Any = None  # the app's test seams for its own two types
    gesture_models: Any = None
```

- **`parse` runs when the file loads**, so a bad setting refuses the file before anything starts, as a bad section always has. It returns the type's own settings object.
- **`build` runs after the body is entered.** A `build` that raises costs that capability only: one banner line, `<name>: <why>`, the rest of the app up.
- **Types are found by Python entry point**, group `wica_interaction.capabilities`, each naming a `CapabilityType`. So a package installed next to the app adds a type without the app naming it. The app declares its own two, `hearing` and `hand_signs`, in its `pyproject.toml` the same way.
- **An unknown type** refuses the file, naming the definition and the installed types.

### The app's capabilities

| Capability | Built by | Entries | Commands | Instructions | Producer |
|---|---|---|---|---|---|
| `hearing` | the `hearing` type, over the body's mic ([asr-bridge.md](asr-bridge.md)) | `speech_input` | `start_dictation`, `stop_dictation` | "Dictation" | the ASR bridge |
| `hand_signs` | the `hand_signs` type, over the body's camera ([gesture-input.md](gesture-input.md)) | `hand_gesture_1` … `hand_gesture_<max_hands>` | — | "Hand signs" | the gesture input |
| `page` | the app, always ("`page`") | `typed_input` | — | "Typed text"; "Your replies are shown as text" when it provides the output | — |
| `speech` | each embodiment | — | — (it is the `output`) | "How you speak", saying where the voice comes out | — |
| `robot_control` | the Reachy Mini | — | `play_emotion`, `get_motors_state`, `set_motors_state` | "How you move", then "Your emotions" when the names were read | — |
| `people` | the Reachy Mini | `person_event`, `people_in_view`, `personal_space`, `tracked_person` | — | "The people around you" | the people input |
| `tracking` | the Reachy Mini, requires `people` | — | `start_tracking`, `stop_tracking` | "Following a person" | — |

The instructions are the persona text that was appended at startup or written in the persona files, moved: the "Dictation" section leaves the two persona files for `hearing`; "How you speak" leaves them for each body's `speech`; the robot's "How you move" leaves its persona for `robot_control`, its emotion names after it; the paragraph on following a person leaves "The people around you" for `tracking`; the voiceless computer's "Your replies are shown as text" moves to `page`.

## The embodiment provides capabilities

The protocol ([embodiment.md](embodiment.md)) keeps the body as hardware and gains one member for what it provides:

| Member | Role |
|---|---|
| `display_name`, `missing` | the page's title and banner lines |
| `enter()`, `exit()` | connect and release |
| `mic`, `mic_error` | the audio source `hearing` reads, and why capture died |
| `camera(fps=…)` | the frame feed `hand_signs` reads |
| `view()` | what the page shows of the body |
| `capabilities()` | what the body provides to the agent: its voice, its Commands, its perceptions, their instructions and effects |

`voice`, `commands()`, `inputs()`, `prompt_addendum` and `effects()` are gone; each is a field of one of the body's capabilities.

- **The body is constructed from its config and the names of its activated capabilities**, so it builds only what is on: a robot not activating `robot_control` reads no emotion library, one not activating `people` builds no people input.
- **`capabilities()` is called once, after `enter()`**, and returns what the body built, in no particular order: the lifecycle orders them by `activated.embodiment.capabilities`.
- **Degradation stays per component.** A body whose face detector failed returns no `people` capability and one `missing` line; its `speech` and `robot_control` are there.
- **A body's capability is named under `activated.embodiment`**, a definition under `activated.capabilities`, so the two may share a name: where it is listed says whose it is.
- **A body's capabilities are its type's catalogue.** The computer provides `speech`; the robot `speech`, `robot_control`, `people` and `tracking`. They are not found by entry point and take no settings: the body's config parser refuses an activated one its config cannot serve ([computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md)).

## `page`

The page is the process's shell in this step: there is always one, so `page` is built by the app, needs no definition, and cannot be defined. It gives the agent two things.

**Typed text.** The typed-text box writes `typed_input`, a one-shot input like `speech_input` ([app.md](app.md), "Inputs are transient"): it triggers a step, its TTL is `TYPED_INPUT_TTL` (2 s, as for speech), and `None` renders nothing. A typed line renders `Someone typed: "<text>"`, and the transcript shows it as `⌨️ "<text>"`. An empty or whitespace line is ignored. The "Typed text" section tells the model that a person may type to it as well as speak, and that a typed line is answered like a spoken one. Without `hearing` there is no `speech_input` at all, and typed text is the only way in.

**The fallback output.** When no activated capability has an `output`, `page` supplies one: a `say` that plays nothing, answers `"OK"` (or the empty-text error for a tag with nothing in it), and whose description says the replies are shown as text. The "Your replies are shown as text" section comes with it. So the `<say>` tag is still taught and the replies show on the page, on any body. A body that has a voice but failed to build it is not this case: its `speech` is there and answers with the TTS error ([embodiment.md](embodiment.md), "A voice that failed to build stays wired").

## Lifecycle

`build_system` walks one list instead of naming each bundle, on a `Session` ([session.md](session.md)), which does the registering and the wiring as each capability is added:

1. **Enter** the activated embodiment. A raise is "no embodiment": no body capability, and no `hearing` or `hand_signs` (they need its mic or camera), with the banner line as before.
2. **Build** the activated capabilities, in order: each name of `activated.embodiment.capabilities` from `capabilities()`, then each definition of `activated.capabilities` through its type's `build`. A name the body did not provide (it degraded) is skipped, its `missing` line already given.
3. **The agent**, with the config's persona file.
4. **Each capability added to the session**, in the order of step 2, then `page`. Adding checks `requires` against what is already added (a miss is `<name>: needs <required>`), drops a second `output` with a banner line (only a body's `speech` carries one today, so this guards against a third-party type), registers the entries, the Commands and the guards, adds the instructions as a WICA prompt section of its own, sets the output and hands the effects to the latency view. A key, Command or section name already held drops that capability with a banner line, whatever it had registered undone. So the persona reads: the persona file, then each section in the order of step 2, `page` last. A body's capability's section is named `<body>.<capability>` (`reachy.speech`), a definition's after the definition, the page's `page`.
5. **Start**: the agent, then each producer, in order.
6. **Close**: the agent, the producers in reverse order, then the body.

**What the model sees.** For each committed template, the Commands and the World entries are those of the flat config it replaces, the page adding `typed_input`. The persona text holds the same sections, reordered: the persona file now carries who the agent is and the rules that hold whatever is on, then come the body's capabilities' sections ("How you speak", the robot's "How you move", "The people around you", "Following a person"), then "Dictation" and "Hand signs", then the page's "Typed text".

## Later

Not built here; recorded so that nothing here has to be undone.

- **Ready and activated.** A defined capability not in `activated` will be *ready*: built, its description in a catalog in the prompt. Activating it registers what its record holds and adds its instructions as a persona section; deactivating undoes each, cancels its running Commands, and may be refused with a sentence the agent reads. The agent is told of a change it did not ask for by a one-shot World entry.
- **Switching body.** Several embodiments defined, one activated; a switch enters the new body first, then moves the body's capabilities over. The persona file then splits into a character shared by every body and the body's own part.
- **Variants of a body's capability.** An embodiment definition may gain an optional `capabilities` map of `{type, config}` definitions, each of a type in its body's catalogue: `speech_cloud`, of type `speech`, with a voice of its own. A catalogue capability with no definition keeps its name and reads the body's config as today, so the robot's `speech` speaks with the bridge's `tts`, untouched; a definition replaces it for that capability. `activated.embodiment.capabilities` names a type or one of these definitions, one of a type at a time, and every definition is checked at load, the inactive ones too. Switching between them at runtime is a change of the active definition of a type; on the robot it needs the bridge to swap its voice while running, which is to be checked first.
- **What the WICA framework provides for it.** Prompt sections added and removed by name, kept across a change of output Command, are used from startup already. `unregister_command` removes a Command, a call already issued running to its end; every provider accepts a history holding calls to a Command no longer offered. What remains is the app's: each capability's setup and teardown of its own, in place of the body's `enter` doing it for all.
- **A capability in a process of its own**, a store, installing at runtime, permissions.

## Testing

`tests/test_capability.py`, `tests/test_system.py`, `tests/test_page.py` and `tests/test_config.py`, over a `FakeEmbodiment` and scripted capability types handed to the build in place of the entry points:

- a capability's entries render in the prompt through their `serialize_fn`, its Commands route back to it, its instructions appear in the first step's prompt, its producer starts after the agent and stops before the body exits;
- the order of `activated`, the body's capabilities first, is the order of the persona sections and of the producers' start, reversed at stop;
- a `build` that raises, an entry the World refuses, a `requires` not met: one banner line each, the other capabilities up;
- a body capability the body did not provide (degraded) is skipped without a second banner line;
- no capability with an `output`: the page's text-only `say` is the output Command, its section in the prompt, and a scripted reply shows in the transcript; with `speech`, neither;
- a typed line lands in `typed_input`, renders as typed and wakes the agent, with and without `hearing`; an empty line is ignored; with `hearing`, a recognizer final still lands in `speech_input`;
- the config: an unknown type, a name in `activated` that is not defined or not in the body's catalogue, two activated definitions of one type, `page` defined: each refused with its reason (the full list is in [configuration.md](configuration.md));
- types found by entry point: the app's own two are found by name through the installed package's metadata;
- for each committed template, the first step's prompt (a spoken utterance) and the registered Commands, against the expected text written in the test.

## Open questions

1. **What a capability brings to the config-driven app's page.** An app with its own UI shows its capabilities on its own page, from their states ([session.md](session.md)). Only this app's page, built for a config, would need a member to show a capability it does not know (a game's board). Deferred to a page built from what is activated.
2. **`requires` on a resource** (a camera, a mic) and not only on a capability name: needed when a capability may take a camera that is not the activated body's. Deferred.
