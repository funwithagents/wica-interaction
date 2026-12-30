"""Functional tests for the NAOqi ``PeopleInput`` (specs/naoqi-embodiment.md, "Testing").

Over a started bridge on its ``fake`` backend with people perception on: the test changes the
fake's population and raises NAOqi's events, so the bridge's own reports (arrivals, departures,
whom awareness follows) run unmodified, and reads what the input delivered.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from naoqi_bridge import NaoqiBridge
from naoqi_bridge.fake_robot import FakeNaoqiRobot, fake_person

from tests.embodiments.naoqi.fakes import (
    Delivered,
    arrive,
    from_naoqi,
    leave,
    started,
    until,
)
from wica_interaction.embodiments.naoqi.people import (
    PEOPLE_IN_VIEW,
    PERSON_EVENT,
    TRACKED_PERSON,
    PeopleInput,
    PersonChange,
    PersonInView,
    TrackedPerson,
    events_text,
    people_prompt_section,
    people_text,
    person_event_wakes,
    rounded,
    tracked_line,
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@asynccontextmanager
async def _seeing(
    *, before: dict[int, tuple[float, float, float]] | None = None
) -> AsyncIterator[tuple[NaoqiBridge, FakeNaoqiRobot, Delivered]]:
    """A started people input over the fake; *before*: who is already there when it starts."""
    async with started(people=True) as (bridge, robot):
        for person, position in (before or {}).items():
            arrive(robot, person, position)
        if before:
            assert await until(lambda: len(bridge.people.value.people) == len(before))
        people = PeopleInput(bridge, refresh_s=0.05)
        delivered = Delivered()
        await people.start(delivered)
        await asyncio.sleep(0)  # the watchers take their subscriptions
        try:
            yield bridge, robot, delivered
        finally:
            await people.stop()


def test_one_entry_per_concept_and_only_the_event_wakes() -> None:
    async def scenario() -> None:
        async with started(people=True) as (bridge, _):
            by_key = {e.key: e for e in PeopleInput(bridge).entries}
            assert list(by_key) == [PERSON_EVENT, PEOPLE_IN_VIEW, TRACKED_PERSON]
            assert by_key[PERSON_EVENT].triggers_llm_call
            assert by_key[PERSON_EVENT].ttl is not None
            for key in (PEOPLE_IN_VIEW, TRACKED_PERSON):
                assert not by_key[key].triggers_llm_call
                assert by_key[key].ttl is None  # standing

    run(scenario())


def test_start_delivers_the_standing_picture_of_an_empty_room() -> None:
    async def scenario() -> None:
        async with _seeing() as (_, _, delivered):
            assert delivered.last(PEOPLE_IN_VIEW) == ()
            assert delivered.last(TRACKED_PERSON) == TrackedPerson(active=False)
            assert delivered.of(PERSON_EVENT) == []

    run(scenario())


def test_an_arrival_with_nobody_tracked_is_a_waking_event_saying_where() -> None:
    async def scenario() -> None:
        async with _seeing() as (_, robot, delivered):
            arrive(robot, 3, (0.7, -0.5, 0.5))
            assert await until(lambda: delivered.of(PERSON_EVENT))

            [event] = delivered.of(PERSON_EVENT)
            [change] = event
            assert change.kind == "arrived" and change.person == 3 and change.wakes
            assert change.side == "right"  # NAOqi's y points to the robot's left
            assert person_event_wakes(None, event)
            text = events_text(event)
            assert "person 3" in text and "to your right" in text and "m away" in text
            assert delivered.last(PEOPLE_IN_VIEW) == (
                PersonInView(3, "right", change.distance_m),
            )

    run(scenario())


def test_someone_already_there_is_the_start_up_event() -> None:
    async def scenario() -> None:
        async with _seeing(before={5: (1.0, 0.0, 0.5)}) as (_, _, delivered):
            [event] = delivered.of(PERSON_EVENT)
            [change] = event
            assert change.kind == "present" and change.person == 5 and change.wakes
            assert "as you start" in events_text(event)

    run(scenario())


def test_once_someone_is_followed_other_comings_and_goings_are_no_event() -> None:
    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            arrive(robot, 3)
            assert await until(lambda: delivered.of(PERSON_EVENT))
            await bridge.start_awareness(person_id=3)
            assert await until(
                lambda: delivered.last(TRACKED_PERSON) == TrackedPerson(True, 3, 3)
            )

            arrive(robot, 4, (1.0, 0.6, 0.5))
            assert await until(lambda: len(delivered.last(PEOPLE_IN_VIEW)) == 2)
            leave(robot, 4)
            assert await until(lambda: len(delivered.last(PEOPLE_IN_VIEW)) == 1)
            assert len(delivered.of(PERSON_EVENT)) == 1  # only the first arrival

    run(scenario())


def test_the_followed_person_leaving_is_a_waking_event() -> None:
    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            arrive(robot, 3)
            assert await until(lambda: delivered.of(PERSON_EVENT))
            await bridge.start_awareness(person_id=3)
            assert await until(lambda: bridge.awareness.value.tracked_person_id == 3)
            await asyncio.sleep(0.6)  # past the window that joins events

            leave(robot, 3)
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 2)
            event = delivered.last(PERSON_EVENT)
            assert event == (PersonChange("left", 3, wakes=True),)
            assert "whom your head was following" in events_text(event)
            assert delivered.last(PEOPLE_IN_VIEW) == ()

    run(scenario())


HUMAN_TRACKED = "ALBasicAwareness/HumanTracked"


async def _followed(
    bridge: NaoqiBridge, robot: FakeNaoqiRobot, delivered: Delivered, person: int
) -> None:
    """*person* arrives and the head follows them, awareness having chosen them itself."""
    await bridge.start_awareness()
    arrive(robot, person)
    assert await until(lambda: delivered.of(PERSON_EVENT))
    from_naoqi(lambda: robot.awareness_event(HUMAN_TRACKED, person))
    assert await until(
        lambda: delivered.last(TRACKED_PERSON) == TrackedPerson(True, person)
    )
    await asyncio.sleep(0.6)  # past the window that joins events


@pytest.mark.parametrize("cleared", [False, True], ids=["never", "after"])
def test_the_followed_person_gone_an_arrival_wakes_again(cleared: bool) -> None:
    """NAOqi goes on naming a followed person who left, or says so only after they did."""

    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            await _followed(bridge, robot, delivered, 3)
            leave(robot, 3)
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 2)
            if cleared:
                from_naoqi(lambda: robot.awareness_event(HUMAN_TRACKED, -1))
                assert await until(
                    lambda: bridge.awareness.value.tracked_person_id is None
                )
            else:
                assert bridge.awareness.value.tracked_person_id == 3
            await asyncio.sleep(0.6)  # past the window, and several refreshes

            arrive(robot, 4)
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 3)
            [change] = delivered.last(PERSON_EVENT)
            assert (change.kind, change.person, change.wakes) == ("arrived", 4, True)

    run(scenario())


def test_an_arrival_on_the_report_that_loses_the_followed_person_is_told_too() -> None:
    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            await _followed(bridge, robot, delivered, 3)
            robot.people = {4: fake_person(4, (1.0, 0.0, 0.5))}
            from_naoqi(lambda: robot.people_event("PeoplePerception/PopulationUpdated"))
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 3)
            assert [(c.kind, c.person) for c in delivered.last(PERSON_EVENT)] == [
                ("left", 3),
                ("arrived", 4),
            ]

    run(scenario())


def test_the_agent_is_not_told_its_head_follows_someone_who_left() -> None:
    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            await _followed(bridge, robot, delivered, 3)
            leave(robot, 3)
            assert await until(
                lambda: delivered.last(TRACKED_PERSON) == TrackedPerson(True)
            )
            assert bridge.awareness.value.tracked_person_id == 3  # NAOqi still says so

    run(scenario())


def test_someone_followed_who_left_while_stopped_does_not_silence_the_next() -> None:
    async def scenario() -> None:
        async with started(people=True) as (bridge, robot):
            people = PeopleInput(bridge, refresh_s=0.05)
            before = Delivered()
            await people.start(before)
            await asyncio.sleep(0)
            await _followed(bridge, robot, before, 3)
            await people.stop()
            leave(robot, 3)
            assert await until(lambda: not bridge.people.value.people)

            after = Delivered()
            await people.start(after)
            await asyncio.sleep(0)
            try:
                arrive(robot, 4)
                assert await until(lambda: after.of(PERSON_EVENT))
                assert after.last(PERSON_EVENT)[0].person == 4
            finally:
                await people.stop()

    run(scenario())


def test_a_person_nobody_follows_leaving_is_no_event() -> None:
    async def scenario() -> None:
        async with _seeing() as (_, robot, delivered):
            arrive(robot, 3)
            assert await until(lambda: delivered.of(PERSON_EVENT))
            leave(robot, 3)
            assert await until(lambda: delivered.last(PEOPLE_IN_VIEW) == ())
            assert len(delivered.of(PERSON_EVENT)) == 1

    run(scenario())


def test_two_arrivals_close_together_are_written_together() -> None:
    async def scenario() -> None:
        async with _seeing() as (_, robot, delivered):
            arrive(robot, 1)
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 1)
            arrive(robot, 2, (1.0, 0.6, 0.5))
            assert await until(lambda: len(delivered.of(PERSON_EVENT)) == 2)
            first, joined = delivered.of(PERSON_EVENT)
            assert [c.person for c in joined] == [1, 2]
            assert person_event_wakes(first, joined)  # the second person is news

    run(scenario())


def test_a_person_who_moves_rewrites_the_standing_entry_only_when_the_words_change() -> (
    None
):
    async def scenario() -> None:
        async with _seeing() as (_, robot, delivered):
            arrive(robot, 3, (1.0, 0.0, 0.5))
            assert await until(lambda: delivered.last(PEOPLE_IN_VIEW))
            writes = len(delivered.of(PEOPLE_IN_VIEW))

            def move(position: tuple[float, float, float]) -> None:
                robot.people = {3: fake_person(3, position)}
                from_naoqi(
                    lambda: robot.people_event("PeoplePerception/PopulationUpdated")
                )

            move((1.02, 0.01, 0.5))  # a sway: the same side, the same rounded distance
            await asyncio.sleep(0.2)
            assert len(delivered.of(PEOPLE_IN_VIEW)) == writes

            move((1.0, 0.8, 0.5))  # a step to the robot's left
            assert await until(lambda: delivered.last(PEOPLE_IN_VIEW)[0].side == "left")
            assert len(delivered.of(PERSON_EVENT)) == 1

    run(scenario())


def test_perception_switched_off_omits_who_is_in_view() -> None:
    async def scenario() -> None:
        async with _seeing() as (bridge, robot, delivered):
            arrive(robot, 3)
            assert await until(lambda: delivered.of(PERSON_EVENT))
            await bridge.set_people_perception(False)
            assert await until(lambda: delivered.last(PEOPLE_IN_VIEW) is None)
            assert len(delivered.of(PERSON_EVENT)) == 1  # "stopped" is nobody leaving

    run(scenario())


def test_stop_ends_the_watchers() -> None:
    async def scenario() -> None:
        async with started(people=True) as (bridge, robot):
            people = PeopleInput(bridge, refresh_s=0.05)
            delivered = Delivered()
            await people.start(delivered)
            await asyncio.sleep(0)
            await people.stop()
            count = len(delivered.writes)
            arrive(robot, 3)
            await asyncio.sleep(0.2)
            assert len(delivered.writes) == count

    run(scenario())


def test_the_wordings() -> None:
    assert people_text(()) == "Nobody is in view."
    assert people_text(
        (PersonInView(3, "front", 0.7), PersonInView(5, "left", 1.5, visible=False))
    ) == (
        "In view: person 3 (about 0.7 m away, in front of you), "
        "person 5 (about 1.5 m away, to your left; out of your sight right now)."
    )
    assert tracked_line(TrackedPerson(False)) == (
        "You are not following anyone with your head."
    )
    assert tracked_line(TrackedPerson(True, 3, 3)) == (
        "Your head is following person 3, as you chose."
    )
    assert tracked_line(TrackedPerson(True, 3)) == "Your head is following person 3."
    assert "turning to them" in tracked_line(TrackedPerson(True, None, 3))
    assert "follows nobody yet" in tracked_line(TrackedPerson(True))
    assert events_text((PersonChange("left", 3),)) == "Person 3 left your view."
    assert rounded(0.68) == 0.7 and rounded(1.3) == 1.5 and rounded(0.0) is None
    section = people_prompt_section()
    for name in (PERSON_EVENT, PEOPLE_IN_VIEW, TRACKED_PERSON):
        assert name in section


def test_a_joined_change_does_not_wake_twice() -> None:
    woke = PersonChange("arrived", 1, "front", 1.0, wakes=True)
    quiet = PersonChange("left", 2)
    assert person_event_wakes(None, (woke,))
    assert not person_event_wakes((woke,), (woke, quiet))
    assert not person_event_wakes(None, (quiet,))
