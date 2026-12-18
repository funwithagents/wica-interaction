"""Functional tests for the NAOqi ``RobotControl`` (specs/naoqi-embodiment.md, "Testing").

Driven against a started ``NaoqiBridge`` on its ``fake`` backend, so the real verb wiring runs: the
fake starts with its motors off and honours the precondition, records every command in NAOqi's
terms, and serves a fixed catalog. The tests assert the non-raising Command contract — a readable
string in every case — and the commands the robot received.
"""

from __future__ import annotations

import asyncio
from typing import Any

from naoqi_bridge import NaoqiBridge
from naoqi_bridge.fake_robot import FakeNaoqiRobot
from wica import Command

from tests.embodiments.naoqi.fakes import a_pepper, arrive, started, until
from wica_interaction.embodiments.naoqi.robot_control import (
    RobotControl,
    RobotControlCapability,
    TrackingCapability,
    body_prompt_section,
    moves_prompt_section,
    tracking_prompt_section,
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def _control(bridge: NaoqiBridge, **kwargs: Any) -> RobotControl:
    """The control the embodiment builds: over the catalog the bridge read at start."""
    return RobotControl(
        bridge,
        reactions=bridge.get_expressive_reaction_types(),
        dances=[d.id for d in bridge.get_dance_behaviors()],
        body_actions=[a.id for a in bridge.get_body_action_behaviors()],
        apps=[a.id for a in bridge.get_app_behaviors()],
        **kwargs,
    )


def _names(control: RobotControl) -> list[str]:
    return [
        c.tool.name if isinstance(c, Command) else c.__name__
        for c in control.commands()
    ]


def _sent(robot: FakeNaoqiRobot, method: str) -> list[dict[str, Any]]:
    return [args for name, args in robot.commands if name == method]


def test_commands_follow_the_catalog_and_name_what_it_holds() -> None:
    async def scenario() -> None:
        async with started() as (bridge, _):
            control = _control(bridge)
            assert _names(control) == [
                "wake_up",
                "rest",
                "stand_up",
                "sit_down",
                "set_eyes_color",
                "play_reaction",
                "dance",
                "body_action",
                "run_app",
            ]
            by_name = {
                c.tool.name: c.tool.description
                for c in control.commands()
                if isinstance(c, Command)
            }
            for name in control.reactions:
                assert name in by_name["play_reaction"]
            for name in control.dances:
                assert name in by_name["dance"]
            section = moves_prompt_section(control)
            assert "play_reaction" in section
            for name in control.reactions + control.dances + control.body_actions:
                assert name in section

            # A robot with nothing installed (a sim has no dance): no command to call in vain.
            bare = RobotControl(bridge, reactions=["Happy"])
            assert "dance" not in _names(bare)
            assert "body_action" not in _names(bare)
            assert "dance" not in moves_prompt_section(bare)

    run(scenario())


def test_a_pepper_has_no_sit_down_and_is_told_which_body_it_has() -> None:
    async def scenario() -> None:
        async with started() as (bridge, _):
            nao = _control(bridge, robot=bridge.robot_info)
            assert "sit_down" in _names(nao)
            section = body_prompt_section(nao.robot)
            assert "You are a Nao" in section and "cannot sit" not in section
        with a_pepper():
            async with started() as (bridge, robot):
                pepper = _control(bridge, robot=bridge.robot_info)
                assert _names(pepper)[:4] == [
                    "wake_up",
                    "rest",
                    "stand_up",
                    "set_eyes_color",
                ]
                section = body_prompt_section(pepper.robot)
                assert "You are a Pepper" in section
                assert "You cannot sit" in section
                # Called all the same (a model inventing the command): refused by name, a
                # readable answer, and nothing sent to the robot.
                await pepper.wake_up()
                reply = await pepper.sit_down()
                assert reply.startswith("sit_down failed") and "Pepper" in reply
                assert not _sent(robot, "go_to_posture")

    run(scenario())


def test_a_robot_that_does_not_say_which_it_is_keeps_every_command() -> None:
    async def scenario() -> None:
        async with started() as (bridge, _):
            # No robot given, as a session whose read failed: nothing is assumed missing.
            assert "sit_down" in _names(_control(bridge))
            assert body_prompt_section(None) == ""

    run(scenario())


def test_a_move_with_the_motors_off_answers_the_fix_and_moves_nothing() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            control = _control(bridge)
            for reply in (
                await control.stand_up(),
                await control.sit_down(),
                await control.play_reaction(control.reactions[0]),
            ):
                assert "motors are off" in reply
                assert "wake_up" in reply
            assert not _sent(robot, "go_to_posture")
            assert not _sent(robot, "run_behavior")

            assert (await control.wake_up()).startswith("OK")
            assert (await control.stand_up()).startswith("OK")
            assert _sent(robot, "go_to_posture")[-1]["posture"] == "Stand"
            assert (await control.sit_down()).startswith("OK")
            assert _sent(robot, "go_to_posture")[-1]["posture"] == "Sit"

            assert (await control.rest()).startswith("OK")
            assert "motors are off" in await control.stand_up()

    run(scenario())


def test_a_posture_the_robot_did_not_reach_is_a_readable_failure() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            control = _control(bridge)
            await control.wake_up()
            robot.posture_succeeds = False
            reply = await control.stand_up()
            assert reply.startswith("stand_up failed")

    run(scenario())


def test_playing_runs_the_catalogs_behavior_and_an_unknown_name_lists_the_valid_ones() -> (
    None
):
    async def scenario() -> None:
        async with started() as (bridge, robot):
            control = _control(bridge)
            await control.wake_up()

            reaction = control.reactions[0]
            assert (await control.play_reaction(reaction)).startswith("OK")
            dance = control.dances[0]
            assert (await control.dance(dance)).startswith("OK")
            action = control.body_actions[0]
            assert (await control.body_action(action)).startswith("OK")
            assert len(_sent(robot, "run_behavior")) == 3

            reply = await control.play_reaction("Furious")
            assert reply.startswith("play_reaction failed")
            for name in control.reactions:
                assert name in reply
            assert len(_sent(robot, "run_behavior")) == 3  # nothing was sent

    run(scenario())


def test_eyes_need_no_motors_and_refuse_an_unknown_colour() -> None:
    async def scenario() -> None:
        async with started() as (bridge, robot):
            control = _control(bridge)
            assert (await control.set_eyes_color("blue")).startswith("OK")
            assert _sent(robot, "fade_eyes") == [{"color": "blue"}]
            reply = await control.set_eyes_color("purple")
            assert reply.startswith("set_eyes_color failed")
            assert "cyan" in reply
            assert len(_sent(robot, "fade_eyes")) == 1

    run(scenario())


def test_the_tracking_pair_is_its_own_capability_requiring_people() -> None:
    async def scenario() -> None:
        async with started() as (bridge, _):
            control = _control(bridge)
            assert "start_tracking" not in _names(control)
            moving = RobotControlCapability(control)
            assert moving.name == "robot_control"
            assert len(moving.commands) == len(control.commands())
            assert "## What you can play" in moving.instructions
            tracking = TrackingCapability(control)
            assert [getattr(c, "__name__", None) for c in tracking.commands] == [
                "start_tracking",
                "stop_tracking",
            ]
            assert tracking.requires == ("people",)
            assert tracking.instructions == tracking_prompt_section()

    run(scenario())


def test_tracking_starts_awareness_pins_a_person_present_and_stops() -> None:
    async def scenario() -> None:
        async with started(people=True) as (bridge, robot):
            # No `state.awareness` in the bridge's config: following uses the capability's defaults.
            assert bridge.config.state.awareness is None
            control = _control(bridge, awareness=bridge.config.state.awareness)
            arrive(robot, 3)
            assert await until(lambda: bridge.people.value.people)

            assert (await control.start_tracking()).startswith("OK")
            report = bridge.awareness.value
            assert report.running and report.engaged_person_id is None
            assert report.engagement_mode == "Unengaged"

            reply = await control.start_tracking(3)
            assert "person 3" in reply and reply.startswith("OK")
            assert await until(lambda: bridge.awareness.value.tracked_person_id == 3)
            assert bridge.awareness.value.engaged_person_id == 3
            assert bridge.awareness.value.engagement_mode == "FullyEngaged"

            # A person who left between the step that read the people and the call.
            reply = await control.start_tracking(9)
            assert reply == "Can't follow person 9: they are not in view."

            assert (await control.stop_tracking()).startswith("OK")
            assert not bridge.awareness.value.running

    run(scenario())


# --- Exclusive behaviors (specs/naoqi-embodiment.md, "Exclusive behaviors") ----------------------

APPS_ALONE = {"kinds": ["app"]}


def _description(control: RobotControl, name: str) -> str:
    for command in control.commands():
        if isinstance(command, Command) and command.tool.name == name:
            return command.tool.description
    raise AssertionError(f"no {name!r} command")


def test_run_app_names_the_apps_and_what_plays_alone_is_marked() -> None:
    async def scenario() -> None:
        async with started(exclusive=APPS_ALONE) as (bridge, _):
            control = _control(bridge)
            assert control.apps
            for app in control.apps:
                assert app in _description(control, "run_app")
            section = moves_prompt_section(control)
            assert f"{control.apps[0]} (plays alone)" in section
            assert f"{control.dances[0]} (plays alone)" not in section
            assert "only wait for its command to complete or cancel it" in section
        # A dance named by its NAOqi name, as installed: that one only.
        async with started(exclusive={"behaviors": ["eagle-dance"]}) as (bridge, _):
            section = moves_prompt_section(_control(bridge))
            assert "eagle-dance (plays alone)" in section
            assert "gangnam-style (plays alone)" not in section
        async with started() as (bridge, _):
            # The bridge's default: nothing plays alone, nothing is marked.
            assert "plays alone" not in moves_prompt_section(_control(bridge))

    run(scenario())


def test_while_an_exclusive_app_plays_a_move_answers_why_and_sends_nothing() -> None:
    async def scenario() -> None:
        async with started(exclusive=APPS_ALONE) as (bridge, robot):
            control = _control(bridge)
            await control.wake_up()
            robot.behavior_duration_s = 30.0
            app = control.apps[0]
            running = asyncio.ensure_future(control.run_app(app))
            assert await until(lambda: robot.running_behaviors)
            sent = len(robot.commands)

            reply = await control.dance(control.dances[0])
            assert reply == (
                f"Can't do that now: app '{app}' is playing and runs alone. Cancel what "
                "runs with cancel_command, or try again in a later turn, once it has ended."
            )
            assert (await control.set_eyes_color("red")).startswith("Can't do that now")
            assert robot.commands[sent:] == []  # nothing reached the robot

            running.cancel()  # what cancel_command does: the app stops on the robot
            await asyncio.gather(running, return_exceptions=True)
            assert robot.running_behaviors == []
            assert (await control.set_eyes_color("red")).startswith("OK")

    run(scenario())


def test_an_exclusive_app_is_refused_while_the_robot_speaks() -> None:
    async def scenario() -> None:
        async with started(exclusive=APPS_ALONE) as (bridge, robot):
            control = _control(bridge)
            await control.wake_up()
            robot.speech_duration_s = 30.0
            speaking = asyncio.ensure_future(bridge.say("let me finish"))
            assert await until(lambda: robot.speaking)
            reply = await control.run_app(control.apps[0])
            assert "runs alone, and the robot is speaking" in reply
            assert robot.running_behaviors == []
            speaking.cancel()
            await asyncio.gather(speaking, return_exceptions=True)

    run(scenario())
