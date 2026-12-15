---
code:
  - src/wica_interaction/agents/realtime/agent.py
  - src/wica_interaction/agents/realtime/config.py
  - src/wica_interaction/agents/realtime/engine.py
  - src/wica_interaction/agents/realtime/connection.py
  - src/wica_interaction/agents/realtime/huggingface.py
  - src/wica_interaction/agents/realtime/playback.py
  - src/wica_interaction/agents/realtime/judge.py
  - src/wica_interaction/agents/realtime/audio.py
tests:
  - tests/agents/realtime/test_agent.py
  - tests/agents/realtime/test_config.py
  - tests/agents/realtime/test_engine.py
  - tests/agents/realtime/test_connection.py
  - tests/agents/realtime/test_huggingface.py
  - tests/agents/realtime/test_playback.py
  - tests/agents/realtime/test_judge.py
  - tests/agents/realtime/test_audio.py
  - tests/agents/realtime/fake_server.py
  - tests-e2e/test_realtime.py
---

# Realtime agent

**Status:** Draft

## Purpose

The realtime agent is an external agent ([external-agent.md](external-agent.md)), `RealtimeAgent`: the model does not run in this process. It lives in a session on a server that speaks the **OpenAI Realtime protocol**, which also recognises speech and may synthesise it. WICA keeps the World and the Commands. The agent is the adapter between the two:

- it renders the World into the session;
- it sends the microphone's audio, and writes what the person said into the World;
- it asks for a reply when a World event should make the agent react;
- it runs the session's tool calls as WICA Commands, cancellable;
- it speaks the replies: with the server's voice, or in text through the session's own voice.

It is the config's `agent` of type `realtime`, a package of its own with the `realtime` extra.

Most of this design was run as a prototype, against Hugging Face's speech-to-speech server, local and hosted, with typed turns, then with a simulated robot's audio. What was only read in a server's documentation, or never run, is said so.

## Decided

- **The protocol is the OpenAI Realtime protocol.** Hugging Face's speech-to-speech server is one server that implements it, and the only one this was run against. What is that server's own is kept in one module ("Servers").
- **Voice output is a setting, on or off.** Off: the replies come as text and go to the session's output Command, the voice of whichever `speech` capability is activated. On: the server speaks, and the agent plays its audio on the body's speaker.
- **Voice output off is built first.** It works on every body and needs no change to them.
- **The agent hears by itself.** It needs the `microphone` slot and stands for `hearing` in both modes. With voice output on it also needs `speaker` and stands for `speech`.
- **A World event can cut a reply that is still being generated**, through a second, short model call: the interrupt judge.
- **The agent emits WICA's agent Events**, so the page's panels and the latency view show it as they show WICA's own agent.
- **No response guards.** Nothing stands between the model and what is said; a capability carrying a guard is refused ([external-agent.md](external-agent.md), "The interface the session calls").

## From the World to the session

The server's model never reads the World. The agent translates it into the three things a session holds: **instructions**, a **conversation** and **tools**.

| World element | Becomes | When | Starts a reply? |
|---|---|---|---|
| Entry in the prompt, not triggering | One line of "Current situation" in the instructions | When its rendered text changes, and before each reply request | No |
| Triggering entry | A user-role item starting with `[background event, not said by the user]` | When the World fires its trigger; triggers within the window share one item | Yes, through the gate |
| Running execution: a Command, or a reply being said | One line of "Actions still running, by id" | From its start to its end | A Command's completion does; a reply ending does not |
| Registered Command | A tool schema | At `start()` | No |
| The persona and the prompt sections | The instructions, in order | At `start()`, and when one changes | No |
| Entry not in the prompt | Nothing | Never | No |

The context is two stores, kept differently:

| Store | Describes | How it is kept |
|---|---|---|
| Instructions | The present: the persona, the sections, the current situation, what is running | Rebuilt by the agent and replaced whole with `session.update` whenever the text differs |
| Conversation | What happened: what was said, the events, the tool calls and results | Kept by the server, in order. The agent adds to it and corrects it after a cut, so it holds only what was heard. It never rewrites it |

- **The instructions** are the persona, the prompt sections in the order added, a fixed note (what a background event is, how to stop talking, whether the model can act), then the standing state: one line per entry from its `serialize_fn`, with no envelope. An entry that renders to nothing is left out.
- **The note says whether the model can act.** With Commands, it acts through its tools and stops one with `cancel_command`. With none, it can only listen and talk, and says so when asked for something physical: told of tools it does not have, a model invents a call that fails.
- **An event item** is the marker followed by the entry's rendering. Triggers within `coalescing_window_s` (0.2 s) share one item, one line each, and one request. An entry with `bypass_coalescing` closes the window at once.
- **A trigger travels in two steps.** The item is sent as soon as the window closes, whatever the session is doing, so the model always learns what happened. The request for a reply goes through the gate.
- **Images** in an entry's rendering are dropped.

## The gate on replies

At most one response is active, and at most one request waits.

- A request made while the session is free is sent at once. One made while a response is active, or while an earlier one is unanswered, is kept; requests that wait together merge.
- When the response ends, the waiting request is sent **if it still has a reason**.
- A request the server refuses because a response is already active waits again, and is asked again when a response ends, when a tool output is sent, or after one second. This covers the server starting to answer speech at the moment the agent asks.
- **Reasons.** A request carries the entries that triggered it, each with its version. A reason holds while the World still has that version: it lapses when the entry's time-to-live resets it or it is updated again. `reaction_deadlines` overrides this per key, in seconds from the trigger, `null` for a reason that never lapses.
- A request also holds without reasons when it comes from a Command's completion, from typed text, from the person's speech with voice output off, or from a stop the model made without speaking.
- A request whose reasons have all lapsed is not sent; it is reported as a dropped trigger.

## Commands

- `register_command` before `start()`; the tool schemas come from each Command's tool. Once started, `register_command` and `unregister_command` raise `ValueError` ("Open questions").
- A tool call becomes a task running the Command and a World entry `agent:command:c<n>` holding a `wica.CommandExecution`: `running`, then `complete`, `failed` or `cancelled`. The entry does not trigger: the agent reports the completion itself.
- **Every call gets exactly one output**, at its terminal state: the result, `failed: <error>` or `cancelled`. An unknown name and unreadable arguments are failures of the call.
- After the output, a reply is requested when the Command has `triggers_on_completion`, through the gate.
- **`cancel_command(call_id)`** is a built-in tool: it cancels what runs under that id, a Command's task or a reply being said. The model finds the id in the instructions.
- **`stop_speaking()`** is the other: it cuts everything being said before the reply that carries the call. If the model calls it and says nothing in the same reply, one follow-up reply is requested, so the stop is acknowledged aloud.
- `cancel_command`, `stop_speaking` and the output Command's name are reserved.

## Speaking

### A reply is a running execution

Whichever voice speaks, each reply is one entry `agent:command:c<n>` holding a `CommandExecution` named after the output Command (`say`), as a Command's call is. No tool call starts it: the agent writes it.

| Moment | The entry |
|---|---|
| The reply's first audio or text arrives | `running`, with `text` empty |
| Its text is complete | `running`, with the text |
| It has all been said | `complete` |
| It is cut, by whatever cut it | `cancelled`, with what was heard as its result |

- It is listed with the running actions in the instructions, by id and with the start of its text.
- `cancel_command` with its id cuts that reply and no other.
- It gets no tool output and asks for no reply when it ends.
- The four most recent finished ones stay in the World; older ones are unregistered.

### Voice output off: the session's voice

- **Every reply is asked as text** (`output_modalities: ["text"]` on each request).
- **The agent answers the person's speech itself**: the server is told not to, and a reply is requested when a transcript completes and is not empty.
- **The text goes to the session's output Command**, the one `set_output_command` gave: each reply is one call, its text streamed as it arrives (an `OutputStream`, or the whole text for a Command that takes a `str`), as WICA's agent does for a `<say>` tag. The voice's cleaning of what reaches its engine is the voice's own ([embodiment.md](embodiment.md)).
- **With no output Command at `start()`**, replies are written to the World and to the Events and nobody hears them: one line, `Agent: voice output is off and no capability has a voice`.
- **Cutting a reply cancels its call.** The voice stops as it does for WICA's agent.
- **What was heard is an estimate.** A voice reports nothing of how far it got, so the agent counts the text as heard at a speaking rate from the first sound (the Command's `EffectStart` when it has one, else its start). After a cut, the server's history is corrected: the reply is deleted and an assistant message holding the words counted as heard is added. A cut reply with nothing heard is deleted and nothing is added.

### Voice output on: the server's voice

- **Replies are audio.** The agent plays each on the body's `speaker`: through the device's sink when it has one, which on the computer is the echo canceller's, so the microphone's processing hears what is played.
- **The server answers the person's speech by itself.**
- **The agent knows what was heard**: it holds the audio and its clock. A cut drops what has not been played and reports each cut reply's heard position to the server (`conversation.item.truncate`).
- Audio of a cancelled response that still arrives is not played.
- The head of a robot that sways to what it says does so for whatever its speaker device plays; that is the body's.

Not built in the first plan ("Order of building").

## Hearing

- **The agent reads the body's microphone** (`MicrophoneDevice.source`, asked for 16 kHz mono) and sends each chunk to the session (`input_audio_buffer.append`). The server finds the turns itself.
- **It stands for `hearing`**: it brings a capability holding the `speech_input` entry and writes each completed transcript of the person to it. The entry is `hearing`'s own (its key, serializer, time-to-live, label), from a definition both share in the core (`speech_input.py`, moved there from `hearing`), except that it does **not trigger** here: the reply is the server's, or the agent's own request.
- **The microphone can be muted.** The agent reads it through the mutable microphone `hearing` uses ([asr-bridge.md](asr-bridge.md)), which feeds silence while muted, and exposes it for the page's mute button.
- **`mute_while_speaking`** (off by default) feeds silence while a reply is being said. It is the fallback when a body's echo cancellation lets the agent's own voice through, at the price of the person not being heard over it.
- **Dictation is not available**: its Commands are `hearing`'s ("Open questions").
- **Typed text** is the page's `typed_input`, a triggering entry like any other: an event item and a request.

## Interrupting

Two different things cut a reply.

**The person speaking over it (barge-in).** `barge_in`, off by default.

- Off: speech over a reply is transcribed and answered once the reply has ended; nothing is cut.
- On: when the server reports that speech started, the agent cuts everything being said, and corrects the history as for any cut. With voice output on, the server also cancels its own response.
- Off by default because the microphone hears the agent: where echo gets through, the agent would interrupt itself, and a cut reply cannot be resumed.

**Something happening in the World while a reply is still being generated.** The session's model cannot be asked anything then, so an event would wait for the generation to end: about half a minute for a 300-word story.

- `interrupt_judge` configures a second, stateless model call. With none, events wait.
- The judge is asked when a triggering entry's window closes **while a response is active**. Once the reply is generated and only being said, the session's own model decides, with `stop_speaking`.
- The question holds the rendered events, the reply's text so far and the last thing the person said. The answer is one word, STOP or CONTINUE; anything but a clear STOP is a continue.
- On STOP, if that response is still active, the agent cancels it, cuts what is being said and corrects the history. The reply to the event, already waiting at the gate, is then asked for: the model acknowledges aloud.
- On CONTINUE, an error, or after `timeout_s` (10 s), nothing is cut.
- A Command's completion never goes to the judge.
- **The judge's model is configured as WICA's own agent is**: a provider, a model and the variable naming its key, built by WICA's model construction. It needs that provider's extra.

Measured on the prototype: the judge answered in 0.6 to 0.9 s; without one, a stop sign shown 3 s into a long story cut it after 32 to 34 s.

## Servers

```python
class Connection(Protocol):
    async def send(self, event: dict[str, Any]) -> None: ...
    async def receive(self) -> dict[str, Any] | None: ...  # None once closed
    async def close(self) -> None: ...
```

- A websocket connection to a URL is the real one. Tests use a scripted server behind the same protocol.
- **`start()`** opens the connection and sends one `session.update` (instructions, tools, the server's own voice activity detection, 16 kHz PCM both ways), then waits for its confirmation. A refusal, a closed connection or `session_timeout_s` (90 s) fails the start.
- **A session the server closes** stops the agent: `error()` then says so. Nothing reconnects.

What is Hugging Face's speech-to-speech server's own, in one module:

- **A hosted session is allocated first**, with a Hugging Face token: the allocator returns the websocket URL, which carries a short-lived token and is a secret, never logged. A refusal is reported with its status and short code, never its body. The allocator limits how often sessions are asked for.
- **Three refusal codes** the gate also waits on (`function_call_output_pending`, `tool_followup_user_turn_open`) or drops on (`tool_followup_already_answered`). Believed to be that server's; not checked against the protocol.

Behaviour the design depends on, seen on that server only:

- A conversation item never starts a response; a `response.create` does. One response at a time; a second request is refused, not queued.
- A tool's output never starts a response. A call with no output yet blocks nothing.
- A refused `session.update` drops the instructions and the tools and leaves the session open.
- A reply can be text only, per request. A cancelled text reply is dropped from the history. An assistant message can be added after the fact. Voice output off depends on these three.
- Audio arrives faster than real time, so only the client knows how much was heard.

## The config

```json
"agent": {
  "type": "realtime",
  "config": {
    "server": {
      "url": "ws://127.0.0.1:8765/v1/realtime"
    },
    "voice_output": false,
    "barge_in": false,
    "mute_while_speaking": false,
    "interrupt_judge": {
      "provider": "anthropic",
      "model": "claude-haiku-4-5",
      "api_key_env": "WICA_ANTHROPIC_API_KEY"
    },
    "reaction_deadlines": {}
  }
}
```

| Field | Required | Meaning |
|---|---|---|
| `server` | yes | Either `{"url": …}`, a websocket URL, with an optional `token_env` sent as a bearer token; or `{"hosted": "huggingface", "token_env": …}`, a session allocated on Hugging Face's hosted server |
| `voice_output` | no, `false` | Who speaks ("Speaking") |
| `barge_in` | no, `false` | Whether the person's voice cuts a reply |
| `mute_while_speaking` | no, `false` | Silence to the server while a reply is said |
| `interrupt_judge` | no | A WICA `agent` block (provider, model, `api_key_env`, `model_kwargs`), and `timeout_s`. Without it, no judge |
| `reaction_deadlines` | no | Seconds a triggering entry still deserves a reply, by key; `null` for never lapsing |
| `coalescing_window_s`, `session_timeout_s` | no | 0.2 and 90 |

- **A key is never in the file**: a token is named by its variable, as everywhere ([configuration.md](configuration.md), "Secrets stay referenced, never stored"). A variable unset is an `Agent: environment variable '…' is not set` line.
- Unknown keys are refused.
- **`needs`**: `microphone`; and `speaker` with `voice_output` on.
- **`stands_for`**: `hearing`; and `speech` with `voice_output` on.

## What the page shows

The agent emits WICA's agent Events on the session's `Wica`, with WICA's records:

| Event | Emitted when |
|---|---|
| `on_agent_trigger` | An entry enters an event item |
| `on_agent_trigger_dropped` | A request whose reasons lapsed is not sent |
| `on_agent_prompt` | A reply is requested or starts: the instructions and the items the agent added since the last one, as messages |
| `on_agent_command_started`, `on_agent_command`, `on_agent_command_ended` | A tool call, and a reply being said (`is_output`), at its start, once its text is complete, and at its terminal state |
| `on_agent_reaction_ended` | A response ends, whatever its outcome |
| `on_agent_private_text`, `on_agent_response_rejected` | Never: there is no private text and no guard |

- **A reaction is one response of the server.** One the agent asked for has its triggers. One the server started by itself, answering speech, has the person's turn as its origin: the agent opens it when the server reports the speech ended.
- **The steps are fewer than WICA's agent's.** Hearing and thinking are the server's: one step from the end of the person's speech (or from the request) to the first audio or text, typed as work the app does not see inside. Then the voice's own start, as today, from the Command's `EffectStart`.
- **The panels show** the event items and the person's transcripts on one side, the replies and the Commands on the other, and each request's instructions in the reaction history.

## Where the code lives

`src/wica_interaction/agents/realtime/`, importing only the core ([project.md](project.md), "Layout"):

| Module | Holds |
|---|---|
| `agent.py` | `RealtimeAgent`, the `ExternalAgent` subclass: what the session calls, the devices it takes, the `speech_input` capability it brings, `start` and `stop` |
| `config.py` | Its settings, `parse`, `needs` and `stands_for` |
| `engine.py` | The session logic, free of any device: the instructions, the event items, the gate, the Commands, the replies as executions, the Events |
| `connection.py` | `Connection` and the websocket one |
| `huggingface.py` | What is that server's own: the hosted allocation, its refusal codes |
| `playback.py` | What is being said and how much of it was heard: the estimate for a voice, the clock for audio |
| `judge.py` | The interrupt judge over a WICA model |
| `audio.py` | The microphone read and sent, muting, `mute_while_speaking` |

## Order of building

1. **Voice output off, on the computer.** The agent, its config, the scripted server, the judge, the Events. The computer's real microphone and speaker, with and without its echo canceller, which also measures echo.
2. **On a robot**, the Reachy Mini in its simulator, still with voice output off: nothing to add to the body.
3. **Voice output on**: playing raw audio on the speaker. The computer's speaker has a sink only when its echo canceller runs; the Reachy Mini fills no `speaker` slot. Both are body changes, specified with that step.

## Testing

**Fast tier**, with a scripted server behind `Connection` (`tests/agents/realtime/fake_server.py`) that reproduces the behaviour listed in "Servers", a fake microphone device and a recording output Command:

- the instructions hold the persona, the sections and the standing state, and are re-sent when one changes;
- a triggering entry becomes one event item and one request; a burst shares one; a lapsed reason sends none and reports a dropped trigger;
- a tool call runs the Command, writes its execution and sends exactly one output, for a result, a failure, a cancel and an unknown name;
- with voice output off, a reply's text reaches the output Command as it arrives and is written as a running execution; a cut cancels the call, deletes the reply and adds the words counted as heard;
- a completed transcript is written to `speech_input` and, with voice output off, asks for a reply;
- muting, and `mute_while_speaking`, send silence of the same length;
- the judge is asked only while a response is active; STOP cancels and cuts, CONTINUE does not, an error does not;
- barge-in on and off;
- the Events emitted for a reply the agent asked for, for one the server started, and for a Command;
- `register_command` after `start()` raises; a guard raises;
- a refused set-up, a closed connection and a timeout fail the start; a session closed later is the agent's `error()`;
- the config: each field, the two `server` forms, unknown keys, a variable unset, `needs` and `stands_for` for both settings of `voice_output`;
- the hosted allocation: the URL never logged, a refusal's status and code.

**Live tier** (`tests-e2e/test_realtime.py`), skipped without a server's address in the environment, on the computer body with the tier's virtual audio cable as the microphone ([e2e.md](e2e.md)):

1. A spoken question gets a reply through the app's voice, and `speech_input` holds the question.
2. A standing entry changes; no reply starts; the next answer uses it.
3. A triggering entry changes; the agent speaks without being spoken to.
4. A request to act runs a Command; its completion is followed by a reply.
5. A stop event shown while a long reply is being generated: the judge cuts it, and the agent acknowledges.
6. An unrelated event at the same moment: the reply goes on.

Not in CI at first: it needs a realtime server.

## Open questions

- **Commands while running.** Activation at runtime needs the agent to take and drop Commands once started: one `session.update` with the new tools. Not run; a call in flight to a removed Command is to define.
- **What a voice gives back when it is cut.** The heard part is a speaking-rate estimate, so the history may hold a few words more or fewer than were said. A voice that reported its position would remove the estimate.
- **Where the heard text sits.** With voice output off, the words heard come back as a new assistant message at the end of the history, after anything sent since the reply.
- **Verbatim speech.** A capability that must have exact words said has no way to ask for them: every reply is the model's.
- **Dictation.** `hearing`'s dictation needs speech that does not wake the agent. With voice output off the agent could simply not ask for a reply; the Commands would have to move out of `hearing`.
- **Echo.** Whether a transcribed echo makes the agent answer itself, with barge-in off, is to be measured on the computer with and without its echo canceller, and decides whether `mute_while_speaking` should be on by default on some bodies.
- **Barge-in with a real microphone** was never run. How often a noise cuts a reply, and whether a server's own recovery from a false interruption can be used, are to be measured.
- **Which model judges**, and how often it is wrong. A wrong STOP costs a cut reply. Every event during a generation costs a call; a per-entry opt-out may be wanted.
- **A reply to a crossed request may duplicate**, when the agent's request crosses a reply the server started by itself.
- **Entries that are both an event and a state.** A triggering entry is never shown in the standing state, so once its item has left the server's history its value is unknown to the model.
- **The refusal codes**: the server's or the protocol's. And a run against OpenAI's own service, which is the test of how generic the agent is.
- **Reconnection.** A session that drops loses its history.
- **The hosted server's limits**: one refusal was met after about 17 sessions in 15 minutes. The live tier stays off it except for a check.
- **The latency steps** of a reply the server starts by itself: what the origin's stamp is when the server reports the end of speech late.
