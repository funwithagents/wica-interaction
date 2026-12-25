"""``hearing``'s setup (specs/setup.md, "The app's types"): asr-engine installed (it comes with any
``asr-<provider>`` extra), then asr-engine's own setup on the whole block, which is asr-engine's
engine block: the recognizer's extra, its key variable, its model. The microphone is the body's:
the block takes no ``audio_source``."""

from __future__ import annotations

import importlib
from typing import Any

from wica_interaction.setup import Embedded, compose, item


def _asr_engine() -> dict[str, Any]:
    try:
        importlib.import_module("asr_engine")
    except Exception as exc:  # noqa: BLE001 - any failure to import is the package missing
        return item(
            "package:asr-engine",
            "asr-engine",
            "missing",
            f"Not usable ({type(exc).__name__}: {exc}): install the extra of the recognizer, "
            "uv sync --extra asr-<provider> (asr-mlx-audio for the templates' local one).",
        )
    return item("package:asr-engine", "asr-engine", "ready", "Installed.")


_CONTRACT = compose(
    "Speech in",
    embedded=[
        Embedded(
            at=None,
            library="asr_engine.setup",
            presence=_asr_engine,
            drop=("audio_source",),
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
