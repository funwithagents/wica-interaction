"""The entry point: `wica-interaction --config <file>`.

One command for every body: the config says which one (specs/configuration.md, "One file, one
body"). The body's package is imported here, once the file is loaded, so the command runs with only
the extra of the body its config describes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from wica_interaction.config import BODIES, AppConfig, import_body, load_config
from wica_interaction.embodiment import Embodiment
from wica_interaction.system import run_app

if TYPE_CHECKING:
    from wica_interaction.computer.config import ComputerConfig
    from wica_interaction.reachy.config import ReachyConfig


def embodiment_for(config: ComputerConfig | ReachyConfig) -> Embodiment:
    """The embodiment *config* describes, constructed (no I/O: the lifecycle enters it)."""
    body = next(body for body in BODIES if body.name == config.body)
    module = import_body(body, f"wica_interaction.{body.name}.embodiment")
    if config.body == "reachy":
        return module.ReachyEmbodiment(config)
    return module.ComputerEmbodiment(config)


def load(path: str) -> tuple[AppConfig, Embodiment]:
    """What ``run_app`` builds the system from: the shared config and the body, from one file."""
    config = load_config(path)
    return config.app, embodiment_for(config)


def main() -> None:
    run_app(
        description="Talk to a WICA agent, in the body its config describes.", load=load
    )


if __name__ == "__main__":
    main()
