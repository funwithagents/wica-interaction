"""The people in front of a NAOqi robot, as the agent's input: ``PeopleInput``.

The robot's own perception (specs/naoqi-embodiment.md, "People: ``PeopleInput``"), delivered through
the embodiment's ``inputs()``: this module *describes* three World entries and *produces* their
values; the lifecycle registers them and hands it a guarded ``deliver``. It never sees the World.

Who is there is NAOqi's to decide, on the robot: ``bridge.people`` is its people perception (a
person arrives, is present under an id, leaves), ``bridge.awareness`` its basic awareness (whom the
head follows, whom the agent asked it to engage). This module only *words* them, one entry per
concept:

- ``person_event`` — what just happened, one-shot like ``speech_input``: a person came into view, or
  left it. It wakes the agent only on whom it attends to: the person it follows leaving, or a
  person arriving while it follows nobody. Any other change only shows in ``people_in_view``.
- ``people_in_view`` — who is present now, and where. Standing; never wakes the agent.
- ``tracked_person`` — whom the head follows, or that it follows nobody. Standing; never wakes.

A number is NAOqi's id for a person while it perceives them, not an identity: someone who walks
out of view and back, or only moves around, may come back under another. Nothing here says *the
same person* or a name.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Literal

from naoqi_bridge import AwarenessReport, NaoqiBridge, PeopleReport, Person
from wica import Content, TextPart

from wica_interaction.capability import Capability, Deliver, InputEntry
from wica_interaction.latency import perception

logger = logging.getLogger(__name__)

PERSON_EVENT = "person_event"
PEOPLE_IN_VIEW = "people_in_view"
TRACKED_PERSON = "tracked_person"

# How long an event stays in the World: one-shot, like speech_input.
PERSON_EVENT_TTL = timedelta(seconds=2)
# Events written closer together than this are written as one, so the step the first wakes reads
# them all.
EVENT_JOIN_S = 0.5
# The standing entries are re-rendered this often: NAOqi publishes arrivals and departures, not a
# person moving.
STANDING_REFRESH_S = 1.0
# A person further to a side than this angle, seen from the robot's body, is "to your left/right".
SIDE_ANGLE_RAD = 0.3

Side = Literal["left", "front", "right"]


@dataclass(frozen=True)
class PersonChange:
    """One of ``person_event``'s: what just happened to a person."""

    kind: Literal["arrived", "present", "left"]  # present: already in view at start
    person: int
    side: Side | None = None
    distance_m: float | None = None
    # wakes the agent: the tracked person leaving, or an arrival with nobody tracked
    wakes: bool = False


@dataclass(frozen=True)
class PersonInView:
    """One of ``people_in_view``'s."""

    person: int
    side: Side
    distance_m: float | None
    visible: bool = (
        True  # False: NAOqi keeps them present but does not see them right now
    )


@dataclass(frozen=True)
class TrackedPerson:
    """``tracked_person``'s value."""

    active: bool  # basic awareness runs
    person: int | None = None  # the person the head follows
    pinned: int | None = None  # the person the agent chose; None: awareness chooses


# --- Wording ---------------------------------------------------------------------------------


def side_of(person: Person) -> Side:
    """Where a person stands, seen from the robot's body: NAOqi's y points to the robot's left."""
    x, y, _ = person.position_robot
    angle = math.atan2(y, max(x, 1e-6))
    if angle > SIDE_ANGLE_RAD:
        return "left"
    if angle < -SIDE_ANGLE_RAD:
        return "right"
    return "front"


def rounded(distance_m: float) -> float | None:
    """A distance as coarsely as it is said: to 0.1 m below a metre, to 0.5 m from there; ``None``
    for one NAOqi did not measure."""
    if not math.isfinite(distance_m) or distance_m <= 0:
        return None
    step = 0.1 if distance_m < 1.0 else 0.5
    return round(round(distance_m / step) * step, 1)


def place(side: Side | None, distance_m: float | None) -> str:
    """``about 0.7 m away, in front of you``."""
    where = {
        "left": "to your left",
        "front": "in front of you",
        "right": "to your right",
        None: "",
    }[side]
    how_far = f"about {distance_m:g} m away" if distance_m is not None else ""
    return ", ".join(part for part in (how_far, where) if part)


def _described(person: int, side: Side | None, distance_m: float | None) -> str:
    where = place(side, distance_m)
    return f"person {person}, {where}" if where else f"person {person}"


def event_text(change: PersonChange) -> str:
    who = _described(change.person, change.side, change.distance_m)
    if change.kind == "arrived":
        return f"A person came into view: {who}."
    if change.kind == "present":
        return f"A person is in view as you start: {who}."
    if change.wakes:
        return f"Person {change.person}, whom your head was following, left your view."
    return f"Person {change.person} left your view."


def events_text(changes: Sequence[PersonChange]) -> str:
    return " ".join(event_text(change) for change in changes)


def people_text(people: Sequence[PersonInView]) -> str:
    if not people:
        return "Nobody is in view."
    listed = []
    for person in people:
        where = place(person.side, person.distance_m)
        if not person.visible:
            where = "; ".join(p for p in (where, "out of your sight right now") if p)
        listed.append(
            f"person {person.person} ({where})" if where else f"person {person.person}"
        )
    return "In view: " + ", ".join(listed) + "."


def tracked_line(tracked: TrackedPerson) -> str:
    if not tracked.active:
        return "You are not following anyone with your head."
    if tracked.pinned is not None:
        if tracked.person == tracked.pinned:
            return f"Your head is following person {tracked.pinned}, as you chose."
        return f"You chose to follow person {tracked.pinned}; your head is turning to them."
    if tracked.person is not None:
        return f"Your head is following person {tracked.person}."
    return "Your head will turn to whoever draws your attention; it follows nobody yet."


def person_event_wakes(old: Any, new: Any) -> bool:
    """Whether a ``person_event`` write wakes the agent: it brings a change that wakes and was not
    in the previous value (a change joined to an earlier write does not wake twice)."""
    before = old or ()
    return any(change.wakes and change not in before for change in new or ())


def people_prompt_section() -> str:
    """The ``people`` capability's instructions: who the robot sees, and when that wakes it."""
    return (
        "## The people around you\n\n"
        "You see the people in front of you. Your world tells you who is there: "
        "`people_in_view` lists them with a number each and where they stand, "
        "`tracked_person` says whom your head follows, and `person_event` tells you when "
        "someone came into view or left it. A number is only a label for someone while you "
        "see them: never say it aloud, and the same person may come back under another "
        "number, so never assume you know who they are.\n\n"
        "You are woken by the people around you in two cases only: someone comes into view "
        "while your head follows nobody, and the person your head follows leaves. You may "
        "greet someone who arrives and see off someone who leaves, briefly, or do neither: "
        "never break off a conversation for it. Other comings and goings only show in "
        "`people_in_view`, for you to know, not to react to."
    )


# --- Reading the bridge's reports --------------------------------------------------------------


def people_in_view(report: PeopleReport) -> tuple[PersonInView, ...] | None:
    """Who is present, as the standing entry holds it; ``None`` (omitted) while people perception
    is not running: unknown, not nobody."""
    if not report.active:
        return None
    return tuple(
        PersonInView(p.person_id, side_of(p), rounded(p.distance), p.visible)
        for p in sorted(report.people, key=lambda p: p.person_id)
    )


def tracked_person(report: AwarenessReport, people: PeopleReport) -> TrackedPerson:
    """Whom the head follows, as the standing entry holds it. Awareness may go on naming a person
    who left: one *people* no longer holds is followed no more (while perception is off, who is
    present is unknown, and awareness is taken at its word)."""
    if not (report.active and report.running):
        return TrackedPerson(active=False)
    person = report.tracked_person_id
    if people.active and person not in present_ids(people):
        person = None
    return TrackedPerson(active=True, person=person, pinned=report.engaged_person_id)


def present_ids(report: PeopleReport) -> frozenset[int]:
    return frozenset(p.person_id for p in report.people)


def tracked_ids(report: AwarenessReport) -> frozenset[int]:
    """The people the agent attends to: the one the head follows and the one it chose."""
    if not (report.active and report.running):
        return frozenset()
    ids = (report.tracked_person_id, report.engaged_person_id)
    return frozenset(i for i in ids if i is not None)


def _serializer(render: Callable[[Any], str]) -> Callable[[Any, Any], Content]:
    def serialize(value: Any, previous: Any) -> Content:
        if value is None:
            return []
        return [TextPart(render(value))]

    return serialize


def _wall_ns(monotonic_ts: float) -> int:
    """A bridge stamp (``time.monotonic()``) on the wall clock, in nanoseconds."""
    return time.time_ns() - int((time.monotonic() - monotonic_ts) * 1e9)


class PeopleInput:
    """The people NAOqi perceives, as an embodiment ``Input`` (specs/embodiment.md)."""

    def __init__(
        self,
        bridge: NaoqiBridge,
        *,
        clock: Callable[[], float] = time.monotonic,
        refresh_s: float = STANDING_REFRESH_S,
    ) -> None:
        self._bridge = bridge
        self._clock = clock
        self._refresh_s = refresh_s
        self._deliver: Deliver | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._standing_values: dict[str, Any] = {}
        self._last_event: tuple[PersonChange, ...] = ()
        self._last_event_at = -math.inf
        # The people tracked as this module last saw them; one awareness dropped because they
        # left stays until their departure has been judged (the two watchers are separate tasks).
        self._tracked: set[int] = set()
        self._entries = (
            InputEntry(
                PERSON_EVENT,
                tuple,
                serialize_fn=_serializer(events_text),
                triggers_llm_call=True,
                trigger_condition_fn=person_event_wakes,
                ttl=PERSON_EVENT_TTL,
                display_fn=lambda value: f"👤 {events_text(value)}",
            ),
            InputEntry(
                PEOPLE_IN_VIEW,
                tuple,
                serialize_fn=_serializer(people_text),
                display_fn=lambda value: f"👥 {people_text(value)}",
            ),
            InputEntry(
                TRACKED_PERSON,
                TrackedPerson,
                serialize_fn=_serializer(tracked_line),
                display_fn=lambda value: f"🎯 {tracked_line(value)}",
            ),
        )

    @property
    def entries(self) -> Sequence[InputEntry]:
        return self._entries

    async def start(self, deliver: Deliver) -> None:
        """Deliver who is already there, then follow the bridge's reports. The subscriptions are
        taken in the same loop step as the snapshot, so nothing published in between is lost."""
        self._deliver = deliver
        self._tracked = set()  # departures while stopped were not judged
        people = self._bridge.people.changes(every=True)
        awareness = self._bridge.awareness.changes(every=True)
        snapshot = self._bridge.people.value
        self._refresh()
        if snapshot.active and snapshot.people:
            self._event(
                [self._change("present", p) for p in snapshot.people],
                origin=snapshot.ts,
                arrivals=True,
            )
        loop = asyncio.get_running_loop()
        self._tasks = [
            loop.create_task(self._watch_people(people)),
            loop.create_task(self._watch_awareness(awareness)),
            loop.create_task(self._refresh_forever()),
        ]

    async def stop(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._deliver = None

    # --- The watchers --------------------------------------------------------------------------

    async def _watch_people(self, reports: Any) -> None:
        try:
            async for report in reports:
                self._on_people(report)
        except Exception:
            logger.exception(
                "the people watcher failed; the people entries stop changing"
            )

    async def _watch_awareness(self, reports: Any) -> None:
        try:
            async for _ in reports:
                self._refresh()
        except Exception:
            logger.exception("the awareness watcher failed")

    async def _refresh_forever(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._refresh_s)
                self._refresh()
        except Exception:
            logger.exception("the people refresher failed")

    def _on_people(self, report: PeopleReport) -> None:
        # Departures first: someone arriving on the report that loses the followed person arrives
        # while nobody is followed.
        # Only a person seen walking away is an event, and only the one the head followed: the
        # others just disappear from who is in view.
        gone = [d.person_id for d in report.left if d.reason == "left"]
        followed = [i for i in gone if i in self._tracked]
        if followed:
            self._event(
                [PersonChange("left", i, wakes=True) for i in followed],
                origin=report.ts,
                arrivals=False,
            )
        self._tracked -= {d.person_id for d in report.left}
        by_id = {p.person_id: p for p in report.people}
        arrived = [by_id[i] for i in report.arrived if i in by_id]
        if arrived:
            self._event(
                [self._change("arrived", p) for p in arrived],
                origin=report.ts,
                arrivals=True,
            )
        self._refresh()

    def _change(
        self, kind: Literal["arrived", "present"], person: Person
    ) -> PersonChange:
        return PersonChange(
            kind, person.person_id, side_of(person), rounded(person.distance)
        )

    def _event(
        self, changes: list[PersonChange], *, origin: float, arrivals: bool
    ) -> None:
        """Write *changes* to ``person_event`` inside a perception span from *origin*. Arrivals
        are written only while nobody else is tracked, and then they wake the agent."""
        if arrivals:
            newcomers = {change.person for change in changes}
            self._note_tracked()
            if self._tracked - newcomers:
                return
            changes = [replace(change, wakes=True) for change in changes]
        now = self._clock()
        value = tuple(changes)
        if now - self._last_event_at < EVENT_JOIN_S:
            value = self._last_event + value
        self._last_event, self._last_event_at = value, now
        with perception("person event", _wall_ns(origin)):
            self._write(PERSON_EVENT, value)

    def _note_tracked(self) -> None:
        """Refresh who is tracked: whom awareness names, among the people present, since NAOqi may
        go on naming someone who left. One tracked who is no longer present is kept until the
        people watcher, which may run after this, has judged their departure."""
        present = present_ids(self._bridge.people.value)
        unjudged = self._tracked - present
        named = tracked_ids(self._bridge.awareness.value)
        self._tracked = set((named & present) | unjudged)

    def _refresh(self) -> None:
        """Re-render the standing entries; write each only when its value changed."""
        self._note_tracked()
        self._standing(PEOPLE_IN_VIEW, people_in_view(self._bridge.people.value))
        self._standing(
            TRACKED_PERSON,
            tracked_person(self._bridge.awareness.value, self._bridge.people.value),
        )

    def _standing(self, key: str, value: Any) -> None:
        if key in self._standing_values and self._standing_values[key] == value:
            return
        self._standing_values[key] = value
        self._write(key, value)

    def _write(self, key: str, value: Any) -> None:
        if self._deliver is not None:
            self._deliver(key, value)


class PeopleCapability(Capability):
    """The robot's ``people`` capability: the entries of the people NAOqi sees and the producer
    that writes them, taught by "The people around you". ``people`` is the ``PeopleInput``, for a
    UI to read."""

    embodiment = "naoqi"
    description = "Know who is in front of you"

    def __init__(self, people: PeopleInput, *, name: str = "people") -> None:
        self.people = people
        super().__init__(
            name,
            entries=people.entries,
            instructions=people_prompt_section(),
            producer=people,
        )
