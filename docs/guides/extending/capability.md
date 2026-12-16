# A capability of your own

A capability gives the agent one thing it can perceive or do: World entries, Commands, the instructions to use them, and what feeds the entries ([what a capability is](../../architecture/capabilities.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## The shortest one

No subclass: build a `Capability` from its parts. This one is a front door. The agent perceives the bell, and can open the lock.

```python
from wica import TextPart

from wica_interaction import Capability, InputEntry, Session, WicaInteractionConfig


def open_door() -> str:
    """Unlock the front door."""
    return "The door is open."


doorbell = Capability(
    "doorbell",
    "The front door: its bell and its lock",
    # What the agent perceives: an entry that wakes it when it changes.
    entries=[
        InputEntry(
            "door_event",
            str,
            lambda value, _: [TextPart(value)] if value else [],
            triggers_llm_call=True,
        )
    ],
    # What the agent can do.
    commands=[open_door],
    # How to use both: a section of its prompt.
    instructions="## The front door\n\nWhen `door_event` says someone rang, tell the person and ask whether to open. Call `open_door` only when they say yes.",
)

config = WicaInteractionConfig.from_json_file("examples/configs/computer.json")
session = Session.from_config(config)  # the embodiment, hearing, the voice, hand signs
session.add(doorbell)
session.start()
while input("Enter rings the doorbell, q quits: ") != "q":
    session.wica.world.update("door_event", "Someone is ringing the doorbell.")
session.close()
```

| Part | What to know |
|---|---|
| `InputEntry` | A key, a type, and a function that renders the value for the model as content parts (`TextPart`, `ImagePart`); an empty list renders nothing. `triggers_llm_call=True` makes a change wake the agent; `ttl` makes the value expire |
| `commands` | Plain functions, sync or async. The name, the signature and the docstring are what the model reads |
| `instructions` | Markdown, added to the prompt as one section, and removed with the capability |

## With a producer

Here the program writes the entry itself. A capability that reads hardware does it from a **producer**: an object with `start(deliver)` and `stop()`, started when the session starts. `deliver(key, value)` writes one of the capability's own entries.

Subclass `Capability`, build your parts in the constructor, keep them as attributes for your page to read, and pass the agent-facing ones to `super().__init__`. Name the class `…Capability`. [An embodiment of your own](embodiment.md#a-whole-example) has a complete one, built over a device.

- **An entry the model does not need.** Declare it with `include_in_prompt=False`: it is a World entry your parts read and write, and it never reaches the prompt.
- **Build it once the session holds what it needs**, such as `session.wica.world` or a Command of the robot's.

## Over a device

A capability that needs hardware takes a device, never an embodiment: `HearingCapability(config, microphone=body.device("microphone", MicrophoneDevice))`. It then runs in every embodiment that has that device ([devices](../../architecture/devices.md)).

## Written for one embodiment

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

## Named by a config file

Set `type_name`, say which slots it needs (`needs = {"camera": CameraDevice}`), and implement the classmethods `parse` (check the settings) and `from_definition` (build from them, taking each device with `context.device(slot, kind)`, ending in your constructor); `prepare` too if something must happen on the main thread before the embodiment is entered. Then declare it as an entry point, and a config can say `"type": "yours"` ([the registry](../library.md#the-registry-your-types-in-a-config)).
