"""The realtime agent's engine on the fake server, with no device: a ``Wica`` with no agent of
its own, the World's entries a test plays, and a voice that records what it is asked to say."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from wica import (
    CommandExecution,
    CommandIssued,
    CommandTrace,
    Content,
    OutputStream,
    ReactionTrace,
    TextPart,
    Wica,
    WicaConfig,
    WorldEntry,
)

from wica_interaction.agents.realtime.config import RealtimeSettings, ServerSettings
from wica_interaction.agents.realtime.engine import RealtimeEngine
from wica_interaction.agents.realtime.fake_server import FakeServer
from wica_interaction.agents.realtime.judge import InterruptJudge
from wica_interaction.agents.realtime.playback import ClockPlayer, CommandVoice
from wica_interaction.speech_input import SPEECH_INPUT

WINDOW = 0.02


def as_text(value: Any, previous: Any) -> Content:
    return [TextPart(str(value))] if value else []


async def until(condition: Callable[[], Any], timeout: float = 2.0) -> None:
    """Wait until ``condition()`` is truthy; fail the test if it never is."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)


async def settle(seconds: float = 0.1) -> None:
    """Let what was going to happen, happen: for asserting that nothing did."""
    await asyncio.sleep(seconds)


class Voice:
    """A recording output Command that streams. While ``holding`` it does not return, as a voice
    still speaking would. It answers ``answer``: ``"OK"``, every voice's success, unless a test
    has it refuse."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.holding = False
        self.release = asyncio.Event()
        self.answer = "OK"

    async def say(self, text: OutputStream) -> str:
        """Say something aloud."""
        pieces: list[str] = []
        async for piece in text:
            pieces.append(piece)
        self.said.append("".join(pieces))
        if self.holding:
            await self.release.wait()
        return self.answer


class Harness:
    """An engine on the fake server. ``now`` is the clock of what was heard."""

    def __init__(
        self,
        *,
        audio_replies: bool = False,
        judge: InterruptJudge | None = None,
        **settings: Any,
    ) -> None:
        self.wica = Wica.init(WicaConfig(), loop=asyncio.get_running_loop())
        world = self.wica.world
        world.register("people_in_view", str, serialize_fn=as_text)
        world.register(
            "person_event", str, serialize_fn=as_text, triggers_llm_call=True
        )
        world.register("typed_input", str, serialize_fn=as_text, triggers_llm_call=True)
        # A sign held only briefly: its time-to-live resets it.
        world.register(
            "hand_sign",
            str,
            serialize_fn=as_text,
            triggers_llm_call=True,
            ttl=timedelta(seconds=0.05),
        )
        world.register(SPEECH_INPUT, str, serialize_fn=as_text, include_in_prompt=False)
        self.server = FakeServer()
        self.now = 0.0
        self.voice = Voice()
        output: ClockPlayer | CommandVoice
        if audio_replies:
            output = ClockPlayer(lambda: self.now)
        else:
            # 10 characters a second, from 0.5 s after the first text.
            output = CommandVoice(
                self.voice.say, clock=lambda: self.now, rate=10.0, lead_s=0.5
            )
        self.engine = RealtimeEngine(
            self.wica,
            self.server,
            RealtimeSettings(
                server=ServerSettings(url="ws://fake"),
                reply_mode="audio" if audio_replies else "text",
                coalescing_window_s=WINDOW,
                **settings,
            ),
            output,
            judge=judge,
            audio_replies=audio_replies,
        )
        self.engine.set_persona("You are a small robot.")
        self.triggers: list[WorldEntry] = []
        self.dropped: list[WorldEntry] = []
        self.reactions: list[ReactionTrace] = []
        self.started: list[CommandIssued] = []
        self.issued: list[CommandIssued] = []
        self.ended: list[CommandTrace] = []
        self.prompts: list[list[Any]] = []
        self.wica.on_agent_trigger.subscribe(self.triggers.append)
        self.wica.on_agent_trigger_dropped.subscribe(self.dropped.append)
        self.wica.on_agent_reaction_ended.subscribe(self.reactions.append)
        self.wica.on_agent_command_started.subscribe(self.started.append)
        self.wica.on_agent_command.subscribe(self.issued.append)
        self.wica.on_agent_command_ended.subscribe(self.ended.append)
        # A finished execution leaves the World as it ends: its last value, kept for the tests.
        self.outcomes: dict[str, CommandExecution] = {}
        self.wica.on_agent_command_ended.subscribe(self._keep_outcome)
        self.wica.on_agent_prompt.subscribe(self.prompts.append)

    async def start(self) -> None:
        self.wica.start()
        await self.engine.start()

    async def close(self) -> None:
        self.voice.release.set()
        await self.engine.stop()
        self.wica.stop()

    def _keep_outcome(self, trace: CommandTrace) -> None:
        key = f"agent:command:{trace.call_id}"
        if self.wica.world.is_registered(key):
            self.outcomes[key] = self.wica.world.get(key)

    def in_world(self) -> dict[str, CommandExecution]:
        """The command entries the World holds now: the executions still running."""
        world = self.wica.world
        return {
            key: world.get(key)
            for key in world.keys()  # noqa: SIM118 - a World is not a dict
            if key.startswith("agent:command:")
        }

    def executions(self) -> dict[str, CommandExecution]:
        """Every execution of the run, at its latest value: finished ones as they ended."""
        return {**self.outcomes, **self.in_world()}

    def says(self) -> dict[str, CommandExecution]:
        return {k: v for k, v in self.executions().items() if v.name == "say"}

    def commands(self) -> dict[str, CommandExecution]:
        return {k: v for k, v in self.executions().items() if v.name != "say"}


def run(scenario: Callable[[Harness], Any], **harness: Any) -> None:
    """Run *scenario* on a started harness, closing it whatever happens."""

    async def main() -> None:
        h = Harness(**harness)
        await h.start()
        try:
            await scenario(h)
        finally:
            await h.close()

    asyncio.run(main())
