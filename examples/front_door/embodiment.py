"""An embodiment of your own, whole: the front door as a body.

The door has one device, of a kind of its own: the bell. It brings the front-door capability
(capability.py) itself, built over that bell: whoever runs this body gets the door with it.
"""

from __future__ import annotations

import threading

from capability import FrontDoorCapability

from wica_interaction import Device, Embodiment


class BellDevice(Device):
    """A kind of device of our own: the bell. Your driver calls `press`; `wait` blocks until then."""

    def __init__(self) -> None:
        self._pressed = threading.Event()

    def press(self) -> None:
        self._pressed.set()

    def wait(self) -> None:
        self._pressed.wait()
        self._pressed.clear()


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
