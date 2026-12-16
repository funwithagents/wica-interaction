"""What is Hugging Face's speech-to-speech server's own (specs/realtime-agent.md, "Servers").

Its hosted sessions are allocated before connecting, with a Hugging Face token; and it refuses a
reply request with codes the gate waits on or drops on. Believed to be that server's, not the
protocol's: kept here, so what is generic stays apart.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

import httpx

HOSTED_ALLOCATOR_URL = (
    "https://pollen-robotics-reachy-mini-realtime-url.hf.space/session"
)

# A refused `response.create` worth asking again once the session has moved on. The first is the
# protocol's own; the two others were met on that server only.
RETRY_LATER = frozenset(
    {
        "conversation_already_has_active_response",
        "function_call_output_pending",
        "tool_followup_user_turn_open",
    }
)
# Refused because the server already answered: nothing left to ask for.
ALREADY_ANSWERED = "tool_followup_already_answered"


class AllocationError(Exception):
    """The hosted server's allocator did not grant a session."""


async def allocate_hosted_session(
    token: str,
    *,
    allocator_url: str = HOSTED_ALLOCATOR_URL,
    timeout_s: float = 30.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Ask the hosted server for a session and return the websocket URL to connect to.

    The URL carries a short-lived session token: it is a secret, good for one connection made
    within about a minute, and never logged. A refusal says its status and the allocator's short
    code, never the response body, which may hold a token."""
    async with httpx.AsyncClient(timeout=timeout_s, transport=transport) as http:
        try:
            response = await http.post(
                allocator_url,
                headers={"X-Reachy-Mini-Authorization": f"Bearer {token}"},
                json={},
            )
        except httpx.HTTPError as exc:
            raise AllocationError(
                f"allocator unreachable: {type(exc).__name__}"
            ) from exc
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if response.status_code == 429:
        wait = response.headers.get("Retry-After", "")
        raise AllocationError(
            "allocator answered HTTP 429"
            + (f" (retry after {wait} s)" if wait.isdigit() else "")
        )
    if not isinstance(payload, dict):
        raise AllocationError(f"allocator answered HTTP {response.status_code}")
    url = payload.get("connect_url")
    if response.status_code >= 400 or not isinstance(url, str) or not url:
        detail = payload.get("code") or payload.get("reason") or payload.get("state")
        raise AllocationError(
            f"allocator answered HTTP {response.status_code}"
            + (f" ({detail})" if isinstance(detail, str) else "")
        )
    return url


# --- The server's own account of a turn -----------------------------------------------------------

# Where a terminal response carries it, as compact JSON (that server's docs/response-latency.md).
TURN_LATENCY_KEY = "speech_to_speech.turn_latency"


@dataclass(frozen=True)
class ServerStage:
    """One stage of a spoken turn as the server measured it: a duration, not a moment."""

    name: str
    seconds: float
    kind: Literal["work", "wait"]
    # The latency view's lane, None for the hearing's own.
    lane: Literal["Agent", "Voice"] | None = None
    detail: str = ""


def server_stages(response: dict[str, Any]) -> list[ServerStage] | None:
    """What the server did between the end of the person's speech and its answer, read from a
    finished response's metadata; ``None`` when it says nothing of the hearing (another server, a
    reply the client asked for, an older record).

    That server holds the end of a turn until it is sure the person has finished, and transcribes,
    thinks and starts speaking meanwhile: its events then arrive together, and only this record
    says where the time went. In the order they are laid out: the voice detector's decision, the
    hold on the end of the turn, the final transcription, the model up to its first sentence (or
    its whole generation, for a reply with no speech), the voice's first audio."""
    metadata = response.get("metadata")
    raw = metadata.get(TURN_LATENCY_KEY) if isinstance(metadata, dict) else None
    try:
        record = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        record = None
    if not isinstance(record, dict) or record.get("source") != "speech":
        return None

    def seconds(key: str) -> float | None:
        value = record.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
            return None
        return float(value)

    decision, transcription = seconds("vad_decision_s"), seconds("stt_s")
    if decision is None and transcription is None:
        return None  # nothing about the hearing: the client asked for this reply itself
    measured = "as the server measured it"
    model = seconds("llm_first_tts_s")
    model_detail = f"up to its first sentence, {measured}"
    if model is None:
        model, model_detail = seconds("llm_s"), f"its whole generation, {measured}"
    candidates = [
        ServerStage(
            "deciding you had finished",
            decision or 0.0,
            "wait",
            detail=f"the server's voice detector, {measured}",
        ),
        ServerStage(
            "confirming the end of your turn",
            seconds("hold_s") or 0.0,
            "wait",
            detail=f"the server held its answer in case you went on, {measured}",
        ),
        ServerStage(
            "the server transcribing", transcription or 0.0, "work", detail=measured
        ),
        ServerStage("the server's model", model or 0.0, "work", "Agent", model_detail),
        ServerStage(
            "the server's voice starting",
            seconds("tts_ttfa_s") or 0.0,
            "work",
            "Voice",
            f"its first audio, {measured}",
        ),
    ]
    return [stage for stage in candidates if stage.seconds > 0]
