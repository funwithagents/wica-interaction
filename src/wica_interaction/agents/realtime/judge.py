"""Deciding, beside the session, whether to stop talking (specs/realtime-agent.md, "Interrupting").

While a reply is being generated the session's own model cannot be asked anything. The judge is a
second, stateless model call the agent makes in that window: one request to any OpenAI-compatible
Chat Completions endpoint (the speech server's own model, through its proxy, or a router), with
its own small client: the package does not go through WICA's providers.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class InterruptQuestion:
    # What just happened, one rendered World event per line.
    events: list[str]
    # What the agent is saying: the reply generated so far.
    speech: str
    # The last thing the person said or typed, if anything.
    person_said: str | None = None


# Returns True when the agent should stop talking now.
InterruptJudge = Callable[[InterruptQuestion], Awaitable[bool]]

_SYSTEM = (
    "You watch over an agent that is in the middle of talking to a person. "
    "Something just happened around it. Decide whether it should stop talking "
    "right now because of it: for example when someone signals or asks it to stop, to be "
    "quiet or to wait, or when what happened makes going on rude or pointless. "
    "If it can simply finish what it is saying and react afterwards, it should "
    "continue. Answer with one word: STOP or CONTINUE."
)


def question_text(question: InterruptQuestion) -> str:
    """The question as the judge's model reads it."""
    parts = []
    if question.person_said:
        parts.append(f"The person last said: {question.person_said}")
    parts.append(f"The agent is saying: {question.speech or '(it has just started)'}")
    parts.append("What just happened:\n" + "\n".join(question.events))
    parts.append("STOP or CONTINUE?")
    return "\n\n".join(parts)


class ChatCompletionsJudge:
    """An ``InterruptJudge`` on an OpenAI-compatible Chat Completions endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str = "default",
        *,
        api_key: str | None = None,
        timeout_s: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_s,
            transport=transport,
        )
        self._model = model

    async def __call__(self, question: InterruptQuestion) -> bool:
        response = await self._client.post(
            "/chat/completions",
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": question_text(question)},
                ],
                "max_tokens": 8,
                "temperature": 0,
            },
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"] or ""
        # Anything but a clear STOP lets the agent go on.
        return answer.strip().upper().startswith("STOP")

    async def aclose(self) -> None:
        await self._client.aclose()
