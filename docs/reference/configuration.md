# Configuration reference

The whole app is stood up from **one JSON file** with four main keys: the agent (`wica`, or an external one under `agent`), the body it runs in (`embodiments`), the app's capabilities (`capabilities`), and what is activated (`activated`); `persona_file` names who the agent is. [a run](../architecture/a-run.md#from-the-file-to-a-session) shows what each block becomes. A **capability** is everything the agent needs for one thing: hearing, hand signs, a voice, a robot's emotions. Some come with the body, the others are defined next to it. Switching the model, the voice, the speech recognizer, the robot backend, the camera, the persona or the body is a file edit. This page is the file part by part; the design is [specs/configuration.md](../../specs/configuration.md) and [specs/capability.md](../../specs/capability.md).

Each library's block is **that library's own document, nested verbatim**: `wica` is a WICA config, a `hearing` definition's `config` an asr-engine engine block, a `speech` definition's `config` a tts-engine engine block, the Reachy Mini's `config` a reachy-mini-bridge config, whole, a NAOqi robot's `bridge` block a naoqi-bridge config. The app hands each to its owner's loader, so every field, default and validation rule is the library's, and this page summarizes the fields you will touch and links to the library's own reference for the rest. The parts the app owns (`hand_signs`, the computer's `speaker`, `camera` and `audio_processing`, a NAOqi robot's `voice` and `microphone`, `activated`) are complete here.

## The shape

```json
{
  "persona_file": "prompts/computer.md",
  "wica": {
    "agent": { "…": "…" }
  },
  "embodiments": {
    "computer": {
      "type": "computer",
      "config": {
        "microphone": { "…": "…" },
        "speaker": { "…": "…" },
        "camera": { "…": "…" },
        "audio_processing": { "…": "…" }
      }
    }
  },
  "capabilities": {
    "speech": { "type": "speech", "config": { "…": "…" } },
    "hearing": { "type": "hearing", "config": { "…": "…" } },
    "hand_signs": { "type": "hand_signs", "config": { "…": "…" } }
  },
  "activated": {
    "embodiment": {
      "name": "computer",
      "devices": ["microphone", "speaker", "camera"],
      "capabilities": []
    },
    "capabilities": ["speech", "hearing", "hand_signs"]
  }
}
```

(The templates write every field on its own line; this outline is compressed.)

- **Every body and every capability is a definition**: a name you choose, holding a `type` and a `config`, the type's own settings. `type` is required; `config` may be left out when the type needs none. Nothing else goes next to them.
- **A body comes with its devices.** The computer has a microphone, a speaker and a camera; the Reachy Mini its own microphone, camera and speaker; a Nao or a Pepper its own microphone and camera. You say which are on, under `activated.embodiment.devices`. A capability is built over the device it needs (`hearing` the microphone, `hand_signs` the camera, `speech` the speaker), and a file that activates one whose device is not on is refused.
- **A body may come with capabilities too.** Its type has a fixed list of them, its catalogue (the robot's `speech`, `people`…; the computer has none): you never define them, you say which are on, under `activated.embodiment`. They take no settings of their own: what they need is in the body's `config`.
- **The other capabilities are defined under `capabilities`**: `speech` (a voice), `hearing` (speech in) and `hand_signs`, or one another package installs. You may keep several definitions of one type (a local and a hosted recognizer) and activate one of them, or one per body.
- **`wica` alone is a valid file**: the computer with nothing activated (no device, no capability), no persona, an agent you type to that answers in text.
- **Any other top-level key is refused**, and so is a key written twice in one object, so a misspelt or duplicated key never loads as "off". A file in the flat shape this one replaced (`asr`, `tts`, `vision`, `reachy` at the top) is refused with a message saying where each part now goes.

## One file, one body

| Body | Template | Its `config` holds | Its devices | Its catalogue |
|---|---|---|---|---|
| the computer | [examples/configs/computer.json](../../examples/configs/computer.json) | `microphone`, `speaker`, `camera`, `audio_processing` | `microphone`, `speaker`, `camera` | none |
| the Reachy Mini | [examples/configs/reachy.json](../../examples/configs/reachy.json) | the bridge's config | `microphone`, `camera`, `speaker` (its own; the `speaker` only plays the realtime agent's audio replies) | `speech`, `robot_control`, `people`, `tracking` |
| a Nao or a Pepper | [examples/configs/naoqi.json](../../examples/configs/naoqi.json) | `bridge` (the bridge's config), `voice`, `microphone` | `microphone`, `camera` (its own) | `speech`, `robot_control`, `people`, `tracking`, `touch` |

One command runs every body: `uv run wica-interaction --config <file>`. `--config` is required and has no default. The committed files are **templates**: copy one next to them (a git-ignored `*.local.json`, say), fill in what you have, and point the command at your copy. The persona path inside (`persona_file`) resolves relative to the config file's directory, so a copy in the repo root keeps working.

**The body is the one under `embodiments`**, and `activated.embodiment` names it. A file may define several bodies, and the agent's body can then be switched while it runs ([below](#several-bodies-switching-the-agents-body)). The command needs the extra of each body its file describes; a body other than the starting one whose extra is missing is only unavailable ([install.md](install.md#extras)).

## What the templates run, and the other choices

The computer and the Reachy Mini templates run as much as possible **on your machine** and need **one key**, `WICA_HF_TOKEN`:

| Part | The templates' choice | Extra |
|---|---|---|
| the agent | `openai/gpt-oss-120b` on the Hugging Face Hub, served by Cerebras (`huggingface-hub`) | `wica-huggingface-hub` |
| speech in | Parakeet on the local mlx-audio runner (`mlx-audio`), behind the Silero voice-activity gate | `asr-mlx-audio`, `asr-silero` |
| the voice | Phonon, a local voice (`phonon`), on the computer's speakers or the robot's | `tts-phonon` |

**mlx-audio runs on Apple silicon only.** On another machine, pick another recognizer in the `hearing` definition's `module`: a hosted one (`deepgram-v2`, with the `asr-deepgram` extra and a `DEEPGRAM_API_KEY`), or `openai-transcriptions-compatible` pointed at a speech-to-text server you run yourself.

Every part is a field away from another provider. Change the block, install the matching extra ([install.md](install.md#extras)), set its key variable if it has one. What each provider needs and offers is on its owner's pages:

- **The agent** (`wica.agent`): the providers and their fields in WICA's [configuration reference](https://github.com/funwithagents/wica-framework/blob/main/docs/reference/configuration.md#providers); a model served on your machine or your own server in its [local models guide](https://github.com/funwithagents/wica-framework/blob/main/docs/guides/local-models.md).
- **Speech in** (the `hearing` definition's `module`): asr-engine's [choosing a module](https://github.com/funwithagents/asr-engine/blob/main/docs/choosing-a-module.md), one [page per module](https://github.com/funwithagents/asr-engine/blob/main/docs/modules/index.md), and its [local speech recognition guide](https://github.com/funwithagents/asr-engine/blob/main/docs/local-speech-recognition.md).
- **The voice** (the `speech` definition's `module`, or the `tts.module` of the robot's config): tts-engine's [choosing a backend and a voice](https://github.com/funwithagents/tts-engine/blob/main/docs/choosing-a-backend-and-voice.md) and one [page per module](https://github.com/funwithagents/tts-engine/blob/main/docs/modules/index.md), each with its voices, its key and its platforms.

## `persona_file`: who the agent is

```json
"persona_file": "prompts/character.md"
```

The persona file, relative to the config file: the templates name `prompts/character.md`, who the agent is whatever its body, and each body's definition names its own part with a `persona_file` of its own: `prompts/computer.md`, `prompts/reachy.md` or `prompts/naoqi.md` ([guides/personas.md](../guides/personas.md)). The agent's persona is the character, then the part of the body it has; a file with only the top-level `persona_file` gives that file whole. The app reads it when it builds the agent and hands it to WICA (`set_persona_prompt`); an unreadable file is an `Agent: …` banner line. Optional: without it the agent has no persona, only the capabilities' sections and WICA's own instructions. It sits at the top level, not in `wica`: the persona is the app's, and WICA refuses `system_prompt` and `system_prompt_file` in its block.

## `wica`: the agent

```json
"wica": {
  "agent": {
    "provider": "huggingface-hub",
    "model": "openai/gpt-oss-120b",
    "hf_provider": "cerebras",
    "api_key_env": "WICA_HF_TOKEN",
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
| `model_kwargs` | forwarded to the provider's model constructor: `temperature`, Gemini's `thinking_level` |
| `context_window`, `history_budget`, `history_reactions` | bound the prompt's history; the templates keep the prompt under half the model's 128k window |

Every field, the providers and their notes (Gemini thinks by default, Mistral's free tier) are in WICA's [configuration reference](https://github.com/funwithagents/wica-framework/blob/main/docs/reference/configuration.md). The persona is not in this block (above, `persona_file`), and neither are the capabilities' sections, which the app adds as WICA prompt sections ([agent.md](agent.md#the-persona-what-is-appended-at-startup)); the `say` output Command is the voice (`speech`), set at wiring, not a config field.

## `agent`: an external agent

```json
"agent": {
  "type": "realtime",
  "config": {}
}
```

In place of `wica.agent`, a config may name an agent that is not WICA's own by its `type`, with its own `config`; `wica` may then be left out. Never both: the loader refuses a file with `wica.agent` and `agent`. An external agent may need some of the body's devices, which must then be activated, and may do the job of a capability itself (hearing, for one that listens), which then cannot be activated with it. The one that ships is `realtime`, a session on a server speaking the OpenAI Realtime protocol ([../guides/realtime-agent.md](../guides/realtime-agent.md)).

## `embodiments`: the body

One definition, or several ([below](#several-bodies-switching-the-agents-body)). Its `type` is `computer`, `reachy` or `naoqi`, its `config` is that body's own config, usually written over a preset ([`extends`](#extends-presets-and-shared-files)); the examples below write it out whole: the computer's four blocks below, the Reachy Mini's bridge config, or a NAOqi robot's three blocks; its optional `persona_file` is the body's part of the persona, relative to the config file.

**A block describes a device; `activated` says whether it is on.** Each of the computer's three blocks is optional: absent, the device is described by its defaults. A device is on when `activated.embodiment.devices` lists it ([below](#activated-what-runs)): leave `camera` out for a computer with no camera, `speaker` for a silent one. A capability that needs a device that is not on cannot be activated.

### `microphone`: the computer's microphone

```json
"microphone": {
  "type": "input-device",
  "device": null
}
```

Computer only, optional: absent means the system's default input device. It sits with the body, not with the recognizer, because which microphone is read changes with the body: the robot listens through its own. 
| Field | Default | What it does |
|---|---|---|
| `type` | `"input-device"` | `"input-device"`, a microphone, or `"file"`, a sound file played as one |
| `device` | `null` | the input device: a name, an index, or `null` for the system default |
| `audio_format` | each field `null` | what the device is opened at: `sample_rate`, `channels`, `encoding` (`"linear16"` or `"mulaw"`). A field left `null` is what the recognizer prefers. With `audio_processing` on, leave it unset: the echo canceller opens the device itself, at 16 kHz |
| `audio_file` | | for `"file"`, required: the sound file, read at its own rate; a relative path is from the folder the command runs in |
| `trailing_silence_s` | `0` | for `"file"`: seconds of silence after it, so that the recognizer hears the last sentence end |

### `speaker`: the computer's speaker

```json
"speaker": {
  "device": null
}
```

Computer only, optional: absent means the system's default output device. Where the voice plays. It sits with the body, not with the voice, for the same reason as the microphone.

| Field | Default | What it does |
|---|---|---|
| `device` | `null` | the output device: a name, an index, or `null` for the system default |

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

Computer only, optional: absent means both features off; the template turns echo cancellation on and spells out noise suppression, off. One WebRTC processor cleans the microphone before the speech recognizer hears it ([../guides/embodiments/computer.md](../guides/embodiments/computer.md#echo-cancellation)); the `audio-processing` extra. Echo cancellation needs both the microphone and the speaker activated; without either it does nothing. The app owns this schema.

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

### `reachy`: the robot

```json
"config": {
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
  "tts": {
    "module": {
      "type": "phonon",
      "voice": "Micah"
    }
  },
  "face_detection": {
    "detector": "yunet",
    "enabled": true,
    "width": 1280,
    "score_threshold": 0.6,
    "target_fps": null,
    "max_distance_m": 2.0
  },
  "motion": {
    "presence": true,
    "wobbling": true,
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
    },
    "base_following": {
      "enabled": true
    }
  }
}
```

The robot's `config` is a reachy-mini-bridge config, **whole and untouched**: the app hands it to the bridge as written, so the bridge's [configuration reference](https://github.com/funwithagents/reachy-mini-bridge/blob/main/docs/reference/configuration.md) documents every field with its default, and a bridge config you already have works here. The template keeps to the fields that matter here and leaves the rest at their defaults. What each block means for this app ([../guides/embodiments/reachy-mini.md](../guides/embodiments/reachy-mini.md)):

| Block | What it does here |
|---|---|
| `backend` | `real` for the robot, `sim` for the MuJoCo simulator, `fake` for an offline stand-in (no daemon: set `"daemon": {"spawn": "never"}` with it) |
| `robot` | how to reach the robot: empty for a daemon on this machine; `host` for a wireless robot running its own daemon |
| `daemon` | whether the bridge starts a daemon (`spawn`), with or without the viewer window (`headless`), what the simulated camera shows (`camera.source`: your `webcam`, or the rendered `sim` scene, the default), what the viewer draws over the scene (`sim_displays`: the camera picture, where the robot looks, where it places each face), how long to wait for it (`startup_timeout`, 120 s by default) |
| `tts` | the robot's own voice, for its `speech`: a tts-engine engine block the bridge builds its synthesizer from, plus `gain_db` ([below](#speech-the-voice)) |
| `audio` | the XVF3800 profile; absent or `null` keeps the firmware defaults. Echo cancellation is the robot's, in hardware |
| `face_detection` | the face detector, for `people`: `detector` (`yunet`, shipped, its weights downloaded on first use), `enabled` (detection runs from the session's start), `score_threshold` (the confidence a face is kept from, strictly between 0 and 1), `max_distance_m` (how far a face may be to count, in metres; `null` for no limit), and the cost knobs `width` and `target_fps` |
| `motion` | the robot's aliveness between actions: `presence`, the `idle` move, `wobbling` with the voice, none of it agent-facing, all on by default; `base_following` turns the robot's body toward whoever the head follows; `tracking`, how the head follows someone (`mirroring`, `approach`, `personal_space`, each with its own switch) and `enabled`, whether a session starts following (`false`: the agent starts it) |

Absent, the `config` means the `real` backend with the bridge's defaults. It has no `microphone`, `speaker`, `audio_processing` or `camera`: the robot listens through its own echo-cancelled microphone, whatever rate the recognizer is fed, and sees through its own camera.

### `robot_control`, `people`, `tracking`: what the robot gives the agent

```json
"activated": {
  "embodiment": {
    "name": "reachy",
    "devices": [
      "microphone",
      "camera"
    ],
    "capabilities": [
      "speech",
      "robot_control",
      "people",
      "tracking"
    ]
  }
}
```

The robot's devices are its own microphone, camera and speaker, on when `activated.embodiment.devices` lists them. The `speaker` is for audio that is already made, the realtime agent's replies ([../guides/realtime-agent.md](../guides/realtime-agent.md#choose-who-speaks)); the robot's voice is its `speech` capability and needs no device activated. Its catalogue is below. Each capability is on when `activated.embodiment.capabilities` names it, takes no settings, and uses what the bridge's config sets ([../guides/embodiments/reachy-mini.md](../guides/embodiments/reachy-mini.md)):

| Capability | Needs in the bridge's config | What the agent gets |
|---|---|---|
| `speech` | `tts` | the robot's own voice, out of its speaker, and how to speak |
| `robot_control` | nothing | `play_emotion` (the names listed in its section of the persona), `get_motors_state`, `set_motors_state`, and how to move |
| `people` | `face_detection` with a `detector` and `enabled: true` | who arrives and leaves, who is present, who is very close, whom the head follows ([../guides/embodiments/reachy-mini.md](../guides/embodiments/reachy-mini.md#the-people-in-front-of-the-robot)) |
| `tracking` | `people` activated; the posture in `motion.tracking` | `start_tracking`, `stop_tracking`, and when to follow someone |

An activated capability its config cannot serve is refused, naming the field to set. The reverse is allowed: face detection running with `people` off still boxes the faces on the page, and the agent is told nothing of them.

### `naoqi`: the Nao and the Pepper

```json
"embodiments": {
  "naoqi": {
    "type": "naoqi",
    "config": {
      "bridge": {
        "backend": "real",
        "robot": {
          "ip": "192.168.1.42"
        },
        "streams": {
          "audio": {
            "enabled": true,
            "channel": "front"
          },
          "cameras": {
            "top": {
              "enabled": true,
              "resolution": "qvga",
              "fps": 10
            }
          }
        },
        "perception": {
          "people": {
            "enabled": true
          }
        },
        "state": {
          "awareness": {
            "enabled": false,
            "engagement_mode": "SemiEngaged",
            "tracking_mode": "Head"
          },
          "restore_at_stop": false
        }
      },
      "voice": {
        "language": "English"
      },
      "microphone": {
        "while_speaking": false,
        "resume_after_s": 0.5
      }
    }
  }
}
```

Three blocks. `bridge` is a [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) config, **whole and untouched**, every field, default and rule the bridge's own: [its configuration reference](https://github.com/funwithagents/naoqi-bridge/blob/main/docs/reference/configuration.md). What matters here:

| Field | What it does here |
|---|---|
| `bridge.backend` | `"real"` (a Nao or a Pepper at `robot.ip`; which one is read from the robot), `"sim"` (naoqi-sim, with the `naoqi-sim` extra: [../guides/embodiments/naoqi-robot.md](../guides/embodiments/naoqi-robot.md#the-simulator)) or `"fake"` (the default: an offline stand-in, no robot) |
| `bridge.sim.config.audio_input.source`, `bridge.sim.config.video_input.top.source` | on the simulator, what feeds the robot's microphone (`"mic"`, the computer's; `"fake"`, what code plays) and its top camera (`"webcam"`, `"render"`). Both are `"none"` by default, so with `"sim"` and a simulator the bridge starts, activating the `microphone` or the `camera` device needs its input set; the file is refused otherwise, naming the field. A borrowed simulator (`sim.spawn: "never"`) is not checked |
| `bridge.streams.audio` | the robot's microphone: `enabled` must be `true` for the `microphone` device to be activated; `channel` picks `front`, `rear`, `left` or `right` |
| `bridge.streams.cameras.top` | the robot's top camera: `enabled` must be `true` for the `camera` device to be activated; `resolution` and `fps` are yours (`qvga` unless the robot is wired) |
| `bridge.perception.people.enabled` | whether the robot sees people: must be `true` for `people` to be activated ([../guides/embodiments/naoqi-robot.md](../guides/embodiments/naoqi-robot.md#the-people-in-front-of-the-robot)) |
| `bridge.state.awareness` | how the head follows when the agent starts tracking: `engagement_mode` for "whoever draws your attention", `tracking_mode` for both. `enabled: true` starts it with the session, `false` stops it then, leaving it to the agent. Left out, the session leaves awareness as it finds it and tracking uses `Unengaged` and `Head` |
| `bridge.state.restore_at_stop` | `false` in the templates: when the robot stops being the agent's body, or the session ends, it stays as it was left (awake, its posture); the app itself never wakes or rests the robot. Autonomous Life, which the bridge turns off while it runs, then stays off too. `true`, the bridge's default, puts back the state it found, which can take longer than the app allows a stop, leaving the robot's microphone taken for the next start |

The other two are the body's own:

| Field | Default | What it does |
|---|---|---|
| `voice.language` | `null` | the robot's text-to-speech language, one it has installed (`"English"`, `"French"`); `null` keeps the one it is set to |
| `microphone.while_speaking` | `false` | `false`: a recognizer is fed silence while the robot speaks, since its microphones hear its loudspeakers; `true` keeps listening |
| `microphone.resume_after_s` | `0.5` | how long after the robot's last word a recognizer hears again |

Absent, the `config` means the offline `fake` backend with nothing streaming, so nothing of the body can be activated. There is no `speaker`: the voice is the robot's own, its `speech` capability.

### What a Nao or a Pepper gives the agent

```json
"activated": {
  "embodiment": {
    "name": "naoqi",
    "devices": [
      "microphone",
      "camera"
    ],
    "capabilities": [
      "speech",
      "robot_control",
      "people",
      "tracking",
      "touch"
    ]
  }
}
```

The robot's devices are its own microphone and its top camera, on when `activated.embodiment.devices` lists them. Its catalogue is below. Each capability is on when `activated.embodiment.capabilities` names it, takes no settings, and uses what the body's config sets ([../guides/embodiments/naoqi-robot.md](../guides/embodiments/naoqi-robot.md)):

| Capability | Needs in the body's config | What the agent gets |
|---|---|---|
| `speech` | nothing (`voice.language` sets its language) | the robot's own voice, and how to speak; with the robot's microphone on, that it hears nothing while it speaks |
| `robot_control` | nothing | `wake_up`, `rest`, `stand_up`, `sit_down` (a Nao only), `set_eyes_color`, and `play_reaction`, `dance`, `body_action`, `run_app` for what the robot has installed (what plays alone is `bridge.exclusive`); which body it has and how to move |
| `people` | `bridge.perception.people.enabled: true` | who arrives and leaves, who is present, whom the head follows |
| `tracking` | `people` activated; how the head follows in `bridge.state.awareness` | `start_tracking`, `stop_tracking`, and when to follow someone |
| `touch` | nothing | a hand on the robot's head, and what to make of it |

An activated device or capability the bridge's config does not run is refused, naming the field to set: the app never rewrites the bridge's config from what is activated.

## `capabilities`: the ones that are not the body's

### `speech`: the voice

```json
"speech": {
  "type": "speech",
  "config": {
    "module": {
      "type": "phonon",
      "voice": "Miles"
    }
  }
}
```

A voice, played through the body's speaker. Its `config` is a tts-engine engine block, without `player`: the speaker is the body's (the computer's `speaker`). `module.type` picks the voice provider and the other `module` fields are that provider's own (a key variable, a voice, a model); `gain_db` levels a voice against others. The provider's `tts-<type>` extra must be installed ([install.md](install.md#extras)). Every provider has a page with its install line, fields and voices under tts-engine's [modules](https://github.com/funwithagents/tts-engine/blob/main/docs/modules/index.md); the block itself is documented in its [configuration page](https://github.com/funwithagents/tts-engine/blob/main/docs/configuration.md). Several `speech` definitions may sit in the file (a local and a hosted voice), one activated at a time.

**The robot speaks with a voice of its own**, the `speech` of its catalogue, built by its bridge from the `tts` of its config and played out of the robot's speaker. A `speech` defined here cannot run in the robot yet: it has no speaker a voice can be handed to. If a file activates both, the robot's own is the one that runs.

**Activate no `speech` and the agent has no voice**, on either body: you still talk to it, and its replies show on the page instead of being spoken ([the computer without a voice](../guides/embodiments/computer.md#without-a-voice)). The same happens, with a banner line saying why, when the voice cannot be built (its key unset, its extra not installed).

### `hearing`: speech in

```json
"hearing": {
  "type": "hearing",
  "config": {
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
}
```

Its `config` is an asr-engine engine block, without `audio_source`: the microphone is the body's (the computer's `microphone`, the robot's own). The agent gets what was heard as `speech_input`, and the dictation Commands. Not activated, nothing listens and you type. Several `hearing` definitions may sit in the file under different names (`hearing_local`, `hearing_cloud`), one activated at a time: switching recognizer is then an edit of `activated` alone. The fields that matter here:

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
  "type": "hand_signs",
  "config": {
    "threshold": 0.65,
    "fps": 10,
    "max_hands": 2,
    "hold_s": 0.3,
    "release_hold_s": 0.5
  }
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

The camera itself is the body's: the computer's `camera`, the robot's own camera. The `vision` extra must be installed; its first run downloads the models ([install.md](install.md#first-run-downloads)).

### `self_setup`: the agent turns its abilities on and off

```json
"self_setup": {
  "type": "self_setup",
  "config": {
    "locked": []
  }
}
```

Activated, it gives the agent two Commands, `activate_capability` and `deactivate_capability`, and a section of its prompt listing what is on, what is ready to turn on and what is suspended with the body in use, by name and description ([agent.md](agent.md#the-commands)). With several bodies it adds `switch_embodiment` and lists the bodies ([guides/switching-bodies.md](../guides/switching-bodies.md)). The agent then turns a capability on when the person asks for what it gives ("turn your voice on"), and off when asked. It cannot be turned off itself. Without it, nothing changes while the app runs unless the person ticks a box on the page ([guides/turning-capabilities-on-and-off.md](../guides/turning-capabilities-on-and-off.md)).

| Field | Default | What it does |
|---|---|---|
| `locked` | `[]` | names the agent may not turn on or off, as the page shows them (`hearing`, `reachy.speech`), and bodies it may not switch to or from; the page is not bound by it. A name that is not a capability or a body of the run is a banner line |

## `activated`: what runs

```json
"activated": {
  "embodiment": {
    "name": "computer",
    "devices": [
      "microphone",
      "speaker",
      "camera"
    ],
    "capabilities": []
  },
  "capabilities": [
    "speech",
    "hearing",
    "hand_signs"
  ]
}
```

`embodiment` names the body and, under it, what of the body is on: its `devices` and the `capabilities` of its catalogue. The top-level `capabilities` names the definitions that are on. **A list left out is empty**: nothing of that kind is on. **The order is the order of the persona's sections** ([agent.md](agent.md#the-persona-what-is-appended-at-startup)): the body's first, in their order, then the definitions, in theirs.

**`activated` is what is on at start.** Everything else the file lists is **ready**: checked when the file loads and built when the app starts, but off. The person turns it on from the page, or the agent with `self_setup`, and it is in the agent's next step ([guides/turning-capabilities-on-and-off.md](../guides/turning-capabilities-on-and-off.md)). So the body builds its whole catalogue, and every definition is built, whether or not it is listed here; a second recognizer kept in the file is ready to replace the first.

A definition that is not activated and cannot run in this file is **unavailable**, with why, instead of refusing the file: one that needs a device the body has not activated (`hand_signs` with the camera off), one written for another body type, one whose job an external agent does. The same definition activated refuses the file. A capability of the body's catalogue its config cannot serve (the robot's `people` with no face detection) is unavailable the same way.

At most one capability of a kind is on at a time: activated at start, and turned on later alike. A definition of the type of a capability the body activates itself (a defined `speech` next to the robot's own) is ready, not on: the body's own is the one that runs, and the definition can be turned on once the body's is off.

### Several bodies: switching the agent's body

```json
"activated": {
  "embodiment": "computer",
  "embodiments": {
    "computer": {
      "devices": [
        "microphone",
        "speaker"
      ],
      "capabilities": []
    },
    "reachy": {
      "devices": [
        "microphone",
        "camera"
      ],
      "capabilities": [
        "speech",
        "robot_control",
        "people",
        "tracking"
      ]
    }
  },
  "capabilities": [
    "self_setup",
    "speech",
    "hearing",
    "hand_signs"
  ]
}
```

With several bodies under `embodiments`, `embodiment` is the name of the body the agent starts with, and `embodiments` holds each body's `devices` and the `capabilities` of its catalogue that are on the first time it is the agent's body. The object form above stays valid for the starting body; a body given both ways is refused. The top-level `capabilities` is one list for every body: a definition that cannot run with the body in use (it needs a device the body has not activated, or the body's own capability of its kind is on) is **suspended** there, and comes back on with a body where it can run. One that can run with no defined body refuses the file. [examples/configs/computer-and-reachy.json](../../examples/configs/computer-and-reachy.json) is the template; [guides/switching-bodies.md](../guides/switching-bodies.md) says what a switch does.

A definition may say which bodies it is for, with `embodiments` next to its `type` and `config`. With any other body it is suspended (`is for computer`), or unavailable when it is not activated. So each body can hear with its own recognizer, or speak with its own voice:

```json
"capabilities": {
  "hearing": {
    "type": "hearing",
    "embodiments": [
      "computer"
    ],
    "config": { "…": "a local recognizer" }
  },
  "robot_hearing": {
    "type": "hearing",
    "embodiments": [
      "reachy"
    ],
    "config": { "…": "a hosted one" }
  }
}
```

Both go in `activated.capabilities`: the computer hears with `hearing`, the robot with `robot_hearing`, and each is suspended while the other body is the agent's. Without `embodiments`, or with `null`, a definition is for every body, as far as the devices it needs allow. Two definitions of one type are activated together only when no body is in both lists: for a default and an override, name the bodies of each. A definition of a type the external agent does the job of is refused whatever bodies it is for.

A robot or a simulator can take most of a minute to come up. To pay that once, at start, as a robot is switched on once, mark its body `keep_ready`, next to its `type` and `config`:

```json
"reachy": {
  "type": "reachy",
  "keep_ready": true,
  "config": { "…": "the bridge's config" }
}
```

The app then connects it in the background as soon as it runs (a simulator started), while the agent talks with its starting body. Switched away from, it is stopped but stays connected, so a switch to it only starts it. A body kept ready that cannot connect is shown with why, and a switch to it tries again. Without `keep_ready` (the default), a body is connected when you switch to it, or when you get it ready from the page, and let go when you switch away from it ([guides/switching-bodies.md](../guides/switching-bodies.md#from-the-page)).

### An activation file

```
uv run wica-interaction --config my.local.json --activated on.local.json
```

`--activated` names a file holding what the `activated` block holds, one object with `embodiment` and `capabilities`. It **replaces the block whole**: the main file's own `activated`, when there is one, is ignored, and may be left out. The rules are the same, and a message names both files. It is read once, at start; a change made while the app runs is not written to it.

## `extends`: presets and shared files

A definition's `config` can start from another document and say only what differs from it. Every template's body block does:

```json
"reachy": {
  "type": "reachy",
  "config": {
    "extends": "reachy:sim-desktop",
    "tts": {
      "module": {
        "type": "phonon",
        "voice": "Micah"
      }
    }
  }
}
```

`extends` goes inside the `config` of a body, a capability or the `agent`. Its value is:

- **a preset**, `"<type>:<name>"`, a file the type ships, every field written out so you can read the whole setup: `src/wica_interaction/embodiments/<body>/presets/<name>.json`. The type must be the definition's own;
- **a file of yours**, a path ending in `.json`, relative to the file that holds the `extends`. It may extend a preset or another file.

The block is merged over what it extends: objects key by key, anything else (a list, a value, `null`) replaced, the block's own values winning. `null` is a value, not a deletion. A chain that loops is refused, and so is a preset that extends a file.

| Preset | What it sets up |
|---|---|
| `computer:laptop` | the computer's four blocks, the echo canceller on ([guide](../guides/embodiments/computer.md#echo-cancellation)) |
| `naoqi:robot` | a Nao or a Pepper on the network: the streams and people perception on; `robot.ip` is yours to write |
| `naoqi:sim-desktop` | naoqi-sim with a window, your microphone and webcam as the robot's, its voice on your speakers ([guide](../guides/embodiments/naoqi-robot.md#the-simulator)) |
| `naoqi:sim-headless` | naoqi-sim with no window, the microphone fed by code, the rendered camera |
| `reachy:robot` | a Reachy Mini Lite over USB, face detection on ([guide](../guides/embodiments/reachy-mini.md#a-reachy-mini-lite-over-usb)) |
| `reachy:sim-desktop` | the simulator with its window, your webcam as the robot's camera, the viewer's overlays, face detection on |
| `reachy:sim-headless` | the simulator with no window and the rendered camera, for Linux; on macOS a headless simulator has no camera |

A preset makes no choice for your app: no voice, no persona, no motion, nothing about what plays alone. A setup of one machine, a webcam index or a robot's address, goes in a file of yours that every config on it extends:

```json
{
  "extends": "naoqi:sim-desktop",
  "bridge": {
    "sim": {
      "config": {
        "video_input": {
          "top": {
            "device": 1
          }
        }
      }
    }
  }
}
```

A problem in a block that extends names the chain it was resolved from: `… (the config extends presets/my-mac.json, which extends naoqi:sim-desktop)`. `wica-interaction check --resolved` prints the file as the app reads it, every `extends` merged.

## `logs` and `logging`: where the lines go

Each log line names the body, capability or agent it belongs to, in brackets, and each definition can say where its lines go:

```json
"naoqi": {
  "type": "naoqi",
  "logs": {
    "to": [
      "file"
    ],
    "level": "DEBUG"
  },
  "config": {
    "extends": "naoqi:sim-desktop"
  }
}
```

| `logs` key | Values | What it does |
|---|---|---|
| `to` | `["main"]`, `["file"]`, `["main", "file"]` | the terminal, a file of its own, or both; left out, what `logging.to` says |
| `level` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | the level of its lines, wherever they go; left out, its type's defaults (INFO, unless the type gives a library another) |

A `logs` key goes next to `type` and `config` in a body, a capability or the `agent`. A body's covers the capabilities it brings (`reachy.people`), and the agent's those it brings (`agent.hearing`): their lines carry their full name and go where their owner's go. The top-level `logging` block holds the rest, every key optional:

| `logging` key | Default | What it does |
|---|---|---|
| `directory` | `"logs"` | where the run folders go, relative to the config file |
| `to` | `["main"]` | where a component without a `to` of its own goes, the app's own lines included |
| `keep_runs` | `10` | how many run folders are kept; older ones are deleted at start |
| `native` | `false` | brings in what native libraries write straight to stderr, as the component `native` |
| `main_file` | `false` | keeps what the terminal shows in `main.log`, even with no component going to a file |

With `main_file`, or any component going to `file`, each run has a folder, `logs/2026-12-20_13-14-17/`, holding `main.log` (what the terminal showed, so every component going to `main`) and `<component>.log` for each component that goes to a file.

A `<logger>=<level>` item of `--log-level` wins over a definition's `level`; a bare level (`--log-level WARNING`) does not, it only moves the defaults. Which component a line belongs to, and how far that reaches, is in [specs/logging.md](../../specs/logging.md).

## Checking a file

```
uv run wica-interaction check --config my.local.json [--activated on.local.json] [--prepare] [--resolved]
```

Reads the file as the app does, starts nothing, and prints the body with its devices, one line per capability (activated, ready, suspended or unavailable and why, its kind, what it gives, the device it needs, what it requires), a block like it for each other body the file defines, then **every** problem, each with the part of the file it comes from. The app stops at the first; the check lists them all. It exits with `1` when there is a problem. A part that cannot run is a problem even when the file does not turn it on, and only that part is blocked: the rest of the file is read. A block that extends shows its chain under it (`Extends: presets/my-mac.json, then naoqi:sim-desktop`). `--resolved` prints the file with every `extends` merged, as JSON, instead of the report.

A **Machine** block follows, checked first on the file itself, so it is there even when the file has a problem: each part (each body, capability and the agent) with what this machine has and lacks to run it, one line each, `ready`, `missing` or `unknown`, and `(optional)` for what the part runs without. The extras, the key variables, Docker and a simulator's images, the models. The Reachy Mini's voice is a part of its own, `<body>.speech`. A required one that is not ready is one more problem, and the exit code is `1`. `--prepare` first prepares what can be: it downloads the hand-sign models, builds a simulator's images, showing the progress, and then prints the report.

**The same check runs when the app starts**, before anything slow: a part whose config is wrong, or that this machine cannot run, is not started (the body not entered, the capability not built, no agent), its reason in the terminal at once and on the banner, and the rest comes up ([specs/setup.md](../../specs/setup.md)).

## What the terminal shows: `--log-level`

```
uv run wica-interaction --config my.local.json --log-level naoqi_sim=DEBUG,WARNING
```

`--log-level` sets what the terminal shows; the `WICA_INTERACTION_LOG` variable, holding the same value, is read when the option is not given. Without either, the app's own steps, WICA's and those of the libraries the file's bodies and capabilities drive (each type names them: the robots and simulators, the recognizer, the voice, the hand models) are at `INFO`, and everything else at `WARNING` (a type can also hold a chatty library of its own back). The value is a comma-separated list of items, applied in order, a later one winning:

- **a level**, `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` (case ignored, `WARN` for `WARNING`), sets everything shown at `INFO` by default;
- **`<logger>=<level>`** sets one logger and its children, by the name each line shows (`naoqi_sim`, `asr_engine.engine`), over a definition's own `logs.level` too ([`logs` and `logging`](#logs-and-logging-where-the-lines-go)).

A value that does not parse stops the command at once, naming the item and whether it came from the option or the variable. `wica-interaction check` logs nothing and takes no `--log-level`. What the lines say, and when to raise or lower them: [guides/troubleshooting.md](../guides/troubleshooting.md#what-the-terminal-says).

## Keys stay in the environment

Every block references its key by **environment variable name** (`api_key_env`), never by value, so the templates are safe to commit. The templates need one, `WICA_HF_TOKEN`, a Hugging Face token for the agent; their speech recognizer and voice run locally and need none. A hosted recognizer or voice adds its own variable, named in its `api_key_env` (the e2e tier's configs, for instance, use `WICA_ANTHROPIC_API_KEY` and `DEEPGRAM_API_KEY`).

A variable that is unset does not fail the load: the part that needs it is not started, and the app opens with a banner naming what to set ([guides/troubleshooting.md](../guides/troubleshooting.md#the-banner)). Export the variables in the shell that runs the command; a non-interactive shell does not read your `~/.zshrc`.

## What a loader rejects

Everything a loader can raise for a bad file is one `ValueError`, so the app opens in degraded mode with the message in the banner rather than crashing:

- a file that is missing, unreadable, not JSON, or not a JSON object;
- an `extends` that names neither a preset of the definition's type nor a `.json` file holding an object, a preset that extends a file, a chain that loops ([above](#extends-presets-and-shared-files));
- a missing `wica` (it may be left out only with an `agent`); `wica.agent` and `agent` both there; an `agent` type that is not installed, a device it needs that is not activated, an activated capability whose job it does; a `persona_file` that is not a non-empty string; a persona in `wica`'s block (`system_prompt`, `system_prompt_file`), the message pointing to `persona_file`; a top-level key that is not one of the seven (anything misspelt), or a file in the old flat shape, the message saying where each part now goes;
- in a file loaded from code without the check at launch, a definition whose `config` is wrong, whether it is activated or not (the app and `check` turn off that part only);
- an activated definition whose type requires a capability that is not activated, the message naming it;
- a shape that does not hold: no body under `embodiments`, a definition without a `type` or with a key beside `type`, `config` and `logs` (and, for a body, `persona_file` and `keep_ready`, true or false; for a capability, `embodiments`, a non-empty list of defined bodies), a `logs` or a `logging` holding another key or a value of another shape, an `activated` missing or naming a body that is not defined, a body given in both `activated.embodiment` and `activated.embodiments`, a definition activated that can run with no defined body, a body capability its type does not provide, a name activated that is not defined, a name used twice, two definitions of one type activated that can be on with the same body, `page` defined (the app builds it);
- capabilities that do not go together: `tracking` without `people`;
- a device the body does not have (`speaker` on a Nao), or an activated capability whose device is not activated: `hand_signs` without `camera`, a defined `speech` in the robot without the robot's own (not activated, it is unavailable instead);
- a key of the computer's former shape (`mic`, `tts`), the message saying where it went;
- an activated capability written for another type of body than the activated one, the message naming both types;
- an activated body capability its config cannot serve: the Reachy Mini's `speech` with no `tts`, its `people` with no detector or with detection off; a NAOqi robot's `microphone`, `camera` or `people` with the bridge's stream or perception off;
- a `type` no installed body or capability type provides, the message naming the installed ones;
- from code, as above, a block its owner rejects, with the owner's own message: an unknown `agent` key, a `daemon.spawn` on the `fake` backend, a `face_detection` enabled with no detector; `hearing` holding an `audio_source`, `speech` holding a `player`;
- from code, as above, in the parts the app owns, an unknown key, a wrong type, or an out-of-range value, naming the file and the field: a `hand_signs` `threshold` outside `[0, 1]`, `max_hands` below 1 or not an integer, a negative `hold_s` or `release_hold_s`, a `camera.device` that is neither an int nor a string, a `noise_suppression.level` outside `0` to `3`.

**What is wrong with one part is not a load error in the app**: an extra not installed, a key unset, an unknown field, a provider nothing knows. The check at launch turns that part off, with the reason, and the rest starts.
