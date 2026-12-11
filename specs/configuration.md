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

The whole app is stood up from **one JSON config file** carrying the sub-configurations of the pieces it wires together: `wica` (the agent), `asr` (speech in), optionally `vision` (the hand-sign input), plus the sections of the **embodiment** the file is for — `tts` / `audio_processing` / `camera` for the computer, `reachy` for the robot. **The file is also what says which body runs**: there is one command, and one loader. Switching provider, voice, ASR backend, robot backend, camera, persona or body is a file edit, not a code change. This spec defines the file as a whole — its sections, the body they describe, the rules across them — and how a section becomes a live config, **reusing each engine's own loader and validation** rather than re-implementing it; the embodiment sections are specified in [computer-embodiment.md](computer-embodiment.md) and [reachy-embodiment.md](reachy-embodiment.md).

## Each engine owns its config schema

Each sibling engine already defines and validates its own config, and we do **not** duplicate or fork those schemas:

- **WICA** — `WicaConfig.from_dict(data, base_dir=…)` (`wica-framework/specs/config.md`) parses an `{"agent": {...}}` document (provider/model/key/`system_prompt_file`/`model_kwargs`).
- **ASR** — `ASREngineConfig.from_dict(engine_block)` (`asr-engine/specs/configuration.md`) builds the ASR engine config from an `engine` block.
- **TTS** (computer) — `TTSEngineConfig.from_dict(engine_block)` (`tts-engine/specs/configuration.md`), the same shape one level down.
- **`reachy`** — `ReachyMiniConfig.from_dict(...)` (`reachy-mini-bridge/specs/core/config.md`), the bridge's own declarative config, voice included.

Nesting each engine's native document verbatim (rather than flattening the keys) keeps the file a thin *composition* of schemas the engines already own: an engine adding or renaming a field needs no change here, and a reader can follow each section straight to that engine's config spec.

## The shared sections

```json
{
  "wica": {
    "agent": {
      "provider": "anthropic",
      "model": "claude-sonnet-5",
      "api_key_env": "WICA_ANTHROPIC_API_KEY",
      "system_prompt_file": "prompts/reachy.md"
    }
  },
  "asr": {
    "engine": {
      "module": { "type": "deepgram-v2", "api_key_env": "DEEPGRAM_API_KEY", "model": "flux-general-en" },
      "audio_source": { "type": "custom" },
      "dictation_default_segmentation_mode": "trigger_word",
      "vad": { "type": "silero", "min_silence_duration_ms": 1500 }
    }
  },
  "vision": { "enabled": false, "threshold": 0.55, "fps": 10, "max_hands": 2, "hold_s": 0.3, "release_hold_s": 0.5, "device": null }
}
```

- `wica` is **required**; `asr` and `vision` are optional. Without an `asr` section there is no speech recognition: no recognizer is built, nothing is reported as missing, and the person types ([app.md](app.md), "Wiring and lifecycle").
- **An absent section and one set to `null` are the same: off.** This holds for every section, shared or a body's.
- `asr.engine.vad` is asr-engine's optional voice-activity gate (`asr-engine/specs/vad.md`), part of the engine block and so parsed by its loader, not by the app. Both templates turn it on (`silero`, the `asr-silero` extra): the recognizer they select, `mlx-audio`, is a batch one with no end-of-utterance signal of its own, so the gate's silence closes each utterance; in front of a hosted recognizer it also keeps the room's silence from being billed. It wraps the source the embodiment injects as it would the engine's own capture ([asr-bridge.md](asr-bridge.md)). `min_silence_duration_ms` is `1500` rather than the default `500`, asr-engine's setting for `deepgram-v2`: Flux hears enough real silence to end the turn itself, and the gate removes only the long idle stretches. The end-to-end configs stay ungated ([e2e.md](e2e.md)).
- `wica.agent.system_prompt_file` names the persona — `prompts/computer.md` or `prompts/reachy.md` — resolved relative to the config file's directory.
- `asr.engine.audio_source` says where the audio comes from. The computer's file names its microphone, `{"type": "input-device", "device": …}`; the robot's says `{"type": "custom"}` (the mic is the robot's, supplied by the embodiment), as in the excerpt above. Both bodies' own sources produce 16 kHz mono linear16 and declare it, and the engine converts for a module fed another format, so the module is not constrained by the mic ([asr-bridge.md](asr-bridge.md), "The mic is the embodiment's").

### The `vision` section — the app's own small schema

Enables the hand-sign input ([gesture-input.md](gesture-input.md)) over whichever camera the embodiment provides. Unlike the engine sections it is **not** delegated to a sibling loader: `vision-modules` is a library with constructor kwargs and no config document of its own, so the app owns this schema in `config.py` as a frozen `VisionConfig(enabled, threshold, fps, max_hands, hold_s, release_hold_s, device)` with a `from_dict(data, path=…)` that validates it:

- `enabled` — the switch; a boolean, default **`false`**. The section can stay in the file, tuned, with vision off; turning it on is a one-key edit.
- `threshold` — the gesture classifier's validation threshold; a number in `[0, 1]`, default **`0.55`**.
- `fps` — one rate for the camera poll, the hand stage and the classifier; a number `> 0`, default **`10`** (the robot's camera delivers 10 fps on a local daemon; `5` until 2026-11-18).
- `max_hands` — how many hands are detected, published and classified per frame, and so how many `hand_gesture_<n>` entries exist; an integer `>= 1` (not a bool, not a float), default **`2`** ([gesture-input.md](gesture-input.md), "The pipeline").
- `hold_s` — how long a hand's **sign** must be seen, unbroken, before it is delivered to the World (the hold filter — [gesture-input.md](gesture-input.md), "The hold filter"); a number `>= 0`, default **`0.3`**; `0` delivers on the first frame.
- `release_hold_s` — how long a hand must show **no sign**, unbroken, before its sign is delivered as gone (the same filter's other direction); a number `>= 0`, default **`0.5`**; `0` clears it on the first frame.
- `device` — the classifier's torch device (`"mps"`, `"cuda"`, `"cpu"`); `null`/absent lets the library pick.

**Vision is off unless `enabled` is `true`** — an absent section, `null`, `{}`, or `enabled: false` all mean no camera is opened, no model downloaded, no `hand_gesture_<n>` entry registered. It is an explicit opt-in because its first run downloads ~340 MB of models. Not an object, an unknown key, or an out-of-range value raises `ValueError` from the loader, naming the file and the field. Which camera it reads is the embodiment's business: the computer's `camera` section, the robot's own camera.

## One file, one body

Which body runs is read from the file, not chosen by a command or a discriminator key:

| The file holds | The body |
|---|---|
| a `reachy` section | the Reachy Mini |
| no robot's section | the computer |

| Section | Required | Body | Owner |
|---|---|---|---|
| `wica` | yes | any | WICA |
| `asr` | no | any | asr-engine |
| `vision` | no | any | this app |
| `tts` | no | the computer | tts-engine |
| `audio_processing` | no | the computer | this app |
| `camera` | no | the computer | this app |
| `reachy` | selects the robot | the Reachy Mini | reachy-mini-bridge |

- **A robot's section is its selector**, so it must be present to get that robot; `"reachy": {}` is the robot with every field at the bridge's default. The computer has no selector: it is the body of a file naming no robot, which keeps the smallest file (`wica` alone: an agent you type to, answering in text) valid.
- **Any other top-level key is refused**, so a misspelt section never loads as "that module off".
- **A body is declared once**, as a `Body(name, section, sections, extra, config_module, reason)` in `config.py` (`COMPUTER`, and `ROBOTS`, the tuple of the bodies a section selects). The accepted sections, `body_of` and the rules below are computed from those declarations, so one more robot is one more entry and its package.

### Rules across sections

| Rule | Why |
|---|---|
| a robot's section excludes `tts`, `audio_processing` and `camera` | The robot has its own voice, microphone and camera, set in its section. Two voices would mean two bodies. |
| two robots' sections exclude each other | One config is one body. |
| `audio_processing` needs `asr` | It cleans the microphone the recognizer reads. |

A file breaking one is refused by the loader, with a message naming the two sections and the reason. `config_problems(data) -> list[str]` returns every broken rule in plain words (empty when none), for a caller that wants to show them all; the loader raises on the first.

## Loading

```python
@dataclass
class AppConfig:
    """The shared sections, what the lifecycle (system.py) is built from."""

    wica: WicaConfig
    asr_engine: ASREngineConfig | None = None
    vision: VisionConfig | None = None


def read_config_file(path: str) -> dict[str, Any]: ...
def body_of(data: Mapping[str, Any]) -> Body: ...
def config_problems(data: Mapping[str, Any]) -> list[str]: ...
def load_app_config(data: Mapping[str, Any], *, path: str) -> AppConfig: ...
def load_config(path: str) -> ComputerConfig | ReachyConfig: ...
```

`load_config(path)` is the one loader, called by the entry point ([app.md](app.md), "Wiring and lifecycle"). In order:

1. **`read_config_file(path)`** reads and JSON-parses the file; raises `ValueError` if it is missing, unreadable, not valid JSON, or not a JSON object.
2. **An unknown section** is a `ValueError` naming it.
3. **A broken rule across sections** (`config_problems`) is a `ValueError` carrying the first.
4. **`load_app_config(data, path=…)`** builds the shared part: `wica` must be present, then each section is delegated to its owner's `from_dict`, passing the in-memory block directly (no temp files):
   - `wica` → `WicaConfig.from_dict(data["wica"], base_dir=os.path.dirname(path))`
   - `asr` → `ASREngineConfig.from_dict(data["asr"]["engine"])` when present and not `null` (a section that is not an object with an `engine` block is a `ValueError`), else `None`
   - `vision` → `VisionConfig.from_dict(data["vision"], path=path)` when present and not `null`, else `None`
5. **The body's own sections** go to the body's package: `body_of(data)` names it, its `config_module` is imported **then**, and its `from_data(data, app, *, path)` returns the body's config object (`ComputerConfig`, `ReachyConfig`), whose `.app` holds the `AppConfig` and whose class attribute `body` names the body.

**A body's package is imported only for its own file.** `computer/config.py` imports `tts_engine` and `reachy/config.py` imports `reachy_mini_bridge` at the top; neither is imported by `config.py`, so a computer file loads without the robot SDK installed and a robot's file without anything of the computer's. When that import fails, the loader raises a `ValueError` saying which extra to install (`the reachy body needs the 'reachy' extra (install wica-interaction[reachy])`, followed by the import error): a missing body extra opens the page with that line on its banner, like any other bad file ([project.md](project.md), "Extras").

**The pieces are public** for a host that composes its own file from the same sections (its own section next to them): `read_config_file`, `load_app_config`, `engine_block`, `config_problems`, and each body's config classes.

**One error type.** Everything a loader can raise for a bad file is a `ValueError`, so `run_app` has a single thing to catch to open in degraded mode ([app.md](app.md), "Degraded start"). This falls out for free: WICA's, tts-engine's and the bridge's `ConfigError` all subclass `ValueError`, the ASR loader raises `ValueError` directly, and the app's own `VisionConfig`/`CameraConfig`/`AudioProcessingConfig` parsers raise it too. Field-level errors propagate unchanged, keeping the owner's message; nothing is re-wrapped or swallowed.

**Why `base_dir`, not a temp file:** the one thing a path-based loader gave for free was WICA resolving `agent.system_prompt_file` *relative to the config file's directory*. `WicaConfig.from_dict` takes an optional `base_dir`, so the original config's directory is passed and that resolution is preserved without round-tripping any section through disk. Loading stays a pure, side-effect-free composition.

## Secrets stay referenced, never stored

Each section keeps the secret hygiene its engine prescribes: an `api_key_env` naming an environment variable, not a literal key. The committed `config.computer.example.json` and `config.reachy.example.json` are safe to commit and are **templates**, one per body — copy one to a git-ignored `*.local.json` and adapt it. A missing env var surfaces as that engine's own error at build time (WICA raises `MissingEnvError` at `Wica.init`; the ASR and TTS modules raise when they resolve their key; the bridge records a voice build failure as `api.synthesizer_error`) — the app catches each separately and reports what to set ([app.md](app.md), "Degraded start").

## Relies on the owners' `from_dict`

This dict-based composition rests on each section's owner exposing a `from_dict` constructor that runs the same validation as its file loader. All do — WICA's `from_dict(data, *, base_dir=None)`, ASR's and TTS's `from_dict(engine_block)`, the bridge's `ReachyMiniConfig.from_dict(data)` — and none reads an env var or a file at construction, so loading succeeds with keys unset. `ReachyMiniConfig.from_dict` does import `reachy_mini` lazily (to validate `robot` keys against upstream's signature); that is a load-time cost of a robot's file only — a computer file never imports the bridge.

## Testing

`tests/test_config.py` (the file as a whole) and each embodiment's `tests/<embodiment>/test_config.py` (its own sections), all through `load_config`:

- `read_config_file`: a missing file, invalid JSON, a non-object document each raise `ValueError` naming the path.
- The shared part: a missing or `null` `wica`, an `asr` without an `engine` block, an unknown top-level key, raise `ValueError` naming the offender; an absent or `null` `asr` loads with `asr_engine` `None`; a relative `system_prompt_file` resolves against the file's directory; keys unset do not fail the load.
- The body: a file naming no robot loads as a `ComputerConfig`, one with a `reachy` section as a `ReachyConfig`, one whose `reachy` is `null` as the computer's; each computer section next to `reachy`, and `audio_processing` without `asr`, is refused with its reason, and `config_problems` names every broken rule; a robot's file whose package cannot be imported raises a `ValueError` naming the extra while a computer file still loads.
- `VisionConfig`: absent/`null`/`{}` ⇒ off; `{"enabled": true}` ⇒ on with defaults (`fps` 10, `hold_s` 0.3 and `release_hold_s` 0.5 among them); each field's type/range rule (a negative or non-numeric `hold_s` or `release_hold_s` included); an unknown key.

## Open questions

1. **A single shared `api_key_env` per provider.** The sections name their keys independently; whether to allow one top-level key reference shared across sections is deferred.
