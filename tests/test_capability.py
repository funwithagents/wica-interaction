"""Functional tests for the capability's own module (specs/capability.md, "Capabilities a config
can define"): what is required of a class a config can name. Finding the installed classes by
entry point is the registry's (``tests/test_registry.py``); how the lifecycle builds, registers,
wires, starts and stops a capability is tested in ``tests/app/test_system.py``; a third-party
type through the loader in ``tests/test_config.py``."""

from __future__ import annotations

from typing import Any

import pytest

from wica_interaction.capability import Capability


def test_a_class_that_sets_type_name_must_implement_the_config_path() -> None:
    """A capability a config can define must parse its settings and build from a definition: a
    class that sets ``type_name`` without both is refused where it is defined."""
    with pytest.raises(TypeError, match="'notes'.*from_definition"):

        class _Notes(Capability):
            type_name = "notes"

            @classmethod
            def parse(cls, settings: Any, context: Any) -> Any:
                return settings


def test_a_plain_capability_is_built_directly_and_cannot_be_defined() -> None:
    simple = Capability("wave", "Wave", commands=(print,))
    assert simple.commands == (print,) and Capability.type_name is None
    with pytest.raises(NotImplementedError):
        Capability.from_definition("wave", None, None)  # type: ignore[arg-type]
