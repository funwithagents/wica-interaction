"""The realtime agent's settings (`config.py`, specs/realtime-agent.md, "The config")."""

from __future__ import annotations

from typing import Any

import pytest

from wica_interaction.agents.realtime.config import needs, parse_settings, stands_for
from wica_interaction.device import MicrophoneDevice, SpeakerDevice

LOCAL = {"server": {"url": "ws://127.0.0.1:8765/v1/realtime"}}


def test_defaults_are_the_auto_reply_mode_and_typed_text_as_the_persons_words() -> None:
    settings = parse_settings(LOCAL)
    assert settings.reply_mode == "auto" and not settings.barge_in
    assert settings.person_entries == ("typed_input",)
    assert settings.interrupt_judge is None
    assert settings.coalescing_window_s == 0.2 and settings.session_timeout_s == 90.0


def test_the_judge_and_the_hosted_server_are_read() -> None:
    settings = parse_settings(
        {
            "server": {"hosted": "huggingface", "token_env": "HF_TOKEN"},
            "interrupt_judge": {
                "provider": "openai-chat-completions-compatible",
                "model": "default",
                "base_url": "http://127.0.0.1:8765/v1",
                "model_timeout": 5,
            },
            "reaction_deadlines": {"hand_gesture_1": 3, "person_event": None},
        }
    )
    assert settings.server.hosted == "huggingface"
    assert settings.interrupt_judge is not None
    # A WICA model definition, read by WICA: the provider's own fields, its deadline.
    assert settings.interrupt_judge.provider == "openai-chat-completions-compatible"
    assert settings.interrupt_judge.base_url == "http://127.0.0.1:8765/v1"
    assert settings.interrupt_judge.model_timeout == 5.0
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
        (
            {**LOCAL, "reply_mode": "voice"},
            "'reply_mode' must be one of 'audio', 'text', 'auto'",
        ),
        ({**LOCAL, "voice_output": True}, "unknown key"),
        (
            {**LOCAL, "interrupt_judge": {"model": "m"}},
            "'interrupt_judge': .*missing required key 'provider'",
        ),
        (
            # WICA's rule across fields: an address is for the compatible server only.
            {
                **LOCAL,
                "interrupt_judge": {
                    "provider": "openai",
                    "model": "gpt-4.1-mini",
                    "base_url": "http://x/v1",
                },
            },
            "'interrupt_judge': .*'base_url' is only for provider",
        ),
        (
            # What only a conversation needs is not a judge's.
            {
                **LOCAL,
                "interrupt_judge": {
                    "provider": "openai",
                    "model": "gpt-4.1-mini",
                    "history_budget": 0.5,
                },
            },
            "unknown key",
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


@pytest.mark.parametrize("mode", ["audio", "text", "auto"])
def test_what_it_needs_and_does_the_job_of_follow_its_reply_mode(mode: str) -> None:
    """Forced to audio it needs the speaker and is the only thing that speaks; in "text" and in
    "auto" a `speech` may be activated beside it, and the speaker is not needed."""
    settings = parse_settings({**LOCAL, "reply_mode": mode})
    expected: dict[str, type] = {"microphone": MicrophoneDevice}
    if mode == "audio":
        expected["speaker"] = SpeakerDevice
    assert dict(needs(settings)) == expected
    assert stands_for(settings) == (
        ("hearing", "speech") if mode == "audio" else ("hearing",)
    )


def test_the_audio_rate_is_the_protocols_by_default_and_hugging_faces_on_request() -> (
    None
):
    assert parse_settings(LOCAL).audio_rate == 24000
    assert parse_settings({**LOCAL, "audio_rate": 16000}).audio_rate == 16000
    with pytest.raises(ValueError, match="'audio_rate' must be one of 24000, 16000"):
        parse_settings({**LOCAL, "audio_rate": 44100})


def test_extra_session_fields_are_kept_for_the_server() -> None:
    extra = {
        "audio": {
            "input": {
                "transcription": {"model": "gpt-4o-mini-transcribe"},
                "turn_detection": {"type": "semantic_vad", "eagerness": "low"},
            },
            "output": {"voice": "marin"},
        }
    }
    assert parse_settings({**LOCAL, "extra_session": extra}).extra_session == extra


@pytest.mark.parametrize(
    ("extra", "owner"),
    [
        ({"instructions": "x"}, "the persona"),
        ({"tools": []}, "the session's Commands"),
        ({"output_modalities": ["text"]}, "'reply_mode'"),
        ({"audio": {"input": {"format": {"type": "audio/pcm"}}}}, "'audio_rate'"),
        ({"audio": {"output": {"format": {"rate": 16000}}}}, "'audio_rate'"),
        (
            {"audio": {"input": {"turn_detection": {"create_response": True}}}},
            "'reply_mode'",
        ),
        (
            {"audio": {"input": {"turn_detection": {"interrupt_response": True}}}},
            "'barge_in'",
        ),
    ],
)
def test_a_field_the_agent_writes_itself_is_refused_naming_its_setting(
    extra: dict[str, Any], owner: str
) -> None:
    with pytest.raises(ValueError, match=f"is the agent's: it follows {owner}"):
        parse_settings({**LOCAL, "extra_session": extra})


def test_turn_detection_cannot_be_turned_off() -> None:
    extra = {"audio": {"input": {"turn_detection": None}}}
    with pytest.raises(ValueError, match="cannot be null"):
        parse_settings({**LOCAL, "extra_session": extra})
