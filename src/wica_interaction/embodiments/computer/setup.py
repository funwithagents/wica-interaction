"""The computer body's setup (specs/setup.md, "The app's types"): its schema, its own parser as
``check_config``, the ``computer`` extra its devices are driven with, and a probe reading one
frame from the camera. Echo cancellation and noise suppression without their extra degrade at run
time, so that extra is no item.
Nothing heavy is imported at module level."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from wica_interaction.setup import (
    describe,
    extra_item,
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
                "microphone": obj(
                    "The microphone, or a sound file played as one.",
                    {
                        "type": field(
                            "string",
                            "'input-device': a microphone; 'file': a sound file.",
                            default="input-device",
                            enum=["input-device", "file"],
                        ),
                        "device": field(
                            device,
                            "The input device, by index or name; null: the system's.",
                            default=None,
                        ),
                        "audio_format": obj(
                            "What the input device is opened at, when the recognizer's own "
                            "format does not suit it.",
                            {
                                "sample_rate": field(
                                    ["integer", "null"],
                                    "In Hz; null: the recognizer's.",
                                    default=None,
                                    minimum=1,
                                ),
                                "channels": field(
                                    ["integer", "null"],
                                    "How many; null: the recognizer's.",
                                    default=None,
                                    minimum=1,
                                ),
                                "encoding": field(
                                    ["string", "null"],
                                    "How samples are encoded; null: the recognizer's.",
                                    default=None,
                                    enum=["linear16", "mulaw", None],
                                ),
                            },
                        ),
                        "audio_file": field(
                            "string", "The sound file's path, for the type 'file'."
                        ),
                        "trailing_silence_s": field(
                            "number",
                            "Seconds of silence after the file, for the type 'file'.",
                            default=0,
                            minimum=0,
                        ),
                    },
                ),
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
    """What drives the devices. Not the audio processing's: it degrades at run time without its
    extra (a raw microphone, a banner line), and the contract has no optional extra."""
    return ["wica-interaction[computer]"]


def check_setup(
    config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    """The devices' extra. The audio processing's is no item: it degrades at run time, said by
    its banner line."""
    return [extra_item("computer", ("sounddevice", "soundfile", "cv2"))]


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
    from wica_interaction.embodiments.computer.camera import read_one_frame

    height, width = read_one_frame(device).shape[:2]
    return f"Read one {width}x{height} frame from camera {device!r}."


def probe(config: dict[str, Any], *, base_dir: str | None = None) -> dict[str, Any]:
    camera = config.get("camera")
    device = camera.get("device", 0) if isinstance(camera, Mapping) else 0
    if device is None:
        return {"ok": True, "message": "No camera configured.", "duration_s": 0}
    return probed(lambda: _read_one_frame(device))
