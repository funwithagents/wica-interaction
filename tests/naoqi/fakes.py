"""Shared helpers for the NAOqi embodiment's tests: the bridge on its ``fake`` backend.

The bridge's own fake robot is the test double (no robot, no ``qi``, no Docker): it records every
command, serves a fixed catalog, starts with its motors off, and lets a test raise the events NAOqi
would — a person arriving, a hand on the head. Its real timings (a sentence 1 s, a behavior 5 s) are
set to zero here; a test that needs a duration sets it on the robot.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, cast

from naoqi_bridge import NaoqiBridge, NaoqiBridgeConfig
from naoqi_bridge.fake_robot import PEPPER, FakeNaoqiRobot, fake_person

from wica_interaction.config import AppConfig
from wica_interaction.naoqi.config import (
    HearingConfig,
    NaoqiConfig,
    VoiceConfig,
    with_required_streams,
)


def bridge_config(*, people: bool = False, camera: bool = False) -> NaoqiBridgeConfig:
    """The fake backend with the streams the app switches on, and people perception or not."""
    config = NaoqiBridgeConfig.from_dict(
        {"backend": "fake", "perception": {"people": {"enabled": people}}}
    )
    return with_required_streams(config, camera=camera)


def naoqi_config(
    *,
    people: bool = False,
    camera: bool = False,
    voice: VoiceConfig | None = None,
    hearing: HearingConfig | None = None,
) -> NaoqiConfig:
    """A NaoqiConfig whose shared sections are irrelevant here (the embodiment reads only its
    own), so they are ``None`` behind a cast."""
    return NaoqiConfig(
        app=cast(AppConfig, None),
        bridge=bridge_config(people=people, camera=camera),
        voice=voice or VoiceConfig(),
        hearing=hearing or HearingConfig(),
    )


def instant(robot: Any) -> FakeNaoqiRobot:
    """The bridge's robot, narrowed to the fake, its speech, moves and behaviors taking no time."""
    assert isinstance(robot, FakeNaoqiRobot)
    robot.speech_duration_s = 0.0
    robot.posture_duration_s = 0.0
    robot.behavior_duration_s = 0.0
    return robot


@contextmanager
def a_pepper() -> Iterator[None]:
    """The fake says it is a Pepper to every bridge started inside: no Sit posture."""
    before = FakeNaoqiRobot.ROBOT
    FakeNaoqiRobot.ROBOT = PEPPER
    try:
        yield
    finally:
        FakeNaoqiRobot.ROBOT = before


@asynccontextmanager
async def started(
    *, people: bool = False, camera: bool = False
) -> AsyncIterator[tuple[NaoqiBridge, FakeNaoqiRobot]]:
    """A started fake bridge and its robot, stopped on the way out."""
    bridge = NaoqiBridge(bridge_config(people=people, camera=camera))
    await bridge.start()
    try:
        yield bridge, instant(bridge.robot)
    finally:
        await bridge.stop()


def from_naoqi(*calls: Callable[[], None]) -> None:
    """Run *calls* on a thread of their own, as NAOqi raises its events."""
    thread = threading.Thread(target=lambda: [call() for call in calls])
    thread.start()
    thread.join()


def arrive(
    robot: FakeNaoqiRobot,
    person: int,
    position: tuple[float, float, float] = (1.0, 0.0, 0.5),
) -> None:
    """A person joins the fake's population and NAOqi says so."""
    robot.people = {**robot.people, person: fake_person(person, position)}
    from_naoqi(lambda: robot.people_event("PeoplePerception/JustArrived", person))


def leave(robot: FakeNaoqiRobot, person: int) -> None:
    robot.people = {i: p for i, p in robot.people.items() if i != person}
    from_naoqi(lambda: robot.people_event("PeoplePerception/JustLeft", person))


async def until(predicate: Callable[[], Any], timeout: float = 2.0) -> bool:
    """Whether *predicate* held within *timeout*, polled on the running loop."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return bool(predicate())


class Delivered:
    """An input's ``deliver``: every write, in order."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, Any]] = []

    def __call__(self, key: str, value: Any) -> None:
        self.writes.append((key, value))

    def of(self, key: str) -> list[Any]:
        return [value for k, value in self.writes if k == key]

    def last(self, key: str) -> Any:
        return self.of(key)[-1]
