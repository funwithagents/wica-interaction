"""The NAOqi body's setup (specs/setup.md, "The app's types"): the ``naoqi`` extra, then
naoqi-bridge's own setup on the ``bridge`` block (libqi, the ``sim`` extra, Docker and the
simulator's images), its problems under ``/bridge``. The ``voice`` and ``microphone`` blocks are
the body's, checked by its ``parse``. Imports nothing of the bridge until its extra is there."""

from __future__ import annotations

from typing import Any

from wica_interaction.setup import (
    Embedded,
    compose,
    describe,
    extra_item,
    field,
    obj,
    parse_problems,
)


class _Own:
    """The body's own blocks, ``voice`` and ``microphone``: what naoqi-bridge has no place for."""

    @staticmethod
    def config_schema() -> dict[str, Any]:
        return describe(
            "A Nao or a Pepper",
            {
                "type": "object",
                "properties": {
                    "voice": obj(
                        "The robot's own text-to-speech.",
                        {
                            "language": field(
                                ["string", "null"],
                                "A language the robot has installed (English, French); "
                                "null keeps the one it is set to.",
                                default=None,
                            )
                        },
                    ),
                    "microphone": obj(
                        "What a recognizer is fed while the robot speaks.",
                        {
                            "while_speaking": field(
                                "boolean",
                                "Keep listening while the robot speaks (a robot whose voice "
                                "is muted); by default the recognizer is fed silence.",
                                default=False,
                            ),
                            "resume_after_s": field(
                                "number",
                                "How long after the robot's last word the recognizer hears "
                                "again, in seconds.",
                                default=0.5,
                                minimum=0,
                            ),
                        },
                    ),
                },
            },
        )

    @staticmethod
    def check_config(config: dict[str, Any]) -> list[dict[str, Any]]:
        """The body's parser on its own blocks, the bridge's left to the bridge's setup; nothing
        while the extra is missing, since the parser imports the bridge."""
        if extra_item("naoqi", ("naoqi_bridge",))["status"] != "ready":
            return []
        from wica_interaction.embodiments.naoqi.config import from_definition

        own = {k: config[k] for k in ("voice", "microphone") if k in config}
        return parse_problems(
            lambda: from_definition(
                "naoqi", own, devices=(), capabilities=(), path="<config>"
            )
        )


_CONTRACT = compose(
    "A Nao or a Pepper",
    own=_Own,
    embedded=[
        Embedded(
            at="bridge",
            library="naoqi_bridge.setup",
            extra="naoqi",
            imports=("naoqi_bridge",),
            description="naoqi-bridge's config: the backend, the robot, the streams, "
            "perception, the state.",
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
