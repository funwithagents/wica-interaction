"""Functional tests for the NAOqi ``TouchInput`` (specs/naoqi-embodiment.md, "Testing").

Over a started fake bridge, the test presses the head's sensors as NAOqi would raise them, and
reads what the input delivered.
"""

from __future__ import annotations

import asyncio
from typing import Any

from tests.embodiments.naoqi.fakes import Delivered, from_naoqi, started, until
from wica_interaction.embodiments.naoqi.touch import (
    TOUCH_EVENT,
    Touch,
    TouchInput,
    touch_prompt_section,
    touch_text,
    touch_wakes,
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_a_press_is_one_touch_event_that_wakes_and_a_release_is_none() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            touch = TouchInput(bridge)
            [entry] = touch.entries
            assert entry.key == TOUCH_EVENT
            assert entry.triggers_llm_call and entry.ttl is not None
            delivered = Delivered()
            await touch.start(delivered)

            from_naoqi(lambda: robot.touch("FrontTactilTouched", 1.0))
            assert await until(lambda: delivered.writes)
            from_naoqi(lambda: robot.touch("FrontTactilTouched", 0.0))
            await asyncio.sleep(0.05)

            [value] = delivered.of(TOUCH_EVENT)
            assert value.places == ("front",)
            assert entry.trigger_condition_fn is not None
            assert entry.trigger_condition_fn(None, value)
            [part] = entry.serialize_fn(value, None)
            assert "front of your head" in part.text  # type: ignore[union-attr]
            assert entry.serialize_fn(None, value) == []

            await touch.stop()
            from_naoqi(lambda: robot.touch("RearTactilTouched", 1.0))
            await asyncio.sleep(0.05)
            assert len(delivered.writes) == 1  # nothing after stop

    run(scenario())


def test_a_stroke_is_one_touch_and_a_later_press_a_new_one() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            clock = Clock()
            touch = TouchInput(bridge, clock=clock)
            delivered = Delivered()
            await touch.start(delivered)

            from_naoqi(lambda: robot.touch("FrontTactilTouched", 1.0))
            assert await until(lambda: len(delivered.writes) == 1)  # after the hold
            from_naoqi(lambda: robot.touch("FrontTactilTouched", 0.0))
            clock.now += 0.3
            from_naoqi(lambda: robot.touch("MiddleTactilTouched", 1.0))
            assert await until(lambda: len(delivered.writes) == 2)
            first, stroke = delivered.of(TOUCH_EVENT)
            assert first.places == ("front",)
            assert stroke.places == ("front", "top")
            assert touch_wakes(None, first)
            assert not touch_wakes(first, stroke)  # the same touch, one wake

            from_naoqi(lambda: robot.touch("MiddleTactilTouched", 0.0))
            clock.now += 5.0
            from_naoqi(lambda: robot.touch("RearTactilTouched", 1.0))
            assert await until(lambda: len(delivered.writes) == 3)
            later = delivered.last(TOUCH_EVENT)
            assert later.places == ("back",)
            assert touch_wakes(stroke, later)
            await touch.stop()

    run(scenario())


def test_a_stroke_over_the_three_sensors_names_them_and_is_no_hand() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            touch = TouchInput(bridge, clock=Clock())
            delivered = Delivered()
            await touch.start(delivered)

            # A finger sliding front to back: each sensor released before the next is pressed.
            from_naoqi(
                lambda: robot.touch("FrontTactilTouched", 1.0),
                lambda: robot.touch("FrontTactilTouched", 0.0),
                lambda: robot.touch("MiddleTactilTouched", 1.0),
                lambda: robot.touch("MiddleTactilTouched", 0.0),
                lambda: robot.touch("RearTactilTouched", 1.0),
                lambda: robot.touch("RearTactilTouched", 0.0),
            )
            assert await until(lambda: delivered.writes)
            await asyncio.sleep(0.1)
            [stroke] = delivered.of(TOUCH_EVENT)
            assert stroke.places == ("front", "top", "back")
            assert not stroke.whole_head
            await touch.stop()

    run(scenario())


def test_a_hand_laid_on_the_head_is_one_whole_head_touch_woken_once() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            touch = TouchInput(bridge, clock=Clock())
            delivered = Delivered()
            await touch.start(delivered)

            # A hand lands on the three a few milliseconds apart, and stays.
            from_naoqi(
                lambda: robot.touch("MiddleTactilTouched", 1.0),
                lambda: robot.touch("FrontTactilTouched", 1.0),
                lambda: robot.touch("RearTactilTouched", 1.0),
            )
            assert await until(lambda: delivered.writes)
            await asyncio.sleep(0.25)  # past the hold: nothing more is written
            [hand] = delivered.of(TOUCH_EVENT)
            assert hand.whole_head
            assert hand.places == ("front", "top", "back")
            assert touch_wakes(None, hand)
            assert "laid a hand on your head" in touch_text(hand)

            # The hand shifting on the head is the same touch.
            from_naoqi(
                lambda: robot.touch("FrontTactilTouched", 0.0),
                lambda: robot.touch("FrontTactilTouched", 1.0),
            )
            await asyncio.sleep(0.05)
            assert len(delivered.writes) == 1
            await touch.stop()

    run(scenario())


def test_the_three_sensors_down_together_after_a_stroke_is_a_new_touch() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            clock = Clock()
            touch = TouchInput(bridge, clock=clock)
            delivered = Delivered()
            await touch.start(delivered)

            from_naoqi(lambda: robot.touch("FrontTactilTouched", 1.0))
            assert await until(lambda: len(delivered.writes) == 1)
            clock.now += 0.3  # within the stroke's join
            from_naoqi(
                lambda: robot.touch("MiddleTactilTouched", 1.0),
                lambda: robot.touch("RearTactilTouched", 1.0),
            )
            # The second sensor joins the stroke; the third, with the first still down, is a hand.
            assert await until(lambda: len(delivered.writes) == 3)
            _, stroke, hand = delivered.of(TOUCH_EVENT)
            assert stroke.places == ("front", "top")
            assert not stroke.whole_head
            assert hand.whole_head
            assert touch_wakes(stroke, hand)  # it wakes the agent again
            await touch.stop()

    run(scenario())


def test_two_sensors_held_then_the_third_is_a_hand() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            clock = Clock()
            touch = TouchInput(bridge, clock=clock)
            delivered = Delivered()
            await touch.start(delivered)

            from_naoqi(
                lambda: robot.touch("FrontTactilTouched", 1.0),
                lambda: robot.touch("MiddleTactilTouched", 1.0),
            )
            assert await until(lambda: len(delivered.writes) == 1)
            clock.now += 2.0  # held past the join
            from_naoqi(lambda: robot.touch("RearTactilTouched", 1.0))
            assert await until(lambda: len(delivered.writes) == 2)
            assert delivered.last(TOUCH_EVENT).whole_head
            await touch.stop()

    run(scenario())


def test_the_wording_says_where() -> None:
    assert touch_text(Touch(("top",), 1)) == "Someone touched the top of your head."
    assert "front and the back" in touch_text(Touch(("front", "back"), 1))
    assert "the front, the top and the back of your head" in touch_text(
        Touch(("front", "top", "back"), 1)
    )


def test_the_section_states_what_is_felt_and_no_rule() -> None:
    section = touch_prompt_section()
    assert "touch_event" in section
    assert "all three at once" in section
    assert "cancel_command" not in section  # what a touch means is the persona's
