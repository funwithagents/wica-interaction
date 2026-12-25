---
code:
  - src/wica_interaction/external_agent.py
  - src/wica_interaction/session.py
  - src/wica_interaction/registry.py
  - src/wica_interaction/config.py
  - src/wica_interaction/app/ui.py
tests:
  - tests/test_external_agent.py
  - tests/test_session.py
  - tests/test_registry.py
  - tests/test_config.py
---

# External agent

**Status:** Implemented

## Purpose

A session has one agent: what reads the World, calls the Commands and speaks. Until now it is always WICA's own, a model called from this process, built by `Wica.init` from the config's `wica.agent` block. This spec lets a config name **an external agent**, one that is not WICA's own, built by a class a package provides, and says what the session asks of either.

The first is the realtime agent ([realtime-agent.md](realtime-agent.md)): a session held on a realtime speech server, where the model hears, thinks and may speak on the server.

Nothing changes for a config that names no external agent.

## Decided

- **An external agent is not a third thing beside bodies and capabilities; it takes the place of WICA's own.** A session has exactly one agent, WICA's or an external one.
- **WICA stays the entry point and owns the World.** The session always builds a `Wica`. With an external agent, that `Wica` is built with no agent of its own (a WICA config with no `agent` block): it is the World, the loop and the agent Events. The external agent is built over `wica.world`, on the session's loop. No agent owns a World.
- **The session calls one small interface**, the calls it already makes on `Wica`. `Wica` satisfies it as it is, so WICA's own agent needs no code here.
- **What an agent cannot do is refused, not ignored.** An agent that has no response guards raises when it is given one; the capability carrying it is then refused like any other, with one line in `missing`.
- **An agent may need devices and stand for capabilities.** One that hears by itself needs the `microphone` slot and stands for `hearing`. The loader checks the file against that.
- **An agent type is found by entry point**, like a body type and a capability type.
- **One agent, fixed for the run.** No named agent definitions, nothing in `activated`: they would come with changing agent while running ("Later").
- **Words.** "WICA's agent" is the framework's own (`wica.Agent`). An **external agent** is one this spec adds, of another type; "external" says it is not WICA's, not where it runs. Its base class is `ExternalAgent`, a name chosen so it is never confused with `wica.Agent`.

## The interface the session calls

```python
# src/wica_interaction/external_agent.py
class AgentSetup(Protocol):
    """What the session calls on its agent. `Wica` satisfies it; so does `ExternalAgent`."""

    def register_command(self, fn: Callable[..., Any] | Command) -> None: ...
    def unregister_command(self, name: str) -> None: ...
    def set_persona_prompt(self, text: str) -> None: ...
    def add_prompt_section(self, name: str, text: str) -> None: ...
    def update_prompt_section(self, name: str, text: str) -> None: ...
    def remove_prompt_section(self, name: str) -> None: ...
    def add_response_guard(
        self, guard: ResponseGuard, *, name: str | None = None
    ) -> None: ...
    def remove_response_guard(self, name: str) -> None: ...
    def set_output_command(self, fn: Callable[..., Any] | Command | None) -> None: ...
```

- **The names and meanings are WICA's** (WICA's `specs/wica.md`). Entries are not part of it: the session registers them in `wica.world`, whichever agent runs.
- **A call an agent does not support raises `ValueError`**, saying why: `"the realtime agent has no response guards"`. `Session.add` already catches a `ValueError`, undoes what the capability had registered and records `<capability>: <why>`. So no list of abilities is declared: the refusal is the declaration.
- **`unregister_command` must undo a `register_command` made before `start()`**, since that is how a refused capability is undone.
- **Once started, an agent takes and drops Commands, sections, guards and the output Command, or refuses** with a `ValueError` saying why: that is how a capability is activated and deactivated while it runs ([activation.md](activation.md), "With an external agent"). `ExternalAgent.cancel_command(call_id)` cancels one of its running Commands; it does nothing by default.
- **`set_output_command(None)` clears the output**, as in WICA.

## The base class

```python
class ExternalAgent:
    type_name: ClassVar[str]  # the config's `type`; checked when the class is defined

    # --- what a config needs of it, before anything is built ---
    @classmethod
    def parse(cls, config: Mapping[str, Any], context: ParseContext) -> Any: ...
    @classmethod
    def needs(cls, settings: Any) -> Mapping[str, type[Device]]: ...  # slot → kind
    @classmethod
    def stands_for(cls, settings: Any) -> tuple[str, ...]: ...  # capability type names
    @classmethod
    def from_definition(
        cls, settings: Any, context: ExternalAgentContext
    ) -> ExternalAgent: ...

    # --- the AgentSetup calls, each raising ValueError unless overridden ---

    # --- what the session reads and drives ---
    @property
    def output_command_name(self) -> str | None: ...
    def capabilities(
        self,
    ) -> Sequence[Capability]: ...  # what it brings; empty by default
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    def error(self) -> str | None: ...  # why it stopped by itself; None while healthy


@dataclass(frozen=True)
class ExternalAgentContext:
    wica: Wica  # built without an agent of its own: the World, the loop, the Events
    embodiment: Embodiment
    loop: asyncio.AbstractEventLoop
    latency: LatencyCollector | None
    base_dir: str

    def device(self, slot: str, kind: type[D]) -> D: ...  # the body's, checked
```

- **`parse`** turns the definition's `config` into the type's own settings and raises a `ValueError` on a wrong one, as a capability's does; the loader names the agent in front of it (`agent 'realtime': …`). `ParseContext` is the capabilities' ([capability.md](capability.md)).
- **`needs(settings)` and `stands_for(settings)` read the settings**, since they may depend on them: the realtime agent needs the speaker and stands for `speech` only when its replies are set to audio. Both are empty by default.
- **`from_definition`** builds the agent once the body is entered and the `Wica` exists. It takes its devices from the context. It opens nothing: `start()` does.
- **`capabilities()`** is what the agent brings for the session to add like any other: the realtime agent brings the `speech_input` entry it writes what it heard to. The session adds them first, before the body's, under `agent.<name>`, pinned: they are never deactivated.
- **`current_reply_mode`** says how its replies come right now: `"text"`, handed to the session's output Command, or `"audio"`, played by the agent itself, which then takes no output Command. An app reads it to know whether to add an output Command of its own. `"text"` by default.
- **`notice()`** is a line for the page once the agent has started, that is not an error: replies nobody will hear. The session adds it to what is missing as `Agent: <line>`. `None` by default.
- **`start()` and `stop()`** run on the session's loop. `start()` raising is an `Agent: <why>` line, and the session then runs as it does without an agent.
- **The agent Events are the agent's to emit**, on `context.wica` (`on_agent_trigger`, `on_agent_command`, `on_agent_reaction_ended` and the others), with WICA's records. What the page and the latency view read is then the same whichever agent runs. An agent emits those that mean something for it.
- **`error()`** says why an agent stopped by itself (the server closed its session), as a device's `error` does. The page shows it in the speech panel's status line ([app.md](app.md), "With an external agent").

## The config

```json
{
  "persona_file": "prompts/computer.md",
  "wica": {},
  "agent": {
    "type": "realtime",
    "config": {
      "server": {
        "url": "ws://127.0.0.1:8765/v1/realtime"
      },
      "reply_mode": "text"
    }
  },
  "embodiments": { "…": "…" },
  "activated": { "…": "…" }
}
```

| The file has | The agent is |
|---|---|
| `wica.agent`, no top-level `agent` | WICA's own, as today |
| A top-level `agent`, no `wica.agent` | That agent |
| Both | Refused: `two agents: 'wica.agent' configures WICA's own and 'agent' names a 'realtime' one; keep one` |
| Neither | None: the `Agent: …` line the session already gives when no agent can be built |

- **`agent` is a definition**: an object with a `type` (a string) and an optional `config` (an object), nothing else, as a body's and a capability's are.
- **`wica` may be left out when `agent` is there**; it is then `{}`. It stays required otherwise.
- **`wica.agent` is left out, not emptied**, when an external agent runs: WICA refuses an empty block.
- **The persona stays the app's**: `persona_file`, given to whichever agent runs with `set_persona_prompt`.
- **`WicaInteractionConfig`** gains `agent: AgentDefinition | None`: the name of the type, its class and its parsed settings.

Rules added to [configuration.md](configuration.md), "Rules":

| Rule | Why |
|---|---|
| `agent` and `wica.agent` are not both there | One agent |
| `agent.type` is an installed agent type | Refused naming the installed ones; a name two packages declare is refused naming both |
| every slot the agent needs is one the body fills and `activated.embodiment.devices` turns on, with a device of that kind | An agent cannot run without its hardware: `agent 'realtime' needs a microphone; embodiment 'nao' has none activated` |
| no activated capability, the body's own or a definition, is of a type the agent stands for | Two would read the same microphone, or speak at once: `agent 'realtime' does the job of 'hearing' itself; 'hearing' cannot be activated with it` (a body's own is named `<body>.<capability>`) |

- **The last rule refuses; it does not set aside.** A body's own capability wins silently over a definition of its type ([device.md](device.md), "What is active"), because the file cannot mean anything else. Here it can: a `speech` activated next to a realtime agent set to audio replies may mean either. The ways out are the agent's to document: set its replies to text, or leave `speech` out.
- **The names an agent stands for count as held** when a capability's `requires` is checked: a capability that requires `hearing` is added with an agent that hears. `Session.find(HearingCapability)` still returns `None`: the class is not there.
- `config_problems` reports these with the others.

## The registry

- A third entry-point group, **`wica_interaction.agents`**: a name and the `ExternalAgent` class it stands for.
- `Registry` gains `agent_names`, `agent(name)` and `add_agent(kind, *, name=None)`, with the rules of the other two kinds ([session.md](session.md), "The registry"): loaded when looked up, an unknown name listing the ones there are, a failed load naming the extra, a name declared twice refused when used, a class added from code winning.
- `Registry(...)` takes `agents=` next to `embodiments=` and `capabilities=`.

## The session

```python
class Session:
    wica: Wica | None  # always the World's owner, when the agent could be built
    external_agent: ExternalAgent | None  # None with WICA's own

    def init_agent(
        self, config: WicaConfig, *, persona: str = ""
    ) -> bool: ...  # unchanged
    def init_external_agent(
        self, definition: AgentDefinition, *, persona: str = "", base_dir: str = ""
    ) -> bool: ...
```

- **`init_external_agent`** builds a `Wica` from a WICA config with no `agent` block, on the session's loop, then the agent through its class's `from_definition`, and sets its persona. It needs the body entered. Any failure is an `Agent: <why>` line and no agent; it returns whether the agent was built.
- **`Session.add` calls `self.external_agent` when there is one, else `self.wica`**, for every call of the interface. The rest of `add` is unchanged: the entries in `wica.world`, the undo on a `ValueError`, the output taken from the first capability that carries one, the effects.
- **The output Command's name** given to the latency collector is the agent's `output_command_name`, read from `self.external_agent` or from WICA's.
- **`start()`**: `wica.start()`, then the external agent's `start()`, then the producers. A `start()` that raises is the `Agent: <why>` line: `wica` is stopped again and no producer starts. **`close()`**: the external agent's `stop()` first when it had started, bounded like every teardown step, then `wica.close()`, the producers, the body.
- **`Session.from_config`**, step 4 ([session.md](session.md), "A session from a config"): with an `agent` definition, `init_external_agent`; else `init_agent`. Then the agent's own capabilities are added, before the body's.
- **`deliver` is unchanged**: a producer writes to `wica.world` while `wica.is_running`.
- **A session without a body cannot build an external agent** that needs a device; one that needs none is built over an empty body.

### A switch of body

Three members, for a session with several bodies ([embodiment-switch.md](embodiment-switch.md), "With an external agent"): `refuses_embodiment(embodiment)`, asked when a switch is planned (the session itself refuses a body that does not fill a slot `needs` names); `async change_embodiment(context)`, called during the switch with the new body's context, whose `voice` says whether a capability will carry the output Command; `stands_for_now()`, what it does the job of after a switch (`None`: as at start). `change_embodiment` is optional: an agent whose `needs` is not empty and that does not implement it is built again from its definition at a switch, over the same `Wica`, its own capabilities with it, and started again; what it held itself is lost ([embodiment-switch.md](embodiment-switch.md), "With an external agent").

## The page

- **The World, conversation and reaction panels and the latency view keep reading `session.wica`.** They show what the agent emits on its Events.
- **The panels are given the output Command's name** (`output_command_name=`, a callable reading the session's), since a `Wica` without an agent has none to read.
- **The page says when an external agent runs**, under its heading, by the agent's type. With WICA's own the page is unchanged.
- An agent may expose parts for the page as attributes, as a capability does (the realtime agent's mutable microphone, whose state the mute button shows).
- **`mute(muted)`** is called when the person mutes the microphone or unmutes it, from any thread: an agent that hears by itself hears silence while muted. Nothing by default ([asr-bridge.md](asr-bridge.md), "Muting the microphone").

## What changes in the other specs

Applied with the plan that built this spec (`202612152306_external-agent.md`). What only the first external agent brings is left to it ([realtime-agent.md](realtime-agent.md)): the `agents/` area and its import rule, the `realtime` extra, the latency view's records.

| Spec | Change |
|---|---|
| [session.md](session.md) | "The registry": the third group. "A session from a config": step 4 and the agent's own capabilities first |
| [configuration.md](configuration.md) | A section on the `agent` block, pointing here for its rules |
| [device.md](device.md) | "Needs" and "What is active": an agent needs slots and stands for capability types |
| [capability.md](capability.md) | `requires` counts what the agent stands for; the guard a capability carries may be refused by the agent |
| [app.md](app.md) | The panels given the output Command's name; the page saying which agent runs |
| [project.md](project.md) | The `wica_interaction.agents` entry-point group |
| [testing.md](testing.md) | A fake external agent in the shared fakes |

## Later

- **`Wica` building the external agent itself.** Once one external agent has run this way, the interface can move to the framework: `Wica` would take the agent's type, forward the setup calls and drive its lifecycle, and the session would go back to building only a `Wica`. What depends on devices and capabilities stays here.
- **Changing agent while running**, a fallback from one agent to another, named agent definitions.
- ~~**Adding and removing a capability on a running session**~~: built ([activation.md](activation.md)).
- **Two agents on one World**, one answering and one thinking: WICA's own design; an external agent as either is not looked at here.

## Testing

Fast tier, in `tests/test_external_agent.py`, with a fake external agent type (`FakeExternalAgent`, `tests/fakes.py`) added to a registry from code, recording what it is given:

- **The base class**: a `type_name` without `parse` and `from_definition` is refused when the class is defined; a call the agent does not override raises, naming the agent and what it lacks.
- **Registry**: the third group found by name, an unknown name listing the ones there are, a name declared twice refused until one is added from code.
- **Config**: the `agent` block parsed through its class, `wica` left out; both blocks refused; `wica` still required without `agent`; an unknown type, an unknown key, a missing `type`; a needed slot that is not activated; an activated definition of a type the agent stands for, fine once unactivated, and a body's own, named `<body>.<capability>`; a settings error naming the agent.
- **Session**:
  - a session from a config with the fake agent holds a `Wica` with no agent of its own and the fake one, its persona set, its devices taken;
  - the agent's own capabilities added first; a capability's entries in `wica.world`, its Commands, section and output on the agent;
  - a capability with a guard refused by an agent without guards, what it had registered undone on both sides;
  - `requires` met by what the agent stands for;
  - `start` and `close` in order around the producers; a `start()` that raises is one line and no producer starts; an agent that cannot be built is one line and no agent.
- A config with `wica.agent` builds what it built before: every existing test passes unchanged.
- **Layout** (`tests/test_layout.py`): an agent package imports only the core; added with the first one, the realtime agent.

## Open questions

These are deferrals.

- **`needs` and `stands_for` as class methods over settings**, where a capability's `needs` is a class attribute. A capability whose needs depend on its settings may want the same; not unified here.
- **A start that fails.** The session runs on without an agent, as when none can be built. Whether a session should retry, or the page offer to start it again, is left to the app.

Settled on 15 December: the base class is `ExternalAgent`; the `speech_input` entry's definition (its key, serializer, time-to-live and label) moves to the core, shared by `hearing` and the realtime agent, which imports only the core ([realtime-agent.md](realtime-agent.md), "Hearing").
