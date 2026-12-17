"""An embodiment of your own, whole: the front door as a body.

The door has one device, of a kind of its own: the bell. It brings the front-door capability
(capability.py) itself, built over that bell: whoever runs this body gets the door with it.

    uv run python examples/front_door/embodiment.py [config.json]

Everything happens in the terminal: Enter alone rings the bell, a typed line is what you say to
the agent, and its replies are printed. The config file (config.json) is read for its agent and
its persona only: the body is built here.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from capability import DEFAULT_CONFIG, FrontDoorCapability
from wica import CommandIssued

from wica_interaction import Device, Embodiment, Session, WicaInteractionConfig
from wica_interaction.capabilities.page import PageCapability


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


def show(command: CommandIssued) -> None:
    """The terminal as the page: it prints what the agent says."""
    if command.is_output:
        print(f"agent: {command.args['text']}")


def main(config_path: Path) -> None:
    config = WicaInteractionConfig.from_json_file(str(config_path))
    persona = Path(config.persona_file).read_text() if config.persona_file else ""
    body = DoorEmbodiment()
    session = Session()
    session.enter(body)  # connects the body and opens its devices
    session.init_agent(config.wica, persona=persona)
    for capability in body.capabilities():  # what the body brings: the front door
        session.add(capability)
    # The terminal as the page: typed lines in, the agent's replies as text.
    page = PageCapability(has_output=False)
    session.add(page)
    if session.wica is not None:
        session.wica.on_agent_command.subscribe(show)
    for line in session.missing:  # what could not come up, one line each
        print(line)
    session.start()
    print(
        "Enter alone rings the bell. A typed line is said to the agent. Ctrl-C quits."
    )
    bell = body.device("bell", BellDevice)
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
