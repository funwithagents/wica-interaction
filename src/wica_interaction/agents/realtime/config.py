"""The realtime agent's settings: the ``config`` of the file's ``agent`` block
(specs/realtime-agent.md, "The config").

``parse`` checks them when the file loads; ``needs`` and ``stands_for`` read them, since what the
agent takes from the body depends on its reply mode.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from wica_interaction.device import Device, MicrophoneDevice, SpeakerDevice

_KEYS = frozenset(
    {
        "server",
        "reply_mode",
        "barge_in",
        "mute_while_speaking",
        "interrupt_judge",
        "person_entries",
        "reaction_deadlines",
        "coalescing_window_s",
        "session_timeout_s",
        "audio_rate",
        "extra_session",
    }
)
# The rates a session's PCM may have: the OpenAI Realtime protocol's, and Hugging Face's server's
# native one.
AUDIO_RATES = (24000, 16000)
DEFAULT_AUDIO_RATE = 24000

# What the agent writes in the session itself, and the setting that says it: an `extra_session`
# that set one would break the agent silently (specs/realtime-agent.md, "The config").
_OWNED: dict[tuple[str, ...], str] = {
    ("type",): "the agent's own",
    ("instructions",): "the persona and the capabilities' sections",
    ("tools",): "the session's Commands",
    ("tool_choice",): "the agent's own",
    ("output_modalities",): "'reply_mode'",
    ("audio", "input", "format"): "'audio_rate'",
    ("audio", "output", "format"): "'audio_rate'",
    ("audio", "input", "turn_detection", "create_response"): "'reply_mode'",
    ("audio", "input", "turn_detection", "interrupt_response"): "'barge_in'",
}
_SERVER_KEYS = frozenset({"url", "token_env", "hosted"})
_JUDGE_KEYS = frozenset({"url", "model", "api_key_env", "timeout_s"})
HOSTED = ("huggingface",)
ReplyMode = Literal["audio", "text", "auto"]
REPLY_MODES: tuple[ReplyMode, ...] = ("audio", "text", "auto")
DEFAULT_PERSON_ENTRIES = ("typed_input",)


@dataclass(frozen=True)
class ServerSettings:
    """Where the session is held: a websocket URL (with a token sent as a bearer token, named by
    its variable), or a session allocated on a hosted server."""

    url: str | None = None
    token_env: str | None = None
    hosted: str | None = None


@dataclass(frozen=True)
class JudgeSettings:
    url: str
    model: str = "default"
    api_key_env: str | None = None
    timeout_s: float = 10.0


@dataclass(frozen=True)
class RealtimeSettings:
    server: ServerSettings
    # How replies come: "audio" (the server's, played on the speaker), "text" (handed to the
    # output Command), or "auto" (text when an output Command is set, else audio when the body
    # has a speaker, else text).
    reply_mode: ReplyMode = "auto"
    barge_in: bool = False
    mute_while_speaking: bool = False
    interrupt_judge: JudgeSettings | None = None
    person_entries: tuple[str, ...] = DEFAULT_PERSON_ENTRIES
    reaction_deadlines: Mapping[str, float | None] = field(default_factory=dict)
    coalescing_window_s: float = 0.2
    session_timeout_s: float = 90.0
    # The session's PCM rate, both ways.
    audio_rate: int = DEFAULT_AUDIO_RATE
    # Fields of the protocol's `session` object the agent does not own, merged into its set-up:
    # what one server needs and another does not (a transcription model, a voice).
    extra_session: Mapping[str, Any] = field(default_factory=dict)


def parse_settings(config: Mapping[str, Any]) -> RealtimeSettings:
    """The settings of *config*, every field checked; ``ValueError`` naming what is wrong."""
    _known(config, _KEYS, "")
    server = config.get("server")
    if not isinstance(server, Mapping):
        raise ValueError("'server' is required: an object with a 'url', or 'hosted'")  # noqa: TRY004 - one error type for a bad file
    _known(server, _SERVER_KEYS, "server.")
    url = _optional_str(server, "url", "server.")
    hosted = _optional_str(server, "hosted", "server.")
    token_env = _optional_str(server, "token_env", "server.")
    if (url is None) == (hosted is None):
        raise ValueError(
            "'server' needs exactly one of 'url' (a websocket URL) and 'hosted'"
        )
    if url is not None and not url.startswith(("ws://", "wss://")):
        raise ValueError(
            f"'server.url' must be a websocket URL (ws:// or wss://), not {url!r}"
        )
    if hosted is not None and hosted not in HOSTED:
        raise ValueError(
            f"'server.hosted' must be one of {', '.join(repr(h) for h in HOSTED)}, "
            f"not {hosted!r}"
        )
    if hosted is not None and token_env is None:
        raise ValueError(
            "'server.hosted' needs 'token_env': the variable holding its token"
        )

    judge = config.get("interrupt_judge")
    judge_settings: JudgeSettings | None = None
    if judge is not None:
        if not isinstance(judge, Mapping):
            raise ValueError("'interrupt_judge' must be an object")
        _known(judge, _JUDGE_KEYS, "interrupt_judge.")
        judge_url = _optional_str(judge, "url", "interrupt_judge.")
        if judge_url is None or not judge_url.startswith(("http://", "https://")):
            raise ValueError(
                "'interrupt_judge.url' is required: an OpenAI-compatible Chat Completions "
                "base URL (http:// or https://)"
            )
        judge_settings = JudgeSettings(
            url=judge_url,
            model=_optional_str(judge, "model", "interrupt_judge.") or "default",
            api_key_env=_optional_str(judge, "api_key_env", "interrupt_judge."),
            timeout_s=_positive(judge, "timeout_s", 10.0, "interrupt_judge."),
        )

    entries = config.get("person_entries", list(DEFAULT_PERSON_ENTRIES))
    if not isinstance(entries, list) or not all(
        isinstance(e, str) and e for e in entries
    ):
        raise ValueError("'person_entries' must be a list of World keys")

    deadlines = config.get("reaction_deadlines", {})
    if not isinstance(deadlines, Mapping):
        raise ValueError("'reaction_deadlines' must be an object: seconds by World key")  # noqa: TRY004 - one error type for a bad file
    for key, value in deadlines.items():
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int | float) or value < 0
        ):
            raise ValueError(
                f"'reaction_deadlines.{key}' must be a number of seconds, or null"
            )

    mode = config.get("reply_mode", "auto")
    if mode not in REPLY_MODES:
        raise ValueError(
            f"'reply_mode' must be one of {', '.join(repr(m) for m in REPLY_MODES)}, "
            f"not {mode!r}"
        )
    rate = config.get("audio_rate", DEFAULT_AUDIO_RATE)
    if isinstance(rate, bool) or rate not in AUDIO_RATES:
        raise ValueError(
            f"'audio_rate' must be one of {', '.join(map(str, AUDIO_RATES))} (Hz), not {rate!r}"
        )
    extra = config.get("extra_session", {})
    if not isinstance(extra, Mapping):
        raise ValueError(  # noqa: TRY004 - one error type for a bad file
            "'extra_session' must be an object: fields of the protocol's session object"
        )
    _check_extra(extra)

    return RealtimeSettings(
        server=ServerSettings(url=url, token_env=token_env, hosted=hosted),
        reply_mode=mode,
        barge_in=_bool(config, "barge_in", False),
        mute_while_speaking=_bool(config, "mute_while_speaking", False),
        interrupt_judge=judge_settings,
        person_entries=tuple(entries),
        reaction_deadlines={
            k: (None if v is None else float(v)) for k, v in deadlines.items()
        },
        coalescing_window_s=_non_negative(config, "coalescing_window_s", 0.2),
        session_timeout_s=_positive(config, "session_timeout_s", 90.0, ""),
        audio_rate=int(rate),
        extra_session=dict(extra),
    )


def _check_extra(extra: Mapping[str, Any], path: tuple[str, ...] = ()) -> None:
    """Refuse a field the agent writes itself, naming the setting that says it; and a turn
    detection turned off, since the agent waits on the server's turns."""
    for key, value in extra.items():
        here = (*path, str(key))
        owner = _OWNED.get(here)
        if owner is not None:
            raise ValueError(
                f"'extra_session.{'.'.join(here)}' is the agent's: it follows {owner}"
            )
        if here == ("audio", "input", "turn_detection") and value is None:
            raise ValueError(
                "'extra_session.audio.input.turn_detection' cannot be null: the agent waits "
                "on the server's turns"
            )
        if isinstance(value, Mapping):
            _check_extra(value, here)


def merged(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    """*base* with *extra* merged in, objects merged key by key, anything else replaced."""
    out = dict(base)
    for key, value in extra.items():
        current = out.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            out[key] = merged(current, value)
        else:
            out[key] = value
    return out


def needs(settings: RealtimeSettings) -> Mapping[str, type[Device]]:
    """The microphone always; the speaker when replies are forced to audio. In ``"auto"`` the
    speaker is used when it is there, not needed."""
    slots: dict[str, type[Device]] = {"microphone": MicrophoneDevice}
    if settings.reply_mode == "audio":
        slots["speaker"] = SpeakerDevice
    return slots


def stands_for(settings: RealtimeSettings) -> tuple[str, ...]:
    """``hearing`` always; ``speech`` when replies are forced to audio: a ``speech`` beside it
    would be a second thing speaking. In ``"auto"`` an activated ``speech`` is what speaks."""
    return ("hearing", "speech") if settings.reply_mode == "audio" else ("hearing",)


def _known(config: Mapping[str, Any], keys: frozenset[str], prefix: str) -> None:
    unknown = sorted(set(config) - keys)
    if unknown:
        raise ValueError(
            "unknown key(s): " + ", ".join(repr(prefix + k) for k in unknown)
        )


def _optional_str(config: Mapping[str, Any], key: str, prefix: str) -> str | None:
    value = config.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{prefix}{key}' must be a non-empty string")
    return value


def _bool(config: Mapping[str, Any], key: str, default: bool) -> bool:
    value = config.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be true or false")  # noqa: TRY004 - one error type for a bad file
    return value


def _positive(
    config: Mapping[str, Any], key: str, default: float, prefix: str
) -> float:
    value = config.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"'{prefix}{key}' must be a positive number of seconds")
    return float(value)


def _non_negative(config: Mapping[str, Any], key: str, default: float) -> float:
    value = config.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"'{key}' must be a number of seconds, 0 or more")
    return float(value)
