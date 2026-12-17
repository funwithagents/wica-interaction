"""The front door, run: an agent in the door's embodiment, talked to from the terminal.

    uv run python examples/front_door/main.py [config.json]

Enter alone rings the bell. A typed line is what you say to the agent. Its replies are printed.
The config file holds the agent and names the persona; the body is built here.
"""

from __future__ import annotations

import sys
from pathlib import Path

from embodiment import BellDevice, DoorEmbodiment
from wica import CommandIssued

from wica_interaction import Session, WicaInteractionConfig
from wica_interaction.capabilities.page import PageCapability

DEFAULT_CONFIG = Path(__file__).parent / "config.json"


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
