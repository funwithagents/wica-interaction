---
code:
  - src/wica_interaction/session.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/hearing.py
  - src/wica_interaction/hand_signs.py
  - src/wica_interaction/page.py
  - src/wica_interaction/system.py
  - src/wica_interaction/reachy/embodiment.py
tests:
  - tests/test_session.py
  - tests/test_hearing.py
  - tests/test_hand_signs.py
  - tests/test_system.py
---

# Session

**Status:** Implemented

## Purpose

WICA Interaction's bodies and capabilities are meant to be reused by other apps, each with its own UI: a game, a demo, an assistant with a page of its own. Before this spec, only the building blocks could be reused. The embodiments were classes, and so were the capabilities' parts (`AsrBridge`, `MutableMic`, `GestureInput`). But the capabilities were built from config JSON, and what puts them around a WICA agent was private to the app's `system.py`, tied to its `AppConfig`, and imported its Gradio page. That covers registering the entries, adding the prompt sections, wiring the output and the Commands, running the producers and owning the loop. An app had to copy it.

This spec makes WICA Interaction a **library first**:

- a public **`Session`** holds the assembly: a body, the capabilities added to it, a WICA agent, one loop;
- each capability of the app is **built from code** by a plain factory with typed arguments;
- what an app's UI reads of a capability is its **public, typed `state`**;
- an entry can stay **out of the prompt** (`include_in_prompt`).

WICA Interaction's own app ([app.md](app.md)) is one consumer: it reads the config, builds the capabilities through their types ([capability.md](capability.md)) and runs a `Session` behind its own page. Another app composes the same pieces in code and builds its own page. The page is not built from the capabilities: each app writes its own.

## Decided

- **The session is Gradio-free.** `session.py` imports no UI. A UI reads the session (`wica`, `embodiment`, the capabilities' states) and feeds it (a producer's own methods, such as the page's typed text).
- **Adding a capability wires it at once.** Its entries, its prompt section, its Commands, its guards, its output and its effects are all registered by `add`, not in a later wiring step. WICA accepts each of them before and after `start()`. So an app adds what it has and starts, and stage 2's activation at runtime ([capability.md](capability.md), "Later") is the same `add` on a running session.
- **A capability that fails to be added costs only itself.** A key the World already holds, a Command or section name already taken, a required capability not added: one line in `missing`, everything that capability had registered undone, the rest up. Before this spec, a Command name taken twice raised during wiring and stopped the app.
- **A capability is added after the ones it requires.** `requires` is checked against what the session already holds. The app adds the body's capabilities first, then its definitions in the order of `activated`.
- **The session degrades like the app.** A body that cannot be entered, an agent that cannot be built: a line in `missing`, and the session goes on without it. Without an agent, a capability is still held (its state is there for the page) but nothing is registered.
- **The latency view is optional.** A session given a `LatencyCollector` attaches it to the agent and hands it the capabilities' effects. Installing the OpenTelemetry SDK stays the app's choice (`install_tracing`), since it is process-wide.
- **The capability types stay**, as a thin layer over the factories, for apps driven by a config file.
- **No Gradio pieces are shared yet.** The app's ASR panel, camera view and latency view stay in `app_ui.py`. Offering them as functions an app can place is left for later.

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
    def add(self, capability: Capability, *, section: str | None = None) -> bool: ...
    def start(self) -> None: ...
    def close(self) -> None: ...

    # What was added, in order; the one output Command and the name of the capability that
    # carries it; how a transcript labels the entries (key → display_fn); the first capability
    # state of a type.
    @property
    def capabilities(self) -> tuple[Added, ...]: ...
    @property
    def output(self) -> Voice | None: ...
    @property
    def output_holder(self) -> str | None: ...
    @property
    def entry_labels(self) -> Mapping[str, Callable[[Any], str]]: ...
    def state(self, kind: type[T]) -> T | None: ...


@dataclass(frozen=True)
class Added:
    capability: Capability
    deliver: Deliver | None
```

- **Construction** creates the loop and starts its thread. WICA exposes no accessor for a loop it creates, so the session owns it and hands it to `Wica.init` ([app.md](app.md), "One event loop").
- **`enter(embodiment)`** runs `embodiment.enter()` on the loop. Any exception is `<display_name>: <exc>` in `missing`, `embodiment` stays `None`, and it returns `False`. After a successful enter, the body's own `missing` lines are appended.
- **`init_agent(config, persona=...)`** runs `Wica.init(config, loop=…)` and `set_persona_prompt(persona)`, then attaches the latency collector. `MissingSecretError` is `Agent: environment variable '<name>' is not set`. Any other `ConfigError`, and an `ImportError` (a provider's extra not installed), is `Agent: <exc>`. It returns whether the agent was built. Reading a persona file is the app's: the session takes the text.
- **`add(capability, section=None)`** adds one capability, its prompt section named `section` or, by default, after the capability. In order:
  1. **`requires`**: a required name the session does not hold is `<name>: needs <required>`, and nothing is added.
  2. **A second output**: when the session already has an output Command, this capability's is dropped, with `<name>: a second output; '<first>' is the voice, '<name>''s output is not used`. The rest of the capability is added.
  3. **Without an agent**, the capability is held with no `deliver`, and nothing more happens.
  4. **The entries** are registered as declared, `include_in_prompt` included, with a `deliver` that writes only those keys and only while the agent runs (another key is logged and dropped).
  5. **The Commands** are registered, then **the guards**, each named `<capability>:<index>`.
  6. **The section**, when the instructions are not blank, is added with `add_prompt_section`.
  7. **The output**, when it has one, is set with `set_output_command`.
  8. **The effects** are merged into the latency collector's, with the output Command's name.

  A `ValueError` at steps 4 to 6 (a key, a Command name or a section name already held) is `<name>: <exc>`. Whatever this capability had registered is undone: entries unregistered, Commands removed with `unregister_command`, guards removed. The section is the last of these steps, so a refusal never leaves one. It returns `False`. A kept capability's entries' `display_fn` join `entry_labels`.
- **`start()`** starts the agent, then each capability's producer with its `deliver`, in the order added, on the loop. Without an agent nothing starts. A producer that raises is logged and stays silent, and the next one still starts.
- **`close()`** tears down, each step isolated and bounded by 5 s: `wica.close()`, then each producer's `stop()` in reverse order, then `embodiment.exit()`, then the loop stops. A second call does nothing. It runs from any thread but the loop's.
- **`Added.deliver`** is `None` for a capability held without an agent.
- **`state(kind)`** returns the `state` of the first capability added whose state is an instance of `kind`, else `None`. It is how a UI finds, for instance, the hearing's `HearingState`.

### An app on the session

```python
body = ReachyEmbodiment(reachy_config)
session = Session()
session.enter(body)
session.init_agent(wica_config, persona=persona_text)
for capability in body.capabilities():
    session.add(capability, section=f"reachy.{capability.name}")
session.add(build_hearing(engine_config, mic=body.mic))
session.add(
    my_game(session.wica.world)
)  # an app's own capability, built once the World exists
session.add(build_page(has_output=session.output is not None))
session.start()
...  # the app's own UI reads session.state(HearingState), session.wica, body.view()
session.close()
```

A capability that needs the World, the agent or another capability's Command is built once the session holds them: it is the app's code, not a type's `build`.

## Capabilities from code

Each capability of the app has a factory with typed arguments. The type's `build` calls it with what the config and the body give.

| Factory | Arguments | Returns |
|---|---|---|
| `hearing.build_hearing` | the recognizer's `ASREngineConfig`; `mic`, the audio source to read (a body's mic, or `None` to open the configured device); optionally `mic_error` (why capture died), the latency collector, an engine factory, a name | `hearing`, its state a `HearingState` |
| `hand_signs.build_hand_signs` | a camera feed (a body's `camera(fps=…)`); a `HandSignsConfig` (its defaults when left out); optionally the gesture models and a name | `hand_signs`, its state the `GestureInput` |
| `page.build_page` | `has_output`: whether another capability has the voice | `page`, its state the `TypedText` |
| a body's `capabilities()` | built from the body's config and the names of its activated capabilities ([embodiment.md](embodiment.md)) | the body's catalogue |

`build_hand_signs` loads no model and opens no camera. The two imports the hand models need on the main thread, `preload_mediapipe()` before a robot is entered and `preload_transformers()` before any worker starts ([gesture-input.md](gesture-input.md), "App integration"), stay the caller's, as they are the app's today.

## Public states

What a UI reads of a capability is its `state`, a public type:

| Capability | `state` |
|---|---|
| `hearing` | `HearingState`: the `AsrBridge` (partial text, status, dictation) and the `MutableMic` (the mute; `None` when the engine reads a file) |
| `hand_signs` | the `GestureInput` (its status, the last sign of each hand) |
| `page` | the `TypedText` (`submit(text)`) |
| the robot's `people` | the `PeopleInput` (the people present, the person followed) |
| the bodies' `speech`, `robot_control`, `tracking` | none: what the page shows of the body is its `view()` |

## Entries out of the prompt

`InputEntry` gains `include_in_prompt: bool = True`, passed to `world.register`. An entry declared with `False` is a World entry like any other (read, written, listened to, shown in the World state panel), and the agent's prompt never renders it. It is for a capability's own state that another of its parts reads and the model does not need: a drawing's points, the image it was traced from, the raw statuses a derived phase sums up.

## The app on the session

`build_system` ([app.md](app.md)) keeps its signature and its `AppSystem`, which gains `session`. It creates the session (with the latency collector), enters the body, installs tracing, builds the capabilities through their types, reads the persona and builds the agent, then adds each capability (the body's under `<body>.<capability>`), then the page. `wire` disappears: `add` has wired each one. `_start` and `_shutdown` call the session's `start` and `close`. The page reads the same fields as before.

## Testing

`tests/test_session.py`, over a `FakeEmbodiment` and WICA's scripted `fake` provider, with no config:
- a session built in code (a body, its capabilities, `hearing` from `build_hearing` over a fake engine, the page) answers a spoken line through the body's voice;
- an entry declared `include_in_prompt=False` is in the World and absent from the first step's prompt;
- a capability whose Command name is taken is refused with a line, and its entries and section are gone from the World and the prompt, while a capability added before it still works;
- a capability added before the one it requires is refused;
- a second output is refused with its line, and the rest of that capability is added;
- without an agent, a capability is held and its state found, nothing is registered, and `start` starts nothing;
- a capability added to a running session reaches the agent's next step: its Command is callable, its section is in the prompt;
- `close` stops the producers in reverse order before the body exits, and a second call does nothing.

`tests/test_hearing.py` and `tests/test_hand_signs.py` build their capability through the factory as well as through the type. `tests/test_system.py` keeps driving the app through `build_system`, and its wiring-failure test becomes the capability dropped with a banner line.

## Open questions

1. **Shared UI pieces.** The ASR panel, the camera view and the latency view could become Gradio functions taking a capability's state, for an app to place in its own page. Deferred until a second app wants one.
2. **`remove`.** Taking a capability off a running session is the other half of stage 2. The framework has every primitive for it (`unregister`, `unregister_command`, `remove_prompt_section`, `remove_response_guard`). What is missing is the app's: a producer stopped on its own, and registration from any thread. Deferred to stage 2.
