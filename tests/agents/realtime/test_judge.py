"""The interrupt judge (`judge.py`, specs/realtime-agent.md, "Interrupting"): a model WICA's
providers build, here WICA's scripted fake, asked one question and read for a clear STOP."""

from __future__ import annotations

import asyncio

import pytest
from wica.agent import build_chat_model
from wica.config import AgentConfig
from wica.fake_model import FakeChatModel

from wica_interaction.agents.realtime.judge import InterruptQuestion, ModelJudge


def _model(answer: str) -> FakeChatModel:
    model = build_chat_model(
        AgentConfig(
            provider="fake",
            model="judge",
            model_kwargs={"script": [{"text": answer}], "delay_s": 0},
        )
    )
    assert isinstance(model, FakeChatModel)
    return model


@pytest.mark.parametrize(
    ("answer", "stop"),
    [("STOP", True), (" stop.", True), ("CONTINUE", False), ("Hmm", False)],
)
def test_only_a_clear_stop_stops(answer: str, stop: bool) -> None:
    model = _model(answer)
    question = InterruptQuestion(
        events=["Ada shows a stop sign."], speech="Once upon", person_said="Tell me"
    )
    assert asyncio.run(ModelJudge(model)(question)) is stop
    ((system, asked),) = model.calls
    assert "STOP or CONTINUE" in system.text
    assert (
        "Ada shows a stop sign." in asked.text
        and "Once upon" in asked.text
        and "Tell me" in asked.text
    )
