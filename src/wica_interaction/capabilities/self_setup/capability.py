"""The ``self_setup`` capability: the agent turning its own capabilities on and off
(specs/activation.md, "``self_setup``").

It gives the agent two Commands, ``activate_capability`` and ``deactivate_capability``, over the
session it was built in; a section, "What you can turn on and off", ending with the catalog of what
is on and what is ready, rewritten after every change; and one entry, ``capability_change``, which
tells the agent of a change it did not make (the person on the page, the app's code). It is pinned:
the agent cannot turn it off.

Its one setting, ``locked``, names capabilities the agent may not change; the page and the app's
code are not bound by it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from wica import Content, TextPart

from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)

if TYPE_CHECKING:
    from wica_interaction.session import Change, Session

CAPABILITY_CHANGE = "capability_change"

# One-shot, like what is heard: the step it wakes observes it, then it is gone.
CAPABILITY_CHANGE_TTL = timedelta(seconds=5)

_RULE = """## What you can turn on and off

Some of your abilities can be turned on and off while you talk, with `activate_capability` and \
`deactivate_capability`, by the names listed below. Turn one on when the person asks for what it \
gives, or when you clearly need it to do what they ask. Do not turn one off unless they ask. A \
change takes effect from your next step. When the person or the app turns one on or off, \
`capability_change` tells you: take note, and say something only if there is something to say."""

_SETTINGS = frozenset({"locked"})


@dataclass(frozen=True)
class SelfSetupConfig:
    """Its settings: the capabilities the agent may not turn on or off, by their names in the
    session (``hearing``, ``reachy.speech``)."""

    locked: tuple[str, ...] = ()


def _rendered(value: Any, previous: Any) -> Content:
    """A change as the prompt carries it; ``None`` (nothing yet, or expired) renders nothing."""
    return [] if value is None else [TextPart(str(value))]


def _worded(change: Change) -> str:
    """What the agent is told of a change it did not make."""
    state = "on" if change.activated else "off"
    if change.by == "person":
        return f"The person turned {change.name} {state}."
    return f"{change.name} was turned {state}."


class _Watcher:
    """The producer: once the agent runs, rewrites the catalog and tells the agent of each change
    it did not make."""

    def __init__(self, owner: SelfSetupCapability) -> None:
        self._owner = owner
        self._deliver: Deliver | None = None
        self._unsubscribe: Any = None

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver
        owner = self._owner
        self._unsubscribe = owner.session.on_change(self._on_change)
        owner.check_locked()
        owner.refresh()

    async def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._deliver = None

    def _on_change(self, change: Change) -> None:
        self._owner.refresh()
        deliver = self._deliver
        if deliver is not None and change.by != "agent":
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

        super().__init__(
            name,
            entries=(
                InputEntry(
                    key=CAPABILITY_CHANGE,
                    type=str,
                    serialize_fn=_rendered,
                    triggers_llm_call=True,
                    ttl=CAPABILITY_CHANGE_TTL,
                    display_fn=lambda value: f"🔧 {value}",
                ),
            ),
            commands=(activate_capability, deactivate_capability),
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

    def _description(self, name: str) -> str:
        held = next((h for h in self.session.held if h.name == name), None)
        return held.capability.description.rstrip(".") if held is not None else ""

    def catalog(self) -> str:
        """Its section: the rule, then what is on and what is ready, by name and description."""
        on: list[str] = []
        off: list[str] = []
        for held in self.session.held:
            if held.pinned or held.name in self.locked or held.name == self.name:
                continue
            line = f"- {held.name}: {held.capability.description}"
            (on if held.activated else off).append(line)
        parts = [_RULE]
        if on:
            parts.append("On, and you can turn them off:\n" + "\n".join(on))
        if off:
            parts.append("Off, ready to turn on:\n" + "\n".join(off))
        if not on and not off:
            parts.append("Nothing can be turned on or off right now.")
        return "\n\n".join(parts)

    def refresh(self) -> None:
        """Rewrite its section from what the session holds now. On the loop."""
        self.session.update_instructions(self.name, self.catalog())

    def check_locked(self) -> None:
        """A name in ``locked`` the session neither holds nor could build is a banner line."""
        known = {h.name for h in self.session.held} | set(self.session.unavailable)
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
        unknown = sorted(set(settings) - _SETTINGS)
        if unknown:
            raise ValueError(
                f"config file {context.path!r}: 'self_setup' has unknown key(s): "
                f"{', '.join(repr(k) for k in unknown)}"
            )
        locked = settings.get("locked", [])
        if not isinstance(locked, list) or not all(isinstance(n, str) for n in locked):
            raise ValueError(
                f"config file {context.path!r}: 'self_setup.locked' must be a list of names"
            )
        return SelfSetupConfig(locked=tuple(locked))

    @classmethod
    def from_definition(
        cls, name: str, settings: SelfSetupConfig, context: BuildContext
    ) -> SelfSetupCapability:
        if context.session is None:
            raise ValueError("self_setup changes a session, and was given none")
        return cls(context.session, locked=settings.locked, name=name)
