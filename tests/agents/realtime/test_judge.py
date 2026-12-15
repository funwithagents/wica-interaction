"""The interrupt judge and its client (`judge.py`, specs/realtime-agent.md, "Interrupting")."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from wica_interaction.agents.realtime.judge import (
    ChatCompletionsJudge,
    InterruptQuestion,
)


def _judge(answer: str, requests: list[httpx.Request]) -> ChatCompletionsJudge:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    return ChatCompletionsJudge(
        "http://judge/v1",
        "small",
        api_key="sk-test",
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    ("answer", "stop"),
    [("STOP", True), (" stop.", True), ("CONTINUE", False), ("Hmm", False)],
)
def test_only_a_clear_stop_stops(answer: str, stop: bool) -> None:
    requests: list[httpx.Request] = []

    async def scenario() -> None:
        judge = _judge(answer, requests)
        question = InterruptQuestion(
            events=["Ada shows a stop sign."], speech="Once upon", person_said="Tell me"
        )
        assert await judge(question) is stop
        await judge.aclose()

    asyncio.run(scenario())
    (request,) = requests
    assert request.url == "http://judge/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-test"
    body = json.loads(request.content)
    assert body["model"] == "small"
    asked = body["messages"][1]["content"]
    assert (
        "Ada shows a stop sign." in asked
        and "Once upon" in asked
        and "Tell me" in asked
    )
