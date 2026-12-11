---
code:
  - src/wica_interaction/config.py
  - src/wica_interaction/computer/config.py
  - src/wica_interaction/reachy/config.py
tests:
  - tests/test_config.py
  - tests/computer/test_config.py
  - tests/reachy/test_config.py
---

# Configuration

**Status:** Implemented

## Purpose

The whole app is stood up from **one JSON config file**. It holds the agent (`wica`), the **embodiment** the agent is in, the **capabilities** it is given, and which of them are **activated** ([capability.md](capability.md)). Switching provider, voice, recognizer, robot backend, camera, persona or body is a file edit, not a code change. This spec defines the file as a whole, its shape and the rules across its parts, and how each part becomes a live config, **reusing each library's own loader and validation** rather than re-implementing it. The bodies' own settings are specified in [computer-embodiment.md](computer-embodiment.md) and [reachy-embodiment.md](reachy-embodiment.md), the app's capability types in [asr-bridge.md](asr-bridge.md) and [gesture-input.md](gesture-input.md).

## Each library owns its schema

Each library the app is built on defines and validates its own config, and the app does **not** duplicate or fork those schemas:

- **WICA**: `WicaConfig.from_dict(data, base_dir=…)` (`wica-framework/specs/config.md`) parses an `{"agent": {...}}` document (provider, model, key, `system_prompt_file`, `model_kwargs`).
- **ASR**: `ASREngineConfig.from_dict(engine_block)` (`asr-engine/specs/configuration.md`) builds the recognizer's config from an `engine` block.
- **TTS**: `TTSEngineConfig.from_dict(engine_block)` (`tts-engine/specs/configuration.md`), the same shape.
- **The robot**: `ReachyMiniConfig.from_dict(...)` (`reachy-mini-bridge/specs/core/config.md`), the bridge's own declarative config.

Each library's document is nested **verbatim** where it belongs, so a library adding or renaming a field needs no change here, and a reader can follow each block straight to that library's spec. Two blocks are composed by the app from two places, both because a field moved to the body it depends on: the recognizer's `audio_source` (from the body's mic) and the robot's config (its voice, face detection and tracking come from its capabilities). Both are said below where they happen.

## The shape

```json
{
  "wica": {
    "agent": {
      "provider": "anthropic",
      "model": "claude-sonnet-5",
      "api_key_env": "WICA_ANTHROPIC_API_KEY",
      "system_prompt_file": "prompts/computer.md"
    }
  },
  "embodiments": {
    "laptop": {
      "type": "computer",
      "mic": {
        "type": "input-device",
        "device": null
      },
      "audio_processing": {
        "echo_cancellation": {
          "enabled": true,
          "stream_delay_ms": 50
        }
      },
      "camera": {
        "device": 0
      },
      "capabilities": {
        "speech": {
          "module": {
            "type": "phonon",
            "voice": "Miles"
          }
        }
      }
    }
  },
  "capabilities": {
    "hearing": {
      "module": {
        "type": "deepgram-v2",
        "api_key_env": "DEEPGRAM_API_KEY",
        "model": "flux-general-en"
      },
      "vad": {
        "type": "silero",
        "min_silence_duration_ms": 1500
      }
    },
    "hand_signs": {
      "threshold": 0.55,
      "fps": 10
    }
  },
  "activated": {
    "embodiment": "laptop",
    "capabilities": [
      "hearing",
      "speech",
      "hand_signs"
    ]
  }
}
```

| Key | Required | What it holds | Owner |
|---|---|---|---|
| `wica` | yes | the agent: WICA's `{"agent": …}` document, the persona file included | WICA |
| `embodiments` | no | the body, as one named definition | the body's package |
| `capabilities` | no | the capabilities that are not a body's, each a named definition | each capability type |
| `activated` | with `embodiments` | the body and the capabilities activated at start | this app |

- **A definition is a name and an object**: its `type` and that type's settings. `type` may be left out when the name is the type (`hearing` above is the `hearing` type).
- **`wica` alone is a valid file**: the computer with its defaults and no capability, an agent you type to that answers in text (the page's own capability, [capability.md](capability.md), "`page`").
- **`wica.agent.system_prompt_file`** names the persona, one per body (`prompts/computer.md`, `prompts/reachy.md`), resolved relative to the config file's directory. Each activated capability's instructions are appended to it at startup ([capability.md](capability.md), "Lifecycle").
- **An absent key and one set to `null` are the same**: absent.
- **Any other top-level key is refused**, so a misspelt key never loads as "off". A key of the flat shape this one replaced (`asr`, `tts`, `vision`, `audio_processing`, `camera`, `reachy`) is refused with a message saying the file is in the old shape and naming where each part now goes.

### `embodiments`

One definition, the body. Its `type` names an **embodiment type**: `computer` or `reachy`. Each is declared once in `config.py` as a `Body(type_name, extra, config_module, display_name)`, so one more robot is one more entry and its package.

- **The definition is a wrapper the app owns.** It holds `type`, the body's hardware settings, and under `capabilities` the settings of the capabilities the body provides. A library's own document sits inside it untouched (the robot's `reachy` block).
- **One field question places a field: does it change when the agent changes body?** If yes, it is in the body's definition: the mic, the camera, the voice, the echo canceller.
- **A body's package is imported only for a file that lists that body.** `computer/config.py` imports `tts_engine`, `reachy/config.py` imports `reachy_mini_bridge`; neither is imported by `config.py`. When that import fails, the loader raises a `ValueError` saying which extra to install (`the reachy body needs the 'reachy' extra (install wica-interaction[reachy])`, then the import error).
- **The body's package parses its definition**: `from_definition(name, definition, *, path) -> ComputerConfig | ReachyConfig`, including the settings of each capability it provides.

| Body type | Its settings | Capabilities it provides | Spec |
|---|---|---|---|
| `computer` | `mic`, `audio_processing`, `camera` | `speech` | [computer-embodiment.md](computer-embodiment.md) |
| `reachy` | `reachy` (the bridge's document, less the parts below) | `speech`, `robot_control`, `people`, `tracking` | [reachy-embodiment.md](reachy-embodiment.md) |

### `capabilities`

Each definition's `type` names a **capability type** found by entry point ([capability.md](capability.md), "Capability types"). The type checks the settings when the file loads (`parse`) and builds the capability once the body is entered.

| Type | Its settings | Spec |
|---|---|---|
| `hearing` | asr-engine's `engine` block, verbatim, without `audio_source` | [asr-bridge.md](asr-bridge.md) |
| `hand_signs` | `threshold`, `fps`, `max_hands`, `hold_s`, `release_hold_s`, `device` | [gesture-input.md](gesture-input.md) |

**`parse` sees the body.** It is called as `parse(settings, context)` with a `ParseContext(path, body)`: the file's path and the body's parsed config. `hearing` uses it to add the recognizer's `audio_source` from the body ([asr-bridge.md](asr-bridge.md), "The mic is the embodiment's").

### `activated`

```json
"activated": {
  "embodiment": "laptop",
  "capabilities": [
    "hearing",
    "speech",
    "hand_signs"
  ]
}
```

- `embodiment` names the body's definition.
- `capabilities` names capabilities, top-level ones and the body's alike (`speech` is the activated body's). **Its order is the order of the persona sections and of the producers' start** ([capability.md](capability.md), "Lifecycle").
- **Activated replaces every on/off flag** the flat shape had: `vision.enabled`, the robot's `face_detection.enabled` and `motion.tracking` as a switch for the agent's Commands. A capability is on when it is listed and activated.

### Rules

A file breaking one is refused by the loader, with a message naming what is wrong and why.

| Rule | Why |
|---|---|
| `embodiments` holds exactly one definition | One body; switching body is not built yet |
| `activated` is present with `embodiments`, and names that body | What runs is said in one place |
| every name in `activated.capabilities` is listed, once | Nothing is activated that the file does not describe |
| every listed capability, the body's included, is in `activated.capabilities` | Activation while the agent runs is not built yet ([capability.md](capability.md), "Later") |
| a body capability and a top-level one do not share a name | `activated` names each without saying whose it is |
| `page` is not listed | The app builds it always |
| the computer's `audio_processing` needs `hearing` activated | It cleans the microphone the recognizer reads |
| the robot's `tracking` needs `people` activated | The head follows the people the detector sees |
| a `type` that no installed type or body provides | refused, naming the installed ones |

`config_problems(data) -> list[str]` returns every broken rule of the file's shape in plain words (empty when none), for a caller that wants to show them all; the loader raises on the first.

## Loading

```python
@dataclass
class AppConfig:
    """What the lifecycle (system.py) is built from."""

    wica: WicaConfig
    body: (
        ComputerConfig | ReachyConfig
    )  # the activated body, its capabilities' settings included
    capabilities: Sequence[
        CapabilityDefinition
    ]  # the top-level ones, in `activated` order
    activated: Sequence[str]  # activated.capabilities, in order
    base_dir: str


@dataclass(frozen=True)
class CapabilityDefinition:
    name: str
    type: CapabilityType
    settings: Any  # what the type's `parse` returned


def read_config_file(path: str) -> dict[str, Any]: ...
def config_problems(data: Mapping[str, Any]) -> list[str]: ...
def load_config(
    path: str, *, types: Mapping[str, CapabilityType] | None = None
) -> AppConfig: ...
```

`load_config(path)` is the one loader, called by the entry point ([app.md](app.md), "Wiring and lifecycle"). In order:

1. **`read_config_file(path)`** reads and JSON-parses the file; raises `ValueError` if it is missing, unreadable, not valid JSON, or not a JSON object.
2. **The shape** (`config_problems`): an unknown or old-shape key, and every rule above that needs no library, raise a `ValueError` carrying the first.
3. **`wica`** → `WicaConfig.from_dict(data["wica"], base_dir=os.path.dirname(path))`.
4. **The body**: its type's package imported **then**, and its `from_definition` returns the body's config.
5. **Each top-level capability**: its type looked up in `types` (the entry points when `None`), then `parse(settings, ParseContext(path, body))`.

**One error type.** Everything the loader raises for a bad file is a `ValueError`, so `run_app` has a single thing to catch to open in degraded mode ([app.md](app.md), "Degraded start"). WICA's, tts-engine's and the bridge's `ConfigError` all subclass `ValueError`, the ASR loader raises `ValueError` directly, and the app's own parsers raise it too. A capability type's `parse` must raise `ValueError` as well; anything else it raises is wrapped into one naming the definition. Field-level errors keep their owner's message.

**Why `base_dir`, not a temp file:** WICA resolves `agent.system_prompt_file` relative to `base_dir`, so the config file's directory is passed and loading stays a pure composition with nothing written to disk.

**The pieces are public** for a host that composes its own file (a game with its own section next to these): `read_config_file`, `config_problems`, `load_config` with its `types`, the body config classes, and `CapabilityType`.

## Secrets stay referenced, never stored

Each block keeps the secret hygiene its library prescribes: an `api_key_env` naming an environment variable, never a literal key. The committed `config.computer.example.json` and `config.reachy.example.json` are safe to commit and are **templates**, one per body: copy one to a git-ignored `*.local.json` and adapt it. A missing variable surfaces as that library's own error at build time (WICA raises `MissingSecretError` at `Wica.init`; the ASR and TTS modules raise when they resolve their key; the bridge records a voice build failure as `synthesizer_error`). The app catches each separately and reports what to set ([app.md](app.md), "Degraded start").

## Relies on the owners' `from_dict`

This composition rests on each library exposing a `from_dict` constructor that runs the same validation as its file loader. All do, and none reads an environment variable or a file at construction, so loading succeeds with keys unset. `ReachyMiniConfig.from_dict` imports `reachy_mini` lazily to validate `robot` keys; that is a load-time cost of a robot's file only.

## Testing

`tests/test_config.py` (the file as a whole) and each body's `tests/<body>/test_config.py` (its definition), all through `load_config`:

- `read_config_file`: a missing file, invalid JSON, a non-object document each raise `ValueError` naming the path.
- The shape: a missing or `null` `wica`, an unknown key, an old-shape key (the message names the new place), `embodiments` without `activated`, two embodiments, `activated.embodiment` naming another, a name in `activated.capabilities` that is not listed or is listed twice, a listed capability not activated, a top-level capability shadowing a body's, `page` listed, an unknown type: each refused with its reason; `config_problems` names every broken rule.
- `wica` alone loads as the computer with no capability; a relative `system_prompt_file` resolves against the file's directory; keys unset do not fail the load.
- The order of `activated.capabilities` is kept in `AppConfig.activated`.
- A body whose package cannot be imported raises a `ValueError` naming the extra, while a computer file still loads.
- A capability type's `parse` raising something other than `ValueError` surfaces as a `ValueError` naming the definition.
- Each committed template loads, and so does each end-to-end config.

## Open questions

1. **A single shared `api_key_env` per provider.** The blocks name their keys independently; whether to allow one top-level key reference shared across them is deferred.
