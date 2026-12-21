"""The computer body's setup (specs/setup.md, "The app's types"): its schema, its own parser as
``check_config``, and a probe reading one frame from the camera. It needs nothing of the machine
to start: echo cancellation and noise suppression without their extra degrade at run time.
Nothing heavy is imported at module level."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from wica_interaction.setup import (
    describe,
    field,
    no_item,
    obj,
    parse_problems,
    probed,
)


def config_schema() -> dict[str, Any]:
    device = ["integer", "string", "null"]
    return describe(
        "This computer",
        {
            "type": "object",
            "properties": {
                "microphone": {
                    "type": "object",
                    "description": "The microphone: asr-engine's audio source block "
                    "(type 'input-device', its device). Its default is the system's input.",
                    "additionalProperties": True,
                },
                "speaker": obj(
                    "The speaker the voice plays through.",
                    {
                        "device": field(
                            device,
                            "Its device, by index or name; null: the system's.",
                            default=None,
                        )
                    },
                ),
                "camera": obj(
                    "The webcam.",
                    {
                        "device": field(
                            device, "Its device, by index or path.", default=0
                        )
                    },
                ),
                "audio_processing": obj(
                    "The microphone cleaned before the recognizer.",
                    {
                        "echo_cancellation": obj(
                            "Remove the voice from the microphone, so the agent does not "
                            "hear itself through the speakers.",
                            {
                                "enabled": field("boolean", "On.", default=False),
                                "stream_delay_ms": field(
                                    "integer",
                                    "The delay hint between the voice and the microphone, "
                                    "in milliseconds.",
                                    default=0,
                                    minimum=0,
                                ),
                            },
                        ),
                        "noise_suppression": obj(
                            "Attenuate steady ambient noise.",
                            {
                                "enabled": field("boolean", "On.", default=False),
                                "level": field(
                                    "integer",
                                    "WebRTC's aggressiveness, 0 (mild) to 3 (max).",
                                    default=2,
                                    minimum=0,
                                    maximum=3,
                                ),
                            },
                        ),
                    },
                ),
            },
        },
    )


def required_extras(config: dict[str, Any]) -> list[str]:
    """None: echo cancellation and noise suppression degrade at run time without their extra
    (a raw microphone, a banner line), and the contract has no optional extra."""
    return []


def check_setup(
    config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    """Nothing the computer cannot start without: the audio processing's extra degrades it at
    run time, said by its banner line."""
    return []


def check_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """The body's own parser on its block."""
    from wica_interaction.embodiments.computer.config import from_definition

    return parse_problems(
        lambda: from_definition(
            "computer", config, devices=(), capabilities=(), path="<config>"
        )
    )


def prepare(
    config: dict[str, Any],
    item: str,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    base_dir: str | None = None,
) -> None:
    raise no_item(item)


def options(
    name: str, config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    return []


def _read_one_frame(device: int | str) -> str:
    import cv2

    capture = cv2.VideoCapture(device)
    try:
        ok, frame = capture.read()
    finally:
        capture.release()
    if not ok or frame is None:
        raise RuntimeError(f"camera {device!r} gave no frame")
    height, width = frame.shape[:2]
    return f"Read one {width}x{height} frame from camera {device!r}."


def probe(config: dict[str, Any], *, base_dir: str | None = None) -> dict[str, Any]:
    camera = config.get("camera")
    device = camera.get("device", 0) if isinstance(camera, Mapping) else 0
    if device is None:
        return {"ok": True, "message": "No camera configured.", "duration_s": 0}
    return probed(lambda: _read_one_frame(device))
