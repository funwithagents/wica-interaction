"""What is Hugging Face's server's own (`huggingface.py`): the hosted allocation."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from wica_interaction.agents.realtime.huggingface import (
    AllocationError,
    allocate_hosted_session,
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
