# The realtime agent retires a finished call's and reply's entry, and says why a reply was not heard

**Status:** Done

Implements `specs/realtime-agent.md` ("Commands", "A reply is a running execution"): once a tool call's output is sent to the server, and once a reply ends, its `agent:command:c<n>` entry is unregistered. Until now a finished call stayed in the World for the whole session, and the four most recent finished replies did: never in the instructions, which list only running executions, but on the page's World panel, one row more per call. A reply the voice did not say was meant to fail "so the model sees why", which it never did, the instructions listing only running executions: a background event now tells it, in place of the deleted reply ("Text replies"). Leaves out the command-entry lifecycle shared with WICA's own agent, which belongs to the move of the external-agent interface to the framework (`specs/external-agent.md`, "Later").

## Scope

- `specs/realtime-agent.md` — "Commands": a call's entry unregistered once its output is sent; "A reply is a running execution": a reply's once it ends, replacing the four kept; "Text replies" and "Testing": a reply not said replaced by a background event saying why, asking for no reply
- `src/wica_interaction/agents/realtime/engine.py` — `_run_command` unregisters the entry after `_send_output`, reading it first for the completion's trigger; `_end_say` unregisters the reply's, and the list of finished replies goes; `_drop_unheard` deletes a reply not said and sends the note, a reply failed mid-response keeping its reason until the response is done
- `tests/agents/realtime/harness.py` — `outcomes`, each execution's last value kept as it ends, so a test still reads how a finished one ended; `in_world()`, what the World holds now
- `tests/agents/realtime/test_engine.py` — a finished call and a finished reply leave no entry; a running call is listed by id, and a cancelled, a failed and a complete one each leave once answered; a said and a cut reply each leave; a refused reply, at once and mid-response, is replaced by the note and asks for no reply

## Steps

1. In `_run_command`, after the output is sent: read the entry (its version for the completion's `TriggerTrace`), unregister it, then refresh the instructions and request the reply as before.
2. In `_end_say`, after the end Event: unregister the reply's entry.
3. A reply not said: `_drop_unheard` deletes it and sends `Your last reply was not heard: <answer>` as a background event, at once or when its response is done.
4. Tests: the existing tool-call, reply and refused-reply tests assert what is left in the World and what the server is sent; a new one holds two calls and fails a third, cancels one, releases the other, and checks the World and the instructions at each step.

## Verification

`uv run pytest tests/agents/realtime` (the new assertions fail without steps 1 to 3), then the lint, the formatter, the type check and the whole fast tier.
