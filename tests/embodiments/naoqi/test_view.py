"""Functional tests for the NAOqi robot's page view (specs/naoqi-embodiment.md, "Testing")."""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np

from tests.embodiments.naoqi.fakes import arrive, started, until
from wica_interaction.embodiments.naoqi.view import robot_view


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_the_frame_is_the_top_camera_mirrored_and_the_status_names_the_posture() -> (
    None
):
    async def scenario() -> None:
        async with started(camera=True) as (bridge, _):
            feed = bridge.cameras["top"]
            assert await until(lambda: feed.latest() is not None)
            frame = feed.latest()
            assert frame is not None
            view = robot_view(bridge, people=False)

            assert view.frame is not None
            assert view.frame.shape == frame.image.shape
            # RGB and flipped left to right: a selfie of the camera's BGR image.
            assert np.array_equal(view.frame, frame.image[:, ::-1, ::-1])
            posture = bridge.posture.value
            assert posture is not None
            assert "**Robot:** Nao (body 5.0.0)" in view.status
            assert f"**Posture:** {posture.posture}" in view.status
            assert "People" not in view.status

    run(scenario())


def test_no_camera_shows_the_status_alone() -> None:
    async def scenario() -> None:
        async with started() as (bridge, _):
            view = robot_view(bridge, people=False)
            assert view.frame is None
            assert "**Posture:**" in view.status

    run(scenario())


def test_the_people_table_lists_who_is_present_and_whom_the_head_follows() -> None:
    async def scenario() -> None:
        async with started(people=True) as (bridge, robot):
            assert "_Nobody present._" in robot_view(bridge, people=True).status
            assert "tracking off" in robot_view(bridge, people=True).status

            arrive(robot, 4, (1.0, 0.6, 0.5))
            assert await until(lambda: bridge.people.value.people)
            status = robot_view(bridge, people=True).status
            assert "| #4 | yes | about 1.5 m away, to your left |" in status

            await bridge.start_awareness(person_id=4)
            assert await until(lambda: bridge.awareness.value.tracked_person_id == 4)
            status = robot_view(bridge, people=True).status
            assert "follows #4, pinned" in status
            assert "| #4 ● |" in status

    run(scenario())
