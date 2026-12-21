# Startup logs after review: the steps the spec lists, a body's own lines when it is entered

**Status:** Done

Implements what review found missing in [specs/session.md](../specs/session.md) ("What the session logs") and [specs/app.md](../specs/app.md) ("Startup logs") before #72 merges: the session's step list said more than the code logged, and a body's own `missing` lines were merged only after the starting body had started, and never for a body made ready beside the agent's (kept ready, a switch's target, "Get ready"). Also the small things the review listed: a `prepare` that is not a classmethod, a bad `WICA_INTERACTION_LOG` reported as `--log-level`, and the option's home in the reference. The review's `extends` items (`"extends": null` in a file, `source=` unused) went with `extends` into [202612201217_config-presets.md](202612201217_config-presets.md) when the logs and the config were split (21 December).

Left out: a kept-ready body that fails to connect at WARNING, which main already logs (`<body> is not kept ready: …`, since #71); a preset from a separately installed package, which needs a second package in the fast tier.

## Scope

- `src/wica_interaction/session.py`: `Preparing` and `Building` lines before the step; `_overrides` for `prepare` along the MRO, no `__func__`; a body's own lines merged as soon as it is entered, named after it when it is not the agent's; `Deactivating` and `Activating` in a switch's apply; each close step with its time, the activated body's under its name
- `src/wica_interaction/app/logs.py`, `src/wica_interaction/app/system.py`: the error names the option or the variable; `CRITICAL`, and `WARN` as `WARNING`; a logger name holding `=` refused
- `specs/session.md`, `specs/app.md`: the step list as written, a body's own lines, the levels and the error
- `docs/reference/configuration.md`, `docs/guides/troubleshooting.md`: `--log-level` owned by the reference; the sample's lines
- `tests/test_session.py`, `tests/test_embodiment_switch.py`, `tests/app/test_logs.py`: the tests below

## Steps

1. The session's begin lines, the switch's phases, the close steps.
2. A body's own lines merged after `enter()`, in `enter` and in `aprepare_embodiment`, only the lines this entry added.
3. `prepare` found along the MRO.
4. The log-level parse and its error's source.
5. Specs and docs, then the tests.

## Verification

- New tests: a body kept ready says its own lines once ready, named after it, once per entry (fails without step 2); the starting body's own lines said before `started`; a switch's phases in order; each close step timed; a staticmethod `prepare` said before and after (raised `AttributeError` before step 3), a type without one silent; a bad variable refused under its name; `a=b=INFO` refused; `CRITICAL` and `WARN` taken.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
