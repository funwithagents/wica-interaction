"""``speech``'s setup (specs/setup.md, "The app's types"): tts-engine installed (it comes with
any ``tts-<voice>`` extra), then tts-engine's own setup on the whole block, which is tts-engine's
engine block: the voice's extra, its key variable, its model. The speaker is the body's: the block
takes no ``player``."""

from __future__ import annotations

import importlib
from typing import Any

from wica_interaction.setup import Embedded, compose, item


def _tts_engine() -> dict[str, Any]:
    try:
        importlib.import_module("tts_engine")
    except Exception as exc:  # noqa: BLE001 - any failure to import is the package missing
        return item(
            "package:tts-engine",
            "tts-engine",
            "missing",
            f"Not usable ({type(exc).__name__}: {exc}): install the extra of the voice, uv "
            "sync --extra tts-<voice> (tts-phonon for the templates' local voice).",
        )
    return item("package:tts-engine", "tts-engine", "ready", "Installed.")


_CONTRACT = compose(
    "The voice",
    embedded=[
        Embedded(
            at=None, library="tts_engine.setup", presence=_tts_engine, drop=("player",)
        )
    ],
)

config_schema = _CONTRACT.config_schema
required_extras = _CONTRACT.required_extras
check_config = _CONTRACT.check_config
check_setup = _CONTRACT.check_setup
prepare = _CONTRACT.prepare
options = _CONTRACT.options
probe = _CONTRACT.probe
