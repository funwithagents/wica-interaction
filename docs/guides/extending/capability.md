# A capability of your own

A capability gives the agent one thing it can perceive or do: World entries, Commands, the instructions to use them, and what feeds the entries ([what a capability is](../../architecture/capabilities.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## A whole example

A front door. The capability watches the bell itself, keeps the agent informed of whether the door is open, and gives it two Commands.

```python
import threading
from datetime import timedelta

from wica import TextPart

from wica_interaction import Capability, InputEntry, Session, WicaInteractionConfig


def as_text(value, _):
    return [TextPart(value)] if value else []


class FrontDoorCapability(Capability):
    def __init__(self) -> None:
        super().__init__(
            "front_door",
            "The front door: its bell, its lock, and whether it is open",
            entries=[
                # A state the agent always knows. A change does not wake it.
                InputEntry("door_state", str, as_text),
                # An event: it wakes the agent, and lapses after 30 seconds.
                InputEntry(
                    "door_event",
                    str,
                    as_text,
                    triggers_llm_call=True,
                    ttl=timedelta(seconds=30),
                ),
            ],
            commands=[self.open_door, self.close_door],
            instructions="## The front door\n\n`door_state` says whether the door is open. When `door_event` says someone rang, tell the person and ask whether to open. Call `open_door` only on a yes, and `close_door` when asked or once the visitor is in.",
            producer=self,
        )

    # The producer: the capability's own perception, running while the agent runs.
    async def start(self, deliver) -> None:
        self.deliver = deliver  # writes one of this capability's entries
        deliver("door_state", "closed")
        threading.Thread(target=self.watch_bell, daemon=True).start()

    async def stop(self) -> None: ...

    def watch_bell(self) -> None:
        while True:  # the keyboard stands in for the bell's driver
            input("Press Enter to ring the doorbell.\n")
            self.deliver("door_event", "Someone is ringing the doorbell.")

    async def open_door(self) -> str:
        """Unlock and open the front door."""
        self.deliver("door_state", "open")
        return "The door is open."

    async def close_door(self) -> str:
        """Close and lock the front door."""
        self.deliver("door_state", "closed")
        return "The door is closed."


config = WicaInteractionConfig.from_json_file("examples/configs/computer.json")
session = Session.from_config(config)  # the embodiment, hearing, the voice, hand signs
session.add(FrontDoorCapability())
session.start()
try:
    threading.Event().wait()  # until Ctrl-C
except KeyboardInterrupt:
    session.close()
```

| Part | What to know |
|---|---|
| `InputEntry` | A key, a type, and a function that renders the value for the model as content parts (`TextPart`, `ImagePart`); an empty list renders nothing |
| a state (`door_state`) | In every prompt, so the agent always knows it. A change does not wake the agent |
| an event (`door_event`) | `triggers_llm_call=True`: a change wakes the agent. `ttl` makes the value lapse, so an old ring is not read as a new one |
| `commands` | Plain functions or methods, sync or async. The name, the signature and the docstring are what the model reads |
| `instructions` | Markdown, added to the prompt as one section, and removed with the capability |
| the producer | An object with `start(deliver)` and `stop()`, here the capability itself. It is started when the session starts. `deliver(key, value)` writes one of the capability's own entries, from any thread |

## Good to know

- **Name the class `…Capability`**, build your parts in the constructor, and keep them as attributes for your page to read.
- **An entry the model does not need.** Declare it with `include_in_prompt=False`: it is a World entry your parts read and write, and it never reaches the prompt.
- **No perception of its own?** A capability with only Commands, or only instructions, needs no subclass: `Capability("dice", "Roll a dice", commands=[roll_dice])`.
- **Build it once the session holds what it needs**, such as a Command of the robot's.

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
