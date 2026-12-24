"""The session's agent when it is not WICA's own: an external agent (specs/external-agent.md).

A session has exactly one agent. By default it is WICA's, a model called from this process, built
by ``Wica.init`` from the config's ``wica.agent`` block. A config may instead name an **external
agent** by its type, a subclass of ``ExternalAgent`` found by entry point (group
``wica_interaction.agents``), like a body type and a capability type.

WICA stays the entry point and the owner of the World either way: with an external agent the
session builds a ``Wica`` with no agent of its own (the World, the loop, the agent Events), and the
external agent is built over ``wica.world``. The session then calls it through ``AgentSetup``, the
calls it already makes on ``Wica``: ``Wica`` satisfies the protocol as it is, so WICA's own agent
needs no code here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol, TypeVar

from wica_interaction.device import Device

if TYPE_CHECKING:
    import asyncio

    from wica import Command, Wica
    from wica.guards import ResponseGuard

    from wica_interaction.capability import Capability, ParseContext
    from wica_interaction.embodiment import Embodiment
    from wica_interaction.latency import LatencyCollector

D = TypeVar("D", bound=Device)


class AgentSetup(Protocol):
    """What the session calls on its agent, under WICA's names and meanings. ``Wica`` satisfies it;
    so does ``ExternalAgent``. A call an agent does not support raises ``ValueError`` saying why,
    which the session turns into the refusal of the capability that made it."""

    def register_command(self, fn: Callable[..., Any] | Command) -> None: ...
    def unregister_command(self, name: str) -> None: ...
    def set_persona_prompt(self, text: str) -> None: ...
    def add_prompt_section(self, name: str, text: str) -> None: ...
    def update_prompt_section(self, name: str, text: str) -> None: ...
    def remove_prompt_section(self, name: str) -> None: ...
    def add_response_guard(
        self, guard: ResponseGuard, *, name: str | None = None
    ) -> None: ...
    def remove_response_guard(self, name: str) -> None: ...
    def set_output_command(self, fn: Callable[..., Any] | Command | None) -> None: ...


@dataclass(frozen=True)
class ExternalAgentContext:
    """What ``from_definition`` is given besides its settings, once the body is entered and the
    ``Wica`` built: the ``Wica`` holds the World and the agent Events the agent emits on."""

    wica: Wica
    embodiment: Embodiment
    loop: asyncio.AbstractEventLoop
    latency: LatencyCollector | None
    base_dir: str
    # At a switch: whether a capability will carry the output Command once it is applied
    # (specs/embodiment-switch.md, "With an external agent").
    voice: bool = False

    def device(self, slot: str, kind: type[D]) -> D:
        """The body's device in *slot*, checked to be a *kind*. ``LookupError`` when the slot is
        empty (its device failed to open) or holds another kind."""
        return self.embodiment.device(slot, kind)


class ExternalAgent:
    """An agent that is not WICA's own (specs/external-agent.md, "The base class").

    A subclass sets ``type_name``, the config's ``type``, and implements ``parse`` and
    ``from_definition``; it overrides the setup calls it supports, each of the others raising
    ``ValueError`` naming the agent's type. ``needs`` and ``stands_for`` read the parsed settings,
    since what an agent takes from the body may depend on them."""

    type_name: ClassVar[str] = ""
    # The libraries this external agent type drives, by logger name, each with its default level: their
    # records are the component's when no step names one. Its own package needs no entry: it is
    # found, at INFO (specs/logging.md, "The component of a line", "The levels").
    loggers: ClassVar[Mapping[str, int]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not cls.type_name:
            return
        missing = [
            method
            for method in ("parse", "from_definition")
            if getattr(cls, method).__func__ is getattr(ExternalAgent, method).__func__
        ]
        if missing:
            raise TypeError(
                f"external agent {cls.__name__} sets type_name {cls.type_name!r} but does not "
                f"implement {' and '.join(missing)}"
            )

    # --- What a config needs of it, before anything is built -----------------------------------

    @classmethod
    def parse(cls, settings: Mapping[str, Any], context: ParseContext) -> Any:
        """The definition's settings, checked when the file loads; ``ValueError`` on bad ones."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")

    @classmethod
    def needs(cls, settings: Any) -> Mapping[str, type[Device]]:
        """The body's slots this agent reads or drives, with their kinds (slot → kind), from what
        ``parse`` returned. None by default."""
        return {}

    @classmethod
    def stands_for(cls, settings: Any) -> tuple[str, ...]:
        """The capability types this agent does the job of (``hearing``), from what ``parse``
        returned: none of them may be activated with it. None by default."""
        return ()

    @classmethod
    def from_definition(
        cls, settings: Any, context: ExternalAgentContext
    ) -> ExternalAgent:
        """The agent, built from what ``parse`` returned, over ``context.wica``. It opens nothing:
        ``start`` does."""
        raise NotImplementedError(f"{cls.__name__} cannot be defined in a config")

    # --- The setup calls: unsupported unless overridden ------------------------------------------

    def _unsupported(self, what: str) -> ValueError:
        name = self.type_name or type(self).__name__
        return ValueError(f"the {name} agent has no {what}")

    def register_command(self, fn: Callable[..., Any] | Command) -> None:
        raise self._unsupported("Commands")

    def unregister_command(self, name: str) -> None:
        raise self._unsupported("Commands")

    def set_persona_prompt(self, text: str) -> None:
        raise self._unsupported("persona")

    def add_prompt_section(self, name: str, text: str) -> None:
        raise self._unsupported("prompt sections")

    def update_prompt_section(self, name: str, text: str) -> None:
        raise self._unsupported("prompt sections")

    def remove_prompt_section(self, name: str) -> None:
        raise self._unsupported("prompt sections")

    def add_response_guard(
        self, guard: ResponseGuard, *, name: str | None = None
    ) -> None:
        raise self._unsupported("response guards")

    def remove_response_guard(self, name: str) -> None:
        raise self._unsupported("response guards")

    def set_output_command(self, fn: Callable[..., Any] | Command | None) -> None:
        raise self._unsupported("output Command")

    def cancel_command(self, call_id: str) -> None:
        """Cancel one of its running Commands, by the call id of its ``agent:command:<call_id>``
        entry: what the session calls when the capability that gave the Command is deactivated
        (specs/activation.md, "With an external agent"). Nothing by default."""

    # --- What the session reads and drives -------------------------------------------------------

    @property
    def output_command_name(self) -> str | None:
        """The name of the output Command it was given, ``None`` without one."""
        return None

    @property
    def current_reply_mode(self) -> Literal["audio", "text"]:
        """How its replies come right now: ``"text"``, handed to the output Command, or
        ``"audio"``, played by the agent itself, which then takes no output Command (so an app
        adds none of its own). ``"text"`` by default."""
        return "text"

    def notice(self) -> str | None:
        """A line for the page once it has started, that is not an error (replies nobody will
        hear); ``None`` by default."""
        return None

    def capabilities(self) -> Sequence[Capability]:
        """What it brings for the session to add like any other capability (the entry it writes
        what it heard to). None by default."""
        return ()

    async def start(self) -> None:
        """Open what it runs on (a session on a server); on the session's loop. A raise is the
        session's ``Agent: <why>`` line."""

    async def stop(self) -> None:
        """Close it; on the session's loop. Never raising."""

    def error(self) -> str | None:
        """Why it stopped by itself (the server closed its session); ``None`` while healthy."""
        return None

    def mute(self, muted: bool) -> None:
        """The person muted the microphone, or unmuted it: an agent that hears by itself hears
        silence while *muted*. Called from any thread (specs/asr-bridge.md, "Muting the
        microphone"). Nothing by default."""

    # --- A switch of body (specs/embodiment-switch.md, "With an external agent") ---------------

    def refuses_embodiment(self, embodiment: Embodiment) -> str | None:
        """Why it cannot change to *embodiment* (ready, entered), as a sentence, or ``None``: asked
        when a switch is planned. The session checks the slots ``needs`` names itself; this is for
        what only the agent knows. Nothing by default."""
        return None

    async def change_embodiment(self, context: ExternalAgentContext) -> None:
        """Take the devices of the body in *context* in place of the old one's, as a capability
        does in ``rebind``: called at a switch, on the loop, once the old body is deactivated and
        before the new one's capabilities are on. ``context.voice`` says whether one of them will
        carry the output Command. Optional: without it, an agent whose ``needs`` is not empty is
        built again from its definition over the new body and started again, what it held lost
        (specs/embodiment-switch.md, "With an external agent"). It must not raise for a body it did
        not refuse."""

    def stands_for_now(self) -> tuple[str, ...] | None:
        """The capability types it does the job of at this moment, read again after a switch;
        ``None`` (the default) for what ``stands_for`` of its settings said at start."""
        return None
