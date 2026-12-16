"""What is Hugging Face's speech-to-speech server's own (specs/realtime-agent.md, "Servers").

Its hosted sessions are allocated before connecting, with a Hugging Face token; and it refuses a
reply request with codes the gate waits on or drops on. Believed to be that server's, not the
protocol's: kept here, so what is generic stays apart.
"""

from __future__ import annotations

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
