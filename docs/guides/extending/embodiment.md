# An embodiment of your own

An embodiment is the agent's body: it holds devices, connects the hardware, and may bring capabilities only it can provide ([what an embodiment is](../../architecture/embodiments.md)). WICA Interaction runs any capability, embodiment, device or agent that an installed package declares. The ones in this repository are built the same way as yours would be: they are the reference ones, and examples to copy.

## A whole example

The front door as a body: [examples/front_door/embodiment.py](../../../examples/front_door/embodiment.py). It has one device, of a kind of its own, and brings the [front-door capability](capability.md) itself.

```
uv run python examples/front_door/main.py
```

It all happens in the terminal: Enter rings the bell, a typed line is what you say, and the agent's replies are printed.

**The device.** A kind is a class of your own. Nothing is registered: the embodiment and the capability import the same class.

<!-- from examples/front_door/embodiment.py -->
```python
class BellDevice(Device):
    """A kind of device of our own: the bell. Your driver calls `press`; `wait` blocks until then."""

    def __init__(self) -> None:
        self._pressed = threading.Event()

    def press(self) -> None:
        self._pressed.set()

    def wait(self) -> None:
        self._pressed.wait()
        self._pressed.clear()
```

**The embodiment** fills its slots in the constructor, with no I/O there. `connect` and `disconnect` open and close your hardware; a raise from `connect` means "no body", as one line in `session.missing`. What should run only while the body is the agent's (a stream, a behaviour) goes in `start` and `stop`, which do nothing by default; a raise from `start` is "no body" too.

<!-- from examples/front_door/embodiment.py -->
```python
class DoorEmbodiment(Embodiment):
    """The front door: its bell, and the capability that gives the door to the agent."""

    def __init__(self) -> None:
        super().__init__("front door")
        # Fill the slots: a name of your choice, and a device. No I/O here.
        self.add_device("bell", BellDevice())

    async def connect(self) -> None:
        # Start your hardware here: a raise means "no body". Then add what this body gives the
        # agent: the capability takes the device, not the body.
        bell = self.device("bell", BellDevice)
        self.add_capability(FrontDoorCapability(wait_for_ring=bell.wait))

    async def disconnect(self) -> None:
        """Stop your hardware here."""
```

**The session**, built from code in [main.py](../../../examples/front_door/main.py): enter the body, build the agent, then add what the body brings.

<!-- from examples/front_door/main.py -->
```python
body = DoorEmbodiment()
session = Session()
session.enter(body)  # connects the body and opens its devices
session.init_agent(config.wica, persona=persona)
for capability in body.capabilities():  # what the body brings: the front door
    session.add(capability)
```

`Embodiment("my rig")`, with devices added, is enough when the body has nothing of its own to connect. A device belongs to its embodiment: it is opened when the embodiment is entered and closed when it is left.

## Its own capabilities

What comes with your embodiment (a robot's moves, what its sensors perceive, its voice) is a capability the embodiment adds itself, with `self.add_capability(…)` in `connect`. `capabilities()` then lists it, and the session adds it like any other.

In the example it is the front door: the capability is built over the door's own bell, handed to it as the function that waits for a ring. A capability takes a device, never the embodiment, which is what lets it run in another one.

The three embodiments of this repository do exactly that: [the Reachy Mini](../../architecture/embodiments.md#example-the-reachy-mini) adds `speech`, `robot_control`, `people` and `tracking`.

## A device of an existing kind

To use the capabilities that exist (`hearing`, `hand_signs`, `speech`), fill the slots they ask for with a device of the kind they ask for: `MicrophoneDevice`, `CameraDevice`, `SpeakerDevice`, each in a module of its own with what it carries (`wica_interaction.microphone_device`, `.camera_device`, `.speaker_device`). A microphone writes `capture(preferred)`, an `AudioSource` of what it hears: `start()` returns the queue of its chunks, `stop()` ends it, and `audio_format` says what they are; `source`, which the capabilities call, is `capture` with the person's mute applied, so yours is muted by the page's button with nothing more to write. A camera of yours that is read frame by frame becomes the feed `CameraDevice` gives with `StreamFeed`.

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

Set `type_name`, list the devices it has in `fills` (a config activates the ones to fill), and implement `parse` and `from_config`. Its own package's lines carry its name and show at INFO with nothing to declare. Name the libraries it drives in `loggers`, each with its default level (`{"acme_arm": logging.INFO}`, a chatty one at `logging.WARNING`), for theirs to do the same ([specs/logging.md](../../../specs/logging.md), "The levels"). Then declare it as an entry point, and a config can say `"type": "yours"` ([the registry](../library.md#the-registry-your-types-in-a-config)).
