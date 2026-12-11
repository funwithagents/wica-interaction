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
- **The concept lives in this app.** The WICA framework keeps its primitives (entries, Commands, guards, the persona) unchanged.
- **An embodiment is not a capability.** It owns hardware, provides several capabilities that come up and fail one by one, and others depend on what it supplies (its mic, its camera).
- **Named definitions.** Every embodiment and every capability in the config is a definition: a name chosen by the person, a `type`, and that type's settings. Two definitions can share a type.
- **One `activated` block** says what is activated at start: one embodiment, a list of capabilities.
- **Everything listed is activated.** Activation while the agent runs is not built yet, so a listed capability or embodiment that `activated` leaves out is refused, with that reason. The file is already in the shape activation at runtime will use.
- **Instructions are sections of the system prompt**, appended to the persona at startup in the order of `activated.capabilities`; not World entries.
- **The voice is a capability's.** The body's `speech` capability carries the output Command, and `voice` leaves the embodiment protocol.
- **The voice is configured under its body.** Each body speaks its own way (a TTS engine through the machine's speakers, tied to its echo canceller; the robot's own speaker), so each builds its own `speech`.
- **Without `speech`, the page provides the output**: a text-only `say` that plays nothing, so the replies show on the page, whatever the body ("`page`").
- **Dictation is part of `hearing`.** It needs the recognizer `hearing` owns, and comes and goes with it.
- **Typed text is the page's own input.** `hearing` owns `speech_input` and is its only writer; `page` owns `typed_input`. A typed line is no longer told to the model as heard.
- **The config shape replaces the flat one in one change.** A file in the old shape is refused with a message naming the new one ([configuration.md](configuration.md)).
- **The persona file stays one per body** in this step. Splitting it into a character shared by every body and the body's own part comes with switching body ("Later").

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

- **`entries` reuses `InputEntry`** ([embodiment.md](embodiment.md)): registration, the prompt wording and the transcript label travel together. An entry that is the capability's own state (a game's phase) is the same record with `triggers_llm_call=False`.
- **`producer` is the former `Input` without its entries.** `deliver(key, value)` writes only the capability's own keys (any other is logged and dropped) and only while the agent runs.
- **Everything is optional but the name and the description.** A capability with only instructions is legitimate; so is one with only entries.
- **A capability is data.** The lifecycle never asks what kind it is: it registers what the record holds.
- **`state` is for the app's own page only.** The ASR panel reads the `hearing` capability's `AsrBridge` and mic, the Vision panel the `hand_signs` capability's `GestureInput`. A capability the page knows nothing of leaves it `None`; what such a capability shows on the page is an open question.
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
| `speech` | each embodiment | — | — (it is the `output`) | the computer's: none; the robot's: none | — |
| `robot_control` | the Reachy Mini | — | `play_emotion`, `get_motors_state`, `set_motors_state` | "Your emotions" | — |
| `people` | the Reachy Mini | `person_event`, `people_in_view`, `personal_space`, `tracked_person` | — | "The people around you" | the people input |
| `tracking` | the Reachy Mini, requires `people` | — | `start_tracking`, `stop_tracking` | — | — |

The instructions are the persona text that was appended at startup or written in both persona files, moved verbatim: the "Dictation" section leaves the two persona files for `hearing`, and the voiceless computer's "Your replies are shown as text" moves to `page`.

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

- **The body is constructed from its whole definition**, its capabilities' settings included. A robot's voice, face detection and tracking are set in its library's config and take effect when the session starts, before any capability is built, so the body must know them before `enter()`.
- **`capabilities()` is called once, after `enter()`**, and returns what the body built, in no particular order: the lifecycle orders them by `activated.capabilities`.
- **Degradation stays per component.** A body whose face detector failed returns no `people` capability and one `missing` line; its `speech` and `robot_control` are there.
- **A body's capability is named in `activated` without the body's name.** `speech` is the activated body's. A body capability and a top-level one cannot share a name.
- **A body's capability types are its own.** The computer provides `speech`; the robot `speech`, `robot_control`, `people` and `tracking`. They are not found by entry point: the body's config parser checks their settings ([computer-embodiment.md](computer-embodiment.md), [reachy-embodiment.md](reachy-embodiment.md)).

## `page`

The page is the process's shell in this step: there is always one, so `page` is built by the app, needs no definition, and cannot be listed. It gives the agent two things.

**Typed text.** The typed-text box writes `typed_input`, a one-shot input like `speech_input` ([app.md](app.md), "Inputs are transient"): it triggers a step, its TTL is `TYPED_INPUT_TTL` (2 s, as for speech), and `None` renders nothing. A typed line renders `Someone typed: "<text>"`, and the transcript shows it as `⌨️ "<text>"`. An empty or whitespace line is ignored. The "Typed text" section tells the model that a person may type to it as well as speak, and that a typed line is answered like a spoken one. Without `hearing` there is no `speech_input` at all, and typed text is the only way in.

**The fallback output.** When no activated capability has an `output`, `page` supplies one: a `say` that plays nothing, answers `"OK"` (or the empty-text error for a tag with nothing in it), and whose description says the replies are shown as text. The "Your replies are shown as text" section comes with it. So the `<say>` tag is still taught and the replies show on the page, on any body. A body that has a voice but failed to build it is not this case: its `speech` is there and answers with the TTS error ([embodiment.md](embodiment.md), "A voice that failed to build stays wired").

## Lifecycle

`build_system` walks one list instead of naming each bundle:

1. **Enter** the activated embodiment. A raise is "no embodiment": no body capability, and no `hearing` or `hand_signs` (they need its mic or camera), with the banner line as before.
2. **Build** each name of `activated.capabilities`, in order: a body's from `capabilities()`, a top-level one through its type's `build`. A name the body did not provide (it degraded) is skipped, its `missing` line already given. Then `page`.
3. **`requires`**: a capability whose required capability was not built is dropped, with a banner line `<name>: needs <required>`.
4. **More than one `output`**: the first wins and each other is a banner line, its output unused. Only a body's `speech` carries one today, so this guards against a third-party type; the loader cannot tell which types will carry one.
5. **Compose the persona**: the persona file, then each built capability's `instructions`, in the order of step 2, `page` last.
6. **`Wica.init`**, then each capability's `entries` registered. An entry the World refuses drops that capability, its entries already registered undone, with a banner line.
7. **`wire`**: the `output` as the output Command, then each capability's `commands`, `guards` and `effects`.
8. **`_start`**: the agent, then each producer, in order.
9. **`_shutdown`**: the agent, the producers in reverse order, then the body.

**What the model sees.** For each committed template, the Commands, the World entries and the persona text are those of the flat config it replaces, with two changes: the "Dictation" section now follows the persona file instead of ending it (the same place, since it was its last section), and the page adds `typed_input` and its "Typed text" section.

## Later

Not built here; recorded so that nothing here has to be undone.

- **Ready and activated.** A listed capability not in `activated` will be *ready*: built, its description in a catalog in the prompt. Activating it registers what its record holds and adds its instructions as a persona section; deactivating undoes each, cancels its running Commands, and may be refused with a sentence the agent reads. The agent is told of a change it did not ask for by a one-shot World entry.
- **Switching body.** Several embodiments listed, one activated; a switch enters the new body first, then moves the body's capabilities over. The persona file then splits into a character shared by every body and the body's own part.
- **From the WICA framework**: removing a registered Command, with a defined result for a call in flight; persona sections added and removed by name, surviving a change of output Command. Whether every provider accepts a history holding calls to a Command no longer offered is to be checked first.
- **A capability in a process of its own**, a store, installing at runtime, permissions.

## Testing

`tests/test_capability.py`, `tests/test_system.py`, `tests/test_page.py` and `tests/test_config.py`, over a `FakeEmbodiment` and scripted capability types handed to the build in place of the entry points:

- a capability's entries render in the prompt through their `serialize_fn`, its Commands route back to it, its instructions appear in the first step's prompt, its producer starts after the agent and stops before the body exits;
- the order of `activated.capabilities` is the order of the persona sections and of the producers' start, reversed at stop;
- a `build` that raises, an entry the World refuses, a `requires` not met: one banner line each, the other capabilities up;
- a body capability the body did not provide (degraded) is skipped without a second banner line;
- no capability with an `output`: the page's text-only `say` is the output Command, its section in the prompt, and a scripted reply shows in the transcript; with `speech`, neither;
- a typed line lands in `typed_input`, renders as typed and wakes the agent, with and without `hearing`; an empty line is ignored; with `hearing`, a recognizer final still lands in `speech_input`;
- the config: an unknown type, a name in `activated` that is not listed, a listed name not activated, a body capability shadowed by a top-level one, `page` listed: each refused with its reason (the full list is in [configuration.md](configuration.md));
- types found by entry point: the app's own two are found by name through the installed package's metadata;
- for each committed template, the first step's prompt (a spoken utterance) and the registered Commands, against the expected text written in the test.

## Open questions

1. **What a capability brings to the page.** Entries carry their transcript label, and the app's own panels read `state`. A panel of its own for a capability the app does not know (a game's board) needs a member the page calls when it is built; its shape depends on whether the page stays Gradio. Deferred until a capability needs one.
2. **`requires` on a resource** (a camera, a mic) and not only on a capability name: needed when a capability may take a camera that is not the activated body's. Deferred.
