# A capability of your own

A capability gives the agent one thing it can perceive or do: World entries, Commands, the instructions to use them, and what feeds the entries ([what a capability is](../../architecture/capabilities.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## A whole example

A front door: [examples/front_door/capability.py](../../../examples/front_door/capability.py). The capability watches the bell itself, keeps the agent informed of whether the door is open, and gives it two Commands. Run it in the door's own embodiment, from the terminal:

```
uv run python examples/front_door/main.py
```

Its constructor declares every part:

<!-- from examples/front_door/capability.py -->
```python
class FrontDoorCapability(Capability):
    """The front door: its bell, its lock, and whether it is open.

    *wait_for_ring* is the bell's driver: a function that blocks until the bell rings."""

    def __init__(self, wait_for_ring: Callable[[], None]) -> None:
        self.wait_for_ring = wait_for_ring
        self.watching = False
        super().__init__(
            "front_door",
            "The front door: its bell, its lock, and whether it is open",
            entries=[
                # A state: in every prompt, so the agent always knows it. A change does not wake it.
                InputEntry("door_state", str, as_text),
                # An event: a change wakes the agent. It lapses after 30 seconds, so an old ring
                # is not read as a new one.
                InputEntry(
                    "door_event",
                    str,
                    as_text,
                    triggers_llm_call=True,
                    ttl=timedelta(seconds=30),
                ),
            ],
            # What the agent can do.
            commands=[self.open_door, self.close_door],
            # How to use all of it: one section of the agent's prompt.
            instructions=INSTRUCTIONS,
            # What writes the entries while the agent runs: this object, below.
            producer=self,
        )
```

The producer is the capability's own perception. The session calls `start` when it starts, and hands it `deliver`:

<!-- from examples/front_door/capability.py -->
```python
async def start(self, deliver: Deliver) -> None:
    """Called when the session starts. *deliver* writes one of this capability's entries."""
    self.deliver = deliver
    deliver("door_state", "closed")
    self.watching = True
    threading.Thread(target=self.watch_bell, daemon=True).start()


# ...


def watch_bell(self) -> None:
    while True:
        self.wait_for_ring()
        if not self.watching:
            return
        self.deliver("door_event", "Someone is ringing the doorbell.")
```

A Command is a method. It acts, keeps the state true, and returns what the model reads as the result:

<!-- from examples/front_door/capability.py -->
```python
async def open_door(self) -> str:
    """Unlock and open the front door."""
    self.deliver("door_state", "open")
    return "The door is open."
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

A capability that needs hardware takes a device, never an embodiment: `HearingCapability(config, microphone=body.device("microphone", MicrophoneDevice))`. It then runs in every embodiment that has that device ([devices](../../architecture/devices.md)). The front door does the same with its bell: [an embodiment of your own](embodiment.md) runs this capability over the door's button device.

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

Set `type_name`, say which slots it needs (`needs = {"camera": CameraDevice}`), and implement the classmethods `parse` (check the settings) and `from_definition` (build from them, taking each device with `context.device(slot, kind)`, ending in your constructor); `prepare` too if something must happen on the main thread before the embodiment is entered. Its own package's lines carry its name and show at INFO with nothing to declare. Name the libraries it drives in `loggers`, each with its default level (`{"acme_arm": logging.INFO}`, a chatty one at `logging.WARNING`), for theirs to do the same ([specs/logging.md](../../../specs/logging.md), "The levels"). Then declare it as an entry point, and a config can say `"type": "yours"` ([the registry](../library.md#the-registry-your-types-in-a-config)).
