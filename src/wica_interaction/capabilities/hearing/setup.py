"""``hearing``'s setup (specs/setup.md, "The app's types"): asr-engine's own setup on the whole
block, which is asr-engine's engine block: the recognizer's extra, its key variable, its model.
asr-engine is a dependency of the app, always installed. The microphone is the body's: the block
takes no ``audio_source``."""

from __future__ import annotations

from wica_interaction.setup import Embedded, compose

_CONTRACT = compose(
    "Speech in",
    embedded=[Embedded(at=None, library="asr_engine.setup", drop=("audio_source",))],
)

config_schema = _CONTRACT.config_schema
required_extras = _CONTRACT.required_extras
check_config = _CONTRACT.check_config
check_setup = _CONTRACT.check_setup
prepare = _CONTRACT.prepare
options = _CONTRACT.options
probe = _CONTRACT.probe
