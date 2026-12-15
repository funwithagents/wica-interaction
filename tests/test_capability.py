"""Functional tests for the capability's own module (specs/capability.md, "Capabilities a config
can define"): what is required of a class a config can name. Finding the installed classes by
entry point is the registry's (``tests/test_registry.py``); how the lifecycle builds, registers,
wires, starts and stops a capability is tested in ``tests/app/test_system.py``; a third-party
type through the loader in ``tests/test_config.py``."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from tests.fakes import FakeEmbodiment
from wica_interaction.capability import BuildContext, Capability, written_for
from wica_interaction.embodiment import Embodiment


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


def test_embodiment_of_hands_a_capability_the_body_of_the_class_it_reads() -> None:
    """A capability written for a body takes that body from its build context, checked; a generic
    one cannot take it as another class."""

    class _Robot(Embodiment):
        pass

    robot = _Robot("robot")
    context = BuildContext(
        embodiment=robot, loop=asyncio.new_event_loop(), latency=None, base_dir="."
    )
    try:
        assert context.embodiment_of(_Robot) is robot
        with pytest.raises(
            LookupError, match="robot is a _Robot, not a FakeEmbodiment"
        ):
            context.embodiment_of(FakeEmbodiment)
    finally:
        context.loop.close()


def test_written_for_matches_the_body_type_and_the_types_it_subclasses() -> None:
    class _Arm(Embodiment):
        type_name = "arm"

        @classmethod
        def parse(cls, name: str, config: Any, **_: Any) -> Any:  # type: ignore[override]
            return config

        @classmethod
        def from_config(cls, config: Any) -> Any:
            return cls("arm")

    class _LongArm(_Arm):
        pass

    class _ForTheArm(Capability):
        embodiment = "arm"

    assert written_for(_ForTheArm, _Arm) and written_for(_ForTheArm, _LongArm)
    assert not written_for(_ForTheArm, Embodiment)
    assert written_for(Capability, Embodiment) and written_for(Capability, _Arm)
