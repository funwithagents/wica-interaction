"""The ``self_setup`` capability: the agent turning its own capabilities on and off
(specs/activation.md, "``self_setup``")."""

from wica_interaction.capabilities.self_setup.capability import (
    CAPABILITY_CHANGE,
    SelfSetupCapability,
    SelfSetupConfig,
)

__all__ = ["CAPABILITY_CHANGE", "SelfSetupCapability", "SelfSetupConfig"]
