"""The entry point: `wica-interaction --config <file>`.

One command for every body: the config says which one (specs/configuration.md, "`embodiments`").
The body's package is imported here, once the file is loaded, so the command runs with only the
extra of the body its config describes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from wica_interaction.app.system import run_app
from wica_interaction.config import WicaInteractionConfig, body_named, import_body
from wica_interaction.embodiment import Embodiment

if TYPE_CHECKING:
    from wica_interaction.embodiments.computer.config import ComputerConfig
    from wica_interaction.embodiments.reachy.config import ReachyConfig


def embodiment_for(config: ComputerConfig | ReachyConfig) -> Embodiment:
    """The embodiment *config* describes, constructed (no I/O: the lifecycle enters it)."""
    body = body_named(config.body)
    assert body is not None  # a body config's class names a declared body
    module = import_body(body, body.embodiment_module)
    return getattr(module, body.embodiment_class)(config)


def load(path: str) -> tuple[WicaInteractionConfig, Embodiment]:
    """What ``run_app`` builds the system from: the config and the body, from one file."""
    config = WicaInteractionConfig.from_json_file(path)
    return config, embodiment_for(config.body)


def main() -> None:
    run_app(
        description="Talk to a WICA agent, in the body its config describes.", load=load
    )


if __name__ == "__main__":
    main()
