"""What is Hugging Face's server's own (`huggingface.py`): the hosted allocation."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from wica_interaction.agents.realtime.huggingface import (
    TURN_LATENCY_KEY,
    AllocationError,
    allocate_hosted_session,
    server_stages,
)

SECRET_URL = "wss://session.example/v1/realtime?token=secret-session-token"


def _allocate(response: httpx.Response) -> str:
    async def scenario() -> str:
        return await allocate_hosted_session(
            "hf_token", transport=httpx.MockTransport(lambda request: response)
        )

    return asyncio.run(scenario())


def test_a_granted_session_is_its_websocket_url() -> None:
    assert (
        _allocate(httpx.Response(200, json={"connect_url": SECRET_URL})) == SECRET_URL
    )


def test_a_refusal_says_its_status_and_code_never_the_body() -> None:
    with pytest.raises(AllocationError) as refused:
        _allocate(
            httpx.Response(403, json={"code": "forbidden", "connect_url": SECRET_URL})
        )
    assert str(refused.value) == "allocator answered HTTP 403 (forbidden)"
    with pytest.raises(AllocationError, match=r"HTTP 429 \(retry after 60 s\)"):
        _allocate(httpx.Response(429, headers={"Retry-After": "60"}))


# --- The server's own account of a turn -----------------------------------------------------------


def _done(record: dict[str, object] | str | None) -> dict[str, object]:
    if record is None:
        return {"id": "resp_1", "metadata": None}
    raw = record if isinstance(record, str) else json.dumps(record)
    return {"id": "resp_1", "metadata": {TURN_LATENCY_KEY: raw}}


# As the hosted server sent them on 16 December: a spoken reply, then a reply that is a tool call.
SPOKEN = {
    "e2e_s": 0.8967883619479835,
    "hold_s": 0.064469391,
    "llm_first_tts_s": 0.447178264,
    "llm_rounds": 1,
    "llm_s": 0.444990761927329,
    "smart_status": "complete",
    "source": "speech",
    "status": "completed",
    "stt_s": 0.11734113190323114,
    "tts_ttfa_s": 0.11697641492355615,
    "vad_decision_s": 0.096379394,
    "version": 2,
}
TOOL_CALL = {
    **SPOKEN,
    "e2e_s": None,
    "hold_s": 0.369713498,
    "llm_first_tts_s": None,
    "llm_s": 0.27563385607209057,
    "tts_ttfa_s": None,
}


def test_a_spoken_reply_gives_every_stage_in_order() -> None:
    stages = server_stages(_done(SPOKEN))
    assert stages is not None
    assert [(s.name, s.kind, s.lane, round(s.seconds, 2)) for s in stages] == [
        ("deciding you had finished", "wait", None, 0.10),
        ("confirming the end of your turn", "wait", None, 0.06),
        ("the server transcribing", "work", None, 0.12),
        ("the server's model", "work", "Agent", 0.45),
        ("the server's voice starting", "work", "Voice", 0.12),
    ]
    assert "first sentence" in stages[3].detail


def test_a_tool_call_has_no_voice_and_counts_the_whole_generation() -> None:
    stages = server_stages(_done(TOOL_CALL))
    assert stages is not None
    assert [s.name for s in stages] == [
        "deciding you had finished",
        "confirming the end of your turn",
        "the server transcribing",
        "the server's model",
    ]
    assert round(stages[3].seconds, 2) == 0.28
    assert "whole generation" in stages[3].detail


@pytest.mark.parametrize(
    "record",
    [
        None,  # another server: no metadata
        "not json",
        {**SPOKEN, "source": "client"},  # a reply nobody spoke for
        # A reply the client asked for itself: nothing about the hearing.
        {**SPOKEN, "vad_decision_s": None, "stt_s": None, "hold_s": None},
    ],
)
def test_nothing_about_the_hearing_is_no_account(record: Any) -> None:
    assert server_stages(_done(record)) is None
