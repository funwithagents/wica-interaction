"""The end-to-end tier on the NAOqi embodiment (specs/e2e.md, "The NAOqi embodiment"): the real app
over a naoqi-sim the bridge's harness starts — Aldebaran's own NAOqi in Docker, 2.1 or 2.8
(`NAOQI_E2E_SIM_VERSION`). The person's voice is played into the sim's fake microphone, which also
hears the robot's own voice as a Nao's does; a person is a face prop NAOqi's perception detects.
The sim has no prop to show a hand photo with, so the hand scenarios are the other bodies'."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import scenarios
from person import NAO_PERSON
from support import E2E


def test_startup(naoqi: E2E) -> None:
    scenarios.startup(naoqi)


def test_a_spoken_turn_is_heard_and_answered(naoqi: E2E) -> None:
    scenarios.question(naoqi)


def test_the_robot_does_not_hear_its_own_voice(naoqi: E2E) -> None:
    scenarios.heard_only_the_person(naoqi)


def test_nothing_is_heard_while_muted(naoqi: E2E) -> None:
    scenarios.muted(naoqi)


def test_a_person_arriving_and_leaving_reaches_the_agent(naoqi: E2E) -> None:
    scenarios.nao_people(naoqi, NAO_PERSON)


def test_a_reaction_is_played_once_the_motors_are_on(naoqi: E2E) -> None:
    scenarios.nao_reaction(naoqi)


def test_a_touch_on_the_head_reaches_the_agent(naoqi: E2E, naoqi_target: Any) -> None:
    touch = getattr(naoqi_target.sim, "touch", None)
    if touch is None:
        pytest.skip("this naoqi-sim has no touch input")
    scenarios.nao_touch(naoqi, lambda: asyncio.run(touch.tap("Head")))
