"""Deciding, beside the session, whether to stop talking (specs/realtime-agent.md, "Interrupting").

While a reply is being generated the session's own model cannot be asked anything. The judge is a
second, stateless model call the agent makes in that window, on any model WICA's providers build:
the speech server's own model through its proxy, a hosted one, or WICA's scripted fake.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage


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


class ModelJudge:
    """An ``InterruptJudge`` on a chat model, as WICA's ``build_chat_model`` makes one."""

    def __init__(self, model: BaseChatModel) -> None:
        self._model = model

    async def __call__(self, question: InterruptQuestion) -> bool:
        message = await self._model.ainvoke(
            [SystemMessage(_SYSTEM), HumanMessage(question_text(question))]
        )
        # Anything but a clear STOP lets the agent go on.
        return message.text.strip().upper().startswith("STOP")
