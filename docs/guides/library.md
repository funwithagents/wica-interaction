# Using WICA Interaction as a library

WICA Interaction is an app, and also a library: another program can take its session, the embodiments and the capabilities it ships or your own, put them around a WICA agent, and show its own page. This page is for whoever writes such a program. [../architecture.md](../architecture.md) shows how the pieces fit, in diagrams. The design, with every guarantee, is in [specs/session.md](../../specs/session.md) and [specs/device.md](../../specs/device.md).

## The pieces

| Piece | What it is | Import |
|---|---|---|
| `Session` | The assembly: a body, the capabilities added to it and the agent, on one loop it owns | `wica_interaction` |
| `Embodiment` | A body: its devices by slot (`microphone`, `camera`, `speaker`…), and the capabilities only it can provide. `ComputerEmbodiment`, `ReachyEmbodiment` and `NaoqiEmbodiment` are three; `Embodiment("my rig")` is an empty one | `wica_interaction`; `wica_interaction.embodiments.computer`, `wica_interaction.embodiments.reachy`, `wica_interaction.embodiments.naoqi` |
| `Device` | One piece of hardware, of a kind: `MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`, or a kind of your own | `wica_interaction` |
| `Capability` | One package of what the agent needs for one thing: World entries, Commands, the instructions that teach them, a producer that feeds the entries. Use it directly for a simple one, or subclass it | `wica_interaction` |
| `HearingCapability` | Speech in: the recognizer over a microphone device, `speech_input`, the dictation Commands; its `bridge` for your page | `wica_interaction.capabilities.hearing` |
| `HandSignsCapability` | The hand signs a camera device sees, one entry per hand; its `gesture` for your page | `wica_interaction.capabilities.hand_signs` |
| `SpeechCapability` | A voice: a TTS engine playing through a speaker device, as the `say` output | `wica_interaction.capabilities.speech` |
| `PageCapability` | Typed text as `typed_input` (`submit`), and a text-only `say` when nothing else has a voice | `wica_interaction.capabilities.page` |
| `ExternalAgent` | An agent that is not WICA's own, in its place for the run. `RealtimeAgent` is one: a session on a realtime speech server | `wica_interaction.external_agent`; `wica_interaction.agents.realtime` |
| `Registry` | What is installed, by name: it turns a config's `type` into its class | `wica_interaction` |
| `WicaInteractionConfig` | A WICA Interaction config, loaded and checked | `wica_interaction` |

Every capability is an object of a `Capability` class: you build one with its constructor, keep it, and read its attributes. The session imports no UI. Your program builds its own page and reads what it needs from the capabilities it holds.

## From a config, in a few lines

The shortest way: describe the body and the capabilities in a config file ([../reference/configuration.md](../reference/configuration.md)), and let the session build what it names.

```python
from wica_interaction import Session, WicaInteractionConfig
from wica_interaction.capabilities.hearing import HearingCapability
from wica_interaction.capabilities.page import PageCapability

config = WicaInteractionConfig.from_json_file("my.json")
session = Session.from_config(
    config
)  # the body entered, its capabilities built and added
session.add(MyGameCapability(session.wica.world))  # your own, on top
page = PageCapability()
session.add(page)
session.start()
# … your page: session.find(HearingCapability).bridge.display_text, page.submit(text),
#   session.embodiment.view(), session.wica (its events, its World), session.missing …
session.close()
```

- **`Session.from_config` adds what the config names and nothing else.** The page's capability and your own are yours to add, before `start()`.
- **If your program has a config of its own**, hold this one whole under a `wica_interaction` section next to yours, read your file with `read_config_file` (from `wica_interaction.config`), and load the section with `WicaInteractionConfig.from_dict(document["wica_interaction"], base_dir=<your file's folder>, source="<your file>: wica_interaction")`. It is checked by WICA Interaction's rules.
- **Mute the microphone** with `session.mute(True)`: whatever listens to the body's microphone hears silence, on every body. `session.muted` says whether it is, `session.can_mute` whether the body in use has a microphone, for a button.
- **A capability you did not build** is found by its class: `session.find(HearingCapability)`, `session.find(PeopleCapability)`.

## From code, piece by piece

Nothing needs a config. Build the body, enter it, build the agent, then add each capability over the device it needs:

```python
from asr_engine.config import ASREngineConfig
from tts_engine.config import TTSEngineConfig
from wica.config import WicaConfig

from wica_interaction import MicrophoneDevice, Session, SpeakerDevice
from wica_interaction.capabilities.hearing import HearingCapability
from wica_interaction.capabilities.page import PageCapability
from wica_interaction.capabilities.speech import SpeechCapability
from wica_interaction.embodiments.computer import ComputerEmbodiment

body = ComputerEmbodiment.from_config(
    ComputerEmbodiment.parse(
        "laptop",
        {},
        devices=("microphone", "speaker"),
        capabilities=(),
        path="my-app",
    )
)
session = Session()
session.enter(body)  # False, and a line in session.missing, when it cannot be entered
session.init_agent(WicaConfig.from_dict({...}), persona="You are a friendly host.")
session.add(
    SpeechCapability(
        TTSEngineConfig.from_dict({"module": {"type": "phonon", "voice": "Miles"}}),
        speaker=body.device("speaker", SpeakerDevice),
    )
)
session.add(
    HearingCapability(
        ASREngineConfig.from_dict({"module": {"type": "deepgram-v2"}}),
        microphone=body.device("microphone", MicrophoneDevice),
    )
)
session.add(PageCapability())
session.start()
```

- **Order.** Enter the body, build the agent, then add the capabilities. A body's own capabilities come from `body.capabilities()`. A capability that needs another (`tracking` needs `people`) is added after it.
- **A capability takes its device, not the body.** `body.device(slot, kind)` returns the device in a slot, checked to be of that kind, and says what is missing otherwise.
- **What can fail.** A body that cannot be entered, a device that fails to open, an agent whose key is unset, a capability whose Command name is already taken: each is one line in `session.missing`, and the rest comes up. Show those lines on your page.

## Your own elements

Each has its page, with a complete example:

| To write | Read |
|---|---|
| a capability: something the agent perceives or does | [extending/capability.md](extending/capability.md) |
| an embodiment, and its devices | [extending/embodiment.md](extending/embodiment.md) |
| an agent that is not WICA's own | [extending/agent.md](extending/agent.md) |

WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## The registry: your types in a config

A config names a type by a word (`"type": "hearing"`); the registry is what turns the word into a class. `Registry.installed()` holds what the installed packages declare, as Python entry points:

```toml
# your package's pyproject.toml
[project.entry-points."wica_interaction.capabilities"]
acme_mapping = "acme_robot.mapping:MappingCapability"

[project.entry-points."wica_interaction.embodiments"]
acme_arm = "acme_robot.arm:ArmEmbodiment"

[project.entry-points."wica_interaction.agents"]
acme_voice = "acme_robot.voice:VoiceAgent"
```

Installing your package is then all it takes for a config to say `"type": "acme_mapping"`.

- **Start your type names with your package's** (`acme_mapping`): the short names (`hearing`, `speech`, `computer`, `realtime`) are WICA Interaction's own.
- **A class no package declares** (one written in your app's own code) is added from code, and the loader given that registry:

  ```python
  registry = Registry.installed()
  # under its type_name; add_embodiment and add_agent likewise
  registry.add_capability(MyGameCapability)
  config = WicaInteractionConfig.from_json_file("my.json", registry=registry)
  ```

- **A name two installed packages declare** is refused when a config uses it, naming both. Adding the one you want from code settles it; that is also how you replace a built-in type on purpose.

## Changing what the agent has while it runs

A session holds each capability either **activated** (on the agent) or **ready** (built, off). `add(capability, activated=False)` holds one ready; `activate(name)` and `deactivate(name)` turn it on and off while the session runs, its Commands, entries, section and producer with it; `remove(name)` forgets it. The name is the one the session gives it: its section's name (`reachy.speech` for the robot's voice). A refusal is not an exception: the call returns an `Outcome` whose `message` says why, one sentence the person or the model can read.

```python
session.add(
    HandSignsCapability(camera=body.device("camera", CameraDevice)), activated=False
)
session.start()
...
outcome = session.activate("hand_signs", by="person")
if not outcome.done:
    print(
        outcome.message
    )  # "hand_signs needs …", "… is on and is a hand_signs too; turn it off first"
session.on_change(lambda change: print(change.name, change.activated, change.by))
```

Every change runs on the session's loop, one at a time. From a Command, which runs on that loop, await `aactivate`, `adeactivate`, `aadd` or `aremove`; the plain calls would block the loop, and raise saying so. `session.held` lists what is held and its state, `session.unavailable` what could not be built and why. A capability whose `refuses_deactivation()` returns a sentence stays on (`hearing` during a dictation), unless `force=True`. The page's text-only voice is a fallback: the session uses it while no capability with a voice is on.

From a config, `Session.from_config` holds everything the file lists, activated or ready, and `self_setup` gives the agent the two Commands ([turning-capabilities-on-and-off.md](turning-capabilities-on-and-off.md)). Changing a body's devices once it is entered, and changing agent, are not offered yet.

## Switching the agent's body

A session can hold several bodies, one of them the agent's at a time. Each is held under a name, with its part of the persona; the first one entered is the agent's body, the others are entered only when they are made ready.

```python
session = Session()
session.add_embodiment("laptop", laptop, persona="Your body is this laptop.")
session.add_embodiment("robot", robot, persona="Your body is a small robot.")
session.enter(laptop)
session.init_agent(wica_config, persona="You are Wica.")
session.add(
    HearingCapability(
        asr_config, microphone=laptop.device("microphone", MicrophoneDevice)
    )
)
session.start()
...
plan = session.plan_embodiment_switch("robot")  # what would change; nothing changes
outcome = session.switch_embodiment("robot", by="person")
print(outcome.message)  # "Your body is now robot. On: robot.speech, …, hearing."
```

`switch_embodiment` makes the body ready if it is not (`prepare_embodiment`), computes the plan, waits until none of the Commands it would disturb is running (`wait_s`, 10 s by default; past it the switch is refused and nothing changed; `force=True` cancels them instead), then deactivates the old body and activates the new one at once. The old body's own capabilities go off with it and the new body's come on; a capability that belongs to no body and reads a device is **rebound** to the new body's device, the same object; one that cannot run with the new body is **suspended**, and comes back on with a body where it can. `session.bodies` lists the bodies and their states, `on_embodiment_switch` tells you of each switch. A capability that reads a device changes body through its class's `rebind` when it has one; without, the session builds it again from its definition, under the same name, and what it held is lost; one added in code with neither cannot change body and is suspended. An external agent that reads a device changes body through `change_embodiment`, or is built again and started again without it, what it held lost (a server's history). Both are optional; implementing them is how a class keeps its state across a switch. A body may define `description`, `on_activation` and `on_deactivation` ([switching-bodies.md](switching-bodies.md)).
