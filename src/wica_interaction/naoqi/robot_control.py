"""Robot control: the agent's action commands on a NAOqi robot (``RobotControl``).

A thin, **non-raising** adapter that turns ``NaoqiBridge`` verbs into WICA Commands the agent
chooses among (specs/naoqi-embodiment.md, "``RobotControl``"): wake the motors and rest them, stand
up and sit down, play one of the robot's expressive reactions, colour its eyes, and — when the robot
has them installed — dance and move its arms; when it sees people, follow one with its head through
NAOqi's basic awareness. ``say`` is not here: that is the output Command (embodiment.py).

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
    from naoqi_bridge import AwarenessSettings, NaoqiBridge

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
    "Move the arms: one of the arm movements installed on the robot. Valid names: {names}. "
    "The motors must be on."
)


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
            "The arm movements you can do with `body_action`, by exact name: "
            + ", ".join(control.body_actions)
            + "."
        )
    if not lines:
        lines.append(
            "This robot has no reaction, dance or arm movement installed: you have no "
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
    ) -> None:
        self._bridge = bridge
        self.reactions = tuple(reactions)
        self.dances = tuple(dances)
        self.body_actions = tuple(body_actions)
        self._tracking = tracking
        self._awareness = awareness

    def commands(self) -> tuple[Command | Callable[..., Any], ...]:
        """The Commands to register, in order: the motors and postures, the eyes, then what the
        catalog holds (each described by its names), then — with *tracking* — the tracking pair."""
        actions: list[Command | Callable[..., Any]] = [
            self.wake_up,
            self.rest,
            self.stand_up,
            self.sit_down,
            self.set_eyes_color,
        ]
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
        are off when you start. Do it before you move, stand, sit or play anything."""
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
        """Move the arms: one of the arm movements installed on the robot."""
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
