---
code:
  - src/wica_interaction/config.py
  - src/wica_interaction/extends.py
  - src/wica_interaction/embodiments/computer/config.py
  - src/wica_interaction/embodiments/reachy/config.py
  - src/wica_interaction/embodiments/naoqi/config.py
tests:
  - tests/test_config.py
  - tests/test_extends.py
  - tests/embodiments/computer/test_config.py
  - tests/embodiments/reachy/test_config.py
  - tests/embodiments/naoqi/test_config.py
---

# Configuration

**Status:** Implemented

## Purpose

The whole app is stood up from **one JSON config file**. It holds the agent (`wica`), the **embodiment** the agent is in, the **capabilities** it is given, and which of them are **activated** ([capability.md](capability.md)). Switching provider, voice, recognizer, robot backend, camera, persona or body is a file edit, not a code change. This spec defines the file as a whole, its shape and the rules across its parts, and how each part becomes a live config, **reusing each library's own loader and validation** rather than re-implementing it. The bodies' own settings are specified in [computer-embodiment.md](computer-embodiment.md) and [reachy-embodiment.md](reachy-embodiment.md), the app's capability types in [asr-bridge.md](asr-bridge.md) and [gesture-input.md](gesture-input.md).

## Each library owns its schema

Each library the app is built on defines and validates its own config, and the app does **not** duplicate or fork those schemas:

- **WICA**: `WicaConfig.from_dict(data, base_dir=…)` (`wica-framework/specs/config.md`) parses an `{"agent": {...}}` document (provider, model, key, `model_kwargs`); it holds no persona, which is the app's (`persona_file`, below).
- **ASR**: `ASREngineConfig.from_dict(engine_block)` (`asr-engine/specs/configuration.md`) builds the recognizer's config from an `engine` block.
- **TTS**: `TTSEngineConfig.from_dict(engine_block)` (`tts-engine/specs/configuration.md`), the same shape.
- **The robot**: `ReachyMiniConfig.from_dict(...)` (`reachy-mini-bridge/specs/core/config.md`), the bridge's own declarative config.
- **A NAOqi robot**: `NaoqiBridgeConfig.from_dict(...)` (`naoqi-bridge/specs/config.md`) for the `bridge` block of its `config`; the `voice` and `microphone` blocks next to it are the body's own ([naoqi-embodiment.md](naoqi-embodiment.md), "Configuration").

Each library's document is nested **verbatim** where it belongs, so a library adding or renaming a field needs no change here, and a reader can follow each block straight to that library's spec. Two blocks leave one field to the body, which the capability refuses in its own settings: the recognizer's `audio_source` (the microphone is the body's, [asr-bridge.md](asr-bridge.md), "The mic is the embodiment's") and the voice's `player` (so is the speaker, [device.md](device.md), "`speech`"). The robot's config is the bridge's own, handed over untouched. A block may be written short, over a preset or a file of its own ("`extends`" below), but it is merged before anything reads it, and what reaches the library is still one whole document in its own shape.

## The shape

```json
{
  "persona_file": "prompts/computer.md",
  "wica": {
    "agent": {
      "provider": "anthropic",
      "model": "claude-sonnet-5",
      "api_key_env": "WICA_ANTHROPIC_API_KEY"
    }
  },
  "embodiments": {
    "laptop": {
      "type": "computer",
      "config": {
        "microphone": {
          "type": "input-device",
          "device": null
        },
        "speaker": {
          "device": null
        },
        "camera": {
          "device": 0
        },
        "audio_processing": {
          "echo_cancellation": {
            "enabled": true,
            "stream_delay_ms": 50
          }
        }
      }
    }
  },
  "capabilities": {
    "speech": {
      "type": "speech",
      "config": {
        "module": {
          "type": "phonon",
          "voice": "Miles"
        }
      }
    },
    "hearing_cloud": {
      "type": "hearing",
      "config": {
        "module": {
          "type": "deepgram-v2",
          "api_key_env": "DEEPGRAM_API_KEY",
          "model": "flux-general-en"
        }
      }
    },
    "hearing_local": {
      "type": "hearing",
      "config": {
        "module": {
          "type": "mlx-audio",
          "model": "mlx-community/parakeet-tdt-0.6b-v3"
        }
      }
    },
    "hand_signs": {
      "type": "hand_signs",
      "config": {
        "threshold": 0.55,
        "fps": 10
      }
    }
  },
  "activated": {
    "embodiment": {
      "name": "laptop",
      "devices": [
        "microphone",
        "speaker",
        "camera"
      ],
      "capabilities": []
    },
    "capabilities": [
      "speech",
      "hearing_cloud",
      "hand_signs"
    ]
  }
}
```

| Key | Required | What it holds | Owner |
|---|---|---|---|
| `wica` | yes | the agent: WICA's `{"agent": …}` document, the persona file included | WICA |
| `embodiments` | no | the body, as one named definition | the body's package |
| `capabilities` | no | the app's capabilities, each a named definition | each capability class |
| `activated` | with `embodiments` | the body and the capabilities activated at start | this app |
| `logging` | no | where the logs go: the run folders, the default destination, native output ([logging.md](logging.md)) | this app |

- **A definition is a name and an object holding a `type` and a `config`**, for an embodiment and a capability alike: `{"type": …, "config": {…}}`. The app reads `type`; the `config` is the type's own document, which the app never reads into. `type` is required; `config` may be left out, which is `{}`. Any other key is refused.
- **`embodiments` and `capabilities` are maps keyed by name**, not lists: a name is unique by construction, `activated` refers to definitions by it, and a dotted path (`embodiments.laptop.config.mic.device`) reaches any field. A key written twice in one object is refused when the file is read, since `json` would keep the last silently.
- **`wica` alone is a valid file**: the computer with nothing activated, no device and no capability, an agent you type to that answers in text (the page's own capability, [capability.md](capability.md), "`page`").
- **`persona_file`** names the persona, one per body (`prompts/computer.md`, `prompts/reachy.md`, `prompts/naoqi.md`), resolved relative to the config file's directory and kept on `WicaInteractionConfig.persona_file` (absolute); the app reads it when it builds the agent and sets it with `set_persona_prompt`, and each activated capability's instructions follow it as prompt sections ([capability.md](capability.md), "Lifecycle"). Optional: absent, the agent has no persona. It is at the top level, not in `wica`: the persona is the app's, WICA refuses it in its block, and the loader refuses `wica.agent.system_prompt` and `wica.agent.system_prompt_file` with a message pointing here.
- **An absent key and one set to `null` are the same**: absent.
- **Any other top-level key is refused**, so a misspelt key never loads as "off". A key of the flat shape this one replaced (`asr`, `tts`, `vision`, `audio_processing`, `camera`, `reachy`) is refused with a message saying the file is in the old shape and naming where each part now goes.

### `embodiments`

One definition, the body. Its `type` names an **embodiment type**: an `Embodiment` subclass found by entry point, group `wica_interaction.embodiments` ([device.md](device.md), "Bodies a config can define"). The app declares its own three, `computer`, `reachy` and `naoqi`; a package installed next to it adds one without the app naming it.

- **An embodiment type is a fixed object with a catalogue of capabilities** (`catalogue`, by name with their classes): what the body can give the agent. The file never defines them; it says which are on, in `activated`. A future tool lists the catalogue as soon as a type is picked; today the templates activate it whole, and an error naming a capability the body does not provide lists the ones it does.
- **The `config` is the body's own config**: its devices and, for the robot, its driver's document, whole. Everything a capability of the catalogue needs is in it (the robot's voice in the bridge's `tts`), so the body's capabilities take no settings of their own. A capability another package writes for this body type is not in the catalogue: it is a definition under `capabilities`, which the app adds to the body once built ([capability.md](capability.md), "Capabilities bound to a body").
- **One field question places a field: does it change when the agent changes body?** If yes, it is in the body's config: the microphone, the speaker, the camera, the echo canceller. The voice's engine does not, so it is a capability's.
- **A body's class is loaded only for a file that defines that body.** `embodiments/reachy/embodiment.py` imports `reachy_mini_bridge`; `config.py` imports neither body. When loading the class fails (its extra not installed, a broken install), that body is **blocked**, not the file: its reason says which extra to install when the entry names one (`the reachy body needs the 'reachy' extra (install wica-interaction[reachy])`, then the import error), and it is taken out of the load as a part the check at launch blocked ([setup.md](setup.md), "The check at launch"). The same holds for a capability's class and an external agent's. An unknown type, or one two packages declare, still refuses the file.
- **The body's class parses its config**: `parse(name, config, *, devices, capabilities, path)`, with `devices` and `capabilities` the activated ones, in order. It refuses an activated capability its config cannot serve (the robot's `speech` with no `tts`), and the body config carries the activated names (`body.capabilities`) and the slots the body will fill, with their kinds (`body.slots`).

| Body type | Its `config` | Its devices | Its catalogue | Spec |
|---|---|---|---|---|
| `computer` | `microphone`, `speaker`, `camera`, `audio_processing` | `microphone`, `speaker`, `camera` | none | [computer-embodiment.md](computer-embodiment.md) |
| `reachy` | the bridge's config, untouched | `microphone`, `camera` | `speech`, `robot_control`, `people`, `tracking` | [reachy-embodiment.md](reachy-embodiment.md) |
| `naoqi` | `bridge` (the bridge's config, untouched), `voice`, `microphone` | `microphone`, `camera` | `speech`, `robot_control`, `people`, `tracking`, `touch` | [naoqi-embodiment.md](naoqi-embodiment.md) |

### `capabilities`

The app's own capabilities, the ones no body provides. Each definition's `type` names a **capability class** found by entry point ([capability.md](capability.md), "Capabilities a config can define"): a `Capability` subclass that checks the `config` when the file loads (`parse`) and builds the capability once the body is entered (`from_definition`, ending in its constructor).

- **Several definitions may share a type**, under different names and with different configs: a local and a hosted recognizer, a French and an English one. Every definition is parsed and, when it can run in this file, built and held **ready**; switching from one to the other is an edit of `activated`, or a change while the app runs. One not activated that cannot run here (a slot not filled, another body type, a job an external agent does) is **unavailable**, with why ([activation.md](activation.md), "The config").
- **A definition may share a name with a capability of the body's catalogue**: `activated` says whose each name is.
- **A definition may name the bodies it is for**: `embodiments`, a list of body names beside `type` and `config`. With another body it is suspended, or unavailable when it is not activated; left out or `null`, it is for every body ([embodiment-switch.md](embodiment-switch.md), "A definition for some bodies only").

| Type | Its `config` | Needs | Spec |
|---|---|---|---|
| `speech` | tts-engine's `engine` block, verbatim, without `player` | `speaker` | [device.md](device.md), "`speech`" |
| `hearing` | asr-engine's `engine` block, verbatim, without `audio_source` | `microphone` | [asr-bridge.md](asr-bridge.md) |
| `hand_signs` | `threshold`, `fps`, `max_hands`, `hold_s`, `release_hold_s`, `device` | `camera` | [gesture-input.md](gesture-input.md) |

**`parse` sees the body.** It is called as `parse(config, context)` with a `ParseContext(path, body)`: the file's path and the body's parsed config, its name and its slots.

**A capability needs slots.** Each class declares the slots it needs and their kinds; the loader checks them against the body's ([device.md](device.md), "Needs").

### `activated`

```json
"activated": {
  "embodiment": {
    "name": "laptop",
    "devices": [
      "microphone",
      "speaker",
      "camera"
    ],
    "capabilities": []
  },
  "capabilities": [
    "speech",
    "hearing_cloud",
    "hand_signs"
  ]
}
```

- `embodiment` is an object: `name`, the body's definition, `devices`, the ones of the body that are on, and `capabilities`, the names of its catalogue that are on.
- **A list left out is empty**, for the devices as for the capabilities: nothing of that kind is on.
- `capabilities` names capability definitions.
- **The order is the order of the persona sections and of the producers' start**: the body's capabilities first, in their order, then the definitions, in theirs ([capability.md](capability.md), "Lifecycle"). The body always comes first.
- **Activated replaces every on/off flag of the agent's side**: a capability is on when it is activated, and so is a device of the body; a device's block has no `enabled`. The bridge's own switches stay in its config (`face_detection.enabled`, `motion.tracking.enabled`: whether the robot detects faces, whether the head follows someone from the start); the rules below refuse an activated capability whose switch is off.

### `agent`

An external agent, one definition (`{type, config}`) in place of `wica.agent`; `wica` may then be left out. Its rules (never both, an installed type, the slots it needs activated, no activated capability of a type it does the job of) are in [external-agent.md](external-agent.md), "The config"; `WicaInteractionConfig.agent` holds it parsed (`AgentDefinition`).

The Reachy Mini's `speaker` is one of the devices a file may activate (`activated.embodiment.devices`), for the realtime agent with audio replies ([reachy-embodiment.md](reachy-embodiment.md), "The speaker").

### Rules

A file breaking one is refused by the loader, with a message naming what is wrong and why.

| Rule | Why |
|---|---|
| a definition is an object with a `type` (a string) and an optional `config` (an object), nothing else; a capability's may add `embodiments`, a non-empty list of defined bodies, each once, or `null` for every body; any definition may add `logs` ([logging.md](logging.md), "The config") | The app reads `type`; the rest is the type's |
| `logging` and each `logs` hold only their keys, with values of their shape ([logging.md](logging.md), "The config") | A misspelt key never loads as the default |
| a capability definition is not named like a body, and neither is named `agent` or `main` | A part's name is its own: the check at launch, the logs and the page name parts by it ([setup.md](setup.md)); `main` is the main log's ([logging.md](logging.md)) |
| no key appears twice in one object | `json` would keep the last silently |
| `embodiments` holds at least one definition; a body's definition may add its `persona_file`, and `keep_ready` (true or false) | Several bodies, one activated at a time ([embodiment-switch.md](embodiment-switch.md)) |
| `activated` is present with `embodiments`; its `embodiment` names the starting body, as a string or as an object holding that body's lists | What runs is said in one place |
| every name in `activated.embodiment.devices` is a device the body type has, once | The body fills only the slots its type declares |
| every name in `activated.embodiment.capabilities` is in the body's catalogue, once | The body provides only what its type declares |
| every name in `activated.capabilities` is defined, once | Nothing is activated that the file does not describe |
| at most one activated definition of a type with each body: two of a type are refused when they can be on with the same body | Two would write the same World entries and host the same Commands; a definition per body is allowed (`embodiments`) |
| `page` is not defined | The app builds it always |
| the robot's `tracking` needs `people` activated | The head follows the people the detector sees |
| a body's activated capability its config cannot serve (the robot's `speech` with no `tts`, its `people` with face detection off or no detector) | Refused by the body's class, naming the field to set |
| an activated definition whose class is written for a body type (`embodiment`) is for the activated body's type; not activated, it is unavailable | It reads that body and is added to it ([device.md](device.md), "What is active"); checked before the definition is parsed |
| every slot an activated definition needs is one the body fills, with a device of that kind; not activated, it is unavailable | A capability cannot run without its hardware ([device.md](device.md), "Needs") |
| a definition whose type is a capability the body's own list activates is set aside at start, held ready, not refused | One capability of a kind is on, and the body's own wins ([device.md](device.md), "What is active") |
| every definition's `config` parses, activated or not | A definition is held ready; a broken one would fail at the moment it is wanted |
| an activated definition whose class `requires` a capability is activated with it | `requires` is declared on the class ([activation.md](activation.md), "The config") |
| a `type` that no installed capability class or body class provides | refused, naming the installed ones |
| a `type` that two installed packages declare | refused, naming both, unless the registry was given one from code ([session.md](session.md), "The registry") |
| an `extends` that is not a preset of the definition's type the type ships, nor a path ending in `.json` to a file holding a JSON object; a preset extending a file; a chain that loops | A short block must still say where its rest comes from ("`extends`") |

`config_problems(data, registry=None) -> list[str]` returns every broken rule of the file's shape in plain words (empty when none), for a caller that wants to show them all; the loader raises on the first. `config_report` goes further, every definition and the body parsed, every problem tied to its place, every capability with its state ([activation.md](activation.md), "The check that reports"); the loader and it share one reading of the file, so they cannot disagree. The body's catalogue is its class's, found in the registry (the installed one by default). The rules that read a body's own config are its class's, raised when it parses it.

`WicaInteractionConfig.embodiment()` constructs the body the config describes, through `body_type.from_config(body)`, with no I/O: whoever runs it enters it.

### Several bodies

A file may define several bodies; one is activated at a time, and the agent's body can be switched while the session runs. `activated.embodiment` is then the starting body's name, and `activated.embodiments` holds each body's activated `devices` and `capabilities`; the object form of `activated.embodiment` stays valid, for that body. Each body is checked as one body is; an activated definition that cannot run with the starting body is suspended there when another body can run it, and refuses the file when none can. The top-level `persona_file` is the character every body shares, a body's `persona_file` its own part. The loader gives `bodies` (one `BodyDefinition` each), `start` and `unavailable_bodies`, and keeps every other field for the starting body. The detail, the rules and the report are [embodiment-switch.md](embodiment-switch.md), "The config".

## `extends`: presets and shared files

A definition's `config` may start from another document and say only what differs from it. The robots' blocks are long: about 40% of the fields are defaults written out, a quarter say where the robot runs (the robot at an address, the simulator with a window, the simulator headless), and a sixth repeat what `activated` already implies, such as streams and perception switched on. The same "where it runs" part is copied into every file run on one machine.

```json
"naoqi": {
  "type": "naoqi",
  "config": {
    "extends": "naoqi:sim-desktop",
    "bridge": {
      "exclusive": {
        "kinds": [
          "app"
        ]
      }
    }
  }
}
```

**`extends` is a key of a definition's `config`**, for a body, a capability or the external agent alike: inside the `config` object (written first by convention), never a key of the definition beside `type`. Inside, because one rule then holds for every config document: a definition's block, a preset and a file of your own each name their base the same way, and chain the same way. Beside `type`, files would still need it inside them to chain, so the key would live in two places. Its value is one of:

- **a preset**, `"<type>:<name>"`: a document the type ships, found by the type's name ("Presets" below). The `<type>` must be the definition's own `type`: `"naoqi:sim-desktop"` in a `reachy` definition is refused.
- **a file**, a path ending in `.json`: a document of your own, relative to the file that holds the `extends` (the config file for the config's own blocks, the extending file for a file's own), or absolute. Telling the two forms apart by the `.json` suffix keeps a Windows drive letter (`C:\…`) from reading as a preset.

**`extends` is interim.** It shortens the configs while each type still takes its library's config whole. When a body gets a config of its own, its presets become that type's built-in profiles, picked by `config.profile` where `extends` was, its overrides become the type's fields or an `advanced` patch over the library config the type generates, and `extends` is removed; a file still using it is then refused, saying what replaced it. The version is below 1.0.0, so the shape may still break.

**The document it names is a partial `config` of that type**, in the type's own shape: a JSON object, which may itself hold an `extends`. Nothing about it is shared across types, so `extends` needs no common format: each type keeps its own config shape ("Each library owns its schema" above).

**The merge**, from the deepest document up, each one over the one it extends:

- objects merge key by key, recursively;
- anything else replaces: a list, a string, a number, a boolean, `null`;
- where an object meets a value that is not one, the extending side's value wins whole;
- **`null` is a value, not a deletion**: naoqi-bridge reads `null` as "leave as found", so `"language": null` over a preset's `"English"` gives `null`. (The rule that an absent key and `null` are the same holds for the file's top-level keys only.)
- the `extends` key itself is removed from the result.

**A chain may be as long as it needs**, and a loop is refused, naming the chain: `presets/a.json extends presets/b.json, which extends presets/a.json`. A preset may extend another preset of its type, never a file: what ships with a type depends on nothing on the machine. A file may extend a file or a preset.

**What a type's `parse` receives is the merged document**, as if it had been written out whole: the bridges' loaders and our `parse` functions do not change, and never see `extends`. The block a library is handed is still its own document, whole.

**Where the result is resolved**: before the file is read for anything else, in every loader and in the check ("Loading", step 0). `config_problems`, which reads the file's shape only, does not resolve: a broken `extends` is a problem of the definition it is in, reported by the loader and the check.

**Problems name where they come from.**

- A problem with `extends` itself is the definition's, at `<where>.config.extends`: a value that is neither form, a file that is missing, unreadable or not a JSON object, a preset of another type, an unknown preset (naming the type's presets, or saying it ships none), a preset extending a file, a loop.
- A problem raised while the type parses a block that extends names the chain it was resolved from, after the owner's message: `bridge.sim.config.video_input.top: unknown key 'devise' (the config extends presets/my-mac.json, which extends naoqi:sim-desktop)`. Which document a given field came from is not traced (Open question 2).

**The resolved document can be printed**: `wica-interaction check --resolved --config my.json` prints the file with every `extends` merged, as JSON, instead of the report ([activation.md](activation.md), "The check that reports").

**Not in `extends`**: the file's top-level keys (one file extending a whole other file), `wica`'s block (WICA's own document, not a definition), and `activated` (an activation file does that, [activation.md](activation.md), "Activation in a file of its own").

### Presets

**A preset is a JSON file shipped with its type**, in a `presets` folder next to the module the type's entry point names: `wica_interaction/embodiments/naoqi/presets/sim-desktop.json` is `"naoqi:sim-desktop"`. The file's stem is the preset's name.

- **Found without importing the type's class.** The registry locates the folder from the entry point's module name with `importlib.util.find_spec`, which imports the module's parent packages and not the module itself. So a robot's presets resolve, and the check reports on them, on an install without the robot's extra; the bridge's own loader then refuses what it must ([session.md](session.md), "The registry").
- **For a class added from code** (`registry.add_embodiment`), the folder next to the class's own module.
- **A package of its own** ships presets the same way: a `presets` folder beside the module of its entry point, included in its wheel.
- **Named by where the body runs**: `robot`, `sim-desktop`, `sim-headless` for a robot, `laptop` for the computer.
- **What a preset is about**: where the body runs (the backend and its connection, the simulator's window and inputs, the computer's devices and its microphone's processing), and the switches the body's activatable parts need (streams, perception, face detection), so a file that activates them loads with no more said. It makes no choice for an app: no voice, no persona, no aliveness settings, nothing about what plays alone. Where a block it writes holds such a field (the face detector's `score_threshold` beside its `enabled`), the field is at its library's default, and the app's file sets its own.
- **Written out in full, to be read.** Every field of the blocks a preset is about is written, a default included: `streams.audio.channel: "front"` is in `naoqi:robot` even though it is the bridge's default. A person opens the preset and sees the whole setup it gives, not a diff against defaults written elsewhere. A block outside what the preset is about is not written at all.
- **A default written in a preset stops following its library.** A renamed or removed field is caught, since the tests parse every preset with its library's loader. A default the library changes is not: the preset keeps the old value until it is edited. That is the price of a preset that can be read; a preset's values are reviewed when its library's pin is raised.

| Type | Presets | Spec |
|---|---|---|
| `naoqi` | `robot`, `sim-desktop`, `sim-headless` | [naoqi-embodiment.md](naoqi-embodiment.md), "Presets" |
| `reachy` | `robot`, `sim-desktop`, `sim-headless` | [reachy-embodiment.md](reachy-embodiment.md), "Presets" |
| `computer` | `laptop` | [computer-embodiment.md](computer-embodiment.md), "Presets" |
| the capabilities, the external agents | none yet; `extends` takes a file | |

**A machine's own preset is a file.** The setup of one machine (a webcam index, a robot's address) lives in one file that every config on it extends:

```
~/wica/
├── naoqi-sim.json          the config run
├── presets/
│   └── my-mac.json         { "extends": "naoqi:sim-desktop", "bridge": { "sim": { "config": { "video_input": { "top": { "device": 1 } } } } } }
└── persona.md
```

`naoqi-sim.json` writes `"extends": "presets/my-mac.json"` in its `naoqi` block, and its own choices next to it. The block resolves in three steps, each changing only what it names: the built-in `naoqi:sim-desktop`, then `presets/my-mac.json` over it (the webcam becomes device 1), then the block's own fields.

**The templates are written on the presets**: each holds only what differs from them and from the types' defaults, and the configuration reference lists every field.

## Loading

```python
@dataclass
class WicaInteractionConfig:
    """What the lifecycle (system.py) is built from."""

    wica: WicaConfig
    # The activated body; `body.capabilities` the activated ones of its catalogue,
    # `body.slots` the slots it fills.
    body: BodyConfig
    # The class its `type` names; `embodiment()` constructs the body through it.
    body_type: type[Embodiment] | None = None
    # The activated definitions, in `activated` order, without those set aside.
    capabilities: Sequence[CapabilityDefinition]
    base_dir: str
    persona_file: str | None = None
    # The activated definitions the body's own capability of their type replaces at start.
    set_aside: tuple[str, ...] = ()
    # The other definitions that can run, in the file's order: held ready.
    ready: Sequence[CapabilityDefinition] = ()
    # The definitions that cannot run in this file, by name, with why.
    unavailable: Mapping[str, str] = {}
    # Each definition whose config extends, by place ("embodiments.naoqi"): its chain, nearest
    # first ("`extends`").
    extends: Mapping[str, tuple[str, ...]] = {}
    # Where the logs go: `logging` and each definition's `logs`, by component (specs/logging.md).
    logging: LoggingSettings = LoggingSettings()
    # The parts the check at launch found cannot run, with why, and those that follow from them;
    # those of them the file does not turn on (specs/setup.md).
    blocked: Mapping[str, str] = {}
    blocked_off: frozenset[str] = frozenset()
    # The starting body and its type as the file names them, when it is blocked: `body` is then
    # what stands in for it.
    start_blocked: tuple[str, str] | None = None

    @classmethod
    def from_dict(
        cls, data, *, base_dir=None, registry=None, source=None, activated=None
    ) -> WicaInteractionConfig: ...
    @classmethod
    def from_json(
        cls, text, *, base_dir=None, registry=None, source=None
    ) -> WicaInteractionConfig: ...
    @classmethod
    def from_json_file(
        cls, path, *, registry=None, activated=None
    ) -> WicaInteractionConfig: ...


@dataclass(frozen=True)
class CapabilityDefinition:
    name: str
    type: type[Capability]  # the capability class its `type` names
    settings: Any  # what the class's `parse` returned


def read_config_file(path: str) -> dict[str, Any]: ...
def config_problems(data: Mapping[str, Any], *, registry=None) -> list[str]: ...


# src/wica_interaction/extends.py
@dataclass(frozen=True)
class Resolved:
    # The document with every definition's `extends` merged and removed.
    data: dict[str, Any]
    # For each definition that extends: its dotted place ("embodiments.naoqi") and the chain,
    # nearest first ("presets/my-mac.json", "naoqi:sim-desktop").
    chains: Mapping[str, tuple[str, ...]]
    # Each `extends` that could not be resolved: its place and why. The definition keeps its
    # block as written, without `extends`.
    problems: Mapping[str, str]


def resolve_extends(
    data: Mapping[str, Any], *, base_dir: str, registry=None
) -> Resolved: ...
```

**Three loaders, as in every config of the family.** WICA, tts-engine, asr-engine and the bridge each load their config with `from_dict` (a parsed document), `from_json` (a JSON string) and `from_json_file` (a file); this config does the same:

- **`from_json_file(path)`** reads the file with `read_config_file` and calls `from_dict` with the file's directory as `base_dir` and the path as `source`. The entry point calls it ([app.md](app.md), "Wiring and lifecycle").
- **`from_json(text)`** parses the string (a key written twice refused, as for a file) and calls `from_dict`.
- **`from_dict(data)`** builds the config. A document has no location of its own, so `base_dir` locates its relative paths (the working directory when `None`), and `source` names it in error messages (`"<config>"` when `None`). `registry` is where each `type` finds its class: the installed one when `None`, else the one given, which a test fills with its scripted classes and an app with a class of its own ([session.md](session.md), "The registry").

`from_dict`, in order:

0. **`extends`** (`resolve_extends`): each definition's `config` merged over what its `extends` names ("`extends`"), its relative paths located against `base_dir`. The first unresolved `extends` raises a `ValueError`, at its place. Everything below reads the resolved document. A definition that is not an object, or a `config` that is not one, is left as it is for the shape to refuse.
1. **The shape** (`config_problems`): an unknown or old-shape key, and every rule above that needs no library, raise a `ValueError` carrying the first.
2. **`wica`** → `WicaConfig.from_dict(data["wica"], base_dir=base_dir)`.
3. **The body**: its class looked up in the registry, which loads it **then**, and its `parse(name, config, devices=…, capabilities=…, path=…)` returns the body's config.
4. **Each definition**, activated or not, in the file's order: its class looked up in the registry, then `parse(config, ParseContext(path, body))`. One not activated that cannot run here is unavailable; the others are ready. Of the activated ones, one whose type the body's own list activates is set aside after that; for the others, each needed slot is checked against `body.slots`, and each capability the class `requires` must be activated.

`activated=` (a mapping for `from_dict`, a file's path for `from_json_file`) replaces the document's `activated` block whole: an activation file ([activation.md](activation.md), "Activation in a file of its own").

`blocked=` (the loaders and `config_report`) names the parts the check at launch found this machine cannot run, with why; to them the loader adds each part whose class is installed but cannot be loaded (`Registry.unloadable`), with its import error, ([setup.md](setup.md), "The check at launch"). They are taken out of the resolved document before step 1, so a class whose extra is missing is never looked up: a capability definition and a body other than the starting one become unavailable, a body's own capability loses its block and its place in the body's list, the external agent is removed and `wica`'s block emptied, and the starting body is stood in for by a computer with no device. **Nothing that follows from it refuses the file**: a definition left with no body that can run it, or whose required capability was taken out, is suspended or unavailable with that reason. `WicaInteractionConfig.blocked` holds them, with what follows (an external agent whose body is blocked), and `blocked_off` those the file does not turn on.

`read_config_file(path)` reads and JSON-parses a file; it raises `ValueError` if the file is missing, unreadable, not valid JSON (a key twice in one object included), or not a JSON object.

**One error type.** Everything the loaders raise for a bad document is a `ValueError`, so `run_app` has a single thing to catch to open in degraded mode ([app.md](app.md), "Degraded start"). WICA's, tts-engine's and the bridge's `ConfigError` all subclass `ValueError`, the ASR loader raises `ValueError` directly, and the app's own parsers raise it too. A capability class's `parse` must raise `ValueError` as well; anything else it raises is wrapped into one naming the definition. Field-level errors keep their owner's message.

**Why `base_dir`:** the directory relative paths are located against is passed to WICA's loader, so loading stays a pure composition with nothing written to disk; the app locates `persona_file` against the same directory.

**A host's own file.** An app with a config of its own holds this config whole under a section, `wica_interaction`, next to its own (a game's `game`). It reads its file with `read_config_file`, loads its section with `WicaInteractionConfig.from_dict(document["wica_interaction"], base_dir=<its file's directory>, source="<its file>: wica_interaction")`, and parses the rest itself. WICA Interaction never sees the host's sections. The pieces it can use are public: the three loaders with `registry`, `read_config_file`, `config_problems`, the body config classes, `Capability` with its config path (`parse`, `from_definition`), and `Session.from_config`, which builds what the loaded section describes ([session.md](session.md), "A session from a config").

## Secrets stay referenced, never stored

Each block keeps the secret hygiene its library prescribes: an `api_key_env` naming an environment variable, never a literal key. The committed `examples/configs/computer.json`, `examples/configs/reachy.json` and `examples/configs/naoqi.json` are safe to commit and are **templates**, one per body: copy one to a git-ignored `*.local.json` and adapt it. A missing variable surfaces as that library's own error at build time (WICA raises `MissingSecretError` at `Wica.init`; the ASR and TTS modules raise when they resolve their key; the bridge records a voice build failure as `synthesizer_error`). The app catches each separately and reports what to set ([app.md](app.md), "Degraded start").

## Relies on the owners' `from_dict`

This composition rests on each library exposing a `from_dict` constructor that runs the same validation as its file loader. All do, and none reads an environment variable or a file at construction, so loading succeeds with keys unset. `ReachyMiniConfig.from_dict` imports `reachy_mini` lazily to validate `robot` keys; that is a load-time cost of a robot's file only.

## Testing

`tests/test_config.py` (the file as a whole) and each body's `tests/<body>/test_config.py` (its config), all through `WicaInteractionConfig.from_json_file` or the body's `from_definition`:

- `read_config_file`: a missing file, invalid JSON, a key written twice, a non-object document each raise `ValueError` naming the path.
- The three loaders build the same config from a file, its text and its parsed document, relative paths resolved against the file's directory or the given `base_dir`; a host's section names the `source` it gives; `from_json` refuses a key written twice.
- The shape: a missing or `null` `wica`, an unknown key, an old-shape key (the message names the new place), `embodiments` without `activated`, two embodiments, a definition without `type`, with a key beside `type` and `config`, or with a `config` that is not an object, an `activated.embodiment` that is not an object or names another, a body capability outside the catalogue or named twice, a name in `activated.capabilities` that is not defined or is named twice, two activated definitions of one type, `page` defined, an unknown capability type or body type (the installed ones named), a slot a definition needs that the body does not fill: each refused with its reason; a definition of the type of an activated body capability is set aside and listed; `config_problems` names every broken rule.
- `wica` alone loads as the computer with no capability and no persona; a relative `persona_file` resolves against the file's directory, unread; a `persona_file` that is not a non-empty string, or a persona in `wica`'s block, is refused; keys unset do not fail the load.
- The activated definitions load in the order of `activated.capabilities`, and only they: an unactivated definition with a broken `config` does not fail the load; a definition may share a name with a body capability.
- A body whose class cannot be loaded is blocked, its reason naming the extra, and the file loads, the body stood in for when it is the starting one; a computer file never touches it; body classes are found by entry point, the app's own two by name through the installed package's metadata.
- A capability class's `parse` raising something other than `ValueError` surfaces as a `ValueError` naming the definition.
- Each committed template loads, and so does each end-to-end config.
- `tests/test_extends.py`, through `resolve_extends` and the loaders:
  - the merge: objects key by key at every depth, lists and scalars replaced, `null` kept over a value, an object replaced by a scalar and the reverse, `extends` removed from the result;
  - a file relative to the config, a file relative to the file that extends it, an absolute path; a preset found by type and name; a file extending a preset; a chain of three resolved in order;
  - refused, each at `<where>.config.extends` with its reason: a value that is neither form, a missing file, a file that is not JSON or not an object, a preset of another type, an unknown preset (the type's presets named), a type that ships none, a preset extending a file, a loop (the chain named);
  - a definition of each kind (a body, a capability, the agent) extends; `wica` and the top level do not (an `extends` there is an unknown key);
  - a problem the type's `parse` raises on a resolved block names its chain;
  - the presets of a type whose class cannot be imported are still found (a registry whose entry point names a module that raises on import);
  - the loader, the check and `--resolved` see the same resolved document.

## Open questions

1. **A single shared `api_key_env` per provider.** The blocks name their keys independently; whether to allow one top-level key reference shared across them is deferred.
2. **Which document a field came from.** A problem names the whole chain of the block it is in, not the document that set the faulty field. Tracing each field to its document means following the owner's error paths, which each library writes its own way. Deferred until a chain longer than two makes the chain hard to read.
3. **`extends` for a whole file**, at the top level. Left out: one file extending another moves the persona, the agent and what is activated out of sight. A machine's setup is per body, which a definition's `extends` covers.
