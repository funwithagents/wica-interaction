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
  - src/wica_interaction/capabilities/hearing/capability.py
  - src/wica_interaction/embodiments/computer/embodiment.py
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

- **A component is a definition**: a body under its name, a capability definition under its name (a capability added from code too, under its name: the app's `page`), `agent` for the agent (WICA's own or the external one), `app` for what belongs to none. A capability a body or the agent brings is named after it (`reachy.speech`, `agent.hearing`), so a line says which part it is, and **follows its owner's `logs`**: same places, same level, same file. Decided on 24 December (before: a body's own logged as the body, and the agent's stood alone).
- **The component is found in three ways, in order**: what the session is doing when the line is written; else the logger the line comes from, its type's own package or a library the type declares; else `app`.
- **Configured per definition**, with a `logs` key next to `type` and `config`, and defaults in a top-level `logging` block.
- **The default levels come from the types**, not from a list in the app: a type gives each library it drives its default level, and its own package is at INFO ("The levels"). Decided on 21 December, one mapping of logger to level since 23 December (before: a tuple, and a second one of quiet loggers).
- **Files go in one folder per run**, the last runs kept.
- Attribution per definition and a folder of files per run were confirmed by the maintainer on 21 December, with `main_file`.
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
@contextmanager
def outside_component() -> Iterator[None]: ...  # no component: found by the logger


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
| a body's `on_activation` and `on_deactivation` | the body |
| the agent built and started, an external agent started and stopped | `agent` |

asyncio copies the context into every task created under it, so what a body or a capability starts on the app's loop (a microphone pump, a gesture loop) logs under its name for as long as it runs.

**What a producer delivers reaches the agent outside its component.** WICA carries the writer's context into what a World update schedules: the agent's reaction, the Commands and output it starts, the World's listeners (it does so on purpose, for the trace spans). A producer writes from inside its component, so without care the agent's whole reaction to speech would log as `[hearing]`, and follow `hearing`'s `logs`. The session's `deliver` therefore updates the World under `outside_component()`: the agent's lines are found the second way (`wica`, claimed by `agent`), a Command's by its library (`tts_engine`, claimed by `speech`), and the trace spans, which WICA keeps in its own context variables, are untouched. The realtime agent, which runs the Commands and the voice itself, starts them under `outside_component()` for the same reason.

**2. The logger, as the type claims it.** Each body, capability and external agent type declares the libraries it drives, each with its default level:

```python
class NaoqiEmbodiment(Embodiment):
    loggers: ClassVar[Mapping[str, int]] = {
        "naoqi_bridge": logging.INFO,
        "naoqi_sim": logging.INFO,
        "naoqi_viewer": logging.INFO,
    }
```

`loggers` is a class attribute of `Embodiment`, `Capability` and `ExternalAgent`, empty by default.

**The type's own package needs no entry**: `type_loggers(cls)` finds it, at INFO, from the module the class is defined in (`wica_interaction.embodiments.naoqi`; the module itself when it is in no package), and those of the types it extends. The core's package, `wica_interaction`, is no type's own, so a plain `Capability` or `Embodiment` built from code claims nothing. A type may list its own package to give it another level. Two types in one package share its lines; one that wants its own apart lists its module (`acme.arm`), the longest prefix winning.

**The libraries are declared, not guessed.** A package's dependencies do not tell the library worth following (`naoqi_sim`) from plumbing (`httpx`), and what an import loads depends on the order.

When the session holds a component, a body's own capabilities included, it **claims** its type's loggers, own package included, for it: a record from `naoqi_sim.sim` belongs to the body that claimed `naoqi_sim`, the longest claimed prefix winning. This catches what the context variable cannot reach: a thread a library starts by itself (the recognizer's audio thread, NAOqi's callbacks, the Reachy daemon's relayed lines), a Command's work. WICA's agent claims `wica`.

A logger several held components claim (`hearing` and `dictation`, both of type hearing, drive `asr_engine`) cannot say which one wrote a line: the record gets **all their names, joined**, `dictation+hearing`. Not the type's name, which a definition is often named after: `hearing` would read as that one's. Such a line has no `logs` of its own: it goes where `logging.to` says, at its loggers' main level. When the others belong to one of them (the realtime agent and its `agent.hearing`, in one package), that one's name alone. The context variable, when set, still names the definition.

Claims are replaced, never changed in place, so a thread reading them while the loop claims sees one whole set. They are never released: a capability turned off or a body switched away keeps its claims for the run, which only matters if another component takes up the same logger.

| Type | `loggers` declared, beside its own package |
|---|---|
| `reachy` | `reachy_mini_bridge`, `reachy_mini` at INFO |
| `naoqi` | `naoqi_bridge`, `naoqi_sim`, `naoqi_viewer` at INFO |
| `hearing` | `asr_engine` at INFO; its transcripts are DEBUG lines |
| `speech` | `tts_engine` at INFO |
| `hand_signs` | `vision_modules` at INFO |
| `computer`, `self_setup`, `realtime` | nothing |

**3. Otherwise `app`**: the app's own lines (`wica_interaction.app`, the session's between steps), and any library nobody claimed (`httpx`, `gradio`).

**What a component belongs to** is recorded by the session (`belongs(component, *owners)`), not read from the dot in its name, which a definition's name may hold too. A component with no `logs` of its own follows the first of its owners that has some: for a body's own capability built from a definition of the file, that definition, then the body. What a robot's library logs from a thread of its own stays under the body's name: which capability it was for is not known.

**The prefix** shows it after the level, padded so that the logger names line up. The column starts at the longest name the file defines and widens as longer ones appear (what a body or an agent brings is not known when the file is loaded), up to 24 characters, brackets included. A longer name is printed whole and pushes its own line only: cut, two could read the same, and a search for the name would miss it:

```
13:15:02.512 INFO    [naoqi]      naoqi_sim.sim: NAOqi 2.1 (sim): starting the containers
13:15:03.174 INFO    [hearing]    wica_interaction.session: Built hearing (0.2 s)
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
- **`level`**: `DEBUG`, `INFO`, `WARNING` or `ERROR`, the component's lines in every place they go. Left out, the main log's level for each logger ("The levels").
- Both keys optional; an empty `logs` changes nothing.

At the top level, a `logging` block, every key optional:

```json
"logging": {
  "directory": "logs",
  "to": [
    "main"
  ],
  "keep_runs": 10,
  "native": false,
  "main_file": false
}
```

| Key | Default | What it does |
|---|---|---|
| `directory` | `"logs"` | where the run folders go, relative to the config file |
| `to` | `["main"]` | where a component with no `to` of its own goes, `app` included |
| `keep_runs` | `10` | how many run folders are kept; older ones are deleted at start |
| `native` | `false` | capture native stderr under `native` ("Native output") |
| `main_file` | `false` | write the main log to `main.log` in a run folder, even with no component in a file |

`app`, `native` and `agent` are configured through `logging` (`to`) and, for `agent`, its definition's `logs` when an external agent is defined. A key outside these, a `to` that is not a non-empty list of `main` and `file`, each once, a level that is not one of the four, a `keep_runs` that is not an integer ≥ 1, a `native` or `main_file` that is not a boolean: each refused by the loader.

### The levels

From the lowest priority to the highest:

1. **The app's own**: `wica_interaction` and `wica` at INFO; the root, and so every logger nobody names (`httpx`, `gradio`), at WARNING.
2. **The types'**: each type of the file's own package at INFO, and each library in its `loggers` at the level given there. Two types that disagree on a logger: the more detailed level. A type from another package gets the same treatment as ours, with no list in the app to update.
3. **A bare level on the command line** (`--log-level DEBUG`) moves every logger of 1 and 2 at INFO; those a type put at another level stay.
4. **A definition's `logs.level`**: that component's lines, wherever they go. Its loggers are lowered to it so the records are made at all, and so are their children with a level of their own (one a type holds at WARNING).
5. **A `<logger>=<level>` item on the command line**: that logger and everything under it, over any definition's level and any type's default, for the run; of two items, the one naming the longer logger. A definition's level does not lower a logger the command line names.

A bare level sits below a definition's level because it changes the default detail (`--log-level WARNING` for a quiet terminal), while a definition asked for its component's detail on purpose. A named item is the person asking for one logger now, so it wins.

The types' levels are known once the file is loaded: `run_app` configures the main log with the app's own before reading the file, then again with the file's types, before anything is built, so a robot coming up logs at INFO from its first line.

### The files

A run has a folder when some component goes to `file`, or when `main_file` is on. Then, at start:

```
logs/2026-12-20_13-14-17/
├── main.log       what went to the terminal, whole
├── naoqi.log
└── hearing.log
```

- **One folder per run**, named by the time the app started; the folders beyond `keep_runs` are deleted, oldest first. Only folders named that way are touched.
- **`<component>.log`** for each component that goes to `file`, with that component's lines, created when its first line comes.
- **`main.log`** is the main log written to a file too, whenever the run has a folder: what the terminal showed, whole, kept after the window is closed. A component that goes to `main` is in it; one that goes to `file` only is not.

| The file says | Terminal | `main.log` | `<component>.log` |
|---|---|---|---|
| nothing (every component `main`) | everything | none: no folder | none |
| `main_file: true` | everything | everything | none |
| `naoqi` to `file` | all but naoqi's | all but naoqi's | `naoqi.log` |
| `naoqi` to `main` and `file` | everything | everything | `naoqi.log` |
| `logging.to: ["main", "file"]` | everything | everything | one per component |

- **The folder is made in one step**: two runs started in the same second get two folders (`…_13-14-17`, `…_13-14-17-2`). A folder that cannot be made (an unwritable `directory`) is one ERROR line, `no log files for this run: …`, and the run goes on with the terminal only.
- **A run never deletes its own folder**, also when the clock went back and its name is not the last one.
- **`main` is no part's name**: a body or a capability so named would write into `main.log`; the loader refuses it.
- **Pruning counts every run folder**, a run still going included: with `keep_runs` at 1 and two runs at once, the second deletes the first's folder. Keep it above the number of runs that may overlap.
- **The same line format** everywhere, prefix included, so a line found in a file greps the same in another.
- `run_app` logs the folder once, at start: `Logging to logs/2026-12-20_13-14-17/`.

### Native output

A C library (GStreamer, NAOqi's `qi`) and a progress bar write to the process's stderr directly, never through Python's logging, so they have no prefix and follow no level. With `"native": true`, the app points stderr at a pipe before anything is built; a thread reads it line by line and logs each line under the logger `native`, component `native`, at INFO. The main log keeps writing to the real stderr. Off by default: a crash's last words go through the pipe too, and a reader that falls behind delays the library.

## The handlers

`configure_logging(value, settings=None)` ([app.md](app.md), "Startup logs") installs:

- **the main handler**, on stderr: every record whose component goes to `main` and whose level reaches the command line's item for its logger, else that component's level, else the main level of its logger ("The levels");
- with a run folder, **`main.log`**, the same records;
- **the file router**: each record whose component goes to `file` and reaches its level, into `<component>.log`, its owner's when it follows its owner's `logs`.

A filter on each sets `record.component` once (`component_of`). Where a component asks for a level lower than its loggers' main level, those loggers and their children with a level of their own are lowered to it, so the records are made at all; the main handler still holds the other components to their own level.

`run_app` configures the main log before reading the file, then again with the file's `logging`, `logs` and types once it is loaded: a file that fails to load still logs, to the terminal.

**Native output at exit**: with `native` on, a crash's traceback written to fd 2 goes through the pipe, and a line the reader has not reached when the process dies is lost. This is why `native` is off by default. A handler's own failure (a full disk) is told on the real stderr, never on `sys.stderr`: through the pipe it would be logged, fail again, and block the app once the pipe is full.

## Testing

- `tests/test_log_context.py`:
  - `in_component` and `as_component` set the component, and a task created under them keeps it; a thread does not;
  - `claim` and `component_of`: the longest prefix wins; a logger several components claim gives all their names, joined; no claim and no context is `app`; the context wins over a claim; `reset` forgets;
  - an owner and what belongs to it claiming one logger give the owner's name;
  - `type_loggers`: a type's own package found, with nothing declared too; the core claimed by no type; a type that extends another keeping its loggers, and setting its own package's level;
  - the session sets the component: a capability's producer that logs from a task it starts, a body's `enter` that logs, `from_definition` that logs, each under its name; a body's own capability under its full name, belonging to the body;
  - what a producer's task delivers reaches the World's listeners with no component (it gave the producer's before `outside_component`).
- `tests/app/test_logs.py`:
  - the prefix in the line format; its column growing with the names, a very long one moving its own line only;
  - what a body or the agent brings following its `logs` and written in its file, a definition's own `logs` winning;
  - `to`: a component to `main` only, to `file` only, to both, each record where it should be and nowhere else; `main.log` holding what the terminal held;
  - the levels: before the file, only `wica_interaction` and `wica` at INFO; the file's types' loggers each at its type's level; a bare level moving the INFO ones only; items in order;
  - `level`: a component at `DEBUG` in its file while the terminal stays at INFO for the others; its loggers lowered, and a child with a level of its own; a command-line item winning over a definition's level, a bare level not;
  - the run folder named by the start time, the oldest beyond `keep_runs` deleted, a folder not named that way left alone; two runs in one second, two folders; a folder that cannot be made, one ERROR and the terminal still logging; nothing written when nothing goes to `file`; `main_file` writing `main.log` alone;
  - `native`: a write to fd 2 comes back as a record of component `native`; a log file that cannot be written leaves the app running and the failure on the terminal;
  - a `<logger>=<level>` item reaching the types' loggers under it; a run whose clock went back keeping its folder.
- `tests/test_config.py`: `logs` on a body, a capability and the agent, `logging` at the top level (`main_file` included), read into `WicaInteractionConfig.logging` with the types' default levels, the more detailed one when two types disagree; each wrong shape refused.

## Later

- **A component's logs on the page**, in its status row and in a Logs panel filtered by component: the app's next step, which reads the same `record.component`.
- **What runs inside naoqi-sim's containers**, relayed into logging by naoqi-sim, as reachy-mini-bridge relays its daemon's.
- **A thread a capability starts itself** carrying its component, with `contextvars.copy_context().run` as its target. The type's own package and its `loggers` cover it meanwhile.

## Open questions

1. **Rotation inside a run.** A run that lasts days fills its files; size-based rotation per file is left until a run that long.
