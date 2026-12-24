# Component logs

**Status:** Done

Implements `specs/logging.md`, and the keys it adds to `specs/configuration.md` ("The shape", "Rules"). Each log line names the body, capability or agent it belongs to; per component, the main log, a file of its own or both, at its own level; one folder per run; native stderr captured on request. It leaves out the logs on the page and the relay of naoqi-sim's containers.

Built on `config-presets` (#72).

## Scope

- `src/wica_interaction/log_context.py` (new): the context variable, `in_component`, `as_component`, `claim`, `component_of`, `reset`.
- `src/wica_interaction/capability.py`, `embodiment.py`, `external_agent.py`: `loggers: ClassVar[tuple[str, ...]] = ()`.
- Each of our types: its `loggers` (the table of the spec).
- `src/wica_interaction/session.py`: the component set around each step; each held body, capability and the agent claims its type's loggers.
- `src/wica_interaction/config.py`: `logs` on a definition, the `logging` block; `LoggingSettings` and `ComponentLogs` on `WicaInteractionConfig.logging`.
- `src/wica_interaction/app/logs.py`: the prefix, the main handler, `main.log`, the file router, per-component levels, the run folder, `keep_runs`, native capture.
- `src/wica_interaction/app/system.py`: `configure_logging` again with the loaded file's settings; the folder logged.
- `tests/test_log_context.py` (new), `tests/app/test_logs.py`, `tests/test_config.py`; `tests/conftest.py` resets the claims.
- `AGENTS.md`: a row for `log_context.py`. `docs/reference/configuration.md`: `logs` and `logging`. `docs/guides/troubleshooting.md`: the prefix, the files.
- `specs/logging.md`, `specs/configuration.md`, `specs/app.md`, `specs/_index.md`: statuses.

## Steps

1. **`log_context.py`.** A `ContextVar[str | None]`. `in_component` sets and resets it. `as_component(name, awaitable)` awaits the awaitable under it. Claims: a dict from logger prefix to the set of `(component, kind)` claiming it. `component_of(record)`: the context variable if set; else the longest claimed prefix of `record.name` (a prefix matches the name or the name followed by a dot): one component gives its name, several give their kind when they share one, else `app`; no claim gives `app`.
2. **`loggers` on the types.** The base classes get the empty default; each of our types gets its row.
3. **The session.**
   - Claims: `add_embodiment` claims the body's loggers under its name (kind its `type_name`); `_ahold` claims a capability's under its component (the slot's body for a body's own, else its name; kind its `type_name`); `init_agent` claims `wica` for `agent`, `init_external_agent` that plus the agent class's.
   - The component set: `prepare` and `before_enter` per definition; `from_definition` in `_build_body`; `enter` and `start` in `enter()`, `aprepare_embodiment`, `_start_body`, `_stop_body`, `_exit_body`; `_start_producer` and `_stop_producer`; `init_agent`, `init_external_agent`, `start()`'s agent start; `close`'s steps. The session's own lines inside those steps then carry the component.
4. **The config.** `DEFINITION_KEYS`, `EMBODIMENT_KEYS` and `CAPABILITY_KEYS` gain `logs`; the top-level keys gain `logging`. A shape check: `logs` an object with `to` and `level` only; `logging` with `directory` (a non-empty string), `to`, `keep_runs` (an int ≥ 1, not a bool), `native` (a bool). `LoggingSettings(directory, to, keep_runs, native, components: Mapping[str, ComponentLogs])`, `ComponentLogs(to: tuple[str, ...] | None, level: int | None)`; `directory` absolute, against `base_dir`. Components keyed by body name, definition name and `agent`.
5. **`app/logs.py`.**
   - The format gains `[%(component)s]`, padded to the longest component name configured (at least 8).
   - `configure_logging(value, settings=None, *, started=None)`: the levels as now; then, with settings, the component levels (each component's loggers lowered to its level when lower: the claims are not known yet at configure time, so the loggers come from the types of the loaded file, resolved through the config's definitions and bodies). Handlers, each with a `ComponentFilter` setting `record.component`:
     - main, on stderr (or the saved stderr with native capture): passes a record whose component's `to` holds `main` and whose level reaches the component's `level`, else its logger's configured main level;
     - with any `file`: the run folder `<directory>/<started:%Y-%m-%d_%H-%M-%S>/`, created; older folders matching the pattern beyond `keep_runs` deleted; `main.log` with the main handler's filter; a router handler opening `<component>.log` on its first record, for components whose `to` holds `file`.
   - Native capture: `os.dup(2)` kept for the main handler, a pipe on fd 2, a daemon thread logging each line to `native`. Installed once per process; `restore_native()` for the tests.
6. **`run_app`.** `configure_logging(value)` before the load, as now; after a successful load, `configure_logging(value, config.logging, started=…)`, then the run folder logged when there is one.
7. **Tests**: every bullet of `specs/logging.md`, "Testing"; the reset of the claims in `tests/conftest.py`'s logging fixture.
8. **Docs and the map.** The AGENTS.md row. The reference: `logs` on a definition and the `logging` block, with the example. The troubleshooting page: the prefix, how to send a noisy part to its own file. `.gitignore`: `logs/`.

### After review, and the levels' rule (21 December)

The maintainer confirmed attribution per definition and a folder of files per run, added `main_file`, and decided that the default levels come from the types, not from a list in the app (the configs analysis, 4.5). The stacked-PRs review's findings on this plan (section 6):

9. **The `[hearing]` leak.** `log_context.outside_component()`; the session's `deliver` updates the World under it, so WICA's trigger, listeners and the agent's reaction never carry the producer's component.
10. **The levels.** `DEFAULT_LEVELS` keeps `wica_interaction` and `wica` only. `quiet_loggers` on the three base classes; `hearing`'s is `asr_engine.engine`. `LoggingSettings.type_levels`, from the file's types: their loggers at INFO, their quiet ones at WARNING. In `configure_logging`, the command line's `<logger>=<level>` items kept apart and winning over a component's level in the filter; a bare level moving the INFO defaults only. A component's level reaches its loggers' children with a level of their own; a logger the command line names is not lowered.
11. **A logger several components claim** gives all their names, joined (`dictation+hearing`), not the type's. Claims replaced, not changed in place (a thread reads them).
12. **The computer's audio threads**: its `loggers` gain `asr_engine.audio` and `tts_engine.audio`.
13. **The run folder**: made with one `mkdir`, a clash taking the next suffix; a folder that cannot be made is one ERROR line and no files. `main_file` in the `logging` block. Pruning with overlapping runs, native output at exit and claims never released written down as limits.
14. **Stale lines**: `specs/app.md`'s format and levels; the reference's top-level keys (seven); the extending guides name `loggers`.

### One mapping of logger to level (23 December)

Decided with the maintainer, replacing steps 2, 10 and 12 where they differ:

15. **`loggers` is a mapping**, logger name to default level, on the three base classes; `quiet_loggers` is removed. `LoggingSettings.type_levels` takes each type's levels, the more detailed one when two types disagree.
16. **A type's own package is found**, not declared: `log_context.type_loggers(cls)`, used by the session's claims and the loader. The core's package is no type's own.
17. **The computer's audio names are gone** (step 12): neither module logs anything, and a claim on another library's file layout breaks silently.
18. **`hearing` holds nothing back** (24 December): asr-engine logs transcripts at DEBUG only since its log levels were reviewed, so `asr_engine` is at INFO like the others and the `asr_engine.engine` entry is gone. The pin moves to that commit. A bare `--log-level DEBUG` now shows the transcripts.
19. **What a body or the agent brings** logs under its full name (`reachy.people`, `agent.hearing`) and follows its owner's `logs` (24 December). `log_context.belongs`, set by the session; `logs._configured_as` finds whose `logs` and file apply. Before, a body's own capability showed the body's name only, and `agent.hearing` ignored the agent's `logs` and overflowed the column.
20. **The column** widens with the names seen, up to `MAX_TAG_WIDTH` (24); a longer name is printed whole.

## Verification

- After review: a producer's task delivering a triggering entry, the World's listener seeing no component (it saw `ears` before step 9); the levels before and after the file, a quiet logger, a bare level, a command-line item over a definition's level, a child logger lowered; `main_file` alone; two runs in one second; a folder that cannot be made; the joined names; `main_file` and `type_levels` read by the loader.

- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`: clean.
- By hand on macOS: the NAOqi sim-desktop config with `"logs": {"to": ["file"]}` on the body: the terminal without `naoqi_sim` lines, `logs/<run>/naoqi.log` with them and `main.log` with the rest; each line's prefix names its component.
- Mark this plan `Done` here and in [_index.md](_index.md); `specs/logging.md`, `specs/configuration.md` and `specs/app.md` to `Implemented`, here and in `specs/_index.md`.
