"""WICA Interaction — talk to a WICA agent embodied in the computer it runs on, or in a Reachy
Mini. See specs/_overview.md.

The names below are the core's: what a body, a capability and an app are written against
(specs/project.md, "Layout"). The bodies and the capabilities themselves are in
``wica_interaction.embodiments`` and ``wica_interaction.capabilities``, and are found by name
through the ``Registry``.
"""

from wica_interaction.camera_device import CameraDevice
from wica_interaction.capability import (
    BuildContext,
    Capability,
    InputEntry,
    ParseContext,
)
from wica_interaction.config import WicaInteractionConfig
from wica_interaction.device import Device
from wica_interaction.embodiment import Embodiment, EmbodimentView
from wica_interaction.microphone_device import MicrophoneDevice
from wica_interaction.registry import Registry
from wica_interaction.session import Session
from wica_interaction.speaker_device import SpeakerDevice

__all__ = [
    "BuildContext",
    "CameraDevice",
    "Capability",
    "Device",
    "Embodiment",
    "EmbodimentView",
    "InputEntry",
    "MicrophoneDevice",
    "ParseContext",
    "Registry",
    "Session",
    "SpeakerDevice",
    "WicaInteractionConfig",
]
