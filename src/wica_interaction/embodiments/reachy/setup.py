"""The Reachy Mini body's setup (specs/setup.md, "The app's types"): the ``reachy`` extra, then
reachy-mini-bridge's own setup on the whole block, which is the bridge's config. Imports nothing
of the bridge until its extra is there."""

from __future__ import annotations

from wica_interaction.setup import Embedded, compose

_CONTRACT = compose(
    "A Reachy Mini",
    embedded=[
        Embedded(
            at=None,
            library="reachy_mini_bridge.setup",
            extra="reachy",
            imports=("reachy_mini_bridge",),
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
