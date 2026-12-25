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
  - src/wica_interaction/agents/realtime/fake_server.py
  - src/wica_interaction/speech_input.py
  - src/wica_interaction/embodiments/reachy/embodiment.py
  - src/wica_interaction/device.py
  - src/wica_interaction/app/system.py
  - src/wica_interaction/app/ui.py
tests:
  - tests/agents/realtime/test_agent.py
  - tests/agents/realtime/test_config.py
  - tests/agents/realtime/test_engine.py
  - tests/agents/realtime/test_huggingface.py
  - tests/agents/realtime/test_judge.py
  - tests/agents/realtime/test_audio.py
  - tests/agents/realtime/test_fake_server.py
  - tests/embodiments/reachy/test_embodiment.py
  - tests/test_device.py
  - tests/agents/realtime/test_speaker_cut.py
  - tests/app/test_app_ui.py
  - tests-e2e/test_realtime.py
  - tests-e2e/test_reachy.py
  - tests-e2e/test_naoqi.py
---

# Realtime agent

**Status:** Implemented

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
- **How the replies come is one setting, `reply_mode`.** `"text"`: the replies come as text and go to the session's output Command, the one whichever `speech` capability is activated gives. `"audio"`: the server speaks, and the agent plays its audio on the body's speaker. `"auto"`, the default: whichever of the two the session allows ("The reply mode").
- **Both modes are built and tested.** Text works on every body, through the output Command it already has. Audio needs a body with a `speaker` slot: the computer has one, the Reachy Mini gains one with this spec, a NAOqi robot has none.
- **The agent hears by itself.** It needs the `microphone` slot and stands for `hearing` in every mode. With `reply_mode` `"audio"` it also needs `speaker` and stands for `speech`.
- **A World event can cut a reply that is still being generated**, through a second, short model call: the interrupt judge.
- **The agent emits WICA's agent Events and its trace spans**, so the page's panels and the latency view show it as they show WICA's own agent.
- **The package stands on its own.** It imports the core and nothing else of this package, and brings its own small parts where another package has one: its resampler, its muting. Its judge's model comes from WICA, which the agent drives anyway. It may be split out later.
- **No response guards.** Nothing stands between the model and what is said; a capability carrying a guard is refused ([external-agent.md](external-agent.md), "The interface the session calls").

## From the World to the session

The server's model never reads the World. The agent translates it into the three things a session holds: **instructions**, a **conversation** and **tools**.

| World element | Becomes | When | Starts a reply? |
|---|---|---|---|
| Entry in the prompt, not triggering | One line of "Current situation" in the instructions | When its rendered text changes, and before each reply request | No |
| Triggering entry | A user-role item starting with `[background event, not said by the person]` | When the World fires its trigger; triggers within the window share one item | Yes, through the gate |
| Triggering entry listed in `person_entries` (the page's `typed_input`) | A plain user-role item: the person's own words, with no marker | When the World fires its trigger | Yes, through the gate |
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
- **What the person typed is not a background event.** An entry named in `person_entries` (`typed_input` by default) holds the person's own words: it is sent as an ordinary user message, alone in its item, so the model answers it as it answers speech. Marked as a background event, it would be treated as something the model noticed, not something it was told.
- **Images** in an entry's rendering are dropped.

## The gate on replies

At most one response is active, and at most one request waits.

- A request made while the session is free is sent at once. One made while a response is active, or while an earlier one is unanswered, is kept; requests that wait together merge.
- When the response ends, the waiting request is sent **if it still has a reason**.
- A request the server refuses because a response is already active waits again, and is asked again when a response ends, when a tool output is sent, or after one second. This covers the server starting to answer speech at the moment the agent asks.
- **Reasons.** A request carries the entries that triggered it, each with its version. A reason holds while the World still has that version: it lapses when the entry's time-to-live resets it or it is updated again. How long an event deserves a reply is its entry's own time-to-live, declared where the entry is registered; the agent has no setting of its own for it, so it lapses a reason as WICA's own agent lapses a trigger it kept while busy.
- A request also holds without reasons when it comes from a Command's completion, from typed text, from the person's speech with text replies, or from a stop the model made without speaking.
- A request whose reasons have all lapsed is not sent; it is reported as a dropped trigger.

## Commands

- `register_command` before `start()`; the tool schemas come from each Command's tool. Once started, `register_command` and `unregister_command` raise `ValueError` ("Open questions").
- A tool call becomes a task running the Command and a World entry `agent:command:c<n>` holding a `wica.CommandExecution`: `running`, then `complete`, `failed` or `cancelled`. The entry does not trigger: the agent reports the completion itself.
- **Every call gets exactly one output**, at its terminal state: the result, `failed: <error>` or `cancelled`. An unknown name and unreadable arguments are failures of the call.
- **The entry is unregistered once its output is sent.** The output puts the outcome in the server's history, as a WICA step's observation puts it in WICA's, and WICA's own agent unregisters a terminal entry once a step has observed it. So the World holds the calls still running and no others, and does not grow with every call over a long session. A cancelled call is unregistered the same way: its `cancelled` output is sent first.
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
- **Its entry is unregistered once it ends**, whatever ended it. The server then holds the reply as said, or the correction of a reply cut or not said, so the entry has nothing left to tell, as a call's once its output is sent ("Commands"). The page learns of the end from `on_agent_command_ended`, not from the entry.

### The reply mode

`reply_mode` says how the replies come: `"text"`, `"audio"` or `"auto"`. What the agent does is always one of the first two, its **current reply mode** (`current_reply_mode`).

| `reply_mode` | Current reply mode | What it asks of the file |
|---|---|---|
| `"text"` | text | Nothing. With no output Command, a line (below) |
| `"audio"` | audio | The `speaker` device activated, and no `speech` |
| `"auto"` (default) | text when the session gives an output Command; else audio when the body's `speaker` is activated; else text | Nothing |

- **An output Command wins in `"auto"`.** A file that activates a `speech` capability asked for that one to speak; the speaker alone says nothing of who should use it.
- **`"auto"` lets one `agent` block serve several bodies**: the server's audio where a speaker is activated and no `speech` is, the body's own output Command elsewhere.
- **The mode is settled at `start()`**, when every capability has been added and so every output Command given, and settled again when a switch changes the body ([embodiment-switch.md](embodiment-switch.md)). Before the start, `current_reply_mode` answers from what the agent has been given so far.
- **Where a wrong file is refused:**

| What is wrong | Where | What is said |
|---|---|---|
| `reply_mode` is none of the three | The loader, in the agent's `parse` | `agent 'realtime': 'reply_mode' must be one of …` |
| `"audio"`, and the `speaker` is not activated or the body has none | The loader, by the rule on what an agent `needs` | The slot named ([external-agent.md](external-agent.md), "The config") |
| `"audio"`, and a `speech` capability is activated | The loader, by the rule on what an agent `stands_for` | The capability named |
| `"audio"`, and an output Command is given from code | `set_output_command`, raising | The session refuses that capability, as any refused one |
| An output Command given after `start()` | `set_output_command`, raising | The same |
| `"text"`, or `"auto"` with no speaker, and no output Command at `start()` | Not refused: the session runs | One line, `Agent: replies are text and no capability gives an output Command: nobody will hear them` |

- **The session asks the agent, not the config**: it gives the agent the page's text-only output Command when no capability gives one, unless the agent's `current_reply_mode` is `"audio"` ([activation.md](activation.md), "The fallback output"). In `"auto"` with a speaker and no `speech`, it therefore gives none, and the mode stays audio. It asks again at each switch of body.

### Text replies: the session's output Command

- **Every reply is asked as text** (`output_modalities: ["text"]` on each request).
- **The agent answers the person's speech itself**: the server is told not to, and a reply is requested when a transcript completes and is not empty.
- **The text goes to the session's output Command**, the one `set_output_command` gave: each reply is one call, its text streamed as it arrives (an `OutputStream`, or the whole text for a Command that takes a `str`), as WICA's agent does for a `<say>` tag. The voice's cleaning of what reaches its engine is the voice's own ([embodiment.md](embodiment.md)).
- **With no output Command at `start()`**, replies are written to the World and to the Events and nobody hears them: one line ("The reply mode").
- **A reply has all been said when its call returns**: an output Command returns once it has spoken. No polling.
- **A call that answers anything but `"OK"` was not heard.** Every voice answers `"OK"` once everything was spoken, and says why otherwise without raising: `"TTS error: …"`, or a body that refuses to speak while it plays something alone ([naoqi-embodiment.md](naoqi-embodiment.md), "Exclusive behaviors"). The reply is then deleted from the server's history, which held it as said, and its execution ends `failed` with that answer. In its place, a background event tells the model why its words were not heard: `Your last reply was not heard: <the answer>`, without the reply's text, which may still be arriving when the voice answers. It asks for no reply: a body that refused to speak would refuse that one too, so the model reads it at its next turn. A call that raises is the same. An answer that is not a string (an outside output Command returning nothing) counts as said.
- **Cutting a reply cancels its call.** The output Command stops as it does for WICA's agent.
- **What was heard is an estimate.** An output Command reports nothing of how far it got, so the agent counts the text as heard at a speaking rate (14 characters a second) from the call's start, after a fixed lead (0.3 s) for the first sound. The latency view's `EffectStart` cannot be used for this: it is a declaration read from traces afterwards, not a moment the agent can read while it runs. After a cut, the server's history is corrected: the reply is deleted and an assistant message holding the words counted as heard is added. A cut reply with nothing heard is deleted and nothing is added.

### Audio replies: the server's voice

- **Replies are audio**, PCM at the session's rate, by conversation item. **The server answers the person's speech by itself.**
- **The agent plays them on the body's `speaker`**, through the device's `play_stream` ([device.md](device.md), "A speaker plays a stream"), with its own player keeping the clock:
  - by default through the device's sink when it has one (bound to the session's rate first). On the computer that is the echo canceller's, so the microphone's processing hears what is played;
  - else on the device's `output_device`;
  - on the Reachy Mini, through the robot's own playback.
- **It plays in real time and keeps the clock.** Audio arrives faster than it is heard, so the agent queues it by reply and knows, at any moment, how many milliseconds of each were played.
- **A reply has all been said** when all its audio has arrived and been played.
- **A cut drops what has not been played** and reports each cut reply's heard position to the server (`conversation.item.truncate`), so the history holds only what was heard. Here the heard part is exact, to the block of audio on its way to the device. A reply that is kept goes on from where it was, once the cut call has let go of the speaker.
- Audio of a cancelled response that still arrives is not played.
- **No output Command is used**: with `reply_mode` `"audio"` the session's `set_output_command` is refused, as the loader already refuses a `speech` next to it. The replies are still written as running executions named `say`.
- **The agent adds the "How you speak" section itself**, saying where the sound comes out (the speaker's `played`): no `speech` capability is there to add it.
- The head of a robot that sways to what it says does so for whatever its speaker plays; that is the body's.

### The Reachy Mini's speaker

The robot has a speaker and filled no `speaker` slot: its voice is its own capability, which hands text to the robot, so nothing outside the body ever had to send it sound. Audio replies are the first thing that does.

- **`RobotSpeakerDevice`**, in the `speaker` slot of the `reachy` body: a `SpeakerDevice` whose `play_stream` hands the audio to the bridge's `play_audio_stream`, as float32 samples. `played` is "through the robot's speaker".
- What is played this way goes through the robot's own echo cancellation and moves its head as speech does; both are the robot's.
- **`speaker` joins the devices a file may activate** for the robot. Existing files do not list it and do not change.
- The robot's own `speech` and a realtime agent with audio replies are refused together, by the rule that already holds ([external-agent.md](external-agent.md), "The config").

Specified in [reachy-embodiment.md](reachy-embodiment.md), "The speaker".

## Hearing

- **The agent reads the body's microphone** (`MicrophoneDevice.source`, asked for 16 kHz mono) and sends each chunk to the session (`input_audio_buffer.append`). The server finds the turns itself.
- **It converts what the device gives.** A body may ignore the format asked for (a robot's microphone has its own). The agent resamples with its own code: 16-bit PCM of any rate and channel count to 16 kHz mono, channels averaged, a whole-number rate ratio by averaging blocks, any other by linear interpolation. Another encoding fails the start, saying which. This is the agent's own on purpose ("Decided"); whether it is good enough for a server's recognition is checked on transcripts ("Open questions").
- **It stands for `hearing`**: it brings a capability holding the `speech_input` entry and writes each completed transcript of the person to it. The entry's key, time-to-live and label are `hearing`'s, from a definition both share in the core (`speech_input.py`). Here it does **not trigger** and is **not in the prompt**: the server already holds what the person said, and the reply is the server's or the agent's own request. It is there for whatever reads the World: the page's transcript, a capability that listens to what was heard.
- **The microphone can be muted.** The agent has its own switch, which feeds silence of the same length while muted, and exposes it as `mic` (a `muted` attribute, read and set) for the page's mute button, which drives `hearing`'s or the agent's, whichever is there ([app.md](app.md), "With an external agent"). The speech panel's status line says the agent hears through its server, and shows its `error()`.
- **`mute_while_speaking`** (off by default) feeds silence while a reply is being said. It is the fallback when a body's echo cancellation lets the agent's own voice through, at the price of the person not being heard over it.
- **Dictation is not available**: its Commands are `hearing`'s ("Open questions").
- **Typed text** is the page's `typed_input`: the person's own words ("From the World to the session").

## Interrupting

Two different things cut a reply.

**The person speaking over it (barge-in).** `barge_in`, off by default.

- Off: speech over a reply is transcribed and answered once the reply has ended; nothing is cut.
- On: when the server reports that speech started, the agent cuts everything being said, and corrects the history as for any cut. With audio replies, the server also cancels its own response.
- Off by default because the microphone hears the agent: where echo gets through, the agent would interrupt itself, and a cut reply cannot be resumed.

**Something happening in the World while a reply is still being generated.** The session's model cannot be asked anything then, so an event would wait for the generation to end: about half a minute for a 300-word story.

- `interrupt_judge` configures a second, stateless model call. With none, events wait.
- The judge is asked when a triggering entry's window closes **while a response is active**. Once the reply is generated and only being said, the session's own model decides, with `stop_speaking`.
- The question holds the rendered events, the reply's text so far and the last thing the person said. The answer is one word, STOP or CONTINUE; anything but a clear STOP is a continue.
- On STOP, if that response is still active, the agent cancels it, cuts what is being said and corrects the history. The reply to the event, already waiting at the gate, is then asked for: the model acknowledges aloud.
- On CONTINUE, an error, or after `timeout_s` (10 s), nothing is cut.
- A Command's completion never goes to the judge.
- **The judge's model is built by WICA's providers**: `interrupt_judge` is a WICA model definition, the fields of an `agent` block that name a model (`provider`, `model`, `api_key_env`, `base_url`, `model_kwargs`, `hf_provider`) and its deadline (`model_timeout`, 10 s by default, `null` for none), read by WICA's own reader and built by its `build_chat_model`. Any provider WICA has can judge, its key resolved as WICA resolves an agent's, its extra installed as for an agent. On a local speech-to-speech server started with its model proxy, the `openai-chat-completions-compatible` provider pointed at the server's own model needs no second model and no key. This keeps one way of naming a model across WICA Interaction, and the judge ready to move into WICA if WICA's own agent comes to need it.
- **The judge is built at `start()`, before the session is opened**: a key unset or a provider's extra missing is an `Agent: interrupt judge: …` line, with no session left open.

Measured on the prototype: the judge answered in 0.6 to 0.9 s; without one, a stop sign shown 3 s into a long story cut it after 32 to 34 s.

## Servers

```python
class Connection(Protocol):
    async def send(self, event: dict[str, Any]) -> None: ...
    async def receive(self) -> dict[str, Any] | None: ...  # None once closed
    async def close(self) -> None: ...
```

- A websocket connection to a URL is the real one.
- **A fake server ships with the package** (`fake_server.py`): a scripted stand-in that follows the behaviour listed below, with no model. It finds the person's turns by the loudness of the audio it is sent, answers each with the next transcript and reply of its script (text, a tool call, or audio: a tone of a scripted length, loud enough for a test to hear it back), refuses a second request while one is active, and honours a cancel and a truncate. It runs two ways: in-process behind `Connection`, for the fast tests, and as a real websocket server (`python -m wica_interaction.agents.realtime.fake_server --port … --script …`), for the end-to-end tests and for trying the app by hand with no server.
- **`start()`** opens the connection and sends one `session.update` (instructions, tools, the server's own voice activity detection, 16 kHz PCM both ways), then waits for its confirmation. A refusal, a closed connection or `session_timeout_s` (90 s) fails the start.
- **A session the server closes** stops the agent: `error()` then says so. Nothing reconnects.

What is Hugging Face's speech-to-speech server's own, in one module:

- **A hosted session is allocated first**, with a Hugging Face token: the allocator returns the websocket URL, which carries a short-lived token and is a secret, never logged. A refusal is reported with its status and short code, never its body. The allocator limits how often sessions are asked for.
- **The hosted form is named after the server, `hf-speech-to-speech`**, not after a body: any body may use it. It is a named form, not a URL, because there is no fixed URL to write: a session must be asked for first, and how is that service's own (its allocator's address, its header, the `connect_url` it answers with). Other services that hand out short-lived credentials each do it their own way, and most do not require it of a server-side client, so no generic allocation form is defined; another such service would be another name and its own module.
- **Three refusal codes** the gate also waits on (`function_call_output_pending`, `tool_followup_user_turn_open`) or drops on (`tool_followup_already_answered`). Believed to be that server's; not checked against the protocol.

Behaviour the design depends on, seen on that server only:

- A conversation item never starts a response; a `response.create` does. One response at a time; a second request is refused, not queued.
- A tool's output never starts a response. A call with no output yet blocks nothing.
- A refused `session.update` drops the instructions and the tools and leaves the session open.
- A reply can be text only, per request. A cancelled text reply is dropped from the history. An assistant message can be added after the fact. Text replies depend on these three.
- With its own voice, the server cancels its response when it hears speech over it, if asked to (`interrupt_response`), and assumes the client stopped playing at once; the client's truncate replaces that with the position really heard. Read in that server's documentation and run on a simulated robot only.
- Audio arrives faster than real time, so only the client knows how much was heard.

## The config

```json
"agent": {
  "type": "realtime",
  "config": {
    "server": {
      "url": "ws://127.0.0.1:8765/v1/realtime"
    },
    "reply_mode": "auto",
    "barge_in": false,
    "mute_while_speaking": false,
    "interrupt_judge": {
      "provider": "openai-chat-completions-compatible",
      "model": "default",
      "base_url": "http://127.0.0.1:8765/v1"
    },
    "person_entries": [
      "typed_input"
    ]
  }
}
```

| Field | Required | Meaning |
|---|---|---|
| `server` | yes | Either `{"url": …}`, a websocket URL, with an optional `token_env` sent as a bearer token; or `{"hosted": "hf-speech-to-speech", "token_env": …}`, a session allocated on Hugging Face's hosted server |
| `reply_mode` | no, `"auto"` | How the replies come: `"text"`, `"audio"` or `"auto"` ("The reply mode") |
| `barge_in` | no, `false` | Whether the person's voice cuts a reply |
| `mute_while_speaking` | no, `false` | Silence to the server while a reply is said |
| `interrupt_judge` | no | A WICA model definition: `provider`, `model`, and as that provider takes them `api_key_env`, `base_url`, `model_kwargs`, `hf_provider`; `model_timeout` (10). The other fields of WICA's `agent` block are refused. Without it, no judge |
| `person_entries` | no, `["typed_input"]` | The triggering entries that hold the person's own words: sent as plain user messages |
| `audio_rate` | no, `24000` | The session's PCM rate, both ways: the protocol's 24 kHz, or `16000`, Hugging Face's server's native rate, sent as no rate |
| `extra_session` | no | Fields of the protocol's `session` object the agent does not own, merged into its set-up, object by object: what one server needs and another does not (OpenAI's transcription model, a voice, the turn detector's tuning) |
| `coalescing_window_s`, `session_timeout_s` | no | 0.2 and 90 |

- **A key is never in the file**: a token is named by its variable, as everywhere ([configuration.md](configuration.md), "Secrets stay referenced, never stored"). A variable unset is an `Agent: environment variable '…' is not set` line.
- Unknown keys are refused.
- **`extra_session` cannot set what the agent writes itself**, which would break it silently. The loader refuses each such field, naming the setting that says it: `type`, `instructions` (the persona and the sections), `tools` and `tool_choice` (the Commands), `output_modalities` and `turn_detection.create_response` (`reply_mode`), `turn_detection.interrupt_response` (`barge_in`), both audio `format`s (`audio_rate`). A turn detection set to `null` is refused too: the agent waits on the server's turns.
- **One implementation for every server of the protocol.** What differs between servers is config: the URL and its key, the rate, and the server's own fields in `extra_session`. On OpenAI that is a transcription model, without which it sends no transcript of the person and the agent, with text replies, never answers.
- **`needs`**: `microphone`; and `speaker` with `reply_mode` `"audio"`. In `"auto"` the speaker is used when it is activated and never required.
- **`stands_for`**: `hearing`; and `speech` with `reply_mode` `"audio"`.

## What the page shows

The agent emits WICA's agent Events on the session's `Wica`, with WICA's records:

| Event | Emitted when |
|---|---|
| `on_agent_trigger` | An entry enters an event item; the person's transcript is written to `speech_input` |
| `on_agent_trigger_dropped` | A request whose reasons lapsed is not sent |
| `on_agent_prompt` | Once per reaction, as it starts: the instructions and the items the agent added since the last one, as messages |
| `on_agent_command_started`, `on_agent_command`, `on_agent_command_ended` | A tool call, and a reply being said (`is_output`), at its start, once its text is complete, and at its terminal state |
| `on_agent_reaction_ended` | A response ends, whatever its outcome. One with no trigger of its own is attributed to the person's turn (a reply the server started) or to the agent going on by itself (`agent:next`, as WICA's note is) |
| `on_agent_private_text`, `on_agent_response_rejected` | Never: there is no private text and no guard |

**The Events are not enough for the latency view.** It joins its records by trace spans, by parentage only ([latency-view.md](latency-view.md), "Where the stamps come from"): WICA's reaction span, its Command spans, and under those the voice's own. So the agent opens the same spans WICA's agent does, under the same names and attributes, which the core names for both:

- **a reaction span** around each response, carrying its reaction id;
- **a Command span** around each tool call and around each reply's call to the output Command, carrying its call id and name. The voice is called inside it, so the voice's spans nest under it and its `EffectStart` is found as today;
- **a perception span** for the person's speech, the one this app already opens for its own inputs, current while the transcript is written to `speech_input`. It starts when **the person stopped speaking**: where the server places the end of their speech in the input audio (`audio_end_ms` of `input_audio_buffer.speech_stopped`), turned back into the time that audio was captured; else, from a server that does not say, the moment its message arrives. Its steps:
  - **you speaking** (lane *You*, *work*): from `audio_start_ms` of `speech_started` to the end, as the server's voice detector placed them, its padding included;
  - from the end of the speech to the server's message, **what the server says it did**, when it says: Hugging Face's speech-to-speech server holds `speech_stopped` and the transcript until it is sure the person has finished (the protocol cannot take a stop back), transcribes, thinks and starts speaking meanwhile, so its events arrive together, and it adds its own account of the turn to the finished response (`response.metadata["speech_to_speech.turn_latency"]`: durations, in seconds). Read in `huggingface.py` as stages, laid end to end from the end of the speech: **deciding you had finished** (*wait*, `vad_decision_s`), **confirming the end of your turn** (*wait*, `hold_s`), **the server transcribing** (*work*, `stt_s`), **the server's model** (*work*, lane *Agent*: `llm_first_tts_s`, the time to its first sentence, else `llm_s`, its whole generation, for a reply with no speech), **the server's voice starting** (*work*, lane *Voice*, `tts_ttfa_s`), then **not reported by the server** (*not measured*) for what is left. Durations, not moments, of work that overlaps: their places are approximate, their lengths the server's. The account is used only for the first reply to speech (`source` `speech`) that says something of the hearing;
  - from a server that gives no account, one step, **the server confirming the end of your turn** (*wait*), then **the server transcribing** (*work*) from its message to the transcript.
  The steps are written when the reply to the turn ends, since the account comes with it, and before its record is read. They need both positions and the microphone's clock; without them the span holds the transcription only.
- **The microphone's clock** turns a position back into a time. The microphone sends one continuous stream (silence in place of what is heard while muted), so a position is an amount of audio sent. Each chunk is recorded with when its last sample was captured: when it was read, and, for chunks read in a burst, no sooner than the previous one's end plus its own length, since audio is never captured faster than it lasts. The last 20 000 chunks are kept.

What follows:

- **A reaction is one response of the server.** One the agent asked for has its triggers. One the server started by itself (audio replies) has the person's turn as its origin.
- **The person's input ends when they stop speaking**, not when the transcript arrives nor when the server says it heard them stop: the measure then includes the server's wait for the end of the turn and its time to transcribe, as the person lives it. Measured on 16 December with a spoken question streamed in real time: OpenAI placed the end about 0.36 s after the voice ended and said so 0.14 s later; Hugging Face's hosted server placed it about 0.2 s after and said so 0.93 s later. Both put the start 0.3 to 0.5 s before the voice, their padding.
- **The steps**: the server's transcription (inside the perception span); then one step from the request to the first text or audio, the server's thinking, work the app does not see inside; then the voice's own start.
- **A reaction to a World event** (a hand sign) starts in the context its trigger carries, so it joins that input's perception span as with WICA's agent. To check when built: that the World hands the trigger over inside that context.
- **The panels show** the event items and the person's transcripts on one side, the replies and the Commands on the other, and each request's instructions in the reaction history.

## Where the code lives

`src/wica_interaction/agents/realtime/`, importing only the core ([project.md](project.md), "Layout"). Beside it the package uses `websockets`, `httpx` and `numpy` (the `realtime` extra), and the device types the core gives it:

| Module | Holds |
|---|---|
| `agent.py` | `RealtimeAgent`, the `ExternalAgent` subclass: what the session calls, the devices it takes, the `speech_input` capability it brings, `start` and `stop` |
| `config.py` | Its settings, `parse`, `needs` and `stands_for` |
| `engine.py` | The session logic, free of any device: the instructions, the event items, the gate, the Commands, the replies as executions, the Events |
| `connection.py` | `Connection` and the websocket one |
| `huggingface.py` | What is that server's own: the hosted allocation, its refusal codes |
| `playback.py` | What is being said and how much of it was heard: the estimate for a voice; for audio, the player (a sink, or an output device it opens) and its clock |
| `judge.py` | The interrupt judge: the question, and the answer read from a model WICA's providers build |
| `audio.py` | The microphone read, resampled and sent; muting; `mute_while_speaking` |
| `fake_server.py` | The scripted server, in-process and as a websocket server |

And in the core: `speech_input.py`, the `speech_input` entry's key, time-to-live and label, moved from `hearing`; the names of WICA's spans, public in `latency.py`.

## Order of building

One plan, in this order:

1. **Text replies**: the agent, its config, the fake server, the judge, the Events and spans, on the computer.
2. **Audio replies**: the agent's player and its clock, on the computer.
3. **The Reachy Mini's speaker**, then both modes on the robot in its simulator.
4. **A NAOqi robot**, text replies: nothing to add to the body.

## Testing

**Fast tier**, on the fake server in-process, with a fake microphone device and a recording output Command:

- the instructions hold the persona, the sections and the standing state, and are re-sent when one changes;
- a triggering entry becomes one event item and one request; a burst shares one; a lapsed reason sends none and reports a dropped trigger;
- an entry of `person_entries` becomes a plain user message, alone in its item;
- a tool call runs the Command, writes its execution and sends exactly one output, for a result, a failure, a cancel and an unknown name;
- a reply's text reaches the output Command as it arrives and is written as a running execution, complete when the call returns; a cut cancels the call, deletes the reply and adds the words counted as heard; a call that answers other than `"OK"` deletes the reply, fails its execution with that answer and tells the model why, asking for no reply;
- a completed transcript is written to `speech_input`, out of the prompt, and asks for a reply;
- with audio replies: audio is played by reply in real time, through a sink when the speaker has one and on its output device otherwise; a reply is complete when all of it was played; a cut drops the rest and truncates at the position heard; late audio of a cancelled response is not played; an output Command is refused;
- the Reachy Mini's speaker device: its slot, its sink feeding the robot's playback, a file that activates it and one that does not;
- the resampler: each case of "Hearing", and an encoding it refuses;
- muting, and `mute_while_speaking`, send silence of the same length;
- the judge is asked only while a response is active; STOP cancels and cuts, CONTINUE does not, an error does not; the question it asks a model and its reading of the answer, on WICA's scripted model; its definition read by WICA's reader, a key unset failing the start before any session is opened;
- barge-in on and off;
- the Events and the spans for a reply to speech, for one to a World event, and for a Command; the latency collector builds a record from them with the person's speech as its origin;
- `register_command` after `start()` raises; a guard raises;
- a refused set-up, a closed connection and a timeout fail the start; a session closed later is the agent's `error()`;
- the config: each field, the two `server` forms, unknown keys, a variable unset, `needs` and `stands_for` for each `reply_mode`;
- the reply mode: `"audio"` and `"text"` forced, `"auto"` settled by the output Command and the speaker, one file on two bodies, an output Command refused in audio and after the start, the line when nobody will hear the replies, the "How you speak" section in audio;
- the hosted allocation: the URL never logged, a refusal's status and code;
- the fake server itself, over a real websocket on a free local port: it finds a turn in audio, answers from its script, refuses a second request.

**End-to-end tier**, the real app with only the devices replaced ([e2e.md](e2e.md)). **By default each test starts the fake server**, so it runs anywhere, CI included, with no model: it proves the wiring, from the microphone to the server and from the reply to the sound. The agent's logic is the same on every body, so the whole scenario runs once, and each other test checks only the path it alone has:

| Test | Microphone | Reply | Points |
|---|---|---|---|
| The computer, text replies (`test_realtime.py`) | The computer's, through the tier's cable | The output Command, the `speech` capability | The four below |
| The computer, audio replies (`test_realtime.py`) | The same | The server's audio, the agent's player, the speaker | Point 1: the tone played to its end, the player with no error |
| The Reachy Mini, text replies (`test_reachy.py`) | The robot's, in its own format: the resampler runs | The output Command, the robot's own voice | Point 1, and point 4 with one of the robot's Commands |
| The Reachy Mini, audio replies (`test_reachy.py`) | The same | The server's audio, the robot's speaker device | Point 1 |
| A Nao, text replies (`test_naoqi.py`, one NAOqi version) | The robot's, silent while it speaks | The output Command, NAOqi's voice | Point 1 |

1. A spoken question reaches the server, `speech_input` holds its transcript, and the reply is heard.
2. A standing entry changes; no reply starts; the next request's instructions hold it.
3. A triggering entry changes; a reply is asked for and spoken.
4. A reply that calls a tool runs the Command; its completion is followed by a reply.

**With `WICA_E2E_REALTIME_URL` set, the computer's tests run against that server** (a local speech-to-speech server), where a real model answers and a real recogniser reads the resampled audio. Two more points need a model's judgement and **are not built yet**; the judge is tested with a scripted model in the fast tier only:

5. A stop event shown while a long reply is being generated: the judge cuts it, and the agent acknowledges.
6. An unrelated event at the same moment: the reply goes on.

The hosted server is never the tier's target: its allocator limits sessions.

**The templates**: `examples/configs/computer-realtime.json` (the computer, audio replies), `examples/configs/reachy-realtime.json` (the Reachy Mini, audio replies), `examples/configs/reachy-realtime-hosted.json` (the same on the hosted server, `hf-speech-to-speech`) and `examples/configs/naoqi-realtime.json` (a Nao or a Pepper, text replies, speaking with the robot's own voice). Each is loaded by the fast tier, as every committed template is. Text replies on the computer have no template of their own: the guide shows the lines that change.

## Open questions

- ~~**Changing the reply mode while running.**~~ Built: at a switch the agent rebinds its microphone and settles its reply mode again, one `session.update` when it changes, its player and its "How you speak" section following ([embodiment-switch.md](embodiment-switch.md), "With an external agent"). Still to watch: how a model takes a history mixing its audio and its text replies. As it was written: the current reply mode is settled at `start()` and fixed for the run. A body switch may need it to change: from a body with a speaker to one without, the agent has to go from the server's audio to the new body's own output Command. The protocol allows it without reopening the session, so the conversation would go on: text or audio is asked per reply, and who answers the person is one `session.update`. `"auto"` already says what the mode should be on each body; what is missing is the mode as a state the agent changes once started (its player swapped for the output Command, the microphone rebound, the "How you speak" section replaced). Not checked: how a model takes a history mixing its audio and its text replies.
- ~~**Commands while running.**~~ Built: a Command registered or dropped once the session runs sends the server the tools as they now are (one `session.update`); a call in flight runs to its end, and a call the server makes to a dropped one afterwards fails as an unknown Command. With text replies the output Command can change while running: the next reply is said by the new one ([activation.md](activation.md), "With an external agent").
- **What a voice gives back when it is cut.** The heard part is a speaking-rate estimate, so the history may hold a few words more or fewer than were said. A voice that reported its position would remove the estimate.
- **The resampler's quality.** Averaging and linear interpolation are crude filters. To compare a server's transcripts of the same speech at the device's rate and resampled, on the robot's microphone above all.
- **Neither mode was run with a real microphone and a real speaker.** The prototype ran both on a simulated robot only, where the robot never hears itself, and audio replies never on a computer's speaker.
- **What the fake server cannot show.** It hears by loudness: it shows that audio arrives, not that resampled audio can be transcribed, nor what a model does with the instructions. Only a run on a real server does.
- **Emitting WICA's spans from outside WICA.** The agent copies the names and attributes WICA's agent uses, which the latency view reads. If WICA changes them, both break together in the core's one list; a contract WICA publishes for this would be firmer.
- **Where the heard text sits.** With text replies, the words heard come back as a new assistant message at the end of the history, after anything sent since the reply.
- **Verbatim speech.** A capability that must have exact words said has no way to ask for them: every reply is the model's.
- **Dictation.** `hearing`'s dictation needs speech that does not wake the agent. With text replies the agent could simply not ask for a reply; the Commands would have to move out of `hearing`.
- **Echo.** Whether a transcribed echo makes the agent answer itself, with barge-in off, is to be measured on the computer with and without its echo canceller, and decides whether `mute_while_speaking` should be on by default on some bodies.
- **Barge-in with a real microphone** was never run. How often a noise cuts a reply, and whether a server's own recovery from a false interruption can be used, are to be measured.
- **Which model judges**, and how often it is wrong. A wrong STOP costs a cut reply. Every event during a generation costs a call; a per-entry opt-out may be wanted.
- **A reply to a crossed request may duplicate**, when the agent's request crosses a reply the server started by itself.
- **Entries that are both an event and a state.** A triggering entry is never shown in the standing state, so once its item has left the server's history its value is unknown to the model.
- **The refusal codes**: the server's or the protocol's.
- **OpenAI's own Realtime service.** Spiked on 16 December, the agent's engine on `wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1` with the settings of `examples/configs/computer-realtime-openai.json` and nothing else: `audio_rate` 24000, and in `extra_session` a transcription model (`gpt-4o-mini-transcribe`) and a voice. A typed turn answered in text (2.1 s), a tool call running its Command then a reply (2.6 s), a spoken question heard and answered in text (4.4 s) and in the server's voice (2.25 s of audio and its transcript). Without the transcription model, a spoken question got no transcript in 40 s and no answer.
  - **The judge** on OpenAI's Chat Completions (`gpt-4.1-mini`) answered STOP for a stop sign (1.9 s) and CONTINUE for a passer-by (0.9 s). Inside a session its cut was not exercised: OpenAI finishes generating a text reply before the judge answers, and the session's own model then acknowledges the stop. With such a server the judge matters little; what is being said is cut by the model's `stop_speaking`.
  - **Not documented**: the error code for a `response.create` sent while a response is active; the engine gives up the request on an error it does not know and asks again when the session moves on.
  - **Out-of-band responses** (a `response.create` that writes nothing to the conversation) might let the judge ask the session's own model; whether one may run beside the reply being generated is not checked.
  - **Cost**: billed on the audio both ways, which makes a live job run on demand or nightly, not on every pull request.
- **Reconnection.** A session that drops loses its history.
- **The hosted server's limits**: one refusal was met after about 17 sessions in 15 minutes. The live tier stays off it except for a check.
- **A transcript that arrives beside the reply.** OpenAI transcribes while it answers, so *the server transcribing* overlaps the model's steps and counts as input work; it would read better as context.
- **Where the server places the end of speech.** Each server pads differently: the end it reports falls a little after the voice, by an amount its detector's settings fix (about 0.36 s on OpenAI, 0.2 s on the hosted server), so the measure starts that much late. Correcting it would need each server's padding, configured or measured.
- **The fake server in the end-to-end tier hears by loudness.** In the tier's room the app's own voice comes back on the microphone; the test's config has to keep it from being heard as a turn (the echo canceller, or `mute_while_speaking`).

## As built

Built on 16 December by `plans/202612152307_realtime-agent.md`.

- **The session's audio rate** is the protocol's 24 kHz by default; the templates for Hugging Face's server set its native 16 kHz, the rate that server was run at. That it also works at 24 kHz was seen accepted by the prototype, not run through.
- **The fast tier** runs the engine, the agent in a real session over a real websocket to the fake server (both reply modes), the latency view's record of a reply to speech, the resampler, the judge, the hosted allocation and the fake server itself.
- **The computer's end-to-end tests** (both reply modes, on the fake server) were run on a Mac, with one BlackHole cable as both microphone and speaker and the room's echo off, since one cable would feed itself back. The robots' run in CI.
- **Not run yet**: a local speech-to-speech server with a real model, the interrupt judge on one, and either reply mode with a real microphone and speaker.
