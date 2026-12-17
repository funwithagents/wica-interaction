"""A capability of your own, whole: the front door.

The agent knows whether the door is open (a state), is woken when someone rings (an event), and can
open and close the door (two Commands). The capability watches the bell itself: that is its
producer. Here the keyboard stands in for the bell's driver.

    uv run python examples/front_door/capability.py [config.json]

Press Enter to ring. The agent tells you, and asks whether to open.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from wica import Content, TextPart

from wica_interaction import Capability, InputEntry, Session, WicaInteractionConfig
from wica_interaction.capability import Deliver

# The example's own config: the computer with its microphone and speakers, and the agent.
DEFAULT_CONFIG = Path(__file__).parent / "config.json"

INSTRUCTIONS = """## The front door

`door_state` says whether the door is open. When `door_event` says someone rang, tell the person \
and ask whether to open. Call `open_door` only on a yes, and `close_door` when asked or once the \
visitor is in."""


def wait_for_enter() -> None:
    """The bell's driver, for this example: it returns when Enter is pressed."""
    input("Press Enter to ring the doorbell.\n")


def as_text(value: Any, previous: Any) -> Content:
    """How an entry is rendered for the model: as text, or as nothing while it has no value."""
    return [TextPart(value)] if value else []


class FrontDoorCapability(Capability):
    """The front door: its bell, its lock, and whether it is open.

    *wait_for_ring* is the bell's driver: a function that blocks until the bell rings."""

    def __init__(self, wait_for_ring: Callable[[], None] = wait_for_enter) -> None:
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

    # The producer: the capability's own perception.

    async def start(self, deliver: Deliver) -> None:
        """Called when the session starts. *deliver* writes one of this capability's entries."""
        self.deliver = deliver
        deliver("door_state", "closed")
        self.watching = True
        threading.Thread(target=self.watch_bell, daemon=True).start()

    async def stop(self) -> None:
        """Called when the session closes."""
        self.watching = False

    def watch_bell(self) -> None:
        while True:
            self.wait_for_ring()
            if not self.watching:
                return
            self.deliver("door_event", "Someone is ringing the doorbell.")

    # The Commands: the name, the signature and the docstring are what the model reads.

    async def open_door(self) -> str:
        """Unlock and open the front door."""
        self.deliver("door_state", "open")
        return "The door is open."

    async def close_door(self) -> str:
        """Close and lock the front door."""
        self.deliver("door_state", "closed")
        return "The door is closed."


def main(config_path: Path) -> None:
    config = WicaInteractionConfig.from_json_file(str(config_path))
    session = Session.from_config(config)  # the embodiment and what the file activates
    session.add(FrontDoorCapability())
    for line in session.missing:  # what could not come up, one line each
        print(line)
    session.start()
    try:
        threading.Event().wait()  # until Ctrl-C
    except KeyboardInterrupt:
        session.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CONFIG)
