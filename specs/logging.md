---
code:
  - src/wica_interaction/log_context.py
  - src/wica_interaction/app/logs.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/session.py
  - src/wica_interaction/config.py
  - src/wica_interaction/capability.py
  - src/wica_interaction/embodiment.py
  - src/wica_interaction/external_agent.py
tests:
  - tests/test_log_context.py
  - tests/app/test_logs.py
  - tests/test_config.py
---

# Component logs

**Status:** Implemented

## Purpose

A start goes through several parts at once: a robot and its simulator, a recognizer, a voice, the hand models, the agent. Each logs under its library's name ([app.md](app.md), "Startup logs"), so a line says which module wrote it, not which part of the config it belongs to, and two definitions of one type cannot be told apart. All of it lands in one terminal, where a simulator's chatter buries the rest.

This spec gives each log line the **component** it belongs to (a body, a capability, the agent, or the app), shows it in the line's prefix, and lets the file say, per component, whether its lines go to the main log, to a file of their own, or both, and at which level.

## Decided

- **A component is a definition**: a body under its name, a capability definition under its name (a capability added from code too, under its name: the app's `page`), `agent` for the agent (WICA's own or the external one), `app` for what belongs to none. A body's own capabilities (`reachy.speech`) are the body's: they share its bridge.
- **The component is found in three ways, in order**: what the session is doing when the line is written; else the logger the line comes from, as the component's type declares it; else `app`.
- **Configured per definition**, with a `logs` key next to `type` and `config`, and defaults in a top-level `logging` block.
- **Files go in one folder per run**, the last runs kept.
- **Native output** (what a C library writes straight to stderr) is captured only when asked, under the component `native`.

## The component of a line

```python
# src/wica_interaction/log_context.py
def current_component() -> str | None: ...


@contextmanager
def in_component(
    name: str,
) -> Iterator[None]: ...  # sync code, and the tasks it creates
async def as_component(name: str, awaitable: Awaitable[T]) -> T: ...  # one coroutine


def claim(component: str, loggers: Iterable[str], *, kind: str) -> None: ...
def component_of(record: logging.LogRecord) -> str: ...
def reset() -> None: ...  # forget every claim: a test, a new session
```

**1. What the session is doing.** A context variable holds the component the session is working for. The session sets it around each step it takes for one:

| Step | Component |
|---|---|
| a definition prepared, given the body before it enters (`before_enter`), built (`from_definition`) | the definition |
| a body entered, started, stopped, exited, made ready | the body |
| a capability's producer started and stopped | the capability, or its body for a body's own |
| the agent built and started, an external agent started and stopped | `agent` |

asyncio copies the context into every task created under it, so what a body or a capability starts on the app's loop (a microphone pump, a gesture loop) logs under its name for as long as it runs. A Command runs in WICA's task, created outside any step, so its lines are found the second way.

**2. The logger, as the type declares it.** Each body, capability and external agent type lists the loggers it drives, its own package included:

```python
class NaoqiEmbodiment(Embodiment):
    loggers: ClassVar[tuple[str, ...]] = (
        "wica_interaction.embodiments.naoqi",
        "naoqi_bridge",
        "naoqi_sim",
        "naoqi_viewer",
    )
```

`loggers` is a class attribute of `Embodiment`, `Capability` and `ExternalAgent`, empty by default. When the session holds a component, it **claims** its type's loggers for it: a record from `naoqi_sim.sim` belongs to the body that claimed `naoqi_sim`, the longest claimed prefix winning. This catches what the context variable cannot reach: a thread a library starts by itself (the recognizer's audio thread, NAOqi's callbacks, the Reachy daemon's relayed lines), a Command's work. WICA's agent claims `wica`.

A logger two held components claim (two `hearing` definitions both drive `asr_engine`) cannot say which one wrote a line: the record gets the components' **type**, `hearing`, which no definition need be named. The context variable, when set, still names the definition.

| Type | `loggers` |
|---|---|
| `computer` | `wica_interaction.embodiments.computer` |
| `reachy` | `wica_interaction.embodiments.reachy`, `reachy_mini_bridge`, `reachy_mini` |
| `naoqi` | `wica_interaction.embodiments.naoqi`, `naoqi_bridge`, `naoqi_sim`, `naoqi_viewer` |
| `hearing` | `wica_interaction.capabilities.hearing`, `asr_engine` |
| `speech` | `wica_interaction.capabilities.speech`, `tts_engine` |
| `hand_signs` | `wica_interaction.capabilities.hand_signs`, `vision_modules` |
| `self_setup` | `wica_interaction.capabilities.self_setup` |
| `realtime` | `wica_interaction.agents.realtime` |

**3. Otherwise `app`**: the app's own lines (`wica_interaction.app`, the session's between steps), and any library nobody claimed (`httpx`, `gradio`).

**The prefix** shows it after the level, padded to the longest component name the file defines:

```
13:15:02.512 INFO    [naoqi]      naoqi_sim.sim: NAOqi 2.1 (sim): starting the containers
13:15:03.174 INFO    [hearing]    wica_interaction.session: Built hearing (hearing, 0.2 s)
13:15:03.180 INFO    [agent]      wica_interaction.session: Building the agent (huggingface-hub, openai/gpt-oss-120b)
```

The session's own lines about a component carry that component: "Built hearing" is written while the session works for `hearing`.

## Where lines go

### The config

Per definition, a `logs` key next to `type` and `config`, for a body, a capability and the `agent`:

```json
"naoqi": {
  "type": "naoqi",
  "logs": {
    "to": [
      "file"
    ],
    "level": "DEBUG"
  },
  "config": {
    "extends": "naoqi:sim-desktop"
  }
}
```

- **`to`**: `["main"]`, `["file"]` or `["main", "file"]`. `main` is the terminal; `file` the component's own file.
- **`level`**: `DEBUG`, `INFO`, `WARNING` or `ERROR`, the component's lines in every place they go. Left out, the main log's level for each logger ([app.md](app.md), "Startup logs").
- Both keys optional; an empty `logs` changes nothing.

At the top level, a `logging` block, every key optional:

```json
"logging": {
  "directory": "logs",
  "to": [
    "main"
  ],
  "keep_runs": 10,
  "native": false
}
```

| Key | Default | What it does |
|---|---|---|
| `directory` | `"logs"` | where the run folders go, relative to the config file |
| `to` | `["main"]` | where a component with no `to` of its own goes, `app` included |
| `keep_runs` | `10` | how many run folders are kept; older ones are deleted at start |
| `native` | `false` | capture native stderr under `native` ("Native output") |

`app`, `native` and `agent` are configured through `logging` (`to`) and, for `agent`, its definition's `logs` when an external agent is defined. A key outside these, a `to` that is not a non-empty list of `main` and `file`, each once, a level that is not one of the four, a `keep_runs` that is not an integer ≥ 1: each refused by the loader.

### The files

Files are written only when some component goes to `file`. Then, at start:

```
logs/2026-12-20_13-14-17/
├── main.log       what went to the terminal, whole
├── naoqi.log
└── hearing.log
```

- **One folder per run**, named by the time the app started; the folders beyond `keep_runs` are deleted, oldest first. Only folders named that way are touched.
- **`<component>.log`** for each component that goes to `file`, with that component's lines, created when its first line comes.
- **`main.log`** is the main log written to a file too, whenever the run has a folder: what the terminal showed, whole, kept after the window is closed.
- **The same line format** everywhere, prefix included, so a line found in a file greps the same in another.
- `run_app` logs the folder once, at start: `Logging to logs/2026-12-20_13-14-17/`.

### Native output

A C library (MediaPipe, GStreamer, NAOqi's `qi`) and a progress bar write to the process's stderr directly, never through Python's logging, so they have no prefix and follow no level. With `"native": true`, the app points stderr at a pipe before anything is built; a thread reads it line by line and logs each line under the logger `native`, component `native`, at INFO. The main log keeps writing to the real stderr. Off by default: a crash's last words go through the pipe too, and a reader that falls behind delays the library.

## The handlers

`configure_logging(value, settings=None)` ([app.md](app.md), "Startup logs") installs:

- **the main handler**, on stderr: every record whose component goes to `main` and whose level reaches that component's level, or, without one, the main level of its logger;
- with a run folder, **`main.log`**, the same records;
- **the file router**: each record whose component goes to `file` and reaches its level, into `<component>.log`.

A filter on each sets `record.component` once (`component_of`). Where a component asks for a level lower than its loggers' main level, those loggers are lowered to it, so the records are made at all; the main handler still holds the other components to their own level.

`run_app` configures the main log before reading the file, as now, then again with the file's `logging` and `logs` once it is loaded: a file that fails to load still logs, to the terminal.

## Testing

- `tests/test_log_context.py`:
  - `in_component` and `as_component` set the component, and a task created under them keeps it; a thread does not;
  - `claim` and `component_of`: the longest prefix wins; a logger two components claim gives their type; no claim and no context is `app`; the context wins over a claim; `reset` forgets;
  - the session sets the component: a capability's producer that logs from a task it starts, a body's `enter` that logs, `from_definition` that logs, each under its name; a body's own capability under the body.
- `tests/app/test_logs.py`:
  - the prefix in the line format;
  - `to`: a component to `main` only, to `file` only, to both, each record where it should be and nowhere else; `main.log` holding what the terminal held;
  - `level`: a component at `DEBUG` in its file while the terminal stays at INFO for the others; its loggers lowered;
  - the run folder named by the start time, the oldest beyond `keep_runs` deleted, a folder not named that way left alone; nothing written when nothing goes to `file`;
  - `native`: a write to fd 2 comes back as a record of component `native`.
- `tests/test_config.py`: `logs` on a body, a capability and the agent, `logging` at the top level, read into `WicaInteractionConfig.logging`; each wrong shape refused.

## Later

- **A component's logs on the page**, in its status row and in a Logs panel filtered by component: the app's next step, which reads the same `record.component`.
- **What runs inside naoqi-sim's containers**, relayed into logging by naoqi-sim, as reachy-mini-bridge relays its daemon's.
- **A thread a capability starts itself** carrying its component, with `contextvars.copy_context().run` as its target. The type's `loggers` covers it meanwhile.

## Open questions

1. **Rotation inside a run.** A run that lasts days fills its files; size-based rotation per file is left until a run that long.
