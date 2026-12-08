"""Robot control: the agent's action commands on a NAOqi robot (``RobotControl``).

A thin, **non-raising** adapter that turns ``NaoqiBridge`` verbs into WICA Commands the agent
chooses among (specs/naoqi-embodiment.md, "``RobotControl``"): wake the motors and rest them, stand
up and — on a robot that can, a Nao — sit down, play one of the robot's expressive reactions,
colour its eyes, and — when the robot has them installed — dance and move its arms, hands or head;
when it sees people, follow one with its head through NAOqi's basic awareness. ``say`` is not here:
that is the output Command (embodiment.py).

Which robot it is comes from the robot (``bridge.robot_info``), never from the config: a Pepper
names no Sit posture, so it gets no ``sit_down``, and the persona is told which body it has
(``body_prompt_section``).

What a robot can play is its catalog, read once at the session's start: the names go into each
Command's description and into the persona (``moves_prompt_section``), and a Command whose catalog
is empty is not registered at all — a simulated Nao has reactions and no dance.

Like every Command, each maps the bridge's failures onto a readable string instead of raising. A
verb that moves the body while the motors are off (``MotorsOffError``) answers with the fix,
``wake_up``: the app never wakes the robot on its own, since waking a robot makes it stand.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from naoqi_bridge import MotorsOffError
from wica import Command

if TYPE_CHECKING:
    from naoqi_bridge import AwarenessSettings, NaoqiBridge, RobotInfo

_MOTORS_OFF = "Can't do that: the motors are off. Call wake_up first."

EYE_COLORS = ("white", "red", "green", "blue", "yellow", "magenta", "cyan")

_REACTION_DESCRIPTION = (
    "Play an expressive reaction: a short animation of the whole body, with its sound. "
    "Valid names: {names}. Use exactly one of these, and use it rarely: most replies need "
    "none. The motors must be on: if the reply says they are off, call wake_up, then play it "
    "again."
)
_DANCE_DESCRIPTION = (
    "Dance: one of the dances installed on the robot, with its music; it lasts a minute or "
    "more, until it ends or you cancel it. Valid names: {names}. Only when asked to dance. The "
    "robot must be standing with room around it, and the motors on."
)
_BODY_ACTION_DESCRIPTION = (
    "Move a part of your body: one of the arm, hand and head movements installed on the "
    "robot. Valid names: {names}. The motors must be on."
)

# What the persona is told of its body, by the model the robot reports. A robot that does not
# say which it is gets no section: the persona's own words ("a humanoid robot") stand.
_BODIES = {
    "nao": (
        "You are a Nao: a small humanoid robot, about knee-high, with two arms, two legs and "
        "a head that turns. You stand and sit on the floor."
    ),
    "pepper": (
        "You are a Pepper: a humanoid robot about as tall as a ten-year-old child, with two "
        "arms, hands that open and close, a head that turns, a tablet on your chest and a "
        "wheeled base in place of legs. You have no command for the wheels or the tablet: you "
        "stay where you are. `wake_up` stands you upright and takes a while, up to twenty "
        "seconds; at rest you lean forward with your head down, so you see only the floor: "
        "nobody in front of you, and no hand sign, until you wake up."
    ),
}
_NO_SIT = " You cannot sit: you have no `sit_down` command."


def can_sit(robot: RobotInfo | None) -> bool:
    """Whether the robot has a Sit posture. A robot that named no postures (the read failed, or a
    caller that does not say) is taken to have one: NAOqi's answer then decides."""
    return robot is None or not robot.postures or "Sit" in robot.postures


def body_prompt_section(robot: RobotInfo | None) -> str:
    """The persona addendum saying which body this is, from what the robot reports; empty when it
    does not say. Starts with a blank line, as every addendum section does."""
    body = _BODIES.get(robot.model or "") if robot is not None else None
    if body is None:
        return ""
    return "\n\n## Your body\n\n" + body + ("" if can_sit(robot) else _NO_SIT)


def moves_prompt_section(control: RobotControl) -> str:
    """The persona addendum naming what this robot can play, appended at startup. Starts with a
    blank line so it reads as a new section after the persona's last line."""
    lines = []
    if control.reactions:
        lines.append(
            "The reactions you can play with `play_reaction`, by exact name: "
            + ", ".join(control.reactions)
            + "."
        )
    if control.dances:
        lines.append(
            "The dances you can do with `dance`, by exact name: "
            + ", ".join(control.dances)
            + "."
        )
    if control.body_actions:
        lines.append(
            "The arm, hand and head movements you can do with `body_action`, by exact name: "
            + ", ".join(control.body_actions)
            + "."
        )
    if not lines:
        lines.append(
            "This robot has no reaction, dance or body movement installed: you have no "
            "command for any."
        )
    lines.append("These are the only ones; do not invent others.")
    return "\n\n## What you can play\n\n" + " ".join(lines)


class RobotControl:
    """The agent's robot action commands, over the embodiment's one ``NaoqiBridge``."""

    def __init__(
        self,
        bridge: NaoqiBridge,
        *,
        reactions: Sequence[str] = (),
        dances: Sequence[str] = (),
        body_actions: Sequence[str] = (),
        tracking: bool = False,
        awareness: AwarenessSettings | None = None,
        robot: RobotInfo | None = None,
    ) -> None:
        self._bridge = bridge
        self.robot = robot
        self.reactions = tuple(reactions)
        self.dances = tuple(dances)
        self.body_actions = tuple(body_actions)
        self._tracking = tracking
        self._awareness = awareness

    def commands(self) -> tuple[Command | Callable[..., Any], ...]:
        """The Commands to register, in order: the motors and postures (``sit_down`` only on a
        robot that can sit), the eyes, then what the catalog holds (each described by its names),
        then — with *tracking* — the tracking pair."""
        actions: list[Command | Callable[..., Any]] = [
            self.wake_up,
            self.rest,
            self.stand_up,
        ]
        if can_sit(self.robot):
            actions.append(self.sit_down)
        actions.append(self.set_eyes_color)
        for method, names, description in (
            (self.play_reaction, self.reactions, _REACTION_DESCRIPTION),
            (self.dance, self.dances, _DANCE_DESCRIPTION),
            (self.body_action, self.body_actions, _BODY_ACTION_DESCRIPTION),
        ):
            if names:
                actions.append(
                    Command(
                        method, description=description.format(names=", ".join(names))
                    )
                )
        if self._tracking:
            actions += [self.start_tracking, self.stop_tracking]
        return tuple(actions)

    async def _do(self, verb: str, call: Callable[[], Any], done: str) -> str:
        """Await *call*, a bridge verb, and answer *done*, or why it did not happen."""
        try:
            await call()
        except MotorsOffError:
            return _MOTORS_OFF
        except Exception as exc:  # noqa: BLE001 - any bridge failure becomes a readable reply
            return f"{verb} failed: {exc}"
        return done

    async def wake_up(self) -> str:
        """Turn your motors on, so you can move: your body stiffens and you get up from rest. They
        are off when you start. Do it before you move, change posture or play anything."""
        return await self._do(
            "wake_up", self._bridge.wake_up, "OK — your motors are on."
        )

    async def rest(self) -> str:
        """Go to rest: settle into a safe crouch and turn your motors off. Do it when asked to rest
        or when the conversation is over; you cannot move again until wake_up."""
        return await self._do(
            "rest", self._bridge.rest, "OK — you are at rest, your motors off."
        )

    async def stand_up(self) -> str:
        """Stand up. Takes a few seconds; the motors must be on."""
        return await self._do(
            "stand_up", self._bridge.stand_up, "OK — you are standing."
        )

    async def sit_down(self) -> str:
        """Sit down on the floor. Takes several seconds, sometimes much longer; the motors must be
        on."""
        return await self._do(
            "sit_down", self._bridge.sit_down, "OK — you are sitting."
        )

    async def set_eyes_color(self, color: str) -> str:
        """Change the colour of your eyes: white (their normal colour), red, green, blue, yellow,
        magenta or cyan. They keep it until you change it again."""
        if color not in EYE_COLORS:
            return (
                f"set_eyes_color failed: unknown colour {color!r}. Valid colours: "
                + ", ".join(EYE_COLORS)
                + "."
            )
        return await self._do(
            "set_eyes_color",
            lambda: self._bridge.change_eyes_color(color),
            f"OK — your eyes are {color}.",
        )

    async def play_reaction(self, name: str) -> str:
        """Play an expressive reaction: a short animation of the whole body, with its sound."""
        return await self._play(
            "play_reaction", self._bridge.expressive_reaction, name, self.reactions
        )

    async def dance(self, name: str) -> str:
        """Dance: one of the dances installed on the robot."""
        return await self._play("dance", self._bridge.dance, name, self.dances)

    async def body_action(self, name: str) -> str:
        """Move a part of your body: one of the arm, hand and head movements installed."""
        return await self._play(
            "body_action", self._bridge.body_action, name, self.body_actions
        )

    async def _play(
        self, verb: str, play: Callable[[str], Any], name: str, names: Sequence[str]
    ) -> str:
        """Play a catalog item to its end; a name the catalog does not hold answers the valid
        ones, so the model corrects itself without another lookup."""
        if name not in names:
            return (
                f"{verb} failed: unknown name {name!r}. Valid names: "
                + ", ".join(names)
                + "."
            )
        return await self._do(verb, lambda: play(name), f"OK — played {name!r}.")

    async def start_tracking(self, person: int | None = None) -> str:
        """Follow a person with your head, to show whom you are paying attention to. Give their
        number from the people in view to follow that person only; leave it out to turn to whoever
        draws your attention. It goes on until you call stop_tracking. Your head moves only while
        your motors are on."""
        settings = self._awareness
        tracking_mode: Any = settings.tracking_mode if settings else "Head"
        try:
            if person is None:
                engagement: Any = settings.engagement_mode if settings else "Unengaged"
                await self._bridge.start_awareness(
                    engagement_mode=engagement, tracking_mode=tracking_mode
                )
            else:
                # Held on that person: no other stimulus takes the head away from them.
                await self._bridge.start_awareness(
                    engagement_mode="FullyEngaged",
                    tracking_mode=tracking_mode,
                    person_id=person,
                )
        except ValueError as exc:
            if person is not None:
                return f"Can't follow person {person}: they are not in view."
            return f"start_tracking failed: {exc}"
        except Exception as exc:  # noqa: BLE001 - any bridge failure becomes a readable reply
            return f"start_tracking failed: {exc}"
        if person is None:
            return "OK — your head now turns to whoever draws your attention."
        return f"OK — your head now follows person {person}."

    async def stop_tracking(self) -> str:
        """Stop following people with your head; it stays where it is."""
        return await self._do(
            "stop_tracking",
            self._bridge.stop_awareness,
            "OK — your head no longer follows anyone.",
        )
