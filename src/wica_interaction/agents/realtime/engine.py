"""The realtime agent's session logic, free of any device (specs/realtime-agent.md).

It renders the World into a session on a server speaking the OpenAI Realtime protocol, asks for a
reply when a World event should make the agent react, runs the session's tool calls as WICA
Commands, hands each reply to whatever says it, writes what the person said to the World, and
emits WICA's agent Events and trace spans, so the page and the latency view read it as they read
WICA's own agent.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from opentelemetry import context as otel_context
from opentelemetry import trace
from wica import (
    Command,
    CommandExecution,
    CommandIssued,
    CommandTrace,
    Content,
    ReactionTrace,
    TextPart,
    TriggerTrace,
    Wica,
    WorldEntry,
)

from wica_interaction.agents.realtime.config import RealtimeSettings, merged
from wica_interaction.agents.realtime.connection import Connection
from wica_interaction.agents.realtime.huggingface import (
    ALREADY_ANSWERED,
    RETRY_LATER,
    ServerStage,
    server_stages,
)
from wica_interaction.agents.realtime.judge import InterruptJudge, InterruptQuestion
from wica_interaction.agents.realtime.playback import (
    ClockPlayer,
    ClockVoice,
    CommandVoice,
    CutItem,
)
from wica_interaction.latency import (
    ATTR_STEP_DETAIL,
    ATTR_STEP_KIND,
    ATTR_STEP_LANE,
    ATTR_STEP_NAME,
    ATTR_TRIGGER,
    SPAN_PERCEPTION,
    SPAN_STEP,
    WICA_CALL_ID,
    WICA_COMMAND_NAME,
    WICA_COMMAND_SPAN,
    WICA_REACTION_ID,
    WICA_REACTION_SPAN,
    WICA_TRACER,
)
from wica_interaction.log_context import outside_component
from wica_interaction.speech_input import SPEECH_INPUT

_logger = logging.getLogger(__name__)

COMMAND_KEY_PREFIX = "agent:command:"
BACKGROUND_MARKER = "[background event, not said by the person]"
# What replaces a reply that was not said, before why.
UNHEARD_NOTE = "Your last reply was not heard: "
CANCEL_COMMAND = "cancel_command"
STOP_SPEAKING = "stop_speaking"
_SAY_TEXT_SHOWN = 80
_SPEECH_POLL_S = 0.1
_RETRY_DELAY_S = 1.0

_BUILTIN_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": STOP_SPEAKING,
        "description": "Stop talking now: cuts the speech you have not finished saying.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "type": "function",
        "name": CANCEL_COMMAND,
        "description": (
            "Stop an action that is still running, or something you are still saying, "
            "by its id (for example c1)."
        ),
        "parameters": {
            "type": "object",
            "properties": {"call_id": {"type": "string"}},
            "required": ["call_id"],
        },
    },
]


class SessionError(RuntimeError):
    """The server refused the session set-up, or closed before confirming it."""


@dataclass(frozen=True)
class Reason:
    """Why a reply was asked for: one version of one triggering World entry."""

    key: str
    version_id: int
    at: float


@dataclass
class _Turn:
    """A turn of the person's being heard, until its steps are written."""

    span: trace.Span
    # The end of their speech, and when the server said it heard them stop (wall-clock ns).
    origin_ns: int
    heard_ns: int
    transcript_ns: int | None = None


@dataclass
class _Request:
    reasons: list[Reason] = field(default_factory=list)
    # Asked for by something that does not expire: a Command's completion, the person's words.
    unconditional: bool = False
    # For the reaction it starts: its triggers, the context it descends from, its window.
    triggers: list[TriggerTrace] = field(default_factory=list)
    context: otel_context.Context | None = None
    window_opened_at: datetime | None = None
    window_closed_at: datetime | None = None
    sent_at: datetime | None = None

    def merge(self, other: _Request) -> None:
        self.reasons.extend(other.reasons)
        self.unconditional = self.unconditional or other.unconditional
        self.triggers.extend(other.triggers)
        if self.context is None:
            self.context = other.context
        if other.window_opened_at is not None and (
            self.window_opened_at is None
            or other.window_opened_at < self.window_opened_at
        ):
            self.window_opened_at = other.window_opened_at
        if other.window_closed_at is not None and (
            self.window_closed_at is None
            or other.window_closed_at > self.window_closed_at
        ):
            self.window_closed_at = other.window_closed_at


@dataclass
class _Reaction:
    """One response of the server, as WICA's reaction record and span describe it."""

    id: int
    span: trace.Span
    triggers: list[TriggerTrace]
    window_opened_at: datetime
    window_closed_at: datetime
    prompt_ready_at: datetime | None
    model_started_at: datetime
    from_speech: bool = False
    first_content_at: datetime | None = None
    first_output_at: datetime | None = None
    text_length: int = 0
    call_ids: list[str] = field(default_factory=list)


@dataclass
class _Say:
    """A reply being said: its World key, its text so far, whether all of it has arrived, its
    span, and the reaction it belongs to."""

    key: str
    span: trace.Span
    reaction_id: int
    started_at: datetime
    text: str = ""
    complete: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


def _text_of(content: Content) -> str:
    return "".join(part.text for part in content if isinstance(part, TextPart)).strip()


def _format_call(name: str, args: dict[str, Any]) -> str:
    return f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"


def _outcome(execution: CommandExecution) -> str:
    if execution.state == "complete":
        return execution.result or "Done."
    if execution.state == "failed":
        return f"failed: {execution.error}"
    return "cancelled"


def _serialize_execution(
    value: CommandExecution | None, previous: CommandExecution | None
) -> Content:
    if value is None:
        return []
    call = _format_call(value.name, value.args)
    if value.state == "running":
        return [TextPart(f"{call} is still running")]
    return [TextPart(f"{call}: {_outcome(value)}")]


def _tracer() -> trace.Tracer:
    return trace.get_tracer(WICA_TRACER)


def _ns(at: datetime) -> int:
    return int(at.timestamp() * 1_000_000_000)


class RealtimeEngine:
    """The session logic over *connection*, reading and writing *wica*'s World and emitting on
    its agent Events. What says the replies is *output*: a ``ClockPlayer`` of the server's audio
    (*audio_replies*) or a ``ClockVoice`` of its text (a ``CommandVoice`` calling the session's
    output Command)."""

    def __init__(
        self,
        wica: Wica,
        connection: Connection,
        settings: RealtimeSettings,
        output: ClockPlayer | ClockVoice,
        *,
        judge: InterruptJudge | None = None,
        output_name: str = "say",
        speech_key: str = SPEECH_INPUT,
        audio_replies: bool = False,
    ) -> None:
        self._wica = wica
        self._world = wica.world
        self._connection = connection
        self._settings = settings
        self._output = output
        self._judge = judge
        self._output_name = output_name
        self._speech_key = speech_key
        self._audio_rate = settings.audio_rate
        # The mode in effect for this session: the agent resolves the setting's "auto".
        self._text_replies = not audio_replies
        if isinstance(output, CommandVoice):
            output.span_for = self._span_of_item
            output.on_said = self._on_said

        self.persona = ""
        self._sections: dict[str, str] = {}
        self._commands: dict[str, Command] = {}

        self._outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []
        self._started = False
        self._stopping = False
        self._subscribed = False
        self._session_ready: asyncio.Future[None] | None = None
        self._closed = asyncio.Event()
        # Why the session ended by itself; None while it runs.
        self.error: str | None = None

        # The gate: at most one response at a time, one request waiting.
        self._response_active = False
        self._create_in_flight: _Request | None = None
        # Text replies the voice did not say, deleted from the server's history once their
        # response is done.
        self._unheard: dict[str, str] = {}  # item id: why it was not heard
        self._overtaken: _Request | None = None
        self._pending: _Request | None = None
        self._retry_timer: asyncio.TimerHandle | None = None

        self._window: list[tuple[WorldEntry, otel_context.Context, datetime]] = []
        self._window_opened_at: datetime | None = None
        self._window_timer: asyncio.TimerHandle | None = None

        self._sent_instructions: str | None = None
        self._listened_keys: set[str] = set()
        # Items sent since the last reply was asked for: the prompt the panels show.
        self._items_since_prompt: list[str] = []

        self._call_counter = 0
        self._reaction_counter = 0
        self._reactions: dict[str, _Reaction] = {}
        self._command_tasks: dict[str, asyncio.Task[None]] = {}
        self._item_response: dict[str, str] = {}
        self._stopped_in: set[str] = set()
        self._spoke_in: set[str] = set()
        self._silent_stops = 0
        self._interrupted: str | None = None
        self._says: dict[str, _Say] = {}
        self._speech_watch: asyncio.Task[None] | None = None
        self._cancelled_response: str | None = None

        self._active_response_id = ""
        self._speech_so_far = ""
        self._person_said: str | None = None
        self._judging: set[asyncio.Task[None]] = set()
        # The person's turn being heard: its perception span, opened when the server reports the
        # end of their speech, ended once its transcript is written.
        self._hearing: trace.Span | None = None
        self._hearing_stopped_ns = 0
        # That turn until its steps are written: when the reply to it ends.
        self._turn: _Turn | None = None
        # When the audio at a position of the session's input was captured (the microphone's
        # clock), and where the server last heard speech start in it.
        self._audio_clock: Callable[[float], int | None] | None = None
        self._speech_started_ms: float | None = None
        self._speech_context: otel_context.Context | None = None
        self._speech_trigger: TriggerTrace | None = None

    # --- Set-up ----------------------------------------------------------------------------------

    def set_audio_clock(self, clock: Callable[[float], int | None] | None) -> None:
        """How to turn a position in the input audio (``audio_start_ms``, ``audio_end_ms``) back
        into the time it was captured: the microphone's clock."""
        self._audio_clock = clock

    def set_persona(self, text: str) -> None:
        self.persona = text
        if self._started:
            self._refresh_instructions()

    def add_section(self, name: str, text: str) -> None:
        if name in self._sections:
            raise ValueError(f"a prompt section named {name!r} is already there")
        self._sections[name] = text.strip()
        if self._started:
            self._refresh_instructions()

    def update_section(self, name: str, text: str) -> None:
        if name not in self._sections:
            raise ValueError(f"no prompt section named {name!r}")
        self._sections[name] = text.strip()
        if self._started:
            self._refresh_instructions()

    def remove_section(self, name: str) -> None:
        if self._sections.pop(name, None) is None:
            raise ValueError(f"no prompt section named {name!r}")
        if self._started:
            self._refresh_instructions()

    @property
    def sections(self) -> dict[str, str]:
        return dict(self._sections)

    def register_command(self, command: Command) -> None:
        """Take a Command, before or while the session runs: while it runs, the server is sent the
        tools as they now are (specs/activation.md, "With an external agent")."""
        if command.name in (CANCEL_COMMAND, STOP_SPEAKING, self._output_name):
            raise ValueError(f"{command.name!r} is the realtime agent's own")
        if command.name in self._commands:
            raise ValueError(f"a Command named {command.name!r} is already registered")
        self._commands[command.name] = command
        self._refresh_tools()

    def unregister_command(self, name: str) -> None:
        """Drop a Command, before or while the session runs. A call already running runs to its
        end; one the server makes to it afterwards fails as an unknown Command."""
        if self._commands.pop(name, None) is None:
            raise ValueError(f"no Command named {name!r}")
        self._refresh_tools()

    def set_voice(self, fn: Callable[..., Any] | None) -> None:
        """Hand the replies to another output Command (``None``: to nobody), while text replies
        run; a reply being said keeps the voice it started with."""
        if not self._text_replies:
            if fn is None:
                return  # there was none to clear
            raise ValueError("the server's audio says the replies: no output Command")
        if fn is None:
            self._output = ClockVoice()
            return
        voice = CommandVoice(fn)
        voice.span_for = self._span_of_item
        voice.on_said = self._on_said
        self._output = voice

    async def set_reply_mode(
        self,
        output: ClockPlayer | ClockVoice,
        *,
        audio_replies: bool,
        output_name: str,
    ) -> None:
        """Change how the replies come while the session runs (specs/embodiment-switch.md, "With an
        external agent"): *output* says them from now on, the server's audio when
        *audio_replies*, else the text handed to a voice. The server is told once who answers the
        person's speech: itself with audio, the agent's own request with text. The old output is
        closed; a switch waited for what it was saying."""
        old = self._output
        self._text_replies = not audio_replies
        if isinstance(output, CommandVoice):
            output.span_for = self._span_of_item
            output.on_said = self._on_said
        self._output = output
        self._output_name = output_name
        if self._started and not self._stopping:
            self._send(
                {
                    "type": "session.update",
                    "session": {
                        "type": "realtime",
                        "audio": {
                            "input": {
                                "turn_detection": {
                                    "type": "server_vad",
                                    "create_response": audio_replies,
                                    "interrupt_response": self._settings.barge_in,
                                }
                            }
                        },
                    },
                }
            )
        if old is not output:
            try:
                await old.close()
            except Exception:
                _logger.exception("closing the old output failed")

    def _refresh_tools(self) -> None:
        if not self._started or self._stopping:
            return
        self._send(
            {
                "type": "session.update",
                "session": {"type": "realtime", "tools": self._tool_schemas()},
            }
        )

    @property
    def commands(self) -> dict[str, Command]:
        return dict(self._commands)

    async def start(self) -> None:
        """Configure the session and start reacting to the World. Raises ``SessionError`` when
        the server refuses the configuration, closes, or does not answer in time."""
        if self._started:
            raise RuntimeError("already started")
        self._started = True
        loop = asyncio.get_running_loop()
        self._session_ready = loop.create_future()
        self._tasks = [loop.create_task(self._read()), loop.create_task(self._write())]
        self._sent_instructions = self._render_instructions()
        # Hugging Face's server's native 16 kHz is said as no rate; the protocol's 24 kHz is named.
        rate: int | None = None if self._audio_rate == 16000 else self._audio_rate
        self._send(
            {
                "type": "session.update",
                "session": merged(
                    self._own_session(rate), self._settings.extra_session
                ),
            }
        )
        try:
            await asyncio.wait_for(
                self._session_ready, self._settings.session_timeout_s
            )
        except TimeoutError as exc:
            await self.stop()
            raise SessionError("the server did not confirm the session") from exc
        except SessionError:
            await self.stop()
            raise
        self._world.on_trigger.subscribe(self._on_trigger)
        self._subscribed = True
        self._listen_to_standing_entries()
        self._refresh_instructions()

    def _own_session(self, rate: int | None) -> dict[str, Any]:
        """What the agent writes in the session itself: the rest is the config's
        ``extra_session``."""
        return {
            "type": "realtime",
            "instructions": self._sent_instructions,
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": rate},
                    "turn_detection": {
                        "type": "server_vad",
                        # With text replies the agent answers the person itself.
                        "create_response": not self._text_replies,
                        "interrupt_response": self._settings.barge_in,
                    },
                },
                "output": {"format": {"type": "audio/pcm", "rate": rate}},
            },
            "tools": self._tool_schemas(),
            "tool_choice": "auto",
        }

    async def stop(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        if self._subscribed:
            self._world.on_trigger.unsubscribe(self._on_trigger)
        for key in self._listened_keys:
            self._world.remove_listener(key, self._on_standing_change)
        for timer in (self._window_timer, self._retry_timer):
            if timer is not None:
                timer.cancel()
        tasks = [*self._command_tasks.values(), *self._judging, *self._tasks]
        if self._speech_watch is not None:
            tasks.append(self._speech_watch)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._output.close()
        for say in self._says.values():
            say.span.end()
        for reaction in self._reactions.values():
            reaction.span.end()
        if self._hearing is not None:
            self._hearing.end()
        try:
            await self._connection.close()
        except Exception:
            _logger.exception("the connection did not close cleanly")
        self._closed.set()

    async def wait_closed(self) -> None:
        await self._closed.wait()

    # --- What an application asks for ------------------------------------------------------------

    def send_audio(self, pcm: bytes) -> None:
        """Microphone audio: 16-bit mono PCM at the session's rate. Dropped outside a session."""
        if not self._started or self._stopping or not pcm:
            return
        self._send(
            {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            }
        )

    @property
    def speaking(self) -> bool:
        """Whether a reply is being said: for muting the microphone while it is."""
        return bool(self._says) or bool(self._output.unplayed())

    def cancel_command(self, call_id: str) -> bool:
        """Cancel what runs under an id (``c1``): a Command, or a reply being said, cut alone."""
        key = COMMAND_KEY_PREFIX + call_id.removeprefix(COMMAND_KEY_PREFIX)
        if self._cancel_say(key):
            return True
        task = self._command_tasks.get(key)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    def stop_speaking(self) -> bool:
        return self._cut_speech(keep_response=None)

    # --- The connection --------------------------------------------------------------------------

    def _send(self, event: dict[str, Any]) -> None:
        self._outbox.put_nowait(event)

    async def _write(self) -> None:
        while True:
            await self._connection.send(await self._outbox.get())

    async def _read(self) -> None:
        while True:
            event = await self._connection.receive()
            if event is None:
                self._fail_session("the server closed the connection")
                if not self._stopping:
                    self.error = "the server closed the session"
                self._closed.set()
                return
            try:
                self._handle(event)
            except Exception:
                _logger.exception("failed handling %s", event.get("type"))

    def _fail_session(self, message: str) -> None:
        if self._session_ready is not None and not self._session_ready.done():
            self._session_ready.set_exception(SessionError(message))

    def _handle(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "session.updated":
            if self._session_ready is not None and not self._session_ready.done():
                self._session_ready.set_result(None)
        elif kind == "error":
            self._on_error(event.get("error") or {})
        elif kind == "response.created":
            response_id = (event.get("response") or {}).get("id") or ""
            self._active_response_id = response_id
            self._speech_so_far = ""
            self._response_active = True
            request = self._create_in_flight
            self._overtaken, self._create_in_flight = self._create_in_flight, None
            self._open_reaction(response_id, request)
        elif kind == "response.done":
            self._on_response_done(event.get("response") or {})
        elif kind in ("response.output_audio.delta", "response.audio.delta"):
            item_id = event.get("item_id") or ""
            response_id = event.get("response_id") or ""
            self._item_response[item_id] = response_id
            self._spoke_in.add(response_id)
            self._first_content(response_id)
            if response_id != self._cancelled_response and isinstance(
                self._output, ClockPlayer
            ):
                pcm = base64.b64decode(event.get("delta") or "")
                if pcm:
                    self._begin_say(item_id)
                    self._output.push(item_id, pcm)
        elif kind in ("response.output_audio.done", "response.audio.done"):
            say = self._says.get(event.get("item_id") or "")
            if say is not None:
                say.complete = True
        elif kind in ("response.output_text.delta", "response.text.delta"):
            item_id = event.get("item_id") or ""
            response_id = event.get("response_id") or ""
            self._item_response[item_id] = response_id
            self._spoke_in.add(response_id)
            self._first_content(response_id)
            text = event.get("delta") or ""
            self._speech_so_far += text
            if (
                text
                and response_id != self._cancelled_response
                and isinstance(self._output, ClockVoice)
            ):
                self._begin_say(item_id)
                self._output.say(item_id, text)
        elif kind in ("response.output_text.done", "response.text.done"):
            item_id = event.get("item_id") or ""
            if isinstance(self._output, ClockVoice):
                self._output.finish(item_id)
            self._say_text(item_id, event.get("text"))
            say = self._says.get(item_id)
            if say is not None:
                say.complete = True
        elif kind == "response.function_call_arguments.done":
            self._first_content(event.get("response_id") or "")
            self._on_function_call(event)
        elif kind == "input_audio_buffer.speech_started":
            start = event.get("audio_start_ms")
            self._speech_started_ms = (
                float(start) if isinstance(start, int | float) else None
            )
            if self._settings.barge_in:
                self._cut_speech(keep_response=None)
        elif kind == "input_audio_buffer.speech_stopped":
            end = event.get("audio_end_ms")
            self._open_hearing(float(end) if isinstance(end, int | float) else None)
        elif kind in (
            "response.output_audio_transcript.delta",
            "response.audio_transcript.delta",
        ):
            self._speech_so_far += event.get("delta") or ""
        elif kind in (
            "response.output_audio_transcript.done",
            "response.audio_transcript.done",
        ):
            self._say_text(event.get("item_id") or "", event.get("transcript"))
        elif kind == "conversation.item.input_audio_transcription.completed":
            self._on_transcript(event.get("transcript"))

    def _on_error(self, error: dict[str, Any]) -> None:
        code = error.get("type") or error.get("code") or ""
        if code == "invalid_request_error" and error.get("code"):
            code = error["code"]
        message = f"{code}: {error.get('message')}"
        if self._session_ready is not None and not self._session_ready.done():
            self._fail_session(f"the server refused the session set-up ({message})")
            return
        refused = self._create_in_flight or self._overtaken
        self._overtaken = None
        if refused is not None and code in RETRY_LATER:
            self._create_in_flight = None
            if self._pending is not None:
                refused.merge(self._pending)
            self._pending = refused
            self._arm_retry()
            return
        if refused is not None and code == ALREADY_ANSWERED:
            self._create_in_flight = None
            return
        _logger.warning("server error: %s", message)
        if refused is not None:
            self._create_in_flight = None
            self._pump()

    # --- The person's speech ---------------------------------------------------------------------

    def _open_hearing(self, audio_end_ms: float | None = None) -> None:
        """The server heard the person stop speaking. A perception span opens, current while what
        was heard is written, from the end of their speech (the latency view's origin): where the
        server placed it in the input audio, turned back into the time it was captured, else the
        moment the server said so. Its steps are written once the turn is answered
        (``_finish_turn``), since a server may say only then where the time went."""
        self._finish_turn(None)
        if self._hearing is not None:
            self._hearing.end()
        now = time.time_ns()
        self._hearing_stopped_ns = now
        clock = self._audio_clock
        ended = (
            clock(audio_end_ms)
            if clock is not None and audio_end_ms is not None
            else None
        )
        started = (
            clock(self._speech_started_ms)
            if clock is not None and self._speech_started_ms is not None
            else None
        )
        self._speech_started_ms = None
        origin = ended if ended is not None and ended <= now else now
        self._hearing = _tracer().start_span(
            SPAN_PERCEPTION,
            context=otel_context.Context(),
            start_time=origin,
            attributes={ATTR_TRIGGER: "speech"},
        )
        self._speech_context = trace.set_span_in_context(
            self._hearing, otel_context.Context()
        )
        self._speech_trigger = None
        self._turn = _Turn(self._hearing, origin, now)
        if started is not None and started < origin:
            self._step(
                self._hearing,
                "you speaking",
                started,
                origin,
                "work",
                lane="You",
                detail="where the server's voice detector placed your speech, its padding included",
            )

    def _finish_turn(self, stages: list[ServerStage] | None) -> None:
        """Write the steps of the turn being heard, from the end of the person's speech to the
        server saying it heard them, once: when the reply to it ends (with the server's own account
        of that time, *stages*, when it gives one), or when another turn starts."""
        turn, self._turn = self._turn, None
        if turn is None:
            return
        if stages and turn.origin_ns < turn.heard_ns:
            # The server's durations, laid end to end from the end of the speech: it gives no
            # moments, and what it does overlaps, so their places are approximate.
            at = turn.origin_ns
            for stage in stages:
                end = min(at + round(stage.seconds * 1e9), turn.heard_ns)
                self._step(
                    turn.span,
                    stage.name,
                    at,
                    end,
                    stage.kind,
                    lane=stage.lane,
                    detail=stage.detail,
                )
                at = end
            if turn.heard_ns - at > 1_000_000:
                self._step(
                    turn.span,
                    "not reported by the server",
                    at,
                    turn.heard_ns,
                    "not_measured",
                    detail="the rest of the time before the server's events arrived",
                )
            return
        if turn.origin_ns < turn.heard_ns:
            self._step(
                turn.span,
                "the server confirming the end of your turn",
                turn.origin_ns,
                turn.heard_ns,
                "wait",
                detail="until the server said you had finished; it may already be working meanwhile",
            )
        if turn.transcript_ns is not None:
            self._step(
                turn.span,
                "the server transcribing",
                turn.heard_ns,
                turn.transcript_ns,
                "work",
            )

    def _step(
        self,
        span: trace.Span,
        name: str,
        start_ns: int,
        end_ns: int,
        kind: str,
        *,
        lane: str | None = None,
        detail: str = "",
    ) -> None:
        """One step of a turn, under its perception span (which may have ended)."""
        attributes: dict[str, str] = {ATTR_STEP_NAME: name, ATTR_STEP_KIND: kind}
        if lane is not None:
            attributes[ATTR_STEP_LANE] = lane
        if detail:
            attributes[ATTR_STEP_DETAIL] = detail
        _tracer().start_span(
            SPAN_STEP,
            context=trace.set_span_in_context(span, otel_context.Context()),
            start_time=start_ns,
            attributes=attributes,
        ).end(end_time=max(start_ns, end_ns))

    def _on_transcript(self, transcript: Any) -> None:
        if not isinstance(transcript, str) or not transcript.strip():
            self._turn = None
            if self._hearing is not None:
                self._hearing.end()
                self._hearing = None
            return
        said = transcript.strip()
        self._person_said = said
        hearing = self._hearing
        if hearing is not None:
            if self._turn is not None and self._turn.span is hearing:
                self._turn.transcript_ns = time.time_ns()
            else:
                # Its turn is answered already (a server that transcribes beside its reply).
                self._step(
                    hearing,
                    "the server transcribing",
                    self._hearing_stopped_ns,
                    time.time_ns(),
                    "work",
                )
            with trace.use_span(hearing, end_on_exit=True):
                entry = self._write_speech(said)
            self._hearing = None
        else:
            entry = self._write_speech(said)
        if entry is None:
            return
        self._speech_trigger = TriggerTrace(
            key=entry.key,
            version_id=entry.current.id,
            written_at=entry.current.timestamp,
            arrived_at=_now(),
            is_command_completion=False,
        )
        self._wica.on_agent_trigger.emit(entry)
        if self._text_replies:
            # The agent answers the person itself.
            self._request(
                _Request(
                    unconditional=True,
                    triggers=[self._speech_trigger],
                    context=self._speech_context,
                    window_opened_at=self._speech_trigger.written_at,
                    window_closed_at=self._speech_trigger.written_at,
                )
            )

    def _write_speech(self, said: str) -> WorldEntry | None:
        try:
            self._world.update(self._speech_key, said)
            return self._world.get_entry(self._speech_key)
        except (KeyError, RuntimeError) as exc:
            _logger.warning("what was heard could not be written: %s", exc)
            return None

    # --- The gate on response.create -------------------------------------------------------------

    def _request(self, request: _Request) -> None:
        if self._pending is None:
            self._pending = request
        else:
            self._pending.merge(request)
        self._pump()

    def _pump(self) -> None:
        """Ask for the waiting reply if the session is free and the reply still has a reason."""
        if self._stopping or self._pending is None:
            return
        if self._response_active or self._create_in_flight is not None:
            return
        request, self._pending = self._pending, None
        alive = [r for r in request.reasons if self._still_deserves_a_reply(r)]
        if not alive and not request.unconditional:
            for reason in request.reasons:
                try:
                    self._wica.on_agent_trigger_dropped.emit(
                        self._world.get_entry(reason.key)
                    )
                except KeyError:
                    pass
            return
        request.reasons = alive
        self._refresh_instructions()
        request.sent_at = _now()
        self._create_in_flight = request
        if self._text_replies:
            self._send(
                {"type": "response.create", "response": {"output_modalities": ["text"]}}
            )
        else:
            self._send({"type": "response.create"})

    def _emit_prompt(self) -> None:
        messages: list[BaseMessage] = [
            SystemMessage(content=self._sent_instructions or "")
        ]
        messages += [HumanMessage(content=text) for text in self._items_since_prompt]
        self._items_since_prompt = []
        self._wica.on_agent_prompt.emit(messages)

    def _arm_retry(self) -> None:
        if self._retry_timer is not None:
            self._retry_timer.cancel()
        self._retry_timer = asyncio.get_running_loop().call_later(
            _RETRY_DELAY_S, self._pump
        )

    def _still_deserves_a_reply(self, reason: Reason) -> bool:
        # While the World still has the version that triggered: its time-to-live resetting the
        # entry, or a new write, lapses it (specs/realtime-agent.md, "Reasons").
        try:
            return self._world.get_entry(reason.key).current.id == reason.version_id
        except KeyError:
            return False

    # --- Reactions: WICA's record and span for each response -------------------------------------

    def _open_reaction(self, response_id: str, request: _Request | None) -> None:
        now = _now()
        if request is not None:
            triggers = list(request.triggers)
            context = request.context
            opened = request.window_opened_at or request.sent_at or now
            closed = request.window_closed_at or request.sent_at or now
            prompt_ready = request.sent_at
            started = request.sent_at or now
            from_speech = False
        else:
            # The server answered the person by itself (audio replies).
            triggers = (
                [self._speech_trigger] if self._speech_trigger is not None else []
            )
            context = self._speech_context
            opened = closed = (
                datetime.fromtimestamp(self._hearing_stopped_ns / 1e9, UTC)
                if (self._hearing_stopped_ns)
                else now
            )
            prompt_ready = None
            started = now
            from_speech = True
        self._reaction_counter += 1
        span = _tracer().start_span(
            WICA_REACTION_SPAN,
            context=context if context is not None else otel_context.Context(),
            start_time=_ns(started),
            attributes={
                WICA_REACTION_ID: self._reaction_counter,
                "wica.trigger_count": len(triggers),
            },
        )
        # One prompt per reaction, as WICA's agent emits one before each reaction's model call: what
        # the panels show, and what a tester counts reactions in flight by.
        self._emit_prompt()
        self._reactions[response_id] = _Reaction(
            id=self._reaction_counter,
            span=span,
            triggers=triggers,
            window_opened_at=opened,
            window_closed_at=closed,
            prompt_ready_at=prompt_ready,
            model_started_at=started,
            from_speech=from_speech,
        )

    def _first_content(self, response_id: str) -> None:
        reaction = self._reactions.get(response_id)
        if reaction is not None and reaction.first_content_at is None:
            reaction.first_content_at = _now()

    def _on_response_done(self, response: dict[str, Any]) -> None:
        self._response_active = False
        self._overtaken = None
        response_id = response.get("id") or ""
        status = response.get("status")
        if status == "cancelled":
            self._cancelled_response = response_id
        if response_id in self._spoke_in:
            self._silent_stops = 0
            if response_id != self._interrupted:
                self._interrupted = None
        elif response_id in self._stopped_in:
            # The model stopped without a word: ask it to say so, once.
            self._silent_stops += 1
            if self._silent_stops == 1:
                self._request(_Request(unconditional=True))
        spoke = response_id in self._spoke_in
        self._stopped_in.discard(response_id)
        self._spoke_in.discard(response_id)
        for item_id, say in self._says.items():
            if self._item_response.get(item_id) == response_id:
                say.complete = True
        for item_id in [
            i for i in self._unheard if self._item_response.get(i) == response_id
        ]:
            self._drop_unheard(item_id, self._unheard.pop(item_id))
        self._close_reaction(response_id, status, spoke, server_stages(response))
        self._pump()

    def _close_reaction(
        self,
        response_id: str,
        status: Any,
        spoke: bool,
        stages: list[ServerStage] | None = None,
    ) -> None:
        reaction = self._reactions.pop(response_id, None)
        if reaction is None:
            return
        ended = _now()
        if reaction.from_speech or any(
            trigger.key == self._speech_key for trigger in reaction.triggers
        ):
            # The reply to the turn being heard: its steps, before the record is read.
            self._finish_turn(stages)
        if (
            reaction.from_speech
            and not reaction.triggers
            and self._speech_trigger is not None
        ):
            reaction.triggers = [self._speech_trigger]
        if status == "cancelled":
            outcome = "cancelled"
        elif spoke or reaction.call_ids:
            outcome = "ok"
        else:
            outcome = "empty"
        reaction.span.set_attributes(
            {"wica.outcome": outcome, "wica.command_count": len(reaction.call_ids)}
        )
        reaction.span.end(end_time=_ns(ended))
        if not reaction.triggers:
            # WICA's record needs a trigger: the person's turn for a reply the server started, else
            # the agent going on by itself (a stop acknowledged aloud), as WICA's `<next>` note is.
            key = self._speech_key if reaction.from_speech else "agent:next"
            reaction.triggers = [
                TriggerTrace(
                    key=key,
                    version_id=0,
                    written_at=reaction.window_closed_at,
                    arrived_at=reaction.window_closed_at,
                    is_command_completion=False,
                )
            ]
        context = reaction.span.get_span_context()
        self._wica.on_agent_reaction_ended.emit(
            ReactionTrace(
                reaction_id=reaction.id,
                triggers=tuple(reaction.triggers),
                window_opened_at=reaction.window_opened_at,
                window_closed_at=reaction.window_closed_at,
                prompt_ready_at=reaction.prompt_ready_at,
                model_started_at=reaction.model_started_at,
                model_ended_at=ended,
                outcome=outcome,
                error=None,
                text_length=reaction.text_length,
                command_call_ids=tuple(reaction.call_ids),
                noop=False,
                usage=None,
                ended_at=ended,
                trace_id=format(context.trace_id, "032x") if context.is_valid else None,
                span_id=format(context.span_id, "016x") if context.is_valid else None,
                first_content_at=reaction.first_content_at,
                first_output_at=reaction.first_output_at,
            )
        )

    def _reaction_context(self, response_id: str) -> otel_context.Context:
        reaction = self._reactions.get(response_id)
        if reaction is None:
            return otel_context.Context()
        return trace.set_span_in_context(reaction.span, otel_context.Context())

    # --- World to server: events -----------------------------------------------------------------

    def _on_trigger(self, entry: WorldEntry) -> None:
        # Emitted on the loop, in the writer's context. Command entries are this agent's own.
        if self._stopping or entry.key.startswith(COMMAND_KEY_PREFIX):
            return
        if entry.key == self._speech_key:
            return  # what was heard is the server's already
        now = _now()
        if not self._window:
            self._window_opened_at = now
        self._window.append((entry, otel_context.get_current(), now))
        if entry.bypass_coalescing or self._settings.coalescing_window_s <= 0:
            self._close_window()
        elif self._window_timer is None:
            self._window_timer = asyncio.get_running_loop().call_later(
                self._settings.coalescing_window_s, self._close_window
            )

    def _close_window(self) -> None:
        if self._window_timer is not None:
            self._window_timer.cancel()
            self._window_timer = None
        opened = self._window_opened_at or _now()
        latest: dict[str, tuple[WorldEntry, otel_context.Context, datetime]] = {}
        for item in self._window:
            latest[item[0].key] = item
        self._window = []
        now = time.monotonic()
        closed = _now()
        events: list[str] = []
        reasons: list[Reason] = []
        triggers: list[TriggerTrace] = []
        context: otel_context.Context | None = None
        for entry, entry_context, arrived in latest.values():
            text = self._render_entry(entry)
            if not text:
                continue
            reasons.append(Reason(entry.key, entry.current.id, now))
            triggers.append(
                TriggerTrace(
                    key=entry.key,
                    version_id=entry.current.id,
                    written_at=entry.current.timestamp,
                    arrived_at=arrived,
                    is_command_completion=False,
                )
            )
            if context is None:
                context = entry_context
            self._wica.on_agent_trigger.emit(entry)
            if entry.key in self._settings.person_entries:
                # The person's own words: a plain message, answered as speech is.
                self._person_said = text
                self._send_user_item(text)
            else:
                events.append(text)
        if not reasons:
            return
        if events:
            # Sent now, whatever the session is doing: the model learns it even without a reply.
            self._send_user_item(f"{BACKGROUND_MARKER} " + "\n".join(events))
        self._request(
            _Request(
                reasons=reasons,
                triggers=triggers,
                context=context,
                window_opened_at=opened,
                window_closed_at=closed,
            )
        )
        if events and self._response_active and self._judge is not None:
            task = asyncio.get_running_loop().create_task(
                self._consider_interrupting(events, self._active_response_id)
            )
            self._judging.add(task)
            task.add_done_callback(self._judging.discard)

    async def _consider_interrupting(self, events: list[str], response_id: str) -> None:
        judge = self._judge
        assert judge is not None
        question = InterruptQuestion(
            events=events,
            speech=self._speech_so_far.strip(),
            person_said=self._person_said,
        )
        # The judge's own deadline, as for any WICA model call; None waits for its answer.
        timeout = (
            self._settings.interrupt_judge.model_timeout
            if self._settings.interrupt_judge is not None
            else None
        )
        try:
            stop = await asyncio.wait_for(judge(question), timeout)
        except Exception as exc:  # noqa: BLE001 - a failing judge must not stop the agent
            _logger.warning("interrupt judge failed: %s: %s", type(exc).__name__, exc)
            stop = False
        if not stop or self._stopping:
            return
        if not self._response_active or self._active_response_id != response_id:
            return
        self._send({"type": "response.cancel"})
        self._cut_speech(keep_response=None)
        self._interrupted = response_id
        self._cancelled_response = response_id

    def _render_entry(self, entry: WorldEntry) -> str:
        try:
            serialize_fn = self._world.get_config(entry.key).serialize_fn
        except KeyError:
            return ""
        previous = entry.previous.value if entry.previous is not None else None
        return _text_of(serialize_fn(entry.current.value, previous))

    def _send_user_item(self, text: str) -> None:
        self._items_since_prompt.append(text)
        self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
            }
        )

    # --- World to server: standing state ---------------------------------------------------------

    def _render_instructions(self) -> str:
        state: list[str] = []
        running: list[str] = []
        for entry, config in self._world.get_prompt_snapshot():
            value = entry.current.value
            if entry.key.startswith(COMMAND_KEY_PREFIX):
                if isinstance(value, CommandExecution) and not value.is_terminal():
                    call_id = entry.key.removeprefix(COMMAND_KEY_PREFIX)
                    running.append(f"- {call_id}: {self._format_running(value)}")
                continue
            if config.triggers_llm_call:
                continue  # an event: it travels as a conversation item
            previous = entry.previous.value if entry.previous is not None else None
            text = _text_of(config.serialize_fn(value, previous))
            if text:
                state.append(f"- {text}")
        parts = [self.persona.strip(), *self._sections.values(), self._protocol_note()]
        if state:
            parts.append("Current situation:\n" + "\n".join(state))
        if running:
            parts.append("Actions still running, by id:\n" + "\n".join(running))
        return "\n\n".join(part for part in parts if part)

    def _format_running(self, execution: CommandExecution) -> str:
        if execution.name != self._output_name:
            return _format_call(execution.name, execution.args)
        text = str(execution.args.get("text") or "")
        if not text:
            return f"{self._output_name} (you are speaking)"
        shown = text if len(text) <= _SAY_TEXT_SHOWN else text[:_SAY_TEXT_SHOWN] + "…"
        return f"{self._output_name} {shown!r}"

    def _protocol_note(self) -> str:
        say = self._output_name
        events = (
            f"Messages starting with {BACKGROUND_MARKER} describe things happening around you. "
            "The person did not say them: react to them as something you noticed yourself."
        )
        if self._commands:
            actions = (
                "You act through your tools, and only through them. "
                f"Call {CANCEL_COMMAND} with an action's id to stop it while it is still running."
            )
        else:
            actions = (
                "You have no tools to act right now: you can only listen and talk. If you are "
                "asked to do something, say simply that you cannot do it yet."
            )
        stopping = (
            f"Call {STOP_SPEAKING} when you are asked or signalled to stop talking: it cuts what "
            "you are still saying. What you are still saying is listed with the running actions "
            f"as `{say}`, with its own id: {CANCEL_COMMAND} with that id cuts that speech only. "
            f"`{say}` is not a tool: to speak, just answer."
        )
        return f"{events}\n{actions}\n{stopping}"

    def _refresh_instructions(self) -> None:
        if not self._started or self._stopping:
            return
        self._listen_to_standing_entries()
        text = self._render_instructions()
        if text != self._sent_instructions:
            self._sent_instructions = text
            self._send(
                {
                    "type": "session.update",
                    "session": {"type": "realtime", "instructions": text},
                }
            )

    def _listen_to_standing_entries(self) -> None:
        for entry, config in self._world.get_prompt_snapshot():
            key = entry.key
            if (
                key in self._listened_keys
                or config.triggers_llm_call
                or key.startswith(COMMAND_KEY_PREFIX)
            ):
                continue
            self._world.add_listener(key, self._on_standing_change)
            self._listened_keys.add(key)

    async def _on_standing_change(self, entry: WorldEntry) -> None:
        if not self._stopping:
            self._refresh_instructions()

    # --- Tool calls to Commands ------------------------------------------------------------------

    def _tool_schemas(self) -> list[dict[str, Any]]:
        tools = []
        for command in self._commands.values():
            function = convert_to_openai_tool(command.tool)["function"]
            tools.append({"type": "function", **function})
        return [*tools, *_BUILTIN_TOOLS]

    def _on_function_call(self, event: dict[str, Any]) -> None:
        name = event.get("name") or ""
        server_call_id = event.get("call_id") or ""
        response_id = event.get("response_id") or ""
        try:
            args = json.loads(event.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise TypeError("arguments are not an object")
        except (ValueError, TypeError) as exc:
            self._send_output(server_call_id, f"failed: unreadable arguments ({exc})")
            return
        if name == STOP_SPEAKING:
            cut = self._cut_speech(keep_response=response_id)
            self._stopped_in.add(response_id)
            if cut:
                output = "You stopped talking."
            elif self._interrupted:
                output = "You have already stopped talking."
            else:
                output = "You are not talking right now."
            self._send_output(server_call_id, output)
        elif name == CANCEL_COMMAND:
            call_id = str(args.get("call_id", "")).removeprefix(COMMAND_KEY_PREFIX)
            if self._cancel_say(COMMAND_KEY_PREFIX + call_id):
                self._stopped_in.add(response_id)
                output = f"You stopped saying {call_id}."
            elif self.cancel_command(call_id):
                output = f"Cancelling {call_id}."
            else:
                output = (
                    f"{call_id} is not running: it already finished or never existed."
                )
            self._send_output(server_call_id, output)
        else:
            self._dispatch(name, args, server_call_id, response_id)

    def _new_execution(self, name: str, args: dict[str, Any]) -> str:
        """Register the World entry of something that starts running; return its key."""
        while True:
            self._call_counter += 1
            key = f"{COMMAND_KEY_PREFIX}c{self._call_counter}"
            if not self._world.is_registered(key):
                break
        # Not triggering: this agent reports a completion itself, when there is one to report.
        self._world.register(key, CommandExecution, serialize_fn=_serialize_execution)
        self._world.update(key, CommandExecution(name=name, args=args, state="running"))
        return key

    def _dispatch(
        self, name: str, args: dict[str, Any], server_call_id: str, response_id: str
    ) -> None:
        key = self._new_execution(name, args)
        call_id = key.removeprefix(COMMAND_KEY_PREFIX)
        reaction = self._reactions.get(response_id)
        if reaction is not None:
            reaction.call_ids.append(call_id)
        span = _tracer().start_span(
            WICA_COMMAND_SPAN,
            context=self._reaction_context(response_id),
            attributes={WICA_COMMAND_NAME: name, WICA_CALL_ID: call_id},
        )
        issued = CommandIssued(name=name, args=args, call_id=call_id)
        self._wica.on_agent_command_started.emit(issued)
        self._wica.on_agent_command.emit(issued)
        self._refresh_instructions()
        # Outside the agent's component: a Command's lines are its owner's (specs/logging.md).
        with outside_component():
            task = asyncio.get_running_loop().create_task(
                self._run_command(
                    key,
                    name,
                    args,
                    server_call_id,
                    span,
                    reaction.id if reaction is not None else 0,
                )
            )
        self._command_tasks[key] = task

    async def _run_command(
        self,
        key: str,
        name: str,
        args: dict[str, Any],
        server_call_id: str,
        span: trace.Span,
        reaction_id: int,
    ) -> None:
        command = self._commands.get(name)
        started = _now()
        try:
            with trace.use_span(span, end_on_exit=False):
                if command is None:
                    raise LookupError(f"unknown command {name!r}")
                result = await command.tool.ainvoke(args)
        except asyncio.CancelledError:
            execution = CommandExecution(name=name, args=args, state="cancelled")
        except Exception as exc:  # noqa: BLE001 - a Command may raise anything; it fails the call
            _logger.warning("command %s failed: %s", name, exc)
            execution = CommandExecution(
                name=name, args=args, state="failed", error=str(exc)
            )
        else:
            execution = CommandExecution(
                name=name, args=args, state="complete", result=str(result)
            )
        span.set_attribute("wica.command.state", execution.state)
        span.end()
        self._command_tasks.pop(key, None)
        if self._stopping:
            return
        self._world.update(key, execution)
        triggers_step = command is None or command.triggers_on_completion
        self._wica.on_agent_command_ended.emit(
            CommandTrace(
                call_id=key.removeprefix(COMMAND_KEY_PREFIX),
                name=name,
                reaction_id=reaction_id,
                started_at=started,
                ended_at=_now(),
                state=execution.state,  # type: ignore[arg-type]
                is_output=False,
                triggers_step=triggers_step,
            )
        )
        # Always answered, cancelled included: a call without an output stays "running".
        self._send_output(server_call_id, _outcome(execution))
        # The output put the outcome in the server's history, so the entry has nothing left to
        # tell: it is retired, as WICA's own agent retires one its step has observed
        # (specs/realtime-agent.md, "Commands").
        entry = self._world.get_entry(key)
        self._world.unregister(key)
        self._refresh_instructions()
        if triggers_step:
            self._request(
                _Request(
                    unconditional=True,
                    triggers=[
                        TriggerTrace(
                            key=key,
                            version_id=entry.current.id,
                            written_at=entry.current.timestamp,
                            arrived_at=_now(),
                            is_command_completion=True,
                        )
                    ],
                )
            )
        else:
            self._pump()

    def _send_output(self, server_call_id: str, output: str) -> None:
        self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": server_call_id,
                    "output": output,
                },
            }
        )

    # --- Cutting ---------------------------------------------------------------------------------

    def _cut_speech(self, keep_response: str | None) -> bool:
        keep = (
            {i for i, r in self._item_response.items() if r == keep_response}
            if keep_response
            else set()
        )
        return self._report_cuts(self._output.flush(keep))

    def _cancel_say(self, key: str) -> bool:
        for item_id, say in self._says.items():
            if say.key == key:
                keep = set(self._output.unplayed()) - {item_id}
                self._report_cuts(self._output.flush(keep))
                self._end_say(item_id, "cancelled")
                return True
        return False

    def _report_cuts(self, cuts: list[CutItem]) -> bool:
        """Tell the server how much of each cut reply was heard, and end its execution."""
        for cut in cuts:
            if self._text_replies:
                self._replace_with_heard(cut)
            else:
                self._send(
                    {
                        "type": "conversation.item.truncate",
                        "item_id": cut.item_id,
                        "content_index": 0,
                        "audio_end_ms": cut.played_ms,
                    }
                )
            self._end_say(
                cut.item_id, "cancelled", f"cut after {cut.played_ms / 1000:.1f} s"
            )
        return bool(cuts)

    def _replace_with_heard(self, cut: CutItem) -> None:
        """A text reply cut: deleted, and the words counted as heard added as an assistant
        message, since a text reply cannot be truncated."""
        self._send({"type": "conversation.item.delete", "item_id": cut.item_id})
        heard = (cut.heard_text or "").strip()
        if heard:
            self._send(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": heard}],
                    },
                }
            )

    # --- A reply as a running execution ----------------------------------------------------------

    def _span_of_item(self, item_id: str) -> trace.Span | None:
        say = self._says.get(item_id)
        return say.span if say is not None else None

    def _begin_say(self, item_id: str) -> None:
        if item_id in self._says or self._stopping:
            return
        response_id = self._item_response.get(item_id, "")
        reaction = self._reactions.get(response_id)
        key = self._new_execution(self._output_name, {"text": ""})
        call_id = key.removeprefix(COMMAND_KEY_PREFIX)
        span = _tracer().start_span(
            WICA_COMMAND_SPAN,
            context=self._reaction_context(response_id),
            attributes={WICA_COMMAND_NAME: self._output_name, WICA_CALL_ID: call_id},
        )
        started = _now()
        if reaction is not None:
            reaction.call_ids.append(call_id)
            if reaction.first_output_at is None:
                reaction.first_output_at = started
        self._says[item_id] = _Say(
            key, span, reaction.id if reaction is not None else 0, started
        )
        self._wica.on_agent_command_started.emit(
            CommandIssued(
                name=self._output_name,
                args={"text": ""},
                call_id=call_id,
                is_output=True,
            )
        )
        if isinstance(self._output, ClockPlayer) and (
            self._speech_watch is None or self._speech_watch.done()
        ):
            # Only the player knows when audio has all been heard.
            self._speech_watch = asyncio.get_running_loop().create_task(
                self._watch_audio()
            )

    def _say_text(self, item_id: str, text: Any) -> None:
        say = self._says.get(item_id)
        if say is None or not isinstance(text, str):
            return
        say.text = text.strip()
        reaction = self._reactions.get(self._item_response.get(item_id, ""))
        if reaction is not None:
            reaction.text_length += len(say.text)
        self._world.update(
            say.key,
            CommandExecution(
                name=self._output_name, args={"text": say.text}, state="running"
            ),
        )
        self._wica.on_agent_command.emit(
            CommandIssued(
                name=self._output_name,
                args={"text": say.text},
                call_id=say.key.removeprefix(COMMAND_KEY_PREFIX),
                is_output=True,
            )
        )
        self._refresh_instructions()

    def _on_said(self, item_id: str, error: BaseException | None) -> None:
        """The voice returned: the reply has been said, unless it was cut or not said. One not
        said (an answer other than "OK", or a raise) fails with why, and is deleted from the
        server's history, which holds it as said: at once, or once its response is done, since
        its text may still be arriving."""
        if error is None:
            self._end_say(item_id, "complete")
        elif not isinstance(error, asyncio.CancelledError):
            self._end_say(item_id, "failed", None, str(error))
            response_id = self._item_response.get(item_id)
            if self._response_active and response_id == self._active_response_id:
                self._unheard[item_id] = str(error)
            else:
                self._drop_unheard(item_id, str(error))

    def _drop_unheard(self, item_id: str, why: str) -> None:
        """Delete a reply that was not said, and tell the model why in its place: a background
        event, asking for no reply, since a body that refused to speak would refuse that one
        too (specs/realtime-agent.md, "Text replies")."""
        self._delete_item(item_id)
        self._send_user_item(f"{BACKGROUND_MARKER} {UNHEARD_NOTE}{why}")

    def _delete_item(self, item_id: str) -> None:
        self._send({"type": "conversation.item.delete", "item_id": item_id})

    def _end_say(
        self,
        item_id: str,
        state: Any,
        result: str | None = None,
        error: str | None = None,
    ) -> None:
        say = self._says.pop(item_id, None)
        if say is None or self._stopping:
            return
        say.span.set_attribute("wica.command.state", state)
        say.span.end()
        self._world.update(
            say.key,
            CommandExecution(
                name=self._output_name,
                args={"text": say.text},
                state=state,
                result=result,
                error=error,
            ),
        )
        self._wica.on_agent_command_ended.emit(
            CommandTrace(
                call_id=say.key.removeprefix(COMMAND_KEY_PREFIX),
                name=self._output_name,
                reaction_id=say.reaction_id,
                started_at=say.started_at,
                ended_at=_now(),
                state=state,
                is_output=True,
                triggers_step=False,
            )
        )
        # The server holds the reply as said, or our correction once it was cut or not said: the
        # entry is retired, as a call's is once answered (specs/realtime-agent.md, "Speaking").
        self._world.unregister(say.key)
        self._refresh_instructions()

    async def _watch_audio(self) -> None:
        """Complete each reply once its audio has all arrived and been played."""
        while self._says:
            await asyncio.sleep(_SPEECH_POLL_S)
            unplayed = self._output.unplayed()
            for item_id, say in list(self._says.items()):
                if say.complete and item_id not in unplayed:
                    self._end_say(item_id, "complete")


# For a test or an app: what the engine reads of the clock, replaceable.
Clock = Callable[[], float]
