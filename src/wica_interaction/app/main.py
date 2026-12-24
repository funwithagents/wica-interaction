"""The entry point: `wica-interaction --config <file> [--activated <file>]`, and
`wica-interaction check --config <file>`, which reports on a file without starting anything.

One command for every body: the config says which one (specs/configuration.md, "`embodiments`").
The body's class is found by entry point when the file is loaded, so the command runs with only
the extra of the body its config describes.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping

from wica_interaction.app import check
from wica_interaction.app.system import run_app
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiment import Embodiment


def load(
    path: str,
    activated: str | None = None,
    *,
    blocked: Mapping[str, str] | None = None,
) -> tuple[WicaInteractionConfig, Embodiment]:
    """What ``run_app`` builds the system from: the config and the body it describes, constructed
    through its class (no I/O: the lifecycle enters it). *activated*, an activation file, replaces
    the config's block (specs/activation.md, "Activation in a file of its own"). *blocked*, the
    parts the check at launch found this machine cannot run, are taken out of the load
    (specs/setup.md)."""
    config = WicaInteractionConfig.from_json_file(
        path, activated=activated, blocked=blocked
    )
    return config, config.embodiment()


def main() -> None:
    if sys.argv[1:2] == ["check"]:
        sys.exit(check.main(sys.argv[2:]))
    run_app(
        description="Talk to a WICA agent, in the body its config describes.", load=load
    )


if __name__ == "__main__":
    main()
