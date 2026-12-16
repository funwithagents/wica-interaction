# Using WICA Interaction as a library

WICA Interaction is an app, and also a library: another program can take its bodies and its capabilities, put them around a WICA agent, and show its own page. This page is for whoever writes such a program. [../architecture.md](../architecture.md) shows how the pieces fit, in diagrams. The design, with every guarantee, is in [specs/session.md](../../specs/session.md) and [specs/device.md](../../specs/device.md).

## The pieces

| Piece | What it is | Import |
|---|---|---|
| `Session` | The assembly: a body, the capabilities added to it and the agent, on one loop it owns | `wica_interaction` |
| `Embodiment` | A body: its devices by slot (`microphone`, `camera`, `speaker`…), and the capabilities only it can provide. `ComputerEmbodiment`, `ReachyEmbodiment` and `NaoqiEmbodiment` are three; `Embodiment("my rig")` is an empty one | `wica_interaction`; `wica_interaction.embodiments.computer`, `wica_interaction.embodiments.reachy`, `wica_interaction.embodiments.naoqi` |
| `Device` | One piece of hardware, of a kind: `MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`, or a kind of your own | `wica_interaction` |
| `Capability` | One package of what the agent needs for one thing: World entries, Commands, the instructions that teach them, a producer that feeds the entries. Use it directly for a simple one, or subclass it | `wica_interaction` |
| `HearingCapability` | Speech in: the recognizer over a microphone device, `speech_input`, the dictation Commands; its `bridge` and `mic` (the mute) for your page | `wica_interaction.capabilities.hearing` |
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
page = PageCapability(has_output=session.output is not None)
session.add(page)
session.start()
# … your page: session.find(HearingCapability).bridge.display_text, page.submit(text),
#   session.embodiment.view(), session.wica (its events, its World), session.missing …
session.close()
```

- **`Session.from_config` adds what the config names and nothing else.** The page's capability and your own are yours to add, before `start()`.
- **If your program has a config of its own**, hold this one whole under a `wica_interaction` section next to yours, read your file with `read_config_file` (from `wica_interaction.config`), and load the section with `WicaInteractionConfig.from_dict(document["wica_interaction"], base_dir=<your file's folder>, source="<your file>: wica_interaction")`. It is checked by WICA Interaction's rules.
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
session.add(PageCapability(has_output=session.output is not None))
session.start()
```

- **Order.** Enter the body, build the agent, then add the capabilities. A body's own capabilities come from `body.capabilities()`. A capability that needs another (`tracking` needs `people`) is added after it.
- **A capability takes its device, not the body.** `body.device(slot, kind)` returns the device in a slot, checked to be of that kind, and says what is missing otherwise.
- **What can fail.** A body that cannot be entered, a device that fails to open, an agent whose key is unset, a capability whose Command name is already taken: each is one line in `session.missing`, and the rest comes up. Show those lines on your page.
- **Hand signs.** Call `HandSignsCapability.prepare()` before entering a robot: it imports the hand models' libraries on the main thread, where they load cleanly. `Session.from_config` does it for you.

## Your own capability

Subclass `Capability`: build your parts in the constructor, keep them as attributes, and pass your entries, Commands and instructions to `super().__init__`. Build it once the session holds what it needs, such as `session.wica.world` or a Command of the robot's emotions. Name it `…Capability`.

- **An entry the model does not need.** Declare it with `include_in_prompt=False`: it is a World entry your parts read and write, and it never reaches the prompt.
- **In a config file.** Set `type_name`, say which slots it needs (`needs = {"camera": CameraDevice}`), and implement the classmethods `parse` (check the settings) and `from_definition` (build from them, taking each device with `context.device(slot, kind)`, ending in your constructor); `prepare` too if something must happen on the main thread before the body is entered. A config can then name your type, once the registry knows it (below).

## A capability for one body

Some capabilities are written for one robot: they use what its own library offers, without you changing the robot's code. Say so on the class with `embodiment`, set to the body's type name, and add the capability to the body itself:

```python
class GreeterCapability(Capability):
    embodiment = "reachy"  # written for a Reachy Mini

    # reads the robot through its bridge
    def __init__(self, bridge: ReachyMiniBridge) -> None: ...


session.enter(body)
body.add_capability(GreeterCapability(body.bridge))
for capability in body.capabilities():  # the robot's own, then yours
    session.add(capability, section=f"reachy.{capability.name}")
```

- **The body holds it.** `body.add_capability` is the call the robot uses for its own capabilities, and `body.capabilities()` lists them all, yours after its own. What a body holds goes with it.
- **The wrong body refuses it.** A body of another type raises a `ValueError`, and so does a name the body already holds. A capability with no `embodiment` can be added to any body.
- **The robot's bridge is `body.bridge`**, readable before the body is entered. What the bridge only takes before it starts, such as a face detector of your own, is given to it then: `await body.bridge.set_face_detector(factory)` before `session.enter(body)`.
- **In a config file**, set `type_name` too and write the config path, as above. Take the body with `context.embodiment_of(ReachyEmbodiment)` in `from_definition`, and do what must happen before it connects in the classmethod `before_enter(settings, embodiment)`. A file that activates your capability with another body is refused when it loads. The session adds it to the body for you, and names its prompt section after the body.

## Your own hardware

**A device of an existing kind.** Subclass the kind and add it to a body before the body is entered:

```python
class DepthCameraDevice(CameraDevice):
    def feed(self, *, fps: float) -> CameraFeed: ...


body = config.embodiment()  # the body the config describes, not entered yet
body.remove_device("camera")  # replacing is removing, then adding
body.add_device("camera", DepthCameraDevice())
session = Session.from_config(config, embodiment=body)
```

**A kind of your own.** A kind is a class: subclass `Device`, name it `…Device`, and give it the methods your capability calls. Nothing is registered: the device and the capability import the same class.

```python
class LidarDevice(Device):
    def scan(self) -> list[float]: ...


body.add_device("lidar", MyLidarDevice())  # a subclass of LidarDevice
session.add(MappingCapability(body.device("lidar", LidarDevice)))
```

**A body of your own.** Subclass `Embodiment`: fill its slots in the constructor (no I/O there), write `connect` and `disconnect` (your SDK started and stopped; a raise from `connect` means "no body"), and add what only your body can give the agent with `self.add_capability(…)` in `connect` (`capabilities()` then lists it). `Embodiment("my rig")`, with devices added, is enough when the body has nothing of its own to connect. For a config to name it, set `type_name`, list the devices it has in `fills` (a config activates the ones to fill), and implement `parse` and `from_config`.

A device belongs to its body: it is opened when the body is entered and closed when it is left.

## An agent of your own

A session has one agent. It is WICA's own unless the config's `agent` block names another by type ([../reference/configuration.md](../reference/configuration.md#agent-an-external-agent)); `Session.from_config` then builds that one, and capabilities are added to it the same way.

To write one, subclass `ExternalAgent` (from `wica_interaction.external_agent`):

- **Set `type_name`** and implement the classmethods `parse` (check the settings) and `from_definition` (build it from an `ExternalAgentContext`: the `Wica` that owns the World, the body, the loop).
- **Say what it takes from the body.** `needs` returns the slots it reads or drives, and `stands_for` the capability types it does the job of: an agent that hears for itself needs the `microphone` and stands for `hearing`. A config that does not fit is refused when it loads.
- **Override the setup calls it supports**: `register_command`, `set_persona_prompt`, `add_prompt_section`, `set_output_command` and the others the session makes. One it leaves alone raises, and the capability that needed it is refused with its line in `session.missing`.
- **Write `start` and `stop`**, and read and write the World through the `Wica` it was given. That `Wica` has no agent of its own: it is the World, the loop and the Events the page reads.

The design is [specs/external-agent.md](../../specs/external-agent.md); the realtime agent is the worked example ([specs/realtime-agent.md](../../specs/realtime-agent.md)).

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
  registry.add_capability(MyGameCapability)  # under its type_name; add_embodiment and add_agent likewise
  config = WicaInteractionConfig.from_json_file("my.json", registry=registry)
  ```

- **A name two installed packages declare** is refused when a config uses it, naming both. Adding the one you want from code settles it; that is also how you replace a built-in type on purpose.

## Changing what the agent has while it runs

`add` works on a running session too: a capability added after `start()` is in the agent's next step. Taking one away, changing a body's devices once it is entered, changing agent, and moving the agent to another body are not offered yet. The realtime agent takes no new Command once it has started.
