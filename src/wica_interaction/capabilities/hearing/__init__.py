"""The ``hearing`` capability and its parts: the recognizer bridge and the mic the person can
mute (specs/asr-bridge.md)."""

from wica_interaction.capabilities.hearing.capability import (
    SPEECH_INPUT,
    HearingCapability,
)
from wica_interaction.capabilities.hearing.mic import MutableMic

__all__ = ["SPEECH_INPUT", "HearingCapability", "MutableMic"]
