"""The fake server as a websocket server, and the websocket connection to it (`fake_server.py`,
`connection.py`): what the end-to-end tests and a person trying the app talk to."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

from wica_interaction.agents.realtime.connection import WebsocketConnection
from wica_interaction.agents.realtime.fake_server import FakeServer, serve, tone


async def _next(connection: WebsocketConnection, kind: str) -> dict[str, Any]:
    while True:
        event = await asyncio.wait_for(connection.receive(), 2.0)
        assert event is not None, "the server closed"
        if event["type"] == kind:
            return event


def _append(pcm: bytes) -> dict[str, Any]:
    return {
        "type": "input_audio_buffer.append",
        "audio": base64.b64encode(pcm).decode(),
    }


def test_it_hears_a_turn_by_loudness_and_answers_from_its_script() -> None:
    servers: list[FakeServer] = []

    async def scenario() -> None:
        script = {"transcripts": ["Hello robot"], "responses": [{"text": "Hi there."}]}
        server = await serve("127.0.0.1", 0, script, on_server=servers.append)
        port = next(iter(server.sockets)).getsockname()[1]
        try:
            connection = await WebsocketConnection.open(
                f"ws://127.0.0.1:{port}/v1/realtime"
            )
            await connection.send(
                {
                    "type": "session.update",
                    "session": {
                        "audio": {
                            "input": {"turn_detection": {"create_response": False}}
                        }
                    },
                }
            )
            await _next(connection, "session.updated")
            await connection.send(_append(tone(0.5)))  # loud: a turn starts
            await connection.send(
                _append(bytes(16000 * 2))
            )  # a second of quiet ends it
            heard = await _next(
                connection, "conversation.item.input_audio_transcription.completed"
            )
            assert heard["transcript"] == "Hello robot"
            await connection.send(
                {"type": "response.create", "response": {"output_modalities": ["text"]}}
            )
            written = await _next(connection, "response.output_text.done")
            assert written["text"] == "Hi there."
            await _next(connection, "response.done")
            await connection.close()
        finally:
            server.close()
            await server.wait_closed()
        assert len(servers[0].heard) == 16000 * 2 + len(tone(0.5))

    asyncio.run(scenario())


def test_a_second_request_during_a_response_is_refused() -> None:
    async def scenario() -> None:
        server = FakeServer()
        await server.send({"type": "response.create"})
        await server.send({"type": "response.create"})
        events = [await server.receive() for _ in range(2)]
        assert events[0] == {"type": "response.created", "response": {"id": "resp_1"}}
        assert events[1] is not None and events[1]["type"] == "error"
        assert events[1]["error"]["type"] == "conversation_already_has_active_response"

    asyncio.run(scenario())
