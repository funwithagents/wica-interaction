"""The plan of an embodiment switch: what changes when one body is deactivated and another
activated, computed from plain records of what a session holds, changing nothing
(specs/embodiment-switch.md, "The plan").

The session builds the records and applies the plan; this module only decides. It is a pure
function so that every rule is tested without a session, a loop or an agent.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from wica_interaction.capability import Capability, written_for
from wica_interaction.embodiment import Embodiment


@dataclass(frozen=True)
class EmbodimentSwitchPlan:
    """What a switch from *source* to *target* would do (specs/embodiment-switch.md, "The plan").

    ``deactivated`` and ``activated`` are the bodies' own capabilities, going off with the source
    and coming on with the target; ``suspended`` the capabilities that belong to no body, on now
    and suspended by the switch, with why; ``resumed`` those suspended now and on afterwards;
    ``rebound`` those on before and after that are given the target's devices; ``kept`` those on
    before and after, untouched. ``commands`` are the Commands the switch waits for, ``output``
    who carries the output Command afterwards (``None``: a fallback, or none), and ``problems``
    why it cannot be applied. ``still_suspended`` holds the capabilities suspended now that stay
    suspended, with their reason for the target."""

    source: str | None
    target: str
    deactivated: tuple[str, ...] = ()
    activated: tuple[str, ...] = ()
    suspended: Mapping[str, str] = field(default_factory=dict)
    resumed: tuple[str, ...] = ()
    rebound: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    output: str | None = None
    problems: tuple[str, ...] = ()
    still_suspended: Mapping[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Whether it can be applied: no problem."""
        return not self.problems

    @property
    def done(self) -> bool:
        """Whether there is nothing to do: the target is already the activated body."""
        return self.source == self.target


@dataclass(frozen=True)
class CapabilityRecord:
    """One capability the session holds, as the plan reads it.

    *name* is its name in the session, *own_name* its own (what ``requires`` names), *kind* what
    "one capability of a kind at a time" compares, *body* the body it belongs to (``None``: none).
    *activated* is whether it is on the agent, *suspended* why it is suspended (``None``: it is
    not). *misfit* is why it cannot run with the target body (a slot it needs, another body
    type), *rebind* whether it needs the target's devices before it can be on there. *commands* are the Commands it registered,
    *voice* whether it carries an output, *refusal* why it cannot be turned off right now,
    *embodiments* the bodies its definition is for (``None``: every body)."""

    name: str
    own_name: str
    kind: str
    body: str | None = None
    activated: bool = False
    suspended: str | None = None
    pinned: bool = False
    misfit: str | None = None
    rebind: bool = False
    requires: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    voice: bool = False
    refusal: str | None = None
    embodiments: tuple[str, ...] | None = None


@dataclass(frozen=True)
class BodyRecord:
    """One body the session holds, as the plan reads it: its *name*, its *state* (``"defined"``,
    ``"preparing"``, ``"ready"`` or ``"activated"``) and its own capabilities that come on with it
    (*own_on*, by name in the session, in order)."""

    name: str
    state: str
    own_on: tuple[str, ...] = ()


def not_for(bodies: Sequence[str]) -> str:
    """Why a capability is suspended, or unavailable, with a body its definition is not for
    (specs/embodiment-switch.md, "A definition for some bodies only")."""
    return f"is for {', '.join(bodies)}"


def misfit(capability: Capability, body: Embodiment, name: str) -> str | None:
    """Why *capability* cannot run with *body* (named *name* in the session): a slot it needs that
    the body does not fill with a device of the kind it needs, or a body type it is not written
    for. ``None`` when it can (specs/device.md, "What is active")."""
    devices = body.devices
    for slot, kind in type(capability).needs.items():
        device = devices.get(slot)
        if device is None:
            return f"needs a {slot}; {name} has none"
        if not isinstance(device, kind):
            return (
                f"needs a {kind.__name__} in the {slot} slot; {name} has a "
                f"{type(device).__name__}"
            )
    if not written_for(type(capability), type(body)):
        return f"is for a {type(capability).embodiment} embodiment"
    return None


def _settle(
    candidates: Sequence[CapabilityRecord], on_names: set[str], target: str
) -> tuple[list[CapabilityRecord], list[tuple[CapabilityRecord, str]]]:
    """Which of *candidates*, each able to run with the body *target*, stay on next to the
    capabilities named *on_names*, and why each other does not. Of two of a kind, turned on with
    different bodies, one is kept: the most specific, then the one that is on; what requires a
    capability that is not there goes too. One that would lack what it requires takes no other's
    place (specs/embodiment-switch.md, "The plan")."""
    out: list[tuple[CapabilityRecord, str]] = []
    pool = list(candidates)
    while True:
        out += _without_required(pool, on_names)
        staying = list(pool)
        beaten: list[tuple[CapabilityRecord, str]] = []
        winners: list[CapabilityRecord] = []
        for kind in dict.fromkeys(r.kind for r in pool):
            rivals = [r for r in pool if r.kind == kind]
            if len(rivals) < 2:
                continue
            winner = max(
                rivals, key=lambda r: (r.pinned, r.embodiments is not None, r.activated)
            )
            winners.append(winner)
            for record in rivals:
                if record is winner:
                    continue
                staying.remove(record)
                own = winner.embodiments is not None and record.embodiments is None
                why = f"is for {target}" if own else "is on"
                beaten.append((record, f"{winner.name} {why}"))
        lacking = _without_required(staying, on_names)
        lost = [(r, why) for r, why in lacking if r in winners]
        if not lost:
            return staying, [*out, *beaten, *lacking]
        # A winner that cannot be on after all leaves its place: settled again without it.
        out += lost
        for record, _ in lost:
            pool.remove(record)


def _without_required(
    records: list[CapabilityRecord], on_names: set[str]
) -> list[tuple[CapabilityRecord, str]]:
    """Take off *records* each one that requires what is neither among them nor in *on_names*,
    until nothing more goes; returns those, with why."""
    gone: list[tuple[CapabilityRecord, str]] = []
    changed = True
    while changed:
        changed = False
        for record in list(records):
            there = on_names | {r.own_name for r in records}
            absent = [r for r in record.requires if r not in there]
            if absent:
                records.remove(record)
                gone.append((record, f"needs {', '.join(absent)}"))
                changed = True
    return gone


def plan_switch(
    source: str | None,
    target: BodyRecord,
    capabilities: Sequence[CapabilityRecord],
    *,
    output_holder: str | None = None,
    output_is_fallback: bool = False,
    output_command: str | None = None,
    agent_voice: bool = False,
    stands_for: Sequence[str] = (),
    refusals: Sequence[str] = (),
    force: bool = False,
) -> EmbodimentSwitchPlan:
    """The plan of switching from *source* to *target*, over the *capabilities* the session holds
    in the order added. *output_holder* carries the output Command now (a fallback when
    *output_is_fallback*), whose name is *output_command*; *agent_voice* is whether the external
    agent says the replies itself, on the body's speaker, which a switch always changes;
    *stands_for* are the capability types
    the external agent does the job of; *refusals* are problems the caller found itself (the
    target unavailable or not ready, an external agent's refusal, a switch in progress). *force*
    passes a capability's refusal to be turned off."""
    problems = list(refusals)
    name = target.name
    if source == name:
        return EmbodimentSwitchPlan(
            source, name, problems=(f"{name} is already the activated body",)
        )
    by_name = {c.name: c for c in capabilities}
    # With no body activated (the starting one did not start), nothing goes with it: what belongs
    # to no body is not a body's own.
    deactivated = tuple(
        c.name
        for c in capabilities
        if source is not None and c.body == source and c.activated
    )
    activated = tuple(
        n for n in target.own_on if n in by_name and by_name[n].body == name
    )
    own_kinds = {by_name[n].kind for n in activated}
    on_names = {by_name[n].own_name for n in activated} | set(stands_for)

    suspended: dict[str, str] = {}
    still: dict[str, str] = {}
    staying: list[CapabilityRecord] = []
    for record in capabilities:
        if record.body is not None or not (record.activated or record.suspended):
            continue
        why = record.misfit
        if why is None and record.kind in own_kinds:
            why = f"{name}'s own {record.kind} is on"
        if why is None and record.kind in stands_for and not record.pinned:
            why = f"the agent does the job of {record.kind} itself"
        if why is None:
            staying.append(record)
        elif record.activated:
            suspended[record.name] = why
        else:
            still[record.name] = why
    staying, left = _settle(staying, on_names, name)
    for record, why in left:
        (suspended if record.activated else still)[record.name] = why

    resumed = tuple(r.name for r in staying if not r.activated)
    rebound = tuple(r.name for r in staying if r.activated and r.rebind)
    kept = tuple(r.name for r in staying if r.activated and not r.rebind)
    leaving = (*deactivated, *suspended, *rebound)
    commands = [c for n in leaving for c in by_name[n].commands]

    holder_stays = (
        output_holder is not None
        and not output_is_fallback
        and (output_holder in kept or output_holder in rebound)
    )
    if holder_stays:
        output = output_holder
    else:
        coming = [*activated, *(r.name for r in staying)]
        output = next((n for n in coming if by_name[n].voice), None)
    # A reply in progress is waited for whenever the voice saying it changes: a capability's that
    # leaves or is replaced, or the external agent's own, played on the old body's speaker.
    if output_command and (
        agent_voice
        or (
            output_holder is not None
            and (output_holder in leaving or output != output_holder)
        )
    ):
        commands.append(output_command)

    if not force:
        for leaving_name in leaving:
            refusal = by_name[leaving_name].refusal
            if refusal:
                problems.append(f"{leaving_name}: {refusal}")
    return EmbodimentSwitchPlan(
        source,
        name,
        deactivated=deactivated,
        activated=activated,
        suspended=suspended,
        resumed=resumed,
        rebound=rebound,
        kept=kept,
        commands=tuple(dict.fromkeys(commands)),
        output=output,
        problems=tuple(problems),
        still_suspended=still,
    )
