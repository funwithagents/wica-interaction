# An embodiment of your own

An embodiment is the agent's body: it holds devices, connects the hardware, and may bring capabilities only it can provide ([what an embodiment is](../../architecture/embodiments.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## A whole example

A front door with a bell: an embodiment, a kind of device of its own, and a capability built over that device. The keyboard stands in for the button's driver.

```python
from collections.abc import Callable

from wica import TextPart
from wica.config import WicaConfig

from wica_interaction import Capability, Device, Embodiment, InputEntry, Session


class ButtonDevice(Device):
    """A kind of device of our own: a button that calls back when it is pressed."""

    def __init__(self) -> None:
        self.on_press: Callable[[], None] = lambda: None

    def press(self) -> None:  # your driver calls this; here, the keyboard does
        self.on_press()


class DoorEmbodiment(Embodiment):
    """A body with one device: the bell button of the front door."""

    def __init__(self) -> None:
        super().__init__("front door")
        self.add_device("bell", ButtonDevice())

    async def connect(self) -> None: ...  # start your hardware here

    async def disconnect(self) -> None: ...


class DoorbellCapability(Capability):
    """Built over a button device, whatever body holds it."""

    def __init__(self, button: ButtonDevice) -> None:
        self.button = button
        super().__init__(
            "doorbell",
            "The bell of the front door",
            entries=[
                InputEntry(
                    "door_event",
                    str,
                    lambda value, _: [TextPart(value)] if value else [],
                    triggers_llm_call=True,
                )
            ],
            instructions="## The front door\n\nWhen `door_event` says someone rang, tell the person.",
            producer=self,
        )

    async def start(self, deliver) -> None:
        self.button.on_press = lambda: deliver(
            "door_event", "Someone is ringing the doorbell."
        )

    async def stop(self) -> None:
        self.button.on_press = lambda: None


body = DoorEmbodiment()
session = Session()
print("enter", session.enter(body))
print(
    "agent",
    session.init_agent(WicaConfig.from_dict({...}), persona="You are the house."),
)
print("add", session.add(DoorbellCapability(body.device("bell", ButtonDevice))))
session.start()
while input("Enter rings the doorbell, q quits: ") != "q":
    body.device("bell", ButtonDevice).press()
session.close()
```

- **The embodiment** fills its slots in the constructor, with no I/O there. `connect` and `disconnect` start and stop your SDK; a raise from `connect` means "no body", as one line in `session.missing`.
- **The device** is a class of your own. Nothing is registered: the embodiment and the capability import the same class.
- **The capability** takes the device, not the embodiment, so it would run in any other embodiment that has a `ButtonDevice`.
- **`Embodiment("my rig")`**, with devices added, is enough when the body has nothing of its own to connect.

A device belongs to its embodiment: it is opened when the embodiment is entered and closed when it is left.

## Its own capabilities

What only your embodiment can give the agent (a robot's moves, what its sensors perceive) is a capability the embodiment adds itself, with `self.add_capability(…)` in `connect`. `capabilities()` then lists it, and the session adds it like any other. The three embodiments of this repository do exactly that: [the Reachy Mini](../../architecture/embodiments.md#example-the-reachy-mini) adds `speech`, `robot_control`, `people` and `tracking`.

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
