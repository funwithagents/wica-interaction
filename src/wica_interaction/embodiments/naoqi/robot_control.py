"""Robot control: the agent's action commands on a NAOqi robot (``RobotControl``).

A thin, **non-raising** adapter that turns ``NaoqiBridge`` verbs into WICA Commands the agent
chooses among (specs/naoqi-embodiment.md, "``RobotControl``"): wake the motors and rest them, stand
up and — on a robot that can, a Nao — sit down, play one of the robot's expressive reactions,
colour its eyes, and — when the robot has them installed — dance, move its arms, hands or head, and
run an app; follow a person with its head through NAOqi's basic awareness. ``say`` is not here: that is the
``speech`` capability's output (embodiment.py). Two capabilities give them to the agent:
``RobotControlCapability`` (everything but the pair that follows a person) and
``TrackingCapability`` (that pair, which requires ``people``).

Which robot it is comes from the robot (``bridge.robot_info``), never from the config: a Pepper
names no Sit posture, so it gets no ``sit_down``, and the persona is told which body it has
(``body_prompt_section``).

What a robot can play is its catalog, read once at the session's start: the names go into each
Command's description and into ``robot_control``'s instructions (``moves_prompt_section``), and a Command whose catalog
is empty is not registered at all — a simulated Nao has reactions and no dance.

Like every Command, each maps the bridge's failures onto a readable string instead of raising. A
verb that moves the body while the motors are off (``MotorsOffError``) answers with the fix,
``wake_up``: the app never wakes the robot on its own, since waking a robot makes it stand. One the
bridge refuses because something plays alone (``BusyError``) answers what plays and the two ways on:
wait, or cancel it. A catalog item the bridge's ``exclusive`` block names plays alone, the microphone
gate closed for its duration, as while the robot speaks (specs/naoqi-embodiment.md, "Exclusive
behaviors").
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from naoqi_bridge import BusyError, MotorsOffError
from wica import Command

from wica_interaction.capability import Capability

if TYPE_CHECKING:
    from naoqi_bridge import AwarenessSettings, ExclusiveKind, NaoqiBridge, RobotInfo

    from wica_interaction.embodiments.naoqi.embodiment import SpeechGate

_MOTORS_OFF = "Can't do that: the motors are off. Call wake_up first."


def busy_reason(error: BusyError) -> str:
    """The bridge's reason for a ``BusyError``, without the verb's name before it nor its own
    advice after: ``app 'follow-me' is playing and runs alone``."""
    message = str(error)
    _, _, reason = message.partition(": ")
    return (reason or message).split(";")[0]


def busy_reply(error: BusyError) -> str:
    """What a Command answers when the bridge refuses it because something plays alone: the
    bridge's reason, and the two ways on."""
    return (
        f"Can't do that now: {busy_reason(error)}. Cancel what runs with cancel_command, or "
        "try again in a later turn, once it has ended."
    )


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
_APP_DESCRIPTION = (
    "Run an app installed on the robot: it takes your body over while it runs, speaking, "
    "listening and moving by itself, until it ends or you cancel it. Valid names: {names}. Only "
    "when asked for it. The motors must be on."
)
_ALONE = " (plays alone)"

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
    """The section saying which body this is, from what the robot reports; empty when it does not
    say."""
    body = _BODIES.get(robot.model or "") if robot is not None else None
    if body is None:
        return ""
    return "## Your body\n\n" + body + ("" if can_sit(robot) else _NO_SIT)


_MOTORS = (
    "- **Motors.** Your motors are off when you start: your body is limp and you cannot "
    "move. `wake_up` turns them on (you get up from rest), `rest` puts you back in a safe "
    "crouch and turns them off. Wake up before you move, change posture or play anything; "
    "if a command answers that the motors are off, call `wake_up`, then try again. Do not "
    "wake up just to talk: speaking and the colour of your eyes need no motors.\n"
)
_MOTORS_WOKEN = (
    "- **Motors.** Your motors come on by themselves when you become this body: you get up "
    "from rest, which takes a few seconds. `rest` puts you back in a safe crouch and turns "
    "them off, `wake_up` turns them on again. If a command answers that the motors are off, "
    "call `wake_up`, then try again. Speaking and the colour of your eyes need no motors.\n"
)


def moving_prompt_section(control: RobotControl, *, wakes_itself: bool = False) -> str:
    """``robot_control``'s instructions (specs/naoqi-embodiment.md, "Persona"): which body this
    is, when the robot says so, how it moves, then what it can play, by name. *wakes_itself*: the
    body wakes the robot when it becomes the agent's ("Waking on activation")."""
    postures = (
        "`stand_up` and `sit_down` take"
        if can_sit(control.robot)
        else "`stand_up` takes"
    )
    moving = (
        "## How you move\n\n"
        "You have a body. Use it sparingly and in support of the conversation, not at random:\n\n"
        + (_MOTORS_WOKEN if wakes_itself else _MOTORS)
        + f"- **Postures.** {postures} several seconds. Change posture when asked to, not on your "
        "own.\n"
        "- **Reactions, dances, arm, hand and head movements, apps.** What you can play is "
        'listed under "What you can play" below, with the command for each; use only those '
        "names. Keep a reaction for a real moment — something delightful, surprising or "
        "touching — a few times in a conversation at most: most replies have none. Dance, or "
        "run an app, only when asked to.\n"
        "- **While you dance.** A dancer keeps dancing: say a few words at most while a dance "
        "plays. When someone needs a real answer, or asks you to stop, cancel the dance first, "
        "then answer.\n"
        "- **Eyes.** `set_eyes_color` colours your eyes. Use it when asked, or rarely, to mark "
        "a mood.\n\n"
        "Moving is optional — a good spoken reply alone is fine. Don't narrate your movements "
        '("I am waving"); just move.'
    )
    sections = [
        body_prompt_section(control.robot),
        moving,
        moves_prompt_section(control),
    ]
    return "\n\n".join(section for section in sections if section)


def tracking_prompt_section() -> str:
    """The ``tracking`` capability's instructions: following a person with the head, and when."""
    return (
        "## Following a person\n\n"
        "Following a person with your head shows them you are paying attention: "
        "`start_tracking` with their number follows that person, without a number your head "
        "turns to whoever draws your attention, and `stop_tracking` stops it. Your head "
        "moves only while your motors are on. Follow the person you talk with; when they "
        "leave, follow someone else in view if there is one, and stop when nobody is left. "
        "Tracking may go together with speech in the same turn."
    )


def moves_prompt_section(control: RobotControl) -> str:
    """The section naming what this robot can play, part of ``robot_control``'s instructions."""
    lines = []
    catalog: tuple[tuple[ExclusiveKind, tuple[str, ...], str], ...] = (
        (
            "reaction",
            control.reactions,
            "The reactions you can play with `play_reaction`",
        ),
        ("dance", control.dances, "The dances you can do with `dance`"),
        (
            "body_action",
            control.body_actions,
            "The arm, hand and head movements you can do with `body_action`",
        ),
        ("app", control.apps, "The apps you can run with `run_app`"),
    )
    for kind, names, intro in catalog:
        if names:
            marked = [
                name + (_ALONE if control.is_exclusive(kind, name) else "")
                for name in names
            ]
            lines.append(f"{intro}, by exact name: " + ", ".join(marked) + ".")
    if not lines:
        lines.append(
            "This robot has no reaction, dance, body movement or app installed: you have no "
            "command for any."
        )
    lines.append("These are the only ones; do not invent others.")
    if any(_ALONE in line for line in lines):
        lines.append(
            "One marked (plays alone) takes your whole body while it plays: you can neither "
            "speak nor move until it ends, only wait for its command to complete or cancel it "
            "with `cancel_command`. Start it only when nothing else runs, after you have "
            "spoken, in a turn of its own."
        )
    return "## What you can play\n\n" + " ".join(lines)


class RobotControl:
    """The agent's robot action commands, over the embodiment's one ``NaoqiBridge``."""

    def __init__(
        self,
        bridge: NaoqiBridge,
        *,
        reactions: Sequence[str] = (),
        dances: Sequence[str] = (),
        body_actions: Sequence[str] = (),
        apps: Sequence[str] = (),
        awareness: AwarenessSettings | None = None,
        robot: RobotInfo | None = None,
        gate: SpeechGate | None = None,
    ) -> None:
        self._bridge = bridge
        self.robot = robot
        self.reactions = tuple(reactions)
        self.dances = tuple(dances)
        self.body_actions = tuple(body_actions)
        self.apps = tuple(apps)
        self._awareness = awareness
        self._gate = gate

    def is_exclusive(self, kind: ExclusiveKind, name: str) -> bool:
        """Whether the catalog item *name* of *kind* plays alone, as the bridge's ``exclusive``
        block says: by its kind, or by its behavior's or package's Naoqi name."""
        return self._bridge.is_exclusive(kind, name)

    def commands(self) -> tuple[Command | Callable[..., Any], ...]:
        """The Commands to register, in order: the motors and postures (``sit_down`` only on a
        robot that can sit), the eyes, then what the catalog holds (each described by its
        names). The pair that follows a person is ``tracking_commands``."""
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
            (self.run_app, self.apps, _APP_DESCRIPTION),
        ):
            if names:
                actions.append(
                    Command(
                        method, description=description.format(names=", ".join(names))
                    )
                )
        return tuple(actions)

    def tracking_commands(self) -> tuple[Command | Callable[..., Any], ...]:
        """The pair that follows a person with the head: the ``tracking`` capability's."""
        return (self.start_tracking, self.stop_tracking)

    async def _do(self, verb: str, call: Callable[[], Any], done: str) -> str:
        """Await *call*, a bridge verb, and answer *done*, or why it did not happen."""
        try:
            await call()
        except MotorsOffError:
            return _MOTORS_OFF
        except BusyError as exc:
            return busy_reply(exc)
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
            "play_reaction",
            "reaction",
            self._bridge.expressive_reaction,
            name,
            self.reactions,
        )

    async def dance(self, name: str) -> str:
        """Dance: one of the dances installed on the robot."""
        return await self._play("dance", "dance", self._bridge.dance, name, self.dances)

    async def body_action(self, name: str) -> str:
        """Move a part of your body: one of the arm, hand and head movements installed."""
        return await self._play(
            "body_action",
            "body_action",
            self._bridge.body_action,
            name,
            self.body_actions,
        )

    async def run_app(self, name: str) -> str:
        """Run an app installed on the robot, which takes your body over until it ends."""
        return await self._play("run_app", "app", self._bridge.run_app, name, self.apps)

    async def _play(
        self,
        verb: str,
        kind: ExclusiveKind,
        play: Callable[[str], Any],
        name: str,
        names: Sequence[str],
    ) -> str:
        """Play a catalog item to its end; a name the catalog does not hold answers the valid
        ones, so the model corrects itself without another lookup. One that plays alone closes
        the microphone gate for its duration: an app speaks in the robot's own voice, which the
        recognizer would take for the person's."""
        if name not in names:
            return (
                f"{verb} failed: unknown name {name!r}. Valid names: "
                + ", ".join(names)
                + "."
            )
        deaf = (
            self._gate.speaking()
            if self._gate is not None and self.is_exclusive(kind, name)
            else contextlib.nullcontext()
        )
        with deaf:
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


class RobotControlCapability(Capability):
    """The robot's ``robot_control`` capability: the motors, the postures, the eyes and what its
    catalog holds, taught by "Your body", "How you move" and "What you can play". ``control`` is
    the ``RobotControl`` behind them. No effect declared: the bridge publishes no stamp of the
    robot's first motion, so each Command's effect is taken to start when the Command does."""

    embodiment = "naoqi"
    description = "Move: wake up and rest, stand, the eyes, reactions, dances"

    def __init__(
        self,
        control: RobotControl,
        *,
        name: str = "robot_control",
        wakes_itself: bool = False,
    ) -> None:
        self.control = control
        super().__init__(
            name,
            commands=control.commands(),
            instructions=moving_prompt_section(control, wakes_itself=wakes_itself),
        )


class TrackingCapability(Capability):
    """The robot's ``tracking`` capability: ``start_tracking`` and ``stop_tracking``, taught by
    "Following a person"; it requires ``people``."""

    embodiment = "naoqi"
    description = "Follow a person with your head"
    requires = ("people",)

    def __init__(self, control: RobotControl, *, name: str = "tracking") -> None:
        self.control = control
        super().__init__(
            name,
            commands=control.tracking_commands(),
            instructions=tracking_prompt_section(),
        )
