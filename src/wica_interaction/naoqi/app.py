"""The NAOqi entry point: `wica-interaction-naoqi --config <file>`."""

from __future__ import annotations

from wica_interaction.config import AppConfig
from wica_interaction.embodiment import Embodiment
from wica_interaction.naoqi.config import load_config
from wica_interaction.naoqi.embodiment import NaoqiEmbodiment
from wica_interaction.system import run_app


def _load(path: str) -> tuple[AppConfig, Embodiment]:
    config = load_config(path)
    return config.app, NaoqiEmbodiment(config)


def main() -> None:
    run_app(description="Talk to a WICA-driven Nao or Pepper.", load=_load)


if __name__ == "__main__":
    main()
