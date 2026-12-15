"""The realtime agent's settings (`config.py`, specs/realtime-agent.md, "The config")."""

from __future__ import annotations

from typing import Any

import pytest

from wica_interaction.agents.realtime.config import needs, parse_settings, stands_for
from wica_interaction.device import MicrophoneDevice, SpeakerDevice

LOCAL = {"server": {"url": "ws://127.0.0.1:8765/v1/realtime"}}


def test_defaults_are_voice_output_off_and_typed_text_as_the_persons_words() -> None:
    settings = parse_settings(LOCAL)
    assert not settings.voice_output and not settings.barge_in
    assert settings.person_entries == ("typed_input",)
    assert settings.interrupt_judge is None
    assert settings.coalescing_window_s == 0.2 and settings.session_timeout_s == 90.0


def test_the_judge_and_the_hosted_server_are_read() -> None:
    settings = parse_settings(
        {
            "server": {"hosted": "huggingface", "token_env": "HF_TOKEN"},
            "interrupt_judge": {"url": "http://127.0.0.1:8765/v1", "timeout_s": 5},
            "reaction_deadlines": {"hand_gesture_1": 3, "person_event": None},
        }
    )
    assert settings.server.hosted == "huggingface"
    assert settings.interrupt_judge is not None
    assert settings.interrupt_judge.model == "default"
    assert settings.interrupt_judge.timeout_s == 5.0
    assert settings.reaction_deadlines == {"hand_gesture_1": 3.0, "person_event": None}


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({}, "'server' is required"),
        ({"server": {}}, "exactly one of 'url'"),
        ({"server": {"url": "http://x"}}, "must be a websocket URL"),
        (
            {"server": {"hosted": "elsewhere", "token_env": "T"}},
            "'server.hosted' must be",
        ),
        ({"server": {"hosted": "huggingface"}}, "needs 'token_env'"),
        ({**LOCAL, "voice": "robot"}, "unknown key"),
        ({**LOCAL, "voice_output": "yes"}, "'voice_output' must be true or false"),
        (
            {**LOCAL, "interrupt_judge": {"model": "m"}},
            "'interrupt_judge.url' is required",
        ),
        ({**LOCAL, "person_entries": "typed_input"}, "'person_entries' must be a list"),
        ({**LOCAL, "reaction_deadlines": {"x": -1}}, "'reaction_deadlines.x'"),
    ],
)
def test_a_wrong_setting_is_refused_by_name(
    config: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        parse_settings(config)


@pytest.mark.parametrize("voice_output", [False, True])
def test_what_it_needs_and_does_the_job_of_follow_its_voice_output(
    voice_output: bool,
) -> None:
    settings = parse_settings({**LOCAL, "voice_output": voice_output})
    expected: dict[str, type] = {"microphone": MicrophoneDevice}
    if voice_output:
        expected["speaker"] = SpeakerDevice
    assert dict(needs(settings)) == expected
    assert stands_for(settings) == (
        ("hearing", "speech") if voice_output else ("hearing",)
    )
