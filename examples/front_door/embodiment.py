"""An embodiment of your own, whole: the front door as a body.

The door has two devices, each of a kind of its own: the bell button and a small screen. It brings
one capability only it can provide: the screen as the agent's voice. The front-door capability
(front_door.py) is then built over its bell, unchanged.

    uv run python examples/front_door/embodiment.py [config.json]

Everything happens in the terminal: Enter alone rings the bell, a typed line is what you say to
the agent, and the screen's text is printed. The config file is read for its agent only.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from front_door import DEFAULT_CONFIG, FrontDoorCapability
from wica import OutputStream

from wica_interaction import (
    Capability,
    Device,
    Embodiment,
    Session,
    WicaInteractionConfig,
)
from wica_interaction.capabilities.page import PageCapability

PERSONA = "You keep the front door of a house, and talk with the person inside."

SCREEN_INSTRUCTIONS = """## How you speak

Your replies show as text on the screen by the door. Keep them short."""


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


def main(config_path: Path) -> None:
    config = WicaInteractionConfig.from_json_file(str(config_path))
    body = DoorEmbodiment()
    session = Session()
    session.enter(body)  # connects the body and opens its devices
    session.init_agent(config.wica, persona=PERSONA)
    for capability in body.capabilities():  # the body's own: the screen
        session.add(capability)
    # A capability takes a device, not the body: the same class as in front_door.py.
    bell = body.device("bell", ButtonDevice)
    session.add(FrontDoorCapability(wait_for_ring=bell.wait))
    page = PageCapability(has_output=True)  # typed lines, as what the person says
    session.add(page)
    for line in session.missing:  # what could not come up, one line each
        print(line)
    session.start()
    print(
        "Enter alone rings the bell. A typed line is said to the agent. Ctrl-C quits."
    )
    try:
        for line in sys.stdin:
            if line.strip():
                page.submit(line)
            else:
                bell.press()
    except KeyboardInterrupt:
        pass
    session.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CONFIG)
