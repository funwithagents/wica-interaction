# Activation, cancelled or closed on

**Status:** Done

Implements [specs/activation.md](../specs/activation.md) ("Decided": "A change ends whole", `on_change`) and [specs/session.md](../specs/session.md) (`start()`, `close()`, "A capability that fails to be added costs only itself"). It makes an activation, a deactivation, an add and a removal safe against a cancelled caller, a `close()` during them, an error of an unexpected type and a call out of order. It leaves out what a missing requirement does to `add()` and `remove()`, which goes with the switch's dependencies.

## Scope

- `src/wica_interaction/session.py` — each change in a task of the session's (`_owned`), which `close` settles with the preparations and the switches; a producer cut while it starts or stops; the undo on any exception; a slot held before it is activated; a `deliver` that stops writing when its capability is off; `start()` once, `enter()` and the calls after `close()` answering at once, the loop-thread guard on `start`, `enter` and `close`; `on_change` told of an add and a removal on a started session (`Change.held_only`)
- `src/wica_interaction/capabilities/self_setup/capability.py` — a `held_only` change refreshes the catalog and is not told to the agent
- `tests/test_activation.py` — the tests below
- `specs/activation.md`, `specs/session.md` — the behaviour above

## Steps

1. **Changes owned by the session.** `aadd`, `aactivate`, `adeactivate` and `aremove` run their work in a task kept in `_changes` and await it shielded: a cancelled caller no longer cuts the change. `_settle_bodies` waits for these tasks with the preparations and the switches, then cancels what is left.
2. **A producer cut by `close`.** `_start_producer` on a cancel stops the half-started producer and takes the capability off; `_deactivate` on a cancel during the producer's stop finishes taking it off, then lets the cancel through.
3. **The undo on any exception** while a capability is wired, not only `ValueError`.
4. **Held, then activated.** `_ahold` appends the slot before it activates it and removes it on a refusal or a cancel, so a producer started by `add` on a started session finds its own capability.
5. **`deliver`** checks that it is still its slot's, and drops a write the World refuses.
6. **Calls out of order.** `start()` returns when already started; `enter()` returns false once closed; `_run` stops waiting when the loop has stopped; `start`, `enter` and `close` raise on the loop's thread.
7. **`on_change`** told of an add and of a removal on a started session, with `held_only` when nothing went on or off.

## Verification

- `tests/test_activation.py`: an activation whose caller is cancelled ends whole; `close` waits for an activation in progress; `close` cuts one that does not end; a call after `close` answers at once; a second `start`; an error of another type leaves nothing registered; a producer that asks about itself, added to a started session; `on_change` for what is added and removed; a delivery after a deactivation.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
