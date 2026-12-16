"""A scripted stand-in for a realtime server, with no model (specs/realtime-agent.md, "Servers").

It follows the protocol behaviour the agent depends on: one response at a time, a
``response.create`` during one refused, items sent during one acknowledged when it ends, a cancel,
a truncate, a delete, text-only replies when asked, and speech heard over a response cancelling it
when the session allows. It runs two ways:

- **in-process**, as a ``Connection``: a fast test drives it by hand (``start_response``,
  ``write``, ``speak``, ``call``, ``finish_response``, ``person_spoke``) or lets its script answer;
- **as a websocket server** (``python -m wica_interaction.agents.realtime.fake_server --port 8765
  --script script.json``), for the end-to-end tests and for trying the app with no server.

**Its script answers by itself.** It finds the person's turns by the loudness of the audio it is
sent: a turn starts on a chunk louder than ``threshold``, and ends after ``silence_s`` of quiet.
Each turn takes the next of ``transcripts``; each response takes the next of ``responses``:
``{"text": …}`` (written, or spoken as a tone as long as the text would take to say),
``{"audio_s": …, "text": …}`` (a tone of that length), or ``{"tool": {"name": …, "arguments":
{…}}}``. Past the end of either list, a turn is "(inaudible)" and a response says "OK.".
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import websockets

DEFAULT_RATE = 16000
SPEAKING_RATE = 14.0  # characters a second, for a tone standing for spoken text
TONE_HZ = 440.0
TONE_AMPLITUDE = 0.3


class FakeServer:
    """A scripted server behind the ``Connection`` protocol."""

    def __init__(
        self,
        *,
        script: Mapping[str, Any] | None = None,
        refuse_session: bool = False,
        threshold: float = 500.0,
        silence_s: float = 0.5,
    ) -> None:
        self.received: list[dict[str, Any]] = []
        self.instructions = ""
        self.tools: list[dict[str, Any]] = []
        self.interrupts = True
        self.creates_response = True
        self.rate = DEFAULT_RATE
        self.heard = b""
        self.active = False
        self.closed = False
        self._refuse_session = refuse_session
        self._script = script
        self._transcripts = list((script or {}).get("transcripts", []))
        self._responses = list((script or {}).get("responses", []))
        self._threshold = threshold
        self._silence_s = silence_s
        self._events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._deferred: list[dict[str, Any]] = []
        self._held: list[dict[str, Any]] | None = None
        self._response_count = 0
        self._calls = 0
        self._text_only = False
        self._speaking = False
        self._quiet_s = 0.0
        self._voice_end_ms = 0
        self._replying: asyncio.Task[None] | None = None
        # The text written so far, by item: the done event carries all of it.
        self._written: dict[str, str] = {}

    # --- Connection ------------------------------------------------------------------------------

    async def send(self, event: dict[str, Any]) -> None:
        self.received.append(event)
        kind = event["type"]
        if kind == "session.update":
            if self._refuse_session:
                self._error("invalid_request_error", "invalid session")
                return
            session = event["session"]
            self.instructions = session.get("instructions", self.instructions)
            self.tools = session.get("tools", self.tools)
            audio_in = session.get("audio", {}).get("input", {})
            detection = audio_in.get("turn_detection", {})
            self.interrupts = detection.get("interrupt_response", self.interrupts)
            self.creates_response = detection.get(
                "create_response", self.creates_response
            )
            rate = audio_in.get("format", {}).get("rate")
            if isinstance(rate, int):
                self.rate = rate
            self._emit({"type": "session.updated"})
        elif kind == "conversation.item.create":
            ack = {"type": "conversation.item.created", "item": event["item"]}
            if self.active:
                self._deferred.append(ack)
            else:
                self._emit(ack)
        elif kind == "response.create":
            if self.active:
                self._error(
                    "conversation_already_has_active_response",
                    "Cannot create response while another response is in progress.",
                )
            else:
                modalities = (event.get("response") or {}).get("output_modalities")
                self._text_only = modalities == ["text"]
                self.start_response()
                if self._script is not None:
                    self._answer_from_script()
        elif kind == "response.cancel" and self.active:
            if self._replying is not None:
                self._replying.cancel()
            self.finish_response(status="cancelled")
        elif kind == "input_audio_buffer.append":
            pcm = base64.b64decode(event["audio"])
            self.heard += pcm
            if self._script is not None:
                self._listen(pcm)

    async def receive(self) -> dict[str, Any] | None:
        return await self._events.get()

    async def close(self) -> None:
        self.closed = True
        if self._replying is not None:
            self._replying.cancel()
        self._events.put_nowait(None)

    # --- What a test makes the server do ---------------------------------------------------------

    def start_response(self) -> str:
        """Start a response. Called directly, it is the server answering speech by itself."""
        self._response_count += 1
        self.active = True
        self._emit({"type": "response.created", "response": {"id": self.response_id}})
        return self.response_id

    @property
    def response_id(self) -> str:
        return f"resp_{self._response_count}"

    def speak(self, text: str, *, seconds: float, item_id: str | None = None) -> str:
        """Send the audio (a tone) and the transcript of one item of the active response."""
        item_id = item_id or f"item_{self.response_id}"
        self._emit(
            {
                "type": "response.output_audio.delta",
                "item_id": item_id,
                "response_id": self.response_id,
                "delta": base64.b64encode(tone(seconds, self.rate)).decode(),
            }
        )
        self._emit(
            {
                "type": "response.output_audio.done",
                "item_id": item_id,
                "response_id": self.response_id,
            }
        )
        self._emit(
            {
                "type": "response.output_audio_transcript.done",
                "item_id": item_id,
                "response_id": self.response_id,
                "transcript": text,
            }
        )
        return item_id

    def write(self, text: str, *, item_id: str | None = None, done: bool = True) -> str:
        """Send the text of one item of the active response: a reply in text."""
        item_id = item_id or f"item_{self.response_id}"
        self._written[item_id] = self._written.get(item_id, "") + text
        self._emit(
            {
                "type": "response.output_text.delta",
                "item_id": item_id,
                "response_id": self.response_id,
                "delta": text,
            }
        )
        if done:
            self._emit(
                {
                    "type": "response.output_text.done",
                    "item_id": item_id,
                    "response_id": self.response_id,
                    "text": self._written.pop(item_id, text),
                }
            )
        return item_id

    def call(self, name: str, arguments: dict[str, Any] | str) -> str:
        self._calls += 1
        call_id = f"call_{self._calls}"
        self._emit(
            {
                "type": "response.function_call_arguments.done",
                "call_id": call_id,
                "name": name,
                "arguments": arguments
                if isinstance(arguments, str)
                else json.dumps(arguments),
                "response_id": self.response_id,
            }
        )
        return call_id

    def finish_response(
        self, status: str = "completed", metadata: dict[str, str] | None = None
    ) -> None:
        """End the response; *metadata* is what a server adds to a finished response (its own
        account of the turn, for one that gives it)."""
        self.active = False
        response: dict[str, Any] = {"id": self.response_id, "status": status}
        if metadata is not None:
            response["metadata"] = metadata
        self._emit({"type": "response.done", "response": response})
        for ack in self._deferred:
            self._emit(ack)
        self._deferred = []

    def person_starts_speaking(self, audio_start_ms: int | None = None) -> None:
        """The server hears speech: it cancels the active response when the session allows it.
        *audio_start_ms*: where the speech starts in the session's input audio, as a server reports
        it."""
        if self.active and self.interrupts:
            if self._replying is not None:
                self._replying.cancel()
            self.finish_response(status="cancelled")
        event: dict[str, Any] = {"type": "input_audio_buffer.speech_started"}
        if audio_start_ms is not None:
            event["audio_start_ms"] = audio_start_ms
        self._emit(event)

    def person_spoke(self, transcript: str, audio_end_ms: int | None = None) -> None:
        """The server heard the person stop, then transcribed them. *audio_end_ms*: where the
        speech ended in the session's input audio."""
        event: dict[str, Any] = {"type": "input_audio_buffer.speech_stopped"}
        if audio_end_ms is not None:
            event["audio_end_ms"] = audio_end_ms
        self._emit(event)
        self._emit(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": "item_person",
                "transcript": transcript,
            }
        )

    def hold(self) -> None:
        """Keep events on the wire until ``release()``: a state already out of date."""
        self._held = []

    def release(self) -> None:
        held, self._held = self._held or [], None
        for event in held:
            self._events.put_nowait(event)

    # --- What a test reads -----------------------------------------------------------------------

    def sent(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.received if event["type"] == kind]

    def user_items(self) -> list[str]:
        return [
            event["item"]["content"][0]["text"]
            for event in self.sent("conversation.item.create")
            if event["item"]["type"] == "message"
            and event["item"].get("role", "user") == "user"
        ]

    def assistant_items(self) -> list[str]:
        return [
            event["item"]["content"][0]["text"]
            for event in self.sent("conversation.item.create")
            if event["item"]["type"] == "message"
            and event["item"].get("role") == "assistant"
        ]

    def outputs(self) -> dict[str, str]:
        return {
            event["item"]["call_id"]: event["item"]["output"]
            for event in self.sent("conversation.item.create")
            if event["item"]["type"] == "function_call_output"
        }

    # --- The script ------------------------------------------------------------------------------

    def _listen(self, pcm: bytes) -> None:
        """Find the person's turns by loudness."""
        samples = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2")
        if len(samples) == 0:
            return
        loud = (
            float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))) > self._threshold
        )
        seconds = len(samples) / self.rate
        # Where this chunk ends in the input audio heard so far, as a server counts it.
        at_ms = round(len(self.heard) / 2 / self.rate * 1000)
        if loud:
            self._quiet_s = 0.0
            self._voice_end_ms = at_ms
            if not self._speaking:
                self._speaking = True
                self.person_starts_speaking(
                    audio_start_ms=at_ms - round(seconds * 1000)
                )
        elif self._speaking:
            self._quiet_s += seconds
            if self._quiet_s >= self._silence_s:
                self._speaking = False
                self._quiet_s = 0.0
                transcript = (
                    self._transcripts.pop(0) if self._transcripts else "(inaudible)"
                )
                self.person_spoke(transcript, audio_end_ms=self._voice_end_ms)
                if self.creates_response and not self.active:
                    self._text_only = False
                    self.start_response()
                    self._answer_from_script()

    def _answer_from_script(self) -> None:
        response = self._responses.pop(0) if self._responses else {"text": "OK."}
        self._replying = asyncio.get_running_loop().create_task(self._reply(response))

    async def _reply(self, response: Mapping[str, Any]) -> None:
        await asyncio.sleep(0.05)
        tool = response.get("tool")
        if isinstance(tool, Mapping):
            self.call(str(tool.get("name", "")), dict(tool.get("arguments") or {}))
        else:
            text = str(response.get("text", ""))
            if self._text_only:
                self.write(text)
            else:
                seconds = float(
                    response.get("audio_s") or max(len(text) / SPEAKING_RATE, 0.3)
                )
                self.speak(text, seconds=seconds)
        self.finish_response()

    # --- The wire --------------------------------------------------------------------------------

    def _emit(self, event: dict[str, Any]) -> None:
        if self._held is not None:
            self._held.append(event)
        else:
            self._events.put_nowait(event)

    def _error(self, code: str, message: str) -> None:
        self._emit({"type": "error", "error": {"type": code, "message": message}})


def tone(seconds: float, rate: int = DEFAULT_RATE) -> bytes:
    """A sine tone, 16-bit mono PCM: loud enough for a test to hear it back."""
    count = int(seconds * rate)
    t = np.arange(count) / rate
    wave = TONE_AMPLITUDE * np.sin(2 * math.pi * TONE_HZ * t)
    return (wave * 32767).astype("<i2").tobytes()


async def serve(
    host: str,
    port: int,
    script: Mapping[str, Any] | None,
    *,
    on_server: Callable[[FakeServer], None] = lambda server: None,
) -> websockets.Server:
    """A websocket server holding one ``FakeServer`` per connection, each with a fresh copy of
    *script*. *on_server* is given each one, for a test to read what it received."""

    async def handle(ws: websockets.ServerConnection) -> None:
        server = FakeServer(script=json.loads(json.dumps(script)) if script else {})
        on_server(server)

        async def outgoing() -> None:
            while True:
                event = await server.receive()
                if event is None:
                    return
                await ws.send(json.dumps(event))

        sender = asyncio.get_running_loop().create_task(outgoing())
        try:
            async for raw in ws:
                await server.send(json.loads(raw))
        except websockets.ConnectionClosed:
            pass
        finally:
            await server.close()
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender

    return await websockets.serve(handle, host, port, max_size=None)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m wica_interaction.agents.realtime.fake_server",
        description="A scripted realtime server, with no model: for tests and trying the app.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--script", help="a JSON file: 'transcripts' and 'responses'")
    args = parser.parse_args(argv)
    script: dict[str, Any] = {}
    if args.script:
        with open(args.script, encoding="utf-8") as file:
            script = json.load(file)

    async def run() -> None:
        server = await serve(args.host, args.port, script)
        print(f"fake realtime server on ws://{args.host}:{args.port}/v1/realtime")
        await server.serve_forever()

    asyncio.run(run())


if __name__ == "__main__":
    main()
