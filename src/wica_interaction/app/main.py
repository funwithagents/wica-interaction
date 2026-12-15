"""The entry point: `wica-interaction --config <file>`.

One command for every body: the config says which one (specs/configuration.md, "`embodiments`").
The body's class is found by entry point when the file is loaded, so the command runs with only
the extra of the body its config describes.
"""

from __future__ import annotations

from wica_interaction.app.system import run_app
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiment import Embodiment


def load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
    """What ``run_app`` builds the system from: the config and the body it describes, constructed
    through its class (no I/O: the lifecycle enters it)."""
    config = WicaInteractionConfig.from_json_file(path)
    return config, config.embodiment()


def main() -> None:
    run_app(
        description="Talk to a WICA agent, in the body its config describes.", load=load
    )


if __name__ == "__main__":
    main()
