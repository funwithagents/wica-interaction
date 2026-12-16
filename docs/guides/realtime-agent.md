# The realtime agent

The agent you talk to is usually WICA's own: a language model called from this app, with a recognizer (`hearing`) in front of it and a voice (`speech`) behind it. The **realtime agent** replaces all three with one session on a server that speaks the OpenAI Realtime protocol: the server hears you, thinks and, if you want, speaks. The app keeps the World, the commands and the page.

It has been run against Hugging Face's speech-to-speech server, locally and hosted, and against OpenAI's Realtime API. One agent serves every server of the protocol: what differs between them is in the config.

## Install

```
uv sync --extra realtime
```

The extra brings the websocket client and the HTTP client the hosted session uses (an interrupt judge needs its provider's extra, as an agent does: [../reference/install.md](../reference/install.md#extras)).

## Choose who speaks

| `reply_mode` | Who speaks | What the file activates |
|---|---|---|
| `"text"` | your voice: the `speech` capability on the computer, the robot's own voice on a robot | `speech` on the computer, or the robot's own `speech` |
| `"audio"` | the server's voice, played on the body's speaker | the body's `speaker` device, and no `speech` |
| `"auto"` (default) | your voice when the file activates a `speech`; else the server's when it activates the `speaker`; else nobody | either |

In text mode, the server replies in text and your voice reads it, on any body. In audio mode, the server's own audio plays, which needs a body with a speaker it can play audio on: the computer and the Reachy Mini have one, a Nao or a Pepper does not.

`"auto"` picks between the two from what the file activates, so one `agent` block works on every body. `"text"` and `"audio"` force a mode: the loader refuses `"audio"` without the `speaker` device, or next to a `speech`. With text replies and no `speech`, the app still runs and says so in its banner: the replies show on the page and nobody hears them.

## Start from a template

| Template | Body | Voice |
|---|---|---|
| `examples/configs/computer-realtime.json` | the computer | the server's |
| `examples/configs/reachy-realtime.json` | the Reachy Mini, in its simulator | the server's, on the robot's speaker |
| `examples/configs/reachy-realtime-hosted.json` | the same, on Hugging Face's hosted speech-to-speech server (`HF_TOKEN`) | the server's, on the robot's speaker |
| `examples/configs/naoqi-realtime.json` | a Nao or a Pepper | the robot's own |
| `examples/configs/computer-realtime-openai.json` | the computer, on OpenAI's Realtime API | the server's |

Each names the server as `ws://127.0.0.1:8765/v1/realtime`, a speech-to-speech server running on this machine. For the computer with your own voice instead, take `examples/configs/computer-realtime.json`, set `reply_mode` to `"text"`, add a `speech` definition as in `examples/configs/computer.json`, and activate it.

The realtime agent hears for itself, so a file that uses it activates no `hearing`; the loader refuses one that does, and one that activates a `speech` with audio replies ([../reference/configuration.md](../reference/configuration.md#agent-an-external-agent)).

## The settings

```json
"agent": {
  "type": "realtime",
  "config": {
    "server": {
      "url": "ws://127.0.0.1:8765/v1/realtime"
    },
    "reply_mode": "auto",
    "barge_in": false,
    "mute_while_speaking": false
  }
}
```

| Field | What it does |
|---|---|
| `server` | `{"url": …}`, a websocket URL, with an optional `token_env` naming the variable whose value is sent as a bearer token; or `{"hosted": "hf-speech-to-speech", "token_env": "HF_TOKEN"}` for a session on Hugging Face's hosted server, which limits how often sessions are asked for |
| `reply_mode` | who speaks (above): `"text"`, `"audio"` or `"auto"`, the default |
| `audio_rate` | the session's audio rate: `24000` (the protocol's, the default) or `16000` (Hugging Face's server's native rate, which its templates use) |
| `extra_session` | fields of the protocol's `session` object that one server needs and another does not, merged into what the agent sends: on OpenAI, a transcription model (`audio.input.transcription`; without it OpenAI sends no transcript of you, and with text replies the agent never answers) and a voice (`audio.output.voice`). The fields the agent writes itself are refused here, with the setting that says them |
| `barge_in` | whether your voice cuts the agent while it speaks. Off by default: where the microphone hears the agent, it would cut itself |
| `mute_while_speaking` | the microphone sends silence while the agent speaks: the fallback when its own voice comes back through the microphone |
| `interrupt_judge` | a model, named as WICA's `agent` block names one (`provider`, `model`, and as that provider takes them `api_key_env`, `base_url`, `model_kwargs`; `model_timeout`, 10 seconds by default): a second, short model call that decides whether something happening around the agent should stop a reply still being generated. A speech-to-speech server started with its model proxy offers one: `{"provider": "openai-chat-completions-compatible", "model": "default", "base_url": "http://127.0.0.1:8765/v1"}` |
| `person_entries` | the World entries that hold your own words, sent as a message from you rather than as something the agent noticed: `["typed_input"]` by default, the page's text box |

## Try it without a server

The package ships a scripted server with no model, the one its tests use. It hears your turns by their loudness and answers from a script:

```
uv run python -m wica_interaction.agents.realtime.fake_server --port 8765 --script script.json
```

```json
{
  "transcripts": ["Hello"],
  "responses": [{"text": "Hello! I am a scripted server."}]
}
```

It proves the wiring, from the microphone to the reply, not what a model would say.

## On the page

The speech panel says the agent hears through its server, shows why the session stopped if it did, and its mute button mutes the agent's microphone. The conversation, the reaction history and the latency view read the realtime agent as they read WICA's own: the latency of a reply to your speech is measured from when the server heard you stop.

## What it does not do yet

Commands cannot be added once it has started, dictation is not available, and a session that drops is not reopened. Neither reply mode has been run with a real microphone and speaker yet, only on simulated robots.
