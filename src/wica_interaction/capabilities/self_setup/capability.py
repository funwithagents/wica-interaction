"""The ``self_setup`` capability: the agent turning its own capabilities on and off
(specs/activation.md, "``self_setup``").

It gives the agent two Commands, ``activate_capability`` and ``deactivate_capability``, over the
session it was built in; a section, "What you can turn on and off", ending with the catalog of what
is on, what is ready and what is suspended, rewritten after every change; and one entry,
``capability_change``, which tells the agent of a change it did not make (the person on the page,
the app's code). With several bodies it adds ``switch_embodiment``, the bodies at the end of its
section, and ``embodiment_change`` (specs/embodiment-switch.md, "``self_setup``"). It is pinned:
the agent cannot turn it off.

Its one setting, ``locked``, names capabilities and bodies the agent may not change; the page and
the app's code are not bound by it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from wica import Content, TextPart

from wica_interaction.capabilities.self_setup.config import (
    SelfSetupConfig,
    read_settings,
)
from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)

if TYPE_CHECKING:
    from wica_interaction.session import Change, EmbodimentSwitch, Session

CAPABILITY_CHANGE = "capability_change"
EMBODIMENT_CHANGE = "embodiment_change"

# One-shot, like what is heard: the step it wakes observes it, then it is gone.
CAPABILITY_CHANGE_TTL = timedelta(seconds=5)

_RULE = """## What you can turn on and off

Some of your abilities can be turned on and off while you talk, with `activate_capability` and \
`deactivate_capability`, by the names listed below. Turn one on when the person asks for what it \
gives, or when you clearly need it to do what they ask. Do not turn one off unless they ask. A \
change takes effect from your next step. When the person or the app turns one on or off, \
`capability_change` tells you: take note, and say something only if there is something to say."""

_BODIES_RULE = """\
You can switch to another body with `switch_embodiment`, by its name below: switch when the person \
asks. Say that you are switching before you call it; it can take up to a minute while the body \
gets ready, and you keep your current body until then. When the person or the app switches your \
body, `embodiment_change` tells you."""


def _rendered(value: Any, previous: Any) -> Content:
    """A change as the prompt carries it; ``None`` (nothing yet, or expired) renders nothing."""
    return [] if value is None else [TextPart(str(value))]


def _worded(change: Change) -> str:
    """What the agent is told of a change it did not make."""
    state = "on" if change.activated else "off"
    if change.by == "person":
        return f"The person turned {change.name} {state}."
    return f"{change.name} was turned {state}."


def _switched(switch: EmbodimentSwitch) -> str:
    """What the agent is told of a switch it did not make."""
    if switch.by == "agent":
        # Its Command was cancelled, and says so: too late (specs/embodiment-switch.md,
        # "Cancelling a switch").
        return f"The switch you cancelled was already being made. {switch.message}"
    who = "The person" if switch.by == "person" else "The app"
    return f"{who} switched your body to {switch.target}. {switch.message}".strip()


class _Watcher:
    """The producer: once the agent runs, rewrites the catalog and tells the agent of each change
    it did not make."""

    def __init__(self, owner: SelfSetupCapability) -> None:
        self._owner = owner
        self._deliver: Deliver | None = None
        self._unsubscribe: list[Any] = []

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver
        owner = self._owner
        self._unsubscribe = [
            owner.session.on_change(self._on_change),
            owner.session.on_embodiment_switch(self._on_switch),
        ]
        owner.check_locked()
        owner.refresh()

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        self._deliver = None

    def _on_switch(self, switch: EmbodimentSwitch) -> None:
        self._owner.refresh()
        deliver = self._deliver
        told = switch.by == "agent" and not self._owner.switch_cancelled
        if deliver is not None and not told and self._owner.switches:
            deliver(EMBODIMENT_CHANGE, _switched(switch))

    def _on_change(self, change: Change) -> None:
        self._owner.refresh()
        deliver = self._deliver
        if deliver is not None and change.by != "agent" and not change.at_start:
            deliver(CAPABILITY_CHANGE, _worded(change))


class SelfSetupCapability(Capability):
    """The agent's means to change what it has, over *session*. ``locked`` names what it may not
    change."""

    type_name = "self_setup"
    description = "Turn your own abilities on and off"
    pinned = True

    def __init__(
        self,
        session: Session,
        *,
        locked: tuple[str, ...] = (),
        name: str = "self_setup",
    ) -> None:
        self.session = session
        self.locked = tuple(locked)
        # Whether the agent's last `switch_embodiment` was cancelled.
        self.switch_cancelled = False

        async def activate_capability(name: str) -> str:
            """Turn on one of your abilities, by its name in the list "Off, ready to turn on".

            Args:
                name: the ability's name, as the list gives it.
            """
            return await self._change(name, on=True)

        async def deactivate_capability(name: str) -> str:
            """Turn off one of your abilities, by its name in the list "On, and you can turn them
            off".

            Args:
                name: the ability's name, as the list gives it.
            """
            return await self._change(name, on=False)

        async def switch_embodiment(name: str) -> str:
            """Switch to another body, by its name in the list "You can switch to". It lasts as
            long as the body takes to get ready; its result says your body and what you have in it,
            or why you still have the one you had.

            Args:
                name: the body's name, as the list gives it.
            """
            return await self._switch(name)

        entries = [
            InputEntry(
                key=CAPABILITY_CHANGE,
                type=str,
                serialize_fn=_rendered,
                triggers_llm_call=True,
                ttl=CAPABILITY_CHANGE_TTL,
                display_fn=lambda value: f"🔧 {value}",
            )
        ]
        commands: list[Any] = [activate_capability, deactivate_capability]
        # Several bodies: the agent can switch (a session with one body gets nothing of it).
        self.switches = len(session.bodies) + len(session.unavailable_bodies) > 1
        if self.switches:
            entries.append(
                InputEntry(
                    key=EMBODIMENT_CHANGE,
                    type=str,
                    serialize_fn=_rendered,
                    triggers_llm_call=True,
                    ttl=CAPABILITY_CHANGE_TTL,
                    display_fn=lambda value: f"🤖 {value}",
                )
            )
            commands.append(switch_embodiment)
        super().__init__(
            name,
            entries=entries,
            commands=commands,
            instructions=_RULE,
            producer=_Watcher(self),
        )

    async def _change(self, name: str, *, on: bool) -> str:
        """The Commands' work: the session's change, by the agent, worded as a sentence."""
        if name == self.name or name in self.locked:
            return (
                f"{name} is not yours to turn on or off; the person does it on the page"
            )
        if on:
            outcome = await self.session.aactivate(name, by="agent")
            if outcome.done and outcome.message == f"{name} is on":
                description = self._description(name)
                return (
                    f"{name} is on: {description}." if description else outcome.message
                )
            return outcome.message
        return (await self.session.adeactivate(name, by="agent")).message

    async def _switch(self, name: str) -> str:
        """The switch Command's work: the session's switch, by the agent, as a sentence."""
        current = self.session.embodiment_name
        if name in self.locked:
            return f"{name} is not yours to switch to; the person does it on the page"
        if current is not None and current in self.locked and name != current:
            return (
                f"{current} is not yours to switch from; the person does it on the page"
            )
        self.switch_cancelled = False
        try:
            outcome = await self.session.aswitch_embodiment(
                name, by="agent", command="switch_embodiment"
            )
        except asyncio.CancelledError:
            self.switch_cancelled = True
            raise
        return outcome.message

    def _description(self, name: str) -> str:
        held = next((h for h in self.session.held if h.name == name), None)
        return held.capability.description.rstrip(".") if held is not None else ""

    def catalog(self) -> str:
        """Its section: the rule, then what is on and what is ready, by name and description."""
        on: list[str] = []
        off: list[str] = []
        suspended: list[str] = []
        body = self.session.embodiment_name
        for held in self.session.held:
            if held.pinned or held.name in self.locked or held.name == self.name:
                continue
            if held.body is not None and held.body != body:
                continue  # another body's own: the agent has it by switching
            if held.unavailable is not None:
                continue  # for other bodies only: offered once one of them is activated
            line = f"- {held.name}: {held.capability.description}"
            if held.suspended is not None:
                suspended.append(f"{line} ({held.suspended})")
            elif held.error:
                off.append(f"{line} (could not start: {held.error})")
            else:
                (on if held.activated else off).append(line)
        parts = [_RULE]
        if on:
            parts.append("On, and you can turn them off:\n" + "\n".join(on))
        if off:
            parts.append("Off, ready to turn on:\n" + "\n".join(off))
        if suspended:
            parts.append("Suspended with this body:\n" + "\n".join(suspended))
        if not on and not off and not suspended:
            parts.append("Nothing can be turned on or off right now.")
        if self.switches:
            parts.append(self._bodies())
        return "\n\n".join(parts)

    def _bodies(self) -> str:
        """Where the agent is, and where it can switch to."""
        current = self.session.embodiment_name
        lines: list[str] = []
        here = ""
        for held in self.session.bodies:
            what = held.embodiment.description or held.embodiment.display_name
            if held.name == current:
                here = f"Your body now: {held.name} ({what})."
            elif held.name not in self.locked:
                lines.append(f"- {held.name}: {what}")
        parts = [_BODIES_RULE]
        if here:
            parts.append(here)
        parts.append(
            "You can switch to:\n" + "\n".join(lines)
            if lines
            else "There is no other body you can switch to."
        )
        return "\n\n".join(parts)

    def refresh(self) -> None:
        """Rewrite its section from what the session holds now. On the loop."""
        self.session.update_instructions(self.name, self.catalog())

    def check_locked(self) -> None:
        """A name in ``locked`` the session neither holds nor could build is a banner line."""
        known = (
            {h.name for h in self.session.held}
            | set(self.session.unavailable)
            | {b.name for b in self.session.bodies}
            | set(self.session.unavailable_bodies)
        )
        for name in self.locked:
            if name not in known:
                self.session.missing.append(
                    f"{self.name}: 'locked' names {name!r}, which is not a capability here"
                )

    # --- The config path -------------------------------------------------------------------------

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], context: ParseContext
    ) -> SelfSetupConfig:
        return read_settings(settings, path=context.path)

    @classmethod
    def from_definition(
        cls, name: str, settings: SelfSetupConfig, context: BuildContext
    ) -> SelfSetupCapability:
        if context.session is None:
            raise ValueError("self_setup changes a session, and was given none")
        return cls(context.session, locked=settings.locked, name=name)
