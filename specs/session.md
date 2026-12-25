---
code:
  - src/wica_interaction/session.py
  - src/wica_interaction/registry.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/capabilities/hearing/capability.py
  - src/wica_interaction/capabilities/hand_signs/capability.py
  - src/wica_interaction/capabilities/page/capability.py
  - src/wica_interaction/capabilities/speech/capability.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/embodiments/reachy/embodiment.py
tests:
  - tests/test_session.py
  - tests/test_embodiment_switch.py
  - tests/test_registry.py
  - tests/capabilities/hearing/test_hearing.py
  - tests/capabilities/hand_signs/test_hand_signs.py
  - tests/app/test_system.py
---

# Session

**Status:** Implemented

## Purpose

WICA Interaction's bodies and capabilities are meant to be reused by other apps, each with its own UI: a game, a demo, an assistant with a page of its own. Before this spec, only the building blocks could be reused. The embodiments were classes, and so were the capabilities' parts (`AsrBridge`, `MutableMic`, `GestureInput`). But the capabilities were built from config JSON, and what puts them around a WICA agent was private to the app's `app/system.py`, tied to its `WicaInteractionConfig`, and imported its Gradio page. That covers registering the entries, adding the prompt sections, wiring the output and the Commands, running the producers and owning the loop. An app had to copy it.

This spec makes WICA Interaction a **library first**:

- a public **`Session`** holds the assembly: a body, the capabilities added to it, a WICA agent, one loop;
- each capability is **built from code** by its class's constructor, with typed arguments (`HearingCapability(engine_config, mic=…)`), the class keeping its parts as attributes for a UI to read;
- an entry can stay **out of the prompt** (`include_in_prompt`);
- a **`Registry`** names what is installed, so a config's `type` finds its class;
- **`Session.from_config`** builds a session from a config, so an app with a config does not copy the app's build.

WICA Interaction's own app ([app.md](app.md)) is one consumer: it reads the config, builds the capabilities through their classes' `from_definition` ([capability.md](capability.md)), which ends in the same constructors, and runs a `Session` behind its own page. Another app composes the same pieces in code and builds its own page. The page is not built from the capabilities: each app writes its own.

## Decided

- **The session is Gradio-free.** `session.py` imports no UI. A UI reads the session (`wica`, `embodiment`, the capabilities' attributes) and feeds it (a producer's own methods, such as the page's typed text).
- **Adding a capability wires it at once.** Its entries, its prompt section, its Commands, its guards, its output and its effects are all registered by `add`, not in a later wiring step. WICA accepts each of them before and after `start()`. So an app adds what it has and starts, and stage 2's activation at runtime ([capability.md](capability.md), "Later") is the same `add` on a running session: a capability added once the session is started has its producer started at once.
- **A capability that fails to be added costs only itself.** A key the World already holds, a Command or section name already taken, a required capability not added, or any other error raised while it is wired: one line in `missing`, everything that capability had registered undone, the rest up. Before this spec, a Command name taken twice raised during wiring and stopped the app.
- **A capability is held activated or ready, and changes while the session runs.** `add(..., activated=False)` holds one ready, nothing registered; `activate`, `deactivate` and `remove` change it later, on the session's loop, one change at a time, a refusal being a sentence ([activation.md](activation.md), "The session").
- **A capability is added after the ones it requires.** `requires` is checked against what the session already holds. The app adds the body's capabilities first, then its definitions in the order of `activated`.
- **What is bound to a body is added to the body first, then to the session.** The body holds it for its lifetime; the agent has it while the session holds it. The body holds its own capabilities and the ones added to it (`add_capability`, `capabilities()`); the session adds to the agent what the body holds ([capability.md](capability.md), "Capabilities bound to a body"). The session keeps no record of whose a capability is: the body does.
- **The session degrades like the app.** A body that cannot be entered, an agent that cannot be built: a line in `missing`, and the session goes on without it. Without an agent, a capability is still held (its parts are there for the page) but nothing is registered.
- **The latency view is optional.** A session given a `LatencyCollector` attaches it to the agent and hands it the capabilities' effects. Installing the OpenTelemetry SDK stays the app's choice (`install_tracing`), since it is process-wide.
- **A capability is built by its constructor; the config path ends there.** A capability a config can define also has `parse` and `from_definition` ([capability.md](capability.md), "Capabilities a config can define"), so an app driven by a config file and an app written in code build the same objects.
- **The registry translates a name into a class, and nothing else.** A config holds type names; the class behind each is declared by the package that provides it, as an entry point. The registry is what is installed, read once.
- **A name two packages declare is refused when it is used**, never resolved by install order.
- **Building from a config is the library's.** The app's page aside, what `build_system` did is what any app with a config needs: it is `Session.from_config`. What a config cannot hold is added in code, on top.
- **No Gradio pieces are shared yet.** The app's ASR panel, camera view and latency view stay in `app/ui.py`. Offering them as functions an app can place is left for later.

## The session

```python
# src/wica_interaction/session.py
class Session:
    def __init__(self, *, latency: LatencyCollector | None = None) -> None: ...

    # The loop is owned, run in a daemon thread from construction. `embodiment` is set by
    # enter() and `wica` by init_agent(): None until then, or when it failed. `missing` holds one
    # line per thing that did not come up.
    loop: asyncio.AbstractEventLoop
    embodiment: Embodiment | None
    wica: Wica | None
    latency: LatencyCollector | None
    missing: list[str]

    def enter(self, embodiment: Embodiment) -> bool: ...
    def init_agent(self, config: WicaConfig, *, persona: str = "") -> bool: ...
    def add(
        self,
        capability: Capability,
        *,
        section: str | None = None,
        activated: bool = True,
        pinned: bool | None = None,
    ) -> bool: ...
    # activate, deactivate, remove, their coroutines, held, unavailable, on_change and
    # update_instructions: specs/activation.md, "The session"
    def start(self) -> None: ...
    def close(self) -> None: ...

    # The activated capabilities, in order; the one output Command and the name of the capability
    # that carries it; how a transcript labels the entries (key → display_fn); the capability
    # of a class, the one that is on first.
    @property
    def capabilities(self) -> tuple[Added, ...]: ...
    @property
    def output(self) -> Voice | None: ...
    @property
    def output_holder(self) -> str | None: ...
    @property
    def entry_labels(self) -> Mapping[str, Callable[[Any], str]]: ...
    def find(self, kind: type[C]) -> C | None: ...

    # The person's mute of the microphone: specs/device.md, "Muting the microphone".
    muted: bool

    @property
    def can_mute(self) -> bool: ...  # the body in use has a microphone

    def mute(self, muted: bool) -> None: ...  # from any thread


@dataclass(frozen=True)
class Added:
    capability: Capability
    deliver: Deliver | None
```

- **Construction** creates the loop and starts its thread. WICA exposes no accessor for a loop it creates, so the session owns it and hands it to `Wica.init` ([app.md](app.md), "One event loop").
- **`enter(embodiment)`** runs `embodiment.enter()` on the loop, then `embodiment.start()`: the starting body is the agent's from the first step, so it runs at once ([embodiment.md](embodiment.md), "A body that can be switched to"). Any exception is `<display_name>: <exc>` in `missing`, `embodiment` stays `None`, and it returns `False`; a body whose `start()` raised is exited again. After a successful enter, the body's own `missing` lines are appended.
- **`init_agent(config, persona=...)`** runs `Wica.init(config, loop=…)` and `set_persona_prompt(persona)`, then attaches the latency collector. `MissingSecretError` is `Agent: environment variable '<name>' is not set`. Anything else that breaks the build (a `ConfigError`, a provider's extra not installed, a provider nothing knows) is `Agent: <exc>`, its first line. It returns whether the agent was built. Reading a persona file is the app's: the session takes the text.
- **`add(capability, section=None)`** holds one capability under its name in the session, `section` or, by default, the capability's own, which is also its prompt section's name, and activates it: the steps below, which `activate` runs as well. With `activated=False` it is held ready and none of them runs; `pinned` overrides the capability's own. A name already held is refused with its line. In order:
  1. **`requires`**: a required name the session does not hold is `<name>: needs <required>`, and nothing is added.
  2. **A second output**: when an activated capability already carries the output Command, this capability's is left unused (a fallback gives way to it: [activation.md](activation.md), "The fallback output") (the capability is not changed), with `<name>: a second output; '<first>' is the voice, '<name>''s output is not used`. The rest of the capability is added.
  3. **Without an agent**, the capability is held with no `deliver`, and nothing more happens.
  4. **The entries** are registered as declared, `include_in_prompt` included, with a `deliver` that writes only those keys and only while the agent runs (another key is logged and dropped).
  5. **The Commands** are registered, then **the guards**, each named `<capability>:<index>`.
  6. **The section**, when the instructions are not blank, is added with `add_prompt_section`.
  7. **The output**, when it has one, is set with `set_output_command`.
  8. **The effects** are merged into the latency collector's, with the output Command's name.
  9. **Its producer**, when the session is already started, is started on the loop with its `deliver`, as `start()` would have. One that raises turns the capability off again, as at `start()`; it stays held.

  A `ValueError` at steps 4 to 6 (a key, a Command name or a section name already held) is `<name>: <exc>`. Whatever this capability had registered is undone: entries unregistered, Commands removed with `unregister_command`, guards removed. The section is the last of these steps, so a refusal never leaves one. It returns `False`. A kept capability's entries' `display_fn` join `entry_labels`.
- **`start()`** starts the agent, then each activated capability's producer with its `deliver`, in the order added, on the loop. Without an agent nothing starts. A second call starts nothing twice. A capability is held before its producer starts, so a producer added to a started session can ask the session about its own capability. `deliver` writes only while its capability is on: what a producer delivers after it was turned off is dropped. **A producer that raises turns its capability off**, so that nothing shows as on while it is not working: its traceback logged, one line in `missing` (`<name>: could not start: <why>`), `Held.error` the reason, what it half started stopped; each capability that requires it is turned off with it. The next one still starts. It can be turned on again, which tries the start again and takes the line off once it works. `on_change` is told with `at_start`, which `self_setup` shows in its catalog without waking the agent. `agent_down` is why no agent runs, empty while one does.
- **What is not working**: `problems()` gives each problem as a `Problem`: the kind of part (`agent`, `body`, `capability`, `app`), its name, why, the body it belongs to, whether the part runs with something missing (`partial`), whether it can be tried again while the session runs (`retry`: never a pinned capability, which nothing turns on), whether it is a body that did not start with the session and was made ready since, used by nothing (`ready`), and whether it is `active`: turned on, and of the body in use when it is a body's. A line of `missing` the session did not add is about the app. Parts the file does not turn on have no line, and are there with `active` false. `waiting()` is what comes on with a body, while there is none. **A line goes when what it says is no longer so**: a body's, once a body is in use or, with another in use, once it is ready, never because it merely connected; what a body could not give, when it is entered again; a capability's, when it is turned on again or removed, or, for one that could not be built with a body, once it is built with another; the agent's, when a later try fails for another reason or works. An error with no text (a `TimeoutError()`) is said by its type.
- **`close()`** tears down, each step isolated and bounded: first a body's preparation, a switch or a change (an activation, a deactivation, an add, a removal) in progress is let end, then cut if it does not ([embodiment-switch.md](embodiment-switch.md), "Closing during a switch"; [activation.md](activation.md), "A change ends whole"), then `wica.close()`, then each running producer's `stop()` in reverse order (5 s each), then `embodiment.stop()` and `embodiment.exit()` (30 s each, the bound a switch gives them), then the loop stops. A second call does nothing. It runs from any thread but the loop's, as `start()` and `enter()` do: on the loop's thread each raises. Once closed, a call answers at once: an activation is refused with a sentence, `enter` returns false, and no caller waits on a loop that stopped.
- **`Added.deliver`** is `None` for a capability held without an agent.
- **`find(kind)`** returns the activated capability that is an instance of `kind`, else the first held that is, else `None`. With one of a kind per body it is the one in use, so a UI asks again at each use rather than keeping it. It is how a UI that did not build a capability reaches its parts: `session.find(HearingCapability).bridge`.

### An app on the session

```python
body = ReachyEmbodiment(reachy_config)
session = Session()
session.enter(body)
session.init_agent(wica_config, persona=persona_text)
body.add_capability(WaveCapability(body.bridge))  # an app's own, written for the robot
for capability in body.capabilities():  # the robot's own, then the app's
    session.add(capability, section=f"reachy.{capability.name}")
hearing = HearingCapability(
    engine_config, microphone=body.device("microphone", MicrophoneDevice)
)
session.add(hearing)
session.add(GameCapability(session.wica.world, categories=…))  # an app's own, once the World exists
session.add(PageCapability())
session.start()
...  # the app's own UI reads hearing.bridge, session.wica, body.view()
session.close()
```

A body's devices are its own to change before it is entered: `body.add_device("lidar", MyLidarDevice(...))`, `body.remove_device("camera")` ([device.md](device.md), "The embodiment"). `Embodiment("workbench")` is an empty body to assemble a rig on.

A capability that needs the World, the agent or another capability's Command is built once the session holds them: it is the app's code, not a config's.

A capability written for the body is added to the body, with `add_capability`, once the body is entered: the body then lists it with its own. What the body takes only before it connects is given to it before `session.enter(body)`: the robot's `bridge` is readable from construction ([reachy-embodiment.md](reachy-embodiment.md), "`ReachyEmbodiment`"). On the config path that is the capability's `before_enter` ([capability.md](capability.md), "Capabilities a config can define").

### Several bodies

A session can hold several bodies, one activated: `add_embodiment`, `bodies`, `prepare_embodiment`, `plan_embodiment_switch`, `switch_embodiment`, `release_embodiment` and `on_embodiment_switch`, their coroutines for a caller on the loop, all on the lock of activation. A switch is planned by `embodiment_switch.py`, a pure function of what the session holds, and applied at once: the old body deactivated, then the new one activated, after the Commands it would disturb have ended. `close()` first lets a preparation or a switch in progress end (cancelled past 30 s), then exits every body entered, the activated one last, after its `on_deactivation`. `start()` runs the starting body's `on_activation`. The persona is the character, then the activated body's part. The detail is [embodiment-switch.md](embodiment-switch.md), "The session".

## The registry

A third group, `wica_interaction.agents`, holds the external agent types, with `agent_names`, `agent(name)` and `add_agent` ([external-agent.md](external-agent.md), "The registry").

```python
# src/wica_interaction/registry.py
class Registry:
    def __init__(
        self,
        *,
        embodiments: Iterable[EntryPoint] = (),  # what packages declare
        capabilities: Iterable[EntryPoint] = (),
    ) -> None: ...

    @classmethod
    def installed(cls) -> Registry: ...  # what the entry points declare

    @property
    def embodiment_names(self) -> tuple[str, ...]: ...
    @property
    def capability_names(self) -> tuple[str, ...]: ...

    def embodiment(self, name: str) -> type[Embodiment]: ...
    def capability(self, name: str) -> type[Capability]: ...

    def add_embodiment(
        self, body: type[Embodiment], *, name: str | None = None
    ) -> None: ...
    def add_capability(
        self, kind: type[Capability], *, name: str | None = None
    ) -> None: ...

    # The presets a type ships: the folder, and the names in it (specs/configuration.md,
    # "Presets"). kind: "embodiment", "capability" or "agent".
    def presets(self, kind: str, name: str) -> Path | None: ...
    def preset_names(self, kind: str, name: str) -> tuple[str, ...]: ...
```

- **`Registry.installed()`** reads two entry-point groups, `wica_interaction.embodiments` and `wica_interaction.capabilities` ([project.md](project.md), "Entry point"): each entry is a name and the class it stands for, written by the package that provides the class. Reading them imports nothing.
- **A class is loaded when its name is looked up**, not before: listing the names of a computer-only install never imports a robot's SDK. `embodiment(name)` and `capability(name)` return the class, and raise a `ValueError` otherwise:
  - an unknown name, listing the names there are;
  - a class that fails to load, naming the extra to install when its entry gives one;
  - an entry that is not a subclass with that `type_name`;
  - **a name declared by two packages**: `capability type 'hearing' is declared by two installed packages: wica-interaction (…:HearingCapability) and acme-audio (…:AcmeHearing)`. Two entries naming the same class are one.
- **A name nobody looks up harms nothing**: an ambiguous or broken entry a config does not use does not stop the app.
- **`add_embodiment` and `add_capability`** put a class in from code, under `name` or its `type_name`. A class added from code wins over the entry points, which is how an ambiguity is settled and how a built-in is replaced on purpose. It is also how a class that no package declares (an app's own, in its own code) becomes a type a config can name.
- **`Registry()` is empty**; a test fills one with `add_capability` and `add_embodiment`, or hands it entry points it made up. The constructor takes entry points, never classes: a class is given with the two `add` methods.
- **A third-party name starts with its package's** (`acme_lidar`). The short names are this package's.
- **`presets(kind, name)`** is the `presets` folder of a type, or `None` when it ships none; `preset_names` lists the files in it by stem, sorted. **It imports nothing of the type**: the folder is found from the entry point's module name with `importlib.util.find_spec`, which imports that module's parent packages only, so a robot's presets are found on an install without its extra. For a class added from code, the folder is beside the class's own module. A name declared by two packages is refused as `embodiment(name)` refuses it. The loader's `extends` uses it ([configuration.md](configuration.md), "Presets").
- **The config's loaders take one** (`registry=None`: the installed one), in place of the scripted classes they took ([configuration.md](configuration.md), "Loading"). `load_types()` is gone.

## A session from a config

```python
class Session:
    @classmethod
    def from_config(
        cls,
        config: WicaInteractionConfig,
        *,
        embodiment: Embodiment | None = None,
        latency: LatencyCollector | None = None,
        blocked: Mapping[str, str] | None = None,
    ) -> Session: ...
```

What a config describes, built: the steps the app's build took, without its page. In order:

1. **Prepare**: each definition that can run, activated or ready, is `prepare`d by its class, on the calling thread ([capability.md](capability.md), "Capabilities a config can define").
2. **The body**: `embodiment` when given, else `config.embodiment()`, the body the config describes constructed through its class. A body is given when the app changed it first, its devices added or removed ([device.md](device.md), "The embodiment"). Then each such definition's `before_enter(settings, body)`, on the loop, in order: one that raises is `<name>: <why>`, and that capability is not built. Then `enter` the body.
3. **The capabilities**, built: every one the body holds, from `capabilities()` (its whole catalogue its config can serve), then every definition that can run through its class's `from_definition`, the `BuildContext` carrying the session. One that raises is its banner line and its name in `unavailable`. A definition whose class is written for the body's type (`embodiment`) is added to the body with `add_capability`; a refusal there (a name the body already holds) is its banner line too.
4. **The agent**: the persona file read (`config.persona_file`; an unreadable one is an `Agent: …` line and no agent), then `init_agent`, or `init_external_agent` when the config names an external agent ([external-agent.md](external-agent.md), "The session").
5. **Each capability added**: an external agent's own first, pinned, under `agent.<name>`; then the activated ones, the body's under `<body>.<capability>`, then the definitions, in the order of `activated`; then the rest held ready, the body's then the definitions ([activation.md](activation.md), "A session from a config"). What the config, the body and the build could not make is in `unavailable`.

**`blocked`** names the parts the check at launch found cannot run, with why ([setup.md](setup.md), "The check at launch"): the starting body is not entered, another body is unavailable, a definition is not built and is unavailable, the agent is not built. Each part the file turns on has its line in `missing`; one it does not turn on has none, and is among `problems()` as not active.

The session comes back entered and wired, **not started**, with its `missing` lines.

### What the session logs

Each step above, and each later change of what the session holds, is a line at INFO under the `wica_interaction.session` logger, so a person watching the terminal sees where a slow start is. A step that takes time logs once when it begins and once when it ends, with how long it took:

- each definition whose type has a `prepare` of its own: `Preparing <definition>`, then `Prepared <definition> (3.8 s)`, the time of what it does ahead (none of this package's types has one since 2026-12-23); a type without one, nothing;
- the body: `Entering laptop (computer)`, then `connected` and `started`, each with its time; a body kept ready, `Getting reachy ready in the background`, then `ready` or `not ready: <why>` ([embodiment-switch.md](embodiment-switch.md), "A body kept ready");
- each capability built, `Building speech (speech)` then `Built speech (3.1 s)`, and each set aside with why;
- the agent: `Building the agent (anthropic, claude-sonnet-5)` for WICA's own, its provider and model; for an external agent, its type (`Building the agent (realtime)`), all the session knows of it;
- each capability added, activated or ready, and each later `activate`, `deactivate`, `remove`;
- a switch: `Switching to reachy (asked by the agent)`, then each phase (`Getting reachy ready` when it was not, `Switch plan: …`, `reachy started` with its time, `Waiting for say before switching` when something runs, `Deactivating laptop`, `Activating reachy`), then its message, or a refusal with its reason;
- `start`; `close`: `Closing`, each step as it ends with its time (`Closing: hearing.stop (0.0 s)`, `Closing: reachy.exit (2.1 s)`; one that fails or times out is an ERROR with its traceback instead), then `Closed` with the total.

**Every line added to `missing` is also logged, at WARNING, when it is added**, under the same logger: a degraded part is in the terminal at the moment it degrades, not only in the page's banner once the page is up. **A body's own lines** (a device that did not open, its voice, its people: what its `enter` could not give) are added as soon as it is entered, before it starts: the starting body's as they are, a body made ready beside the agent's (kept ready, a switch's target, "Get ready") named after it, `reachy: People: …`, since another body is the agent's. Entered again after a release, it says them again. The session sets no level and installs no handler: what is shown is the app's choice ([app.md](app.md), "Startup logs"). Nothing is added that the config does not name: the page's capability, an app's own, are added by the app, before `start()`.

```python
config = WicaInteractionConfig.from_json_file("my.json")
session = Session.from_config(config)
session.add(GameCapability(session.wica.world, …))  # the app's own, on top
session.add(PageCapability())
session.start()
```

What a config cannot describe has its place in code:

| Case | Where it goes |
|---|---|
| A class no package declares by entry point | `registry.add_capability(MyCapability)`, then the loader with that registry: the config names its type like any other |
| A capability that needs a live object a file cannot hold (the World, another capability's Command) | built in code and added after `from_config` |
| A device added or removed from code | on a body the app constructs, handed to `from_config` as `embodiment` |

### With several bodies

`Session.from_config` constructs and holds every body the file defines (`embodiments=` replaces any of them), enters only the starting one, and builds a definition that cannot run with it once the first body it can run with is made ready ([embodiment-switch.md](embodiment-switch.md), "A session from a config"). A file with one body gives the session it gave.

## Capabilities from code

Each capability is built by its class's constructor, with typed arguments: the capability's own settings as a typed object, and the live objects a file cannot hold, a device of the body among them ([device.md](device.md), "Needs"). `from_definition` gets the same arguments from the config and the body, then calls it.

| Class | Constructor | Attributes a UI reads |
|---|---|---|
| `HearingCapability` (`capabilities/hearing/capability.py`) | the recognizer's `ASREngineConfig`; `microphone`, a `MicrophoneDevice`; optionally the latency collector, an engine factory, a name | `bridge`, the `AsrBridge` (partial text, status, dictation) |
| `HandSignsCapability` (`capabilities/hand_signs/capability.py`) | a `CameraDevice`; a `HandSignsConfig` (its defaults when left out); optionally the gesture models and a name | `gesture`, the `GestureInput` (its status, the last sign of each hand) |
| `PageCapability` (`capabilities/page/capability.py`) | `fallback`: whether it carries the text-only `say` for when no voice is on (`True` by default) | `submit(text)`, the typed line; `typed`, its producer |
| `SpeechCapability` (`capabilities/speech/capability.py`) | a TTS engine's `TTSEngineConfig`; `speaker`, a `SpeakerDevice`; optionally a name | `engine`, the `TTSEngine` |
| `RobotSpeechCapability` (`embodiments/reachy/embodiment.py`) | the robot's `say` | — |
| `RobotControlCapability`, `TrackingCapability` (`embodiments/reachy/robot_control.py`) | the robot's `RobotControl`; the emotion names | `control` |
| `PeopleCapability` (`embodiments/reachy/people.py`) | the robot's `PeopleInput` | `people` (the people present, the person followed) |

The body's capabilities are built by the body in `enter()`, added with `add_capability` and returned by `capabilities()` ([embodiment.md](embodiment.md)): an app takes them from there. A capability an app or another package writes for the robot is built over `body.bridge` and added to the body the same way ([capability.md](capability.md), "Capabilities bound to a body").

`HandSignsCapability` loads no model and opens no camera, and needs nothing imported ahead ([gesture-input.md](gesture-input.md), "The `hand_signs` capability").

## Entries out of the prompt

`InputEntry` gains `include_in_prompt: bool = True`, passed to `world.register`. An entry declared with `False` is a World entry like any other (read, written, listened to, shown in the World state panel), and the agent's prompt never renders it. It is for a capability's own state that another of its parts reads and the model does not need: a drawing's points, the image it was traced from, the raw statuses a derived phase sums up.

## The app on the session

`build_system` ([app.md](app.md)) keeps its signature and its `AppSystem`, which holds the `session`. It creates the latency collector, installs tracing, and calls `Session.from_config(config, embodiment=embodiment, latency=collector)`, then adds the `PageCapability`. `_start` and `_shutdown` call the session's `start` and `close`. The page reads the same fields as before, filled from the capabilities' attributes.

## Testing

`tests/test_session.py`, over a `FakeEmbodiment` and WICA's scripted `fake` provider, with no config:
- a session built in code (a body, its capabilities, a `HearingCapability` over a fake engine, the page) answers a spoken line through the body's voice;
- an entry declared `include_in_prompt=False` is in the World and absent from the first step's prompt;
- a capability whose Command name is taken is refused with a line, and its entries and section are gone from the World and the prompt, while a capability added before it still works;
- a capability added before the one it requires is refused;
- a second output is refused with its line, and the rest of that capability is added;
- without an agent, a capability is held and found by its class, nothing is registered, and `start` starts nothing;
- a capability added to a running session reaches the agent's next step: its Command is callable, its section is in the prompt; its producer is started at once and what it delivers lands in the World; one whose producer raises on start stays held, off with its reason, what requires it off with it, one line, until turned on again;
- `close` stops the producers in reverse order before the body exits, and a second call does nothing; a second `start` starts no producer twice; after `close`, `activate`, `enter` and `start` answer at once;
- an error of any type while a capability is wired leaves nothing of it registered, and another capability can bring the same key; a producer added to a started session can rewrite its own capability's instructions as it starts.

`tests/test_registry.py`, over entry points a test fakes: a type's presets found by its entry point's module, without that module being imported (one that raises on import), and beside a class added from code; `None` for a type with no `presets` folder; the installed names listed without a class loaded; a name looked up giving its class; an unknown name, a class that fails to load (its extra named), an entry that is not such a class, each refused; a name two packages declare refused when looked up, naming both, and harmless when not; two entries naming one class counted as one; a class added from code found, and winning over an installed one of its name.

`Session.from_config`, in `tests/test_session.py`: a config over the fakes gives a session entered and wired, the body's capabilities first, then the definitions, not started; a definition written for the body's type had its `before_enter` run with the body before the body's `connect`, is held by the body after its own, and is added to the agent under the body's name; one whose `before_enter` raised, or whose name the body already holds, left its line and is not added; nothing the config does not name is added; a body handed over is the one entered, its added device given to the capability that needs it; a definition that fails to build, a persona file that cannot be read: one line each, the rest up, and each logged at WARNING as it is added (`caplog`); the steps logged at INFO in order, the body's entry with its time, each step of close with its time; the body's own lines said before it starts; a `prepare` of its own, a staticmethod as well, said before and after, a type without one silent. In `tests/test_embodiment_switch.py`: a body kept ready says its own lines once ready, named after it, once per entry; a switch logs its phases in order.

`tests/capabilities/hearing/test_hearing.py` and `tests/capabilities/hand_signs/test_hand_signs.py` build their capability through its constructor as well as through `from_definition`; `tests/test_capability.py` checks the config path is required of a class that sets `type_name`. `tests/app/test_system.py` keeps driving the app through `build_system`, and its wiring-failure test becomes the capability dropped with a banner line.

## Open questions

1. **Shared UI pieces.** The ASR panel, the camera view and the latency view could become Gradio functions taking a capability, for an app to place in its own page. Deferred until a second app wants one.
2. ~~**`remove`.**~~ Settled by [activation.md](activation.md): `deactivate` and `remove`, every change on the session's loop.
