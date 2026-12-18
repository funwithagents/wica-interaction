"""The people in front of the Reachy Mini, as the agent's input: ``PeopleInput``.

The robot's own perception (specs/reachy-embodiment.md, "People: ``PeopleInput``"), delivered through
the embodiment's ``inputs()`` — the mirror of its Commands (specs/embodiment.md): this module
*describes* four World entries and *produces* their values; the lifecycle registers the entries and
hands it a guarded ``deliver``. It never sees the World.

The word is the bridge's: a *person* is someone the bridge holds present (reachy-mini-bridge
specs/vision/perception.md, "The people present") — not someone known, a track — a face confirmed over 0.3 s, kept while a
move of the robot's own looks away, dropped after 2 s missing where the camera looks (``"left"``) or
20 s unseen (``"unseen"``). Whom the head follows, and whether that person is inside the personal
space, is its head tracker's (specs/motion/head_tracking.md). This module only *words* it, one entry
per concept:

- ``person_event`` — what just happened, one-shot like ``speech_input``: a person came into view, or
  left it. It wakes the agent only on whom it attends to: the tracked person (followed or pinned)
  leaving, or a person arriving while nobody is tracked. Every other change is not an event at all:
  it only changes ``people_in_view``, so a step another input wakes never reads it as news.
- ``people_in_view`` — who is present now, and where. Standing; never wakes the agent.
- ``personal_space`` — which person, if any, is inside the personal space. Standing; never wakes.
- ``tracked_person`` — whom the head follows, or that it follows nobody. Standing; never wakes.

The standing entries are the app's exception to "no mirrored embodiment state" (specs/app.md, "World,
Commands, persona"): the agent holds the tracking Commands, and decides on what they say.

Every line says what was perceived and no more: a number is a track, not an identity — the same
person coming back after a break gets a new one — so nothing here says *the same person* or a name.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Literal

from reachy_mini_bridge import (
    Face,
    HeadTrackingReport,
    PeopleReport,
    Person,
    ReachyMiniBridge,
)
from reachy_mini_bridge.tracing import wall_clock
from wica import Content, TextPart

from wica_interaction.capability import Capability
from wica_interaction.embodiment import Deliver, InputEntry
from wica_interaction.latency import PerceptionStep, perception

logger = logging.getLogger(__name__)

PERSON_EVENT = "person_event"
PEOPLE_IN_VIEW = "people_in_view"
PERSONAL_SPACE = "personal_space"
TRACKED_PERSON = "tracked_person"

# A person event is one-shot, like an utterance: the step it wakes observes it, then the World clears
# it (specs/app.md, "Inputs are transient").
PERSON_EVENT_TTL = timedelta(seconds=2)
# A second event this soon after the first is written *with* it, so two arrivals on one coalescing
# window both reach the step they wake rather than the second replacing the first.
EVENT_JOIN_S = 0.5
# How often the standing entries are re-rendered between changes (a person moving to the other side,
# coming nearer); each is written only when its value changed.
STANDING_REFRESH_S = 1.0
# How long the personal space says what just changed (someone came in, stepped out) before it is
# rewritten settled, so a step running within those seconds reads that it just happened.
SPACE_CHANGE_S = 2.0

# The side a face is on, from its normalised x in [-1, 1]: the outer thirds are left and right. The
# robot's camera is not mirrored, so the image's right is the robot's right.
_SIDE_THRESHOLD = 1.0 / 3.0

Side = Literal["left", "front", "right"]


# --- The values the entries hold -------------------------------------------------------------------
#
# The World holds what was perceived, as objects: each serializer words it for the prompt, each
# display_fn for the transcript. Positions are kept as coarsely as they are said — a side, a distance
# to the 0.1 m (0.5 m past a metre) — so a person swaying changes no value and writes nothing.


@dataclass(frozen=True)
class PersonChange:
    """One thing that just happened to a person: ``arrived`` (came into view), ``present`` (already
    in view when the input started), ``left`` (seen walking away). ``wakes``: it concerns whom the
    robot attends to — the tracked person leaving, or an arrival with nobody tracked — so it wakes the
    agent (``person_event_wakes``)."""

    kind: Literal["arrived", "present", "left"]
    person: int
    side: Side | None = None
    distance_m: float | None = None
    wakes: bool = False


@dataclass(frozen=True)
class PersonInView:
    """A person present: where they were last seen, and whether the camera can see them now."""

    person: int
    side: Side
    distance_m: float | None
    in_view: bool = True


@dataclass(frozen=True)
class PersonalSpace:
    """The ``personal_space`` entry's value while it is judged (the head following someone):
    the person inside it, or ``None`` for nobody, and how far they are; for ``SPACE_CHANGE_S`` after
    a change, what just happened: ``came_in``, or ``stepped_out`` with the person who ``left``."""

    person: int | None
    distance_m: float | None = None
    change: Literal["came_in", "stepped_out"] | None = None
    left: int | None = None


@dataclass(frozen=True)
class TrackedPerson:
    """Whom the head follows: ``active`` (tracking on), the ``person`` followed, the ``pinned`` one the
    agent chose (``None``: the bridge's automatic choice), and whether that pinned person is present."""

    active: bool
    person: int | None = None
    pinned: int | None = None
    pinned_present: bool = False


# --- From the bridge's reports -----------------------------------------------------------------------


def side_of(face: Face) -> Side:
    if face.x < -_SIDE_THRESHOLD:
        return "left"
    if face.x > _SIDE_THRESHOLD:
        return "right"
    return "front"


def rounded(distance_m: float | None) -> float | None:
    """A distance as coarsely as it is said: to 0.1 m under a metre, to 0.5 m from there; ``None``
    when the bridge has none (no camera model, a detector without a size)."""
    if distance_m is None or not math.isfinite(distance_m) or distance_m <= 0:
        return None
    if distance_m < 0.95:
        return max(round(distance_m, 1), 0.1)
    return round(distance_m * 2) / 2


def person_in_view(person: Person) -> PersonInView:
    return PersonInView(
        person.track_id,
        side_of(person.face),
        rounded(person.face.distance_m),
        person.in_view,
    )


def change(
    kind: Literal["arrived", "present"], person: Person, *, wakes: bool = False
) -> PersonChange:
    return PersonChange(
        kind,
        person.track_id,
        side_of(person.face),
        rounded(person.face.distance_m),
        wakes=wakes,
    )


def person_event_wakes(old: Any, new: Any) -> bool:
    """``person_event`` wakes the agent when a write brings a change that wakes (the tracked person
    leaving, an arrival with nobody tracked) and that the previous value did not already hold — so
    a quiet change appended to a waking one (``EVENT_JOIN_S``) does not wake twice."""
    if not isinstance(new, tuple):
        return False
    before = old if isinstance(old, tuple) else ()
    return any(isinstance(c, PersonChange) and c.wakes and c not in before for c in new)


def tracked_ids(tracking: HeadTrackingReport) -> set[int]:
    """The people tracking is on: the one the head follows and the one the agent pinned."""
    if not tracking.active:
        return set()
    return {t for t in (tracking.track_id, tracking.pinned_track_id) if t is not None}


def people_in_view(people: PeopleReport) -> tuple[PersonInView, ...] | None:
    """``people_in_view``: who is present; ``None`` (the entry omitted) while detection is not
    running — not knowing is not *nobody*."""
    if not people.active:
        return None
    return tuple(person_in_view(u) for u in people.people)


def tracked_person(
    tracking: HeadTrackingReport, present: frozenset[int]
) -> TrackedPerson:
    """``tracked_person``: whom the head follows, or that it follows nobody."""
    if not tracking.active:
        return TrackedPerson(active=False)
    pinned = tracking.pinned_track_id
    return TrackedPerson(
        active=True,
        person=tracking.track_id,
        pinned=pinned,
        pinned_present=pinned is not None and pinned in present,
    )


def personal_space(
    people: PeopleReport, tracking: HeadTrackingReport
) -> PersonalSpace | None:
    """``personal_space``: judged only while the head follows someone (the bridge judges it for the
    followed person), so ``None`` — the entry omitted — with tracking off."""
    if not tracking.active or not people.active:
        return None
    if not tracking.in_personal_space or tracking.track_id is None:
        return PersonalSpace(None)
    distance = next(
        (u.face.distance_m for u in people.people if u.track_id == tracking.track_id),
        None,
    )
    return PersonalSpace(tracking.track_id, rounded(distance))


def personal_space_changed(old: Any, new: Any) -> bool:
    """``personal_space`` wakes the agent when who is inside changes — someone entering, leaving,
    another taking their place — while it is judged; not when tracking starts or stops in itself, nor
    when the person inside only moves. Tracking that starts on a person already inside does wake: it is
    the first time the agent can learn someone is that close."""
    if not isinstance(new, PersonalSpace):
        return False
    before = old.person if isinstance(old, PersonalSpace) else None
    return before != new.person


# --- The wordings ------------------------------------------------------------------------------------

_SIDES: dict[Side, str] = {
    "left": "to your left",
    "front": "in front of you",
    "right": "to your right",
}


def about(distance_m: float | None) -> str | None:
    """A (rounded) distance said: ``about 0.7 m away``; ``None`` without one."""
    return None if distance_m is None else f"about {distance_m:.1f} m away"


def place(side: Side | None, distance_m: float | None) -> str:
    """How far and where: ``about 0.7 m away, in front of you``."""
    parts = [p for p in (about(distance_m), _SIDES[side] if side else None) if p]
    return ", ".join(parts)


def change_line(event: PersonChange) -> str:
    if event.kind == "left":
        if event.wakes:
            return (
                f"Person {event.person}, whom your head was following, left your view."
            )
        return f"Person {event.person} left your view."
    where = place(event.side, event.distance_m)
    lead = (
        "A person came into view"
        if event.kind == "arrived"
        else "A person is in view as you start"
    )
    return f"{lead}: person {event.person}{', ' + where if where else ''}."


def events_text(events: tuple[PersonChange, ...]) -> str:
    return "\n".join(change_line(e) for e in events)


def people_text(people: tuple[PersonInView, ...]) -> str:
    if not people:
        return "Nobody is in view."
    return f"In view: {', '.join(_person_text(u) for u in people)}."


def _person_text(person: PersonInView) -> str:
    details = [place(person.side, person.distance_m)]
    if not person.in_view:
        details.append("out of your sight right now")
    return f"person {person.person} ({'; '.join(d for d in details if d)})"


def tracked_line(tracked: TrackedPerson) -> str:
    if not tracked.active:
        return "You are not following anyone with your head."
    if tracked.person is not None:
        if tracked.pinned == tracked.person:
            return f"Your head is following person {tracked.person}, as you chose."
        return f"Your head is following person {tracked.person}."
    if tracked.pinned is not None:
        # The bridge reports the pin from the call and the follow from the pinned person's next
        # sighting: present means "about to", gone means the head waits on someone who left.
        if tracked.pinned_present:
            return (
                f"Your head is turning to follow person {tracked.pinned}, as you chose."
            )
        return (
            f"You chose to follow person {tracked.pinned}, who is not in view; "
            "your head is waiting for them."
        )
    return "Your head will follow whoever comes in front of you; it follows nobody yet."


def personal_space_line(value: PersonalSpace) -> str:
    distance = about(value.distance_m)
    where = f" ({distance})" if distance else ""
    if value.change == "stepped_out" and value.left is not None:
        return (
            f"Person {value.left} just stepped back out of your personal space; "
            "nobody is in it now."
        )
    if value.person is None:
        return "Nobody is in your personal space."
    if value.change == "came_in":
        return (
            f"Person {value.person} just came into your personal space: "
            f"they are very close to you{where}."
        )
    return f"Person {value.person} is in your personal space, very close to you{where}."


def _serializer(render: Callable[[Any], str]) -> Callable[[Any, Any], Content]:
    """An entry's serialize_fn: *render* words the value; ``None`` renders nothing (the entry
    omitted)."""

    def serialize(value: Any, previous: Any) -> Content:
        if value is None:
            return []
        return [TextPart(render(value))]

    return serialize


def people_prompt_section() -> str:
    """The ``people`` capability's instructions: the people the robot sees, and the entries that
    say so (specs/reachy-embodiment.md, "Persona")."""
    return (
        "## The people around you\n\n"
        "A camera in your head sees the faces of the people in front of you. Each "
        "person gets a number while they stay in view (person 3). A number is a label, not a name: "
        "never say it aloud, and someone who comes back later may get a new one. You cannot tell "
        "who anyone is.\n\n"
        f"- `{PERSON_EVENT}` tells you what just happened: a person came into view, or left your "
        "view. It wakes you only twice: when someone comes into view while your head follows "
        "nobody, and when the person your head follows leaves. Other comings and goings only "
        "change who is in view: they are for you to know, not to react to. You may greet someone "
        "who arrives or say goodbye to the person who leaves, or do nothing; don't break off a "
        "conversation for it.\n"
        f"- `{PEOPLE_IN_VIEW}` tells you who is in view right now, and where.\n"
        f"- `{PERSONAL_SPACE}` tells you which person, if any, is very close to you, inside your "
        "personal space. It is only known while your head follows someone.\n"
        f"- `{TRACKED_PERSON}` tells you whom your head is following, if anyone."
    )


def tracking_prompt_section() -> str:
    """The ``tracking`` capability's instructions: following a person with the head, and when
    (specs/reachy-embodiment.md, "Persona")."""
    return (
        "## Following a person\n\n"
        "Following a person with your head shows them you are paying attention: "
        "`start_tracking(person)` follows that person, `start_tracking()` follows whoever is in "
        "front of you, and `stop_tracking()` stops. When someone comes into view and your head is "
        "not following anyone, start following them. When several people are in view, follow the "
        "one you are talking with. When the person you follow leaves and someone else is in view, "
        f"follow them (your head may already have turned to them: `{TRACKED_PERSON}` says); when "
        "nobody is left, stop. Following collides with nothing: it may go in the same turn as "
        "speaking or an emotion."
    )


# --- The producer --------------------------------------------------------------------------------


class PeopleInput:
    """The people in view, as an ``Input`` (specs/embodiment.md): four entries and the producer that
    writes them from the bridge's ``people`` and ``head_tracking``.

    ``start`` spawns three tasks on the running loop — a watcher per observable, each reading every
    published report in order (``changes(every=True)``: a busy loop misses no arrival), and the
    standing entries' refresher — and ``stop`` cancels and awaits them. The people watcher snapshots
    who is already present in the same loop step as it subscribes (a subscription sees only what is
    published after it), so whoever stands in front of the robot at launch is announced too.
    Everything runs on the one loop, so the bookkeeping needs no lock. *clock* is a test seam.
    """

    def __init__(
        self,
        bridge: ReachyMiniBridge,
        *,
        clock: Callable[[], float] = time.monotonic,
        refresh_s: float = STANDING_REFRESH_S,
    ) -> None:
        self._bridge = bridge
        self._clock = clock
        self._refresh_s = refresh_s
        self._deliver: Deliver | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._written: dict[str, Any] = {}  # each standing entry's value last delivered
        self._event: tuple[
            PersonChange, ...
        ] = ()  # the events last delivered, and when
        self._event_at = -math.inf
        self._space_changed_at = (
            -math.inf
        )  # when personal_space last said what just changed
        # The people tracked (followed or pinned) as this module last saw them; one dropped from
        # tracking because they are no longer present stays until their departure is judged.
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
                PERSONAL_SPACE,
                PersonalSpace,
                serialize_fn=_serializer(personal_space_line),
                display_fn=lambda value: f"📏 {personal_space_line(value)}",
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
        """Begin delivering: the watchers and the refresher, on the running loop. Returns once each
        has taken its first step — the snapshot delivered, the subscriptions open."""
        await self.stop()
        self._deliver = deliver
        self._written = {}
        self._tracked = tracked_ids(self._bridge.head_tracking.value)
        loop = asyncio.get_running_loop()
        self._tasks = [
            loop.create_task(self._guarded(self._watch_people())),
            loop.create_task(self._guarded(self._watch_tracking())),
            loop.create_task(self._guarded(self._refresh_loop())),
        ]
        await asyncio.sleep(0)

    async def stop(self) -> None:
        """Cancel the watchers and the refresher and wait for them; nothing is delivered after."""
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._deliver = None

    async def _guarded(self, work: Any) -> None:
        """A watcher that fails is logged and ends: the robot keeps running, the entries stop
        changing. Cancellation (``stop``) propagates untouched."""
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "the people input's watcher failed; its entries stop changing"
            )

    async def _watch_people(self) -> None:
        # The snapshot and the subscription in one loop step: no await between reading who is
        # present and the iterator's first drive, which is when its buffer is created.
        present = self._bridge.people.value
        self._refresh()
        if present.active and present.people:
            ids = {u.track_id for u in present.people}
            wakes = self._nobody_tracked_but(ids, present=ids)
            self._events(
                tuple(change("present", u, wakes=wakes) for u in present.people),
                present,
            )
        async for report in self._bridge.people.changes(every=True):
            self._on_people(report)

    async def _watch_tracking(self) -> None:
        async for _report in self._bridge.head_tracking.changes(every=True):
            self._refresh()

    async def _refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(self._refresh_s)
            self._refresh()

    def _on_people(self, report: PeopleReport) -> None:
        arrived = set(report.arrived)
        # Judged against who was tracked before this report: an arrival wakes when nobody is
        # tracked but the arrivals themselves (the automatic target may have grabbed one already).
        welcome = bool(arrived) and self._nobody_tracked_but(
            arrived, present={u.track_id for u in report.people}
        )
        events = [
            change("arrived", u, wakes=welcome)
            for u in report.people
            if u.track_id in arrived
        ]
        # Only someone seen walking away is an event: "unseen" (not looked at for a while) and
        # "stopped" (detection stopped) say nothing about the person; the standing entries follow.
        events += [
            PersonChange("left", d.track_id, wakes=d.track_id in self._tracked)
            for d in report.left
            if d.reason == "left"
        ]
        if events:
            self._events(tuple(events), report)
        # A departure judged, the departed person is no longer kept as tracked.
        self._tracked -= {d.track_id for d in report.left}
        self._refresh()

    def _nobody_tracked_but(self, people: Iterable[int], *, present: set[int]) -> bool:
        """Whether no person *present* is tracked but *people* (an arrival the tracker grabbed
        first). A pin on someone who left (the bridge keeps it) is nobody: the head waits on an
        empty spot, and a newcomer is worth waking for."""
        return not ((self._tracked & present) - set(people))

    def _events(self, events: tuple[PersonChange, ...], report: PeopleReport) -> None:
        """Write the changes of *events* that wake the agent as the person event — appended to the
        previous ones when they landed less than ``EVENT_JOIN_S`` ago, so a step woken by both
        reads both. A change that does not wake is not an event: written, it would sit in the
        World for ``PERSON_EVENT_TTL`` and a step another input woke (a finished command) would read
        it as something that just happened; it shows only in the standing entries."""
        events = tuple(e for e in events if e.wakes)
        if not events:
            return
        now = self._clock()
        if self._event and now - self._event_at < EVENT_JOIN_S:
            events = self._event + events
        self._event, self._event_at = events, now
        # The latency view's origin (specs/latency-view.md): an arrival's first sighting, before the
        # bridge confirmed it, else the frame of this report; the write happens inside its span.
        observed = _ns(report.ts)
        arrivals = [
            u.first_seen_ts
            for u in report.people
            if u.track_id in report.arrived
            and any(e.kind == "arrived" and e.person == u.track_id for e in events)
        ]
        steps: list[PerceptionStep] = []
        origin = observed
        if arrivals:
            origin = min(observed, _ns(min(arrivals)))
            steps.append(
                PerceptionStep("confirming the person", "wait", origin, observed)
            )
        with perception("person event", origin, steps):
            self._write(PERSON_EVENT, events)

    def _refresh(self) -> None:
        """Re-render the standing entries from the bridge's current reports, noting who is tracked;
        write each only when its value changed."""
        people = self._bridge.people.value
        tracking = self._bridge.head_tracking.value
        present = frozenset(u.track_id for u in people.people)
        # Tracking as it stands, keeping one it dropped because they left: their departure is
        # judged by the people watcher, which may run after this.
        self._tracked = tracked_ids(tracking) | {
            t for t in self._tracked if t not in present
        }
        self._standing(PEOPLE_IN_VIEW, people_in_view(people))
        self._standing(PERSONAL_SPACE, self._space(personal_space(people, tracking)))
        self._standing(TRACKED_PERSON, tracked_person(tracking, present))

    def _space(self, now: PersonalSpace | None) -> PersonalSpace | None:
        """*now* (settled), saying what just changed: a change of who is inside
        (``personal_space_changed``) is written with it, kept for ``SPACE_CHANGE_S``, then
        rewritten settled."""
        last = self._written.get(PERSONAL_SPACE)
        if now is None:
            return None
        clock = self._clock()
        if personal_space_changed(last, now):
            self._space_changed_at = clock
            if now.person is not None:
                return replace(now, change="came_in")
            left = last.person if isinstance(last, PersonalSpace) else None
            return replace(now, change="stepped_out", left=left)
        if (
            isinstance(last, PersonalSpace)
            and last.change is not None
            and clock - self._space_changed_at < SPACE_CHANGE_S
        ):
            return replace(now, change=last.change, left=last.left)
        return now

    def _standing(self, key: str, value: Any) -> None:
        if key in self._written and self._written[key] == value:
            return
        if key not in self._written and value is None:
            self._written[key] = (
                None  # nothing to say yet: the entry starts empty anyway
            )
            return
        self._written[key] = value
        self._write(key, value)

    def _write(self, key: str, value: Any) -> None:
        if self._deliver is not None:
            self._deliver(key, value)


def _ns(ts: float) -> int:
    """A stamp on the bridge's clock as wall-clock nanoseconds."""
    return int(wall_clock(ts).timestamp() * 1e9)


class PeopleCapability(Capability):
    """The robot's ``people`` capability: the four entries of the people in front of it and the
    producer that writes them, taught by "The people around you". ``people`` is the
    ``PeopleInput`` (who is present, whom the head follows), for a UI to read."""

    embodiment = "reachy"
    description = "Know who is in front of you, and who comes close"

    def __init__(self, people: PeopleInput, *, name: str = "people") -> None:
        self.people = people
        super().__init__(
            name,
            entries=people.entries,
            instructions=people_prompt_section(),
            producer=people,
        )
