# An embodiment of your own

An embodiment is the agent's body: it holds devices, connects the hardware, and may bring capabilities only it can provide ([what an embodiment is](../../architecture/embodiments.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## A whole example

The front door as a body, in one file you can run: [examples/front_door/embodiment.py](../../../examples/front_door/embodiment.py). It has two devices, each of a kind of its own, and brings one capability: its screen as the agent's voice.

```
uv run python examples/front_door/embodiment.py
```

It all happens in the terminal: Enter rings the bell, a typed line is what you say, and the agent's replies show on the door's screen.

**The devices.** A kind is a class of your own. Nothing is registered: the embodiment and the capability import the same class.

<!-- from examples/front_door/embodiment.py -->
```python
class ButtonDevice(Device):
    """A kind of device of our own: a button. Your driver calls `press`; `wait` blocks until then."""

    def __init__(self) -> None:
        self._pressed = threading.Event()

    def press(self) -> None:
        self._pressed.set()

    def wait(self) -> None:
        self._pressed.wait()
        self._pressed.clear()


class ScreenDevice(Device):
    """Another kind: a small screen that shows a line of text. Here, the terminal."""

    def show(self, text: str) -> None:
        print(f"[screen] {text}")
```

**The embodiment** fills its slots in the constructor, with no I/O there. `connect` and `disconnect` start and stop your hardware; a raise from `connect` means "no body", as one line in `session.missing`.

<!-- from examples/front_door/embodiment.py -->
```python
class DoorEmbodiment(Embodiment):
    """The front door: a bell and a screen, and the screen as the agent's voice."""

    def __init__(self) -> None:
        super().__init__("front door")
        # Fill the slots: a name of your choice, and a device. No I/O here.
        self.add_device("bell", ButtonDevice())
        self.add_device("screen", ScreenDevice())

    async def connect(self) -> None:
        # Start your hardware here: a raise means "no body". Then add what only this body can
        # give the agent.
        self.add_capability(ScreenCapability(self.device("screen", ScreenDevice)))

    async def disconnect(self) -> None:
        """Stop your hardware here."""
```

**The session**, built from code: enter the body, build the agent, add the body's own capabilities, then the others over its devices.

<!-- from examples/front_door/embodiment.py -->
```python
body = DoorEmbodiment()
session = Session()
session.enter(body)  # connects the body and opens its devices
session.init_agent(config.wica, persona=PERSONA)
for capability in body.capabilities():  # the body's own: the screen
    session.add(capability)
# A capability takes a device, not the body: the same class as in front_door.py.
bell = body.device("bell", ButtonDevice)
session.add(FrontDoorCapability(wait_for_ring=bell.wait))
```

`Embodiment("my rig")`, with devices added, is enough when the body has nothing of its own to connect. A device belongs to its embodiment: it is opened when the embodiment is entered and closed when it is left.

## Its own capabilities

What only your embodiment can give the agent (a robot's moves, what its sensors perceive, its voice) is a capability the embodiment adds itself, with `self.add_capability(…)` in `connect`. `capabilities()` then lists it, and the session adds it like any other. In the example it is the screen, as the agent's output Command:

<!-- from examples/front_door/embodiment.py -->
```python
class ScreenCapability(Capability):
    """The door's own capability: its screen as the agent's voice (the output Command)."""

    def __init__(self, screen: ScreenDevice) -> None:
        self.screen = screen
        super().__init__(
            "screen",
            "The screen by the door, where the agent's replies show",
            output=self.say,
            instructions=SCREEN_INSTRUCTIONS,
        )

    async def say(self, text: OutputStream) -> str:
        """Your replies to the person: shown as text on the screen by the door."""
        self.screen.show(await text.read())
        return "OK"
```

The three embodiments of this repository do exactly that: [the Reachy Mini](../../architecture/embodiments.md#example-the-reachy-mini) adds `speech`, `robot_control`, `people` and `tracking`.

## A device of an existing kind

To use the capabilities that exist (`hearing`, `hand_signs`, `speech`), fill the slots they ask for with a device of the kind they ask for: `MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`.

Subclass the kind and add it to a body before the body is entered:

```python
class DepthCameraDevice(CameraDevice):
    def feed(self, *, fps: float) -> CameraFeed: ...


body = config.embodiment()  # the body the config describes, not entered yet
body.remove_device("camera")  # replacing is removing, then adding
body.add_device("camera", DepthCameraDevice())
session = Session.from_config(config, embodiment=body)
```

## A kind of device of your own

A kind is a class: subclass `Device`, name it `…Device`, and give it the methods your capability calls. Nothing is registered: the device and the capability import the same class.

```python
class LidarDevice(Device):
    def scan(self) -> list[float]: ...


body.add_device("lidar", MyLidarDevice())  # a subclass of LidarDevice
session.add(MappingCapability(body.device("lidar", LidarDevice)))
```

## Named by a config file

Set `type_name`, list the devices it has in `fills` (a config activates the ones to fill), and implement `parse` and `from_config`. Then declare it as an entry point, and a config can say `"type": "yours"` ([the registry](../library.md#the-registry-your-types-in-a-config)).
