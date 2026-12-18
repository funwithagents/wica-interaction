# The realtime agent retires a finished call's and reply's entry

**Status:** Done

Implements `specs/realtime-agent.md` ("Commands", "A reply is a running execution"): once a tool call's output is sent to the server, and once a reply ends, its `agent:command:c<n>` entry is unregistered. Until now a finished call stayed in the World for the whole session, and the four most recent finished replies did: never in the instructions, which list only running executions, but on the page's World panel, one row more per call. Leaves out the command-entry lifecycle shared with WICA's own agent, which belongs to the move of the external-agent interface to the framework (`specs/external-agent.md`, "Later").

## Scope

- `specs/realtime-agent.md` — "Commands": a call's entry unregistered once its output is sent; "A reply is a running execution": a reply's once it ends, replacing the four kept
- `src/wica_interaction/agents/realtime/engine.py` — `_run_command` unregisters the entry after `_send_output`, reading it first for the completion's trigger; `_end_say` unregisters the reply's, and the list of finished replies goes
- `tests/agents/realtime/harness.py` — `outcomes`, each execution's last value kept as it ends, so a test still reads how a finished one ended; `in_world()`, what the World holds now
- `tests/agents/realtime/test_engine.py` — a finished call and a finished reply leave no entry; a running call is listed by id, and a cancelled, a failed and a complete one each leave once answered; a said and a cut reply each leave

## Steps

1. In `_run_command`, after the output is sent: read the entry (its version for the completion's `TriggerTrace`), unregister it, then refresh the instructions and request the reply as before.
2. In `_end_say`, after the end Event: unregister the reply's entry.
3. Tests: the existing tool-call test asserts no command entry is left; a new one holds two calls and fails a third, cancels one, releases the other, and checks the World and the instructions at each step.

## Verification

`uv run pytest tests/agents/realtime` (the two tests fail without step 1), then the lint, the formatter, the type check and the whole fast tier.
