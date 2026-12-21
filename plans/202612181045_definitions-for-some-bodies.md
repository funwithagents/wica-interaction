# Definitions for some bodies only

**Status:** Done

Implements `specs/embodiment-switch.md` ("A definition for some bodies only", "Rules", "The session", "The plan") and the matching rules of `specs/configuration.md`. A capability definition may name the bodies it is for (`embodiments`, beside `type` and `config`); with another body it is suspended (activated) or unavailable (not activated), with the reason `is for <bodies>`. The one-definition-per-type rule becomes per body. It leaves out any per-body memory of what is on: a definition for some bodies is on or off like any other.

## Scope

- `src/wica_interaction/config.py` — the `embodiments` key of a capability definition (shape check, the bodies it names), the per-body type rule, `CapabilityDefinition.embodiments`, the per-body misfit and the body a definition is parsed with
- `src/wica_interaction/session.py` — `add(..., embodiments=)`, `Held.embodiments`, a slot's bodies from its definition; the reason in the plan's records, in `activate`, and in what is built with a body
- `src/wica_interaction/app/ui.py`, `capabilities/self_setup/capability.py` — an off definition for other bodies read as unavailable (`Held.unavailable`): left out of the catalog, "not available" on the page, not tickable
- `tests/test_config.py`, `tests/test_embodiment_switch.py` — the loader's rules and states, a switch between two bodies each with its own definition of one type, `activate` refused with the reason
- `docs/reference/configuration.md`, `docs/guides/switching-bodies.md` — the key, the rule, an example

## Steps

1. `config.py`: accept `embodiments` in a capability definition only; refuse a non-list, an empty list, a name twice, a body `embodiments` does not define. Replace the per-type rule: two activated definitions of a type are refused when their bodies overlap (absent: every body).
2. `config.py`: `CapabilityDefinition.embodiments`; in `_examine`, a body the definition is not for is a misfit (`is for <names>`), and the host it is parsed with is one of its bodies.
3. `session.py`: `_Slot.embodiments` (from the definition, or from `add`), `Held.embodiments`; one helper giving `is for <names>` for a body not listed, used by `_misfit` (the plan), `aactivate`, and `_build_body` (never built with a body it is not for).
4. Tests, then the docs.
5. After review, rebased on main with #62 merged: `Held.unavailable` for an off definition built with a body that is not the activated one; `add(embodiments=)` names checked; with several bodies the starting body's reason in the same order as a switch's; the agent's job checked against every activated definition; the own-type branch of the build checking `embodiments`; `null` written down as every body; overlap by list written down.

## Verification

Done 2026-12-18; after the review, 2026-12-21: ruff check and format clean, pyright 0 errors, `uv run pytest` all passed. Not run live: no template uses the key yet.

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`. Mark this plan `Done` (here and in [_index.md](_index.md)) and both specs `Implemented` once all pass.
