"""``RealtimeAgent``: the session's agent held on a realtime server (specs/realtime-agent.md).

An external agent (specs/external-agent.md): the session calls it as it calls WICA's own, it reads
the body's microphone, says its replies through the session's voice (text replies) or plays
the server's on the body's speaker (audio replies), and brings the ``speech_input`` entry it
writes what the person said to.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal

from wica import Command, Content, TextPart
from wica.agent import build_chat_model
from wica.config import ConfigError

from wica_interaction.agents.realtime.audio import Microphone, MuteSwitch, target_format
from wica_interaction.agents.realtime.config import (
    RealtimeSettings,
    needs,
    parse_settings,
    stands_for,
)
from wica_interaction.agents.realtime.connection import Connection, WebsocketConnection
from wica_interaction.agents.realtime.engine import RealtimeEngine
from wica_interaction.agents.realtime.huggingface import allocate_hosted_session
from wica_interaction.agents.realtime.judge import ModelJudge
from wica_interaction.agents.realtime.playback import (
    ClockPlayer,
    ClockVoice,
    CommandVoice,
    SpeakerPlayer,
)
from wica_interaction.capability import Capability, InputEntry, ParseContext
from wica_interaction.device import Device, MicrophoneDevice, SpeakerDevice
from wica_interaction.external_agent import ExternalAgent, ExternalAgentContext
from wica_interaction.speech_input import (
    SPEECH_INPUT,
    SPEECH_INPUT_TTL,
    speech_input_label,
)
from wica_interaction.voice import speaking_prompt_section

_logger = logging.getLogger(__name__)

# The name a reply is shown under when the server's voice says it: no output Command to name it.
SERVER_VOICE = "say"

# Opens the connection to the server: a test hands its fake in place.
Connect = Callable[[], Awaitable[Connection]]


def _heard(value: Any, previous: Any) -> Content:
    return [TextPart(str(value))] if value else []


def _secret(variable: str) -> str:
    value = os.environ.get(variable)
    if not value:
        raise RuntimeError(f"environment variable {variable!r} is not set")
    return value


class RealtimeAgent(ExternalAgent):
    """The ``realtime`` agent type. ``mic`` is its mute switch, for the page's mute button."""

    type_name = "realtime"

    def __init__(
        self,
        settings: RealtimeSettings,
        *,
        wica: Any,
        microphone: MicrophoneDevice,
        speaker: SpeakerDevice | None = None,
        connect: Connect | None = None,
    ) -> None:
        self.settings = settings
        self._wica = wica
        self._microphone_device = microphone
        self._speaker = speaker
        self._connect = connect if connect is not None else self._open
        self._audio_rate = settings.audio_rate
        self.mic = MuteSwitch()
        self._persona = ""
        self._sections: dict[str, str] = {}
        self._commands: dict[str, Command] = {}
        self._output: Callable[..., Awaitable[Any]] | None = None
        self.engine: RealtimeEngine | None = None
        self._microphone: Microphone | None = None
        self._player: SpeakerPlayer | None = None
        self._judge: ModelJudge | None = None
        # The mode in effect, settled when it starts; and a line for the page that is not an error.
        self._mode: Literal["audio", "text"] | None = None
        self._notice: str | None = None

    # --- The config ------------------------------------------------------------------------------

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], context: ParseContext
    ) -> RealtimeSettings:
        return parse_settings(settings)

    @classmethod
    def needs(cls, settings: RealtimeSettings) -> Mapping[str, type[Device]]:
        return needs(settings)

    @classmethod
    def stands_for(cls, settings: RealtimeSettings) -> tuple[str, ...]:
        return stands_for(settings)

    @classmethod
    def from_definition(
        cls, settings: RealtimeSettings, context: ExternalAgentContext
    ) -> RealtimeAgent:
        speaker: SpeakerDevice | None = None
        if settings.reply_mode == "audio":
            speaker = context.device("speaker", SpeakerDevice)
        elif settings.reply_mode == "auto":
            # Used when it is there: in "auto" the speaker is not needed.
            found = context.embodiment.devices.get("speaker")
            speaker = found if isinstance(found, SpeakerDevice) else None
        return cls(
            settings,
            wica=context.wica,
            microphone=context.device("microphone", MicrophoneDevice),
            speaker=speaker,
        )

    # --- What the session gives it ---------------------------------------------------------------

    def register_command(self, fn: Callable[..., Any] | Command) -> None:
        command = fn if isinstance(fn, Command) else Command(fn)
        if self.engine is not None:
            self.engine.register_command(command)  # raises: Commands before start only
            return
        if command.name in self._commands:
            raise ValueError(f"a Command named {command.name!r} is already registered")
        self._commands[command.name] = command

    def unregister_command(self, name: str) -> None:
        if self.engine is not None:
            self.engine.unregister_command(name)
            return
        if self._commands.pop(name, None) is None:
            raise ValueError(f"no Command named {name!r}")

    def set_persona_prompt(self, text: str) -> None:
        self._persona = text
        if self.engine is not None:
            self.engine.set_persona(text)

    def add_prompt_section(self, name: str, text: str) -> None:
        if self.engine is not None:
            self.engine.add_section(name, text)
            return
        if name in self._sections:
            raise ValueError(f"a prompt section named {name!r} is already there")
        self._sections[name] = text

    def update_prompt_section(self, name: str, text: str) -> None:
        if self.engine is not None:
            self.engine.update_section(name, text)
            return
        if name not in self._sections:
            raise ValueError(f"no prompt section named {name!r}")
        self._sections[name] = text

    def remove_prompt_section(self, name: str) -> None:
        if self.engine is not None:
            self.engine.remove_section(name)
            return
        if self._sections.pop(name, None) is None:
            raise ValueError(f"no prompt section named {name!r}")

    def set_output_command(self, fn: Callable[..., Any] | Command | None) -> None:
        if self.settings.reply_mode == "audio" and fn is not None:
            raise ValueError(
                "the realtime agent plays the server's audio ('reply_mode' is \"audio\"): "
                "it takes no output Command"
            )
        if isinstance(fn, Command):
            # A ValueError: what the session refuses a capability on.
            message = "the realtime agent takes its output Command as a function"
            raise ValueError(message)  # noqa: TRY004
        if self.engine is not None and self._mode == "text":
            # While it runs with text replies, the next reply is said by the new one. With audio
            # replies (in "auto"), it is kept for when a switch makes them text.
            self.engine.set_voice(fn)
        self._output = fn

    def mute(self, muted: bool) -> None:
        self.mic.muted = muted

    def cancel_command(self, call_id: str) -> None:
        if self.engine is not None:
            self.engine.cancel_command(call_id)

    @property
    def commands(self) -> dict[str, Command]:
        """The Commands it was given: what a tester mirrors."""
        return self.engine.commands if self.engine is not None else dict(self._commands)

    @property
    def current_reply_mode(self) -> Literal["audio", "text"]:
        """The mode in effect, ``"auto"`` resolved: text when an output Command is set, else
        audio when the body has a speaker, else text. Fixed once the agent has started."""
        if self._mode is not None:
            return self._mode
        mode = self.settings.reply_mode
        if mode != "auto":
            return mode
        if self._output is not None:
            return "text"
        return "audio" if self._speaker is not None else "text"

    def notice(self) -> str | None:
        return self._notice

    @property
    def output_command_name(self) -> str | None:
        if self.current_reply_mode == "audio":
            return SERVER_VOICE
        if self._output is None:
            return None
        return getattr(self._output, "__name__", SERVER_VOICE)

    def capabilities(self) -> Sequence[Capability]:
        """What the person said, written by the agent: ``hearing``'s entry, out of the prompt and
        not triggering, since the server already holds it and answers it."""
        return [
            Capability(
                "hearing",
                "What the person said, as the realtime server heard it",
                entries=[
                    InputEntry(
                        key=SPEECH_INPUT,
                        type=str,
                        serialize_fn=_heard,
                        include_in_prompt=False,
                        ttl=SPEECH_INPUT_TTL,
                        display_fn=speech_input_label,
                    )
                ],
            )
        ]

    # --- Running ---------------------------------------------------------------------------------

    async def start(self) -> None:
        judge = self.settings.interrupt_judge
        if judge is not None:
            try:
                # WICA's providers build it, its key read from the variable the file names: before
                # connecting, so a judge that cannot be built leaves no session open.
                self._judge = ModelJudge(build_chat_model(judge))
            except (ConfigError, ImportError) as exc:
                raise RuntimeError(f"interrupt judge: {exc}") from exc
        connection = await self._connect()
        output: ClockPlayer | ClockVoice
        # The mode is settled here, until a switch of body: every output Command has been given.
        self._mode = self.current_reply_mode
        sections = dict(self._sections)
        if self._mode == "audio":
            assert self._speaker is not None
            self._player = SpeakerPlayer(
                self._speaker.play_stream, rate=self._audio_rate
            )
            output = self._player
            # Nobody else teaches the model where it is heard: no `speech` capability is there.
            sections.setdefault(
                "agent.speech", speaking_prompt_section(self._speaker.played)
            )
        elif self._output is not None:
            output = CommandVoice(self._output)
        else:
            self._notice = (
                "replies are text and no capability gives an output Command: nobody "
                "will hear them"
            )
            _logger.warning("realtime agent: %s", self._notice)
            output = ClockVoice()
        engine = RealtimeEngine(
            self._wica,
            connection,
            self.settings,
            output,
            judge=self._judge,
            output_name=self.output_command_name or SERVER_VOICE,
            audio_replies=self._mode == "audio",
        )
        engine.set_persona(self._persona)
        for name, text in sections.items():
            engine.add_section(name, text)
        for command in self._commands.values():
            engine.register_command(command)
        self.engine = engine
        await engine.start()
        self._listen(engine)

    def _listen(self, engine: RealtimeEngine) -> None:
        """Read the body's microphone into *engine*, from now."""
        mute_while_speaking = self.settings.mute_while_speaking
        self._microphone = Microphone(
            self._microphone_device.source(target_format(self._audio_rate)),
            engine.send_audio,
            silent=lambda: self.mic.muted or (mute_while_speaking and engine.speaking),
            rate=self._audio_rate,
        )
        # Where the server places speech in the audio, turned back into when it was captured.
        engine.set_audio_clock(self._microphone.clock.at)
        self._microphone.start()

    # --- A switch of body ------------------------------------------------------------------------

    async def change_embodiment(self, context: ExternalAgentContext) -> None:
        """Take the new body's microphone, and its speaker when it has one, and settle the reply
        mode again by the rule of the start (specs/embodiment-switch.md, "With an external
        agent"): in ``"auto"``, text when a voice will be on (``context.voice``), else audio when
        the body has a speaker, else text. The session on the server stays open: the history is
        kept; a change of mode is one ``session.update``."""
        microphone = context.device("microphone", MicrophoneDevice)
        found = context.embodiment.devices.get("speaker")
        speaker = found if isinstance(found, SpeakerDevice) else None
        self._microphone_device = microphone
        previous_speaker, self._speaker = self._speaker, speaker
        engine = self.engine
        if engine is None:
            return  # not started: `start` settles everything
        if self._microphone is not None:
            await self._microphone.stop()
        self._listen(engine)
        mode = self.settings.reply_mode
        if mode == "auto":
            mode = "text" if context.voice else ("audio" if speaker else "text")
        if mode == "audio" and speaker is None:
            mode = "text"  # refused at the plan with "audio"; never without a speaker
        if mode == self._mode and (mode == "text" or speaker is previous_speaker):
            return
        await self._set_mode(engine, mode)

    async def _set_mode(
        self, engine: RealtimeEngine, mode: Literal["audio", "text"]
    ) -> None:
        """Say the replies in *mode* from now: the server's audio on the body's speaker, with the
        agent's own "How you speak" section; or the text handed to the output Command."""
        output: ClockPlayer | ClockVoice
        if mode == "audio":
            assert self._speaker is not None
            self._player = SpeakerPlayer(
                self._speaker.play_stream, rate=self._audio_rate
            )
            output = self._player
            section = speaking_prompt_section(self._speaker.played)
            if "agent.speech" in engine.sections:
                engine.update_section("agent.speech", section)
            else:
                engine.add_section("agent.speech", section)
        else:
            self._player = None
            output = (
                CommandVoice(self._output) if self._output is not None else ClockVoice()
            )
            if "agent.speech" in engine.sections:
                engine.remove_section("agent.speech")
        self._mode = mode
        await engine.set_reply_mode(
            output,
            audio_replies=mode == "audio",
            output_name=self.output_command_name or SERVER_VOICE,
        )

    async def stop(self) -> None:
        if self._microphone is not None:
            await self._microphone.stop()
        if self.engine is not None:
            await self.engine.stop()

    def error(self) -> str | None:
        for part in (self.engine, self._microphone, self._player):
            message = getattr(part, "error", None) if part is not None else None
            if message:
                return message
        return None

    async def _open(self) -> Connection:
        server = self.settings.server
        if server.hosted is not None:
            assert server.token_env is not None
            token = _secret(server.token_env)
            url = await allocate_hosted_session(token)
            return await WebsocketConnection.open(
                url, headers={"Authorization": f"Bearer {token}"}
            )
        assert server.url is not None
        headers = (
            {"Authorization": f"Bearer {_secret(server.token_env)}"}
            if server.token_env
            else {}
        )
        return await WebsocketConnection.open(server.url, headers=headers)
