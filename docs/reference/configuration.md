# Configuration reference

The whole app is stood up from **one JSON file** with four keys: the agent (`wica`), the body it runs in (`embodiments`), the other capabilities it is given (`capabilities`), and what is activated (`activated`). A **capability** is everything the agent needs for one thing: hearing, hand signs, a voice, a robot's emotions. Some come with the body, the others are listed next to it. Switching the model, the voice, the speech recognizer, the robot backend, the camera, the persona or the body is a file edit. This page is the file part by part; the design is [specs/configuration.md](../../specs/configuration.md) and [specs/capability.md](../../specs/capability.md).

Each library's block is **that library's own document, nested verbatim**: `wica` is a WICA config, `hearing` an asr-engine engine block, the computer's `speech` a tts-engine engine block, the robot's `reachy` a reachy-mini-bridge config. The app hands each to its owner's loader, so every field, default and validation rule is the library's, and this page summarizes the fields you will touch and links to the library's own reference for the rest. The parts the app owns (`hand_signs`, the computer's `mic`, `audio_processing` and `camera`, `activated`) are complete here.

## The shape

```json
{
  "wica": {
    "agent": { "…": "…" }
  },
  "embodiments": {
    "computer": {
      "type": "computer",
      "mic": { "…": "…" },
      "audio_processing": { "…": "…" },
      "camera": { "…": "…" },
      "capabilities": {
        "speech": { "…": "…" }
      }
    }
  },
  "capabilities": {
    "hearing": { "…": "…" },
    "hand_signs": { "…": "…" }
  },
  "activated": {
    "embodiment": "computer",
    "capabilities": ["hearing", "speech", "hand_signs"]
  }
}
```

(The templates write every field on its own line; this outline is compressed.)

- **Every body and every capability is a definition**: a name you choose, a `type`, and that type's settings. `type` may be left out when the name is the type: `hearing` above is of type `hearing`.
- **A capability the body provides is listed under the body** (the computer's `speech`, the robot's `people`). It changes with the body: a robot's voice is not the computer's.
- **A capability that is not the body's is listed under `capabilities`**: `hearing` (speech in) and `hand_signs`, or one another package installs.
- **`wica` alone is a valid file**: the computer, nothing activated, an agent you type to that answers in text.
- **Any other top-level key is refused**, so a misspelt key never loads as "off". A file in the flat shape this one replaced (`asr`, `tts`, `vision`, `reachy` at the top) is refused with a message saying where each part now goes.

## One file, one body

| Body | Template | Its definition holds | Capabilities it provides |
|---|---|---|---|
| the computer | [config.computer.example.json](../../config.computer.example.json) | `mic`, `audio_processing`, `camera` | `speech` |
| the Reachy Mini | [config.reachy.example.json](../../config.reachy.example.json) | `reachy` | `speech`, `robot_control`, `people`, `tracking` |

One command runs every body: `uv run wica-interaction --config <file>`. `--config` is required and has no default. The committed files are **templates**: copy one next to them (a git-ignored `*.local.json`, say), fill in what you have, and point the command at your copy. The persona path inside (`system_prompt_file`) resolves relative to the config file's directory, so a copy in the repo root keeps working.

**The body is the one under `embodiments`**, and `activated.embodiment` names it. One body per file for now. The command needs the extra of the body its file describes, and only that one ([install.md](install.md#extras)).

## What the templates run, and the other choices

Both templates run as much as possible **on your machine** and need **one key**, `WICA_HF_TOKEN`:

| Part | The templates' choice | Extra |
|---|---|---|
| the agent | `openai/gpt-oss-120b` on the Hugging Face Hub, served by Cerebras (`huggingface-hub`) | `wica-huggingface-hub` |
| speech in | Parakeet on the local mlx-audio runner (`mlx-audio`), behind the Silero voice-activity gate | `asr-mlx-audio`, `asr-silero` |
| the voice | Phonon, a local voice (`phonon`), on the computer's speakers or the robot's | `tts-phonon` |

**mlx-audio runs on Apple silicon only.** On another machine, pick another recognizer in `hearing.module`: a hosted one (`deepgram-v2`, with the `asr-deepgram` extra and a `DEEPGRAM_API_KEY`), or `openai-transcriptions-compatible` pointed at a speech-to-text server you run yourself.

Every part is a field away from another provider. Change the block, install the matching extra ([install.md](install.md#extras)), set its key variable if it has one. What each provider needs and offers is on its owner's pages:

- **The agent** (`wica.agent`): the providers and their fields in WICA's [configuration reference](https://github.com/funwithagents/wica-framework/blob/main/docs/reference/configuration.md#providers); a model served on your machine or your own server in its [local models guide](https://github.com/funwithagents/wica-framework/blob/main/docs/guides/local-models.md).
- **Speech in** (`hearing.module`): asr-engine's [choosing a module](https://github.com/funwithagents/asr-engine/blob/main/docs/choosing-a-module.md), one [page per module](https://github.com/funwithagents/asr-engine/blob/main/docs/modules/index.md), and its [local speech recognition guide](https://github.com/funwithagents/asr-engine/blob/main/docs/local-speech-recognition.md).
- **The voice** (`speech.module`, under the body): tts-engine's [choosing a backend and a voice](https://github.com/funwithagents/tts-engine/blob/main/docs/choosing-a-backend-and-voice.md) and one [page per module](https://github.com/funwithagents/tts-engine/blob/main/docs/modules/index.md), each with its voices, its key and its platforms.

## `wica`: the agent

```json
"wica": {
  "agent": {
    "provider": "huggingface-hub",
    "model": "openai/gpt-oss-120b",
    "hf_provider": "cerebras",
    "api_key_env": "WICA_HF_TOKEN",
    "system_prompt_file": "prompts/computer.md",
    "context_window": 128000,
    "history_budget": 0.5
  }
}
```

A WICA config, `{"agent": {...}}`, handed to `WicaConfig.from_dict`. Required. The fields you will set:

| Field | What it does |
|---|---|
| `provider` | `anthropic`, `openai`, `gemini`, `mistral`, `huggingface-hub`, or `openai-chat-completions-compatible` (any server implementing OpenAI's Chat Completions API, a local model among them; it needs `base_url` and the `wica-openai-compatible` extra); the matching `wica-*` extra must be installed ([install.md](install.md#extras)). The old names `google_genai` and `mistralai` still load, with a deprecation warning |
| `model` | the model id (the Hub `repo_id` for `huggingface-hub`, with `hf_provider` naming the backend that serves it) |
| `api_key_env` | the environment variable holding the key, read when the agent is built; never a literal key in a committed file |
| `system_prompt_file` | the persona, relative to the config file: `prompts/computer.md` or `prompts/reachy.md` ([guides/personas.md](../guides/personas.md)) |
| `model_kwargs` | forwarded to the provider's model constructor: `temperature`, Gemini's `thinking_level` |
| `context_window`, `history_budget`, `history_reactions` | bound the prompt's history; the templates keep the prompt under half the model's 128k window |

Every field, the providers and their notes (Gemini thinks by default, Mistral's free tier) are in WICA's [configuration reference](https://github.com/funwithagents/wica-framework/blob/main/docs/reference/configuration.md). Two things the app does with this block: it resolves the persona itself and appends each activated capability's section before WICA sees it ([agent.md](agent.md#the-persona-what-is-appended-at-startup)), and the `say` output Command is the body's voice, set at wiring, not a config field.

## `embodiments`: the body

One definition. Its `type` is `computer` or `reachy`.

### `mic`: the computer's microphone

```json
"mic": {
  "type": "input-device",
  "device": null
}
```

Computer only, optional: absent means the system's default input device. asr-engine's `audio_source` document, verbatim: `{"type": "input-device", "device": …}` names the microphone (a name, an index, or `null` for the default). It sits with the body, not with the recognizer, because which microphone is read changes with the body: the robot listens through its own. With `audio_processing` on, leave its `audio_format` unset: the echo canceller opens the device itself, at 16 kHz.

### `audio_processing`: the computer's mic processing

```json
"audio_processing": {
  "echo_cancellation": {
    "enabled": true,
    "stream_delay_ms": 50
  },
  "noise_suppression": {
    "enabled": false,
    "level": 2
  }
}
```

Computer only, optional: absent means both features off; the template turns echo cancellation on and spells out noise suppression, off. One WebRTC processor cleans the microphone before the speech recognizer hears it ([guides/computer.md](../guides/computer.md#echo-cancellation)); the `audio-processing` extra. It needs `hearing` activated, since it cleans what the recognizer reads. Without `speech` there is nothing to cancel, so echo cancellation is off whatever it says. The app owns this schema.

| Field | Default | What it does |
|---|---|---|
| `echo_cancellation.enabled` | `false` | subtract what the voice is playing from the mic, so the agent does not hear itself |
| `echo_cancellation.stream_delay_ms` | `0` | the output latency of your audio path, in milliseconds, passed to the canceller as a hint; the current one (AEC3) measures the delay itself and all but ignores it |
| `noise_suppression.enabled` | `false` | attenuate steady ambient noise |
| `noise_suppression.level` | `2` | WebRTC's aggressiveness, `0` (mild) to `3` (max) |

Strict on purpose: a misspelt feature or an unknown key is rejected, because the costly typo here is silent (`echo_cancelation` would load as "off" and the assistant would answer its own voice). A feature given as `null` keeps its defaults; one given as a non-object (`false`) is rejected.

### `camera`: the computer's webcam

```json
"camera": {
  "device": 0
}
```

Computer only, optional: absent means device `0`. What `hand_signs` reads when it is activated.

| Field | Default | What it does |
|---|---|---|
| `device` | `0` | what OpenCV opens: a device index, or a path or URL |

### `speech`: the voice

```json
"capabilities": {
  "speech": {
    "module": {
      "type": "phonon",
      "voice": "Miles"
    }
  }
}
```

Under the body's `capabilities`, on either body. A tts-engine engine block: `module.type` picks the voice provider and the other `module` fields are that provider's own (a key variable, a voice, a model); `player.device` is the computer's speaker (`null` for the default); `gain_db` levels a voice against others (the robot's template raises it). On the robot the bridge builds the voice from this block and plays it out of the robot's speaker. The provider's `tts-<type>` extra must be installed ([install.md](install.md#extras)). Every provider has a page with its install line, fields and voices under tts-engine's [modules](https://github.com/funwithagents/tts-engine/blob/main/docs/modules/index.md); the block itself is documented in its [configuration page](https://github.com/funwithagents/tts-engine/blob/main/docs/configuration.md). The templates' `phonon` voice is local and needs no key; it downloads its voice on the first `say`.

**Leave `speech` out and the agent has no voice**, on either body: you still talk to it, and its replies show on the page instead of being spoken ([the computer without a voice](../guides/computer.md#without-a-voice)).

### `reachy`: the robot

```json
"reachy": {
  "backend": "sim",
  "daemon": {
    "spawn": "auto",
    "headless": false,
    "camera": {
      "source": "webcam",
      "device": null,
      "hfov_deg": 70.0
    },
    "sim_displays": {
      "camera_overlay": true,
      "robot_gaze": true,
      "face_markers": true
    }
  },
  "motion": {
    "presence": true,
    "wobbling": true,
    "base_following": {
      "enabled": true
    }
  }
}
```

Robot only. A reachy-mini-bridge config; the bridge's [configuration reference](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/reference/configuration.md) documents every field with its default; the template keeps to the fields that matter here and leaves the rest at them. Three parts of the bridge's config are not written here but as the robot's capabilities, because the agent sees them: the voice (`speech`), face detection (`people`) and head tracking (`tracking`). The app writes them into the bridge's config from the capabilities listed; a `reachy` block holding `tts`, `face_detection` or `motion.tracking` is refused, naming the capability that holds it. What each block means for this app ([guides/reachy-mini.md](../guides/reachy-mini.md)):

| Block | What it does here |
|---|---|
| `backend` | `real` for the robot, `sim` for the MuJoCo simulator, `fake` for an offline stand-in (no daemon: delete the `daemon` block with it) |
| `robot` | how to reach the robot: empty for a daemon on this machine; `host` for a wireless robot running its own daemon |
| `daemon` | whether the bridge starts a daemon (`spawn`), with or without the viewer window (`headless`), what the simulated camera shows (`camera.source`: your `webcam`, or the rendered `sim` scene, the default), what the viewer draws over the scene (`sim_displays`: the camera picture, where the robot looks, where it places each face), how long to wait for it (`startup_timeout`, 45 s by default) |
| `audio` | the XVF3800 profile; absent or `null` keeps the firmware defaults. Echo cancellation is the robot's, in hardware |
| `motion` | the robot's aliveness between actions: `presence`, the `idle` move, `wobbling` with the voice, none of it agent-facing, all on by default; `base_following` turns the robot's body toward whoever the head follows |

Absent, the block means the `real` backend with the bridge's defaults. The robot's definition has no `mic`, `audio_processing` or `camera`: it listens through its own echo-cancelled microphone, whatever rate the recognizer is fed, and sees through its own camera.

### `robot_control`, `people`, `tracking`: what the robot gives the agent

```json
"capabilities": {
  "speech": { "…": "…" },
  "robot_control": {},
  "people": {
    "detector": "yunet",
    "width": 1280,
    "score_threshold": 0.6,
    "target_fps": null,
    "max_distance_m": 2.0
  },
  "tracking": {
    "enabled": false,
    "mirroring": {
      "enabled": true
    },
    "approach": {
      "enabled": true
    },
    "personal_space": {
      "enabled": true,
      "distance_m": 0.3,
      "span_m": 0.1,
      "exit_margin_m": 0.1
    }
  }
}
```

Under the robot's `capabilities` ([guides/reachy-mini.md](../guides/reachy-mini.md)):

| Capability | Settings | What the agent gets |
|---|---|---|
| `robot_control` | none: `{}` | `play_emotion` (the names listed in the persona), `get_motors_state`, `set_motors_state` |
| `people` | the bridge's face detection: `detector` (`yunet` by default, shipped, its weights downloaded on first use), `score_threshold` (the confidence a face is kept from, strictly between 0 and 1), `max_distance_m` (how far a face may be to count, in metres; `null` for no limit), and the cost knobs `width` and `target_fps`. Detection always runs while `people` is activated | who arrives and leaves, who is present, who is very close, whom the head follows ([guides/reachy-mini.md](../guides/reachy-mini.md#the-people-in-front-of-the-robot)) |
| `tracking` | the bridge's tracking posture (`mirroring`, `approach`, `personal_space`, each with its own switch), and `enabled`, whether a session starts following (`false`: the agent starts it). Needs `people` | `start_tracking`, `stop_tracking` |

## `capabilities`: the ones that are not the body's

### `hearing`: speech in

```json
"hearing": {
  "module": {
    "type": "mlx-audio",
    "model": "mlx-community/parakeet-tdt-0.6b-v3",
    "interim_interval_s": 0.5
  },
  "vad": {
    "type": "silero",
    "min_silence_duration_ms": 300
  }
}
```

An asr-engine engine block, without `audio_source`: the microphone is the body's (the computer's `mic`, the robot's own), and the app adds it. The agent gets what was heard as `speech_input`, and the dictation Commands. Not activated, nothing listens and you type. The fields that matter here:

| Field | What it does |
|---|---|
| `module.type` | the speech recognizer: `deepgram-v2` (Deepgram's Flux models, turn-based) or `deepgram-v1` (Nova models), the `asr-deepgram` extra; `mistral-realtime` (`asr-mistral`); `openai-realtime-compatible` and `openai-transcriptions-compatible` (`asr-openai-compatible`); `mlx-audio`, local on Apple silicon, the templates' choice (`asr-mlx-audio`). Other fields of `module` are the module's own: `api_key_env`, `model`, `language`, mlx-audio's `interim_interval_s` (how often the live text is refreshed while you speak). The names written with an underscore (`deepgram_v2`) still load, with a deprecation warning |
| `vad` | a voice-activity gate in front of the recognizer, on in both templates: `{"type": "silero"}`, with the `asr-silero` extra (its 2.3 MB model is downloaded on first use). Only speech reaches the recognizer, so a billed one is not sent the room's silence. `min_silence_duration_ms` is how long the gate keeps forwarding after the person stops (default `500`); with `mlx-audio` it is the pause that ends an utterance, `300` in the templates. With `deepgram-v2` (Flux), set it higher (`1500`) so the recognizer still ends the turn itself. Optional: remove the block, or set it to `null`, to send the recognizer everything. **Required** by the batch recognizers (`mlx-audio`, `openai-transcriptions-compatible`), which have no other end-of-utterance signal |
| `dictation_default_segmentation_mode` | how a dictated passage ends: `timeout` (a pause) or `trigger_word` (a word from `segmentation.trigger_words`, the default) ([guides/dictation.md](../guides/dictation.md)) |
| `segmentation.trigger_words`, `segmentation.end_of_speech_timeout_s`, `segmentation.initial_silence_timeout_s` | the words and the silences the two dictation modes use |

The recognizer does not have to match the microphone: the robot's mic and the computer's echo canceller deliver 16 kHz, and asr-engine converts for a recognizer fed another rate (`openai-realtime-compatible`, 24 kHz). `auto_start` and `auto_start_dictation` are not honored: the app starts the engine itself, in conversation mode. The complete schema, the modes and the default trigger words are in asr-engine's [configuration reference](https://github.com/funwithagents/asr-engine/blob/main/docs/configuration.md); the Kyutai local modules are not offered here ([install.md](install.md#extras)).

### `hand_signs`: hand signs

```json
"hand_signs": {
  "threshold": 0.65,
  "fps": 10,
  "max_hands": 2,
  "hold_s": 0.3,
  "release_hold_s": 0.5,
  "device": null
}
```

The hand-sign input over the body's camera ([guides/hand-signs.md](../guides/hand-signs.md)). On when it is activated; not activated, no camera is opened, no model downloaded and no hand entry registered. The app owns this schema; the templates raise `threshold` to `0.65` so a sign is read only when the classifier is sure, and spell out every other field at its default, so the knobs are in front of you.

| Field | Default | What it does |
|---|---|---|
| `threshold` | `0.55` | the classifier's confidence a label needs to count, in `[0, 1]` |
| `fps` | `10` | one rate for the camera poll (where the body paces it), the hand stage and the classifier |
| `max_hands` | `2` | how many hands are detected and classified per frame, and so how many `hand_gesture_<n>` entries the agent has; an integer `>= 1` |
| `hold_s` | `0.3` | how long a hand's sign must be seen, unbroken, before it reaches the agent; `0` delivers on the first frame |
| `release_hold_s` | `0.5` | how long a hand must show no sign, unbroken, before its sign counts as gone; `0` clears it on the first frame |
| `device` | `null` | the classifier's torch device (`mps`, `cuda`, `cpu`); `null` lets the library pick |

The camera itself is the body's: the computer's `camera`, the robot's own camera. The `vision` extra must be installed; its first run downloads the models ([install.md](install.md#first-run-downloads)).

## `activated`: what runs

```json
"activated": {
  "embodiment": "computer",
  "capabilities": [
    "hearing",
    "speech",
    "hand_signs"
  ]
}
```

`embodiment` names the body; `capabilities` names what is activated, the body's and the others alike (`speech` is the body's). **The order is the order of the persona's sections** ([agent.md](agent.md#the-persona-what-is-appended-at-startup)): the templates put `hearing` first, so its "Dictation" section follows the persona file directly.

**Everything listed must be activated**, for now: turning a capability on while the agent runs is not built yet, and a listed capability left out of `activated` is refused with that reason. To run without one, remove it from both places.

## Keys stay in the environment

Every block references its key by **environment variable name** (`api_key_env`), never by value, so the templates are safe to commit. The templates need one, `WICA_HF_TOKEN`, a Hugging Face token for the agent; their speech recognizer and voice run locally and need none. A hosted recognizer or voice adds its own variable, named in its `api_key_env` (the e2e tier's configs, for instance, use `WICA_ANTHROPIC_API_KEY` and `DEEPGRAM_API_KEY`).

A variable that is unset does not fail the load: it fails that capability's build, and the app opens with a banner naming what to set ([guides/troubleshooting.md](../guides/troubleshooting.md#the-banner)). Export the variables in the shell that runs the command; a non-interactive shell does not read your `~/.zshrc`.

## What a loader rejects

Everything a loader can raise for a bad file is one `ValueError`, so the app opens in degraded mode with the message in the banner rather than crashing:

- a file that is missing, unreadable, not JSON, or not a JSON object;
- a missing `wica`; a top-level key that is not one of the four (anything misspelt), or a file in the old flat shape, the message saying where each part now goes;
- a shape that does not hold: not exactly one body under `embodiments`, an `activated` missing or naming another body, a capability activated but not listed or listed but not activated, a name used twice, `page` listed (the app builds it), a capability the body does not provide;
- capabilities that do not go together: `tracking` without `people`, the computer's `audio_processing` without `hearing`;
- a `type` no installed body or capability type provides, the message naming the installed ones;
- a body whose extra is not installed: a `reachy` body without the `reachy` extra, the message naming it;
- a block its owner rejects, with the owner's own message: an unknown `agent` key, both `system_prompt` and `system_prompt_file`, a `daemon.spawn` on the `fake` backend, a `tracking` written as a boolean; the robot's `reachy` block holding `tts`, `face_detection` or `motion.tracking`; `hearing` holding an `audio_source`;
- in the parts the app owns, an unknown key, a wrong type, or an out-of-range value, naming the file and the field: a `hand_signs` `threshold` outside `[0, 1]`, `max_hands` below 1 or not an integer, a negative `hold_s` or `release_hold_s`, a `camera.device` that is neither an int nor a string, a `noise_suppression.level` outside `0` to `3`, a `people` with no detector.

A key that is unset, or a provider extra that is not installed, is **not** a load error: the file loads, and the failure lands on that capability's banner line at build time.
