"""The realtime agent's setup (specs/setup.md, "The app's types"): the ``realtime`` extra, and
each key variable its config names (``server.token_env``, ``interrupt_judge.api_key_env``),
required when named. Its probe says which server it would open a session on."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from wica_interaction.agents.realtime.config import (
    AUDIO_RATES,
    DEFAULT_AUDIO_RATE,
    DEFAULT_PERSON_ENTRIES,
    HOSTED,
    REPLY_MODES,
    parse_settings,
)
from wica_interaction.setup import (
    describe,
    env_item,
    extra_item,
    field,
    no_item,
    obj,
    parse_problems,
)

REALTIME_MODULES = ("websockets", "httpx")


def _block(config: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = config.get(key)
    return value if isinstance(value, Mapping) else {}


def config_schema() -> dict[str, Any]:
    secret_env = {"x-secret-env": True}
    return describe(
        "The realtime agent",
        {
            "type": "object",
            "properties": {
                "server": obj(
                    "The server the session is opened on: a URL, or a hosted one by name.",
                    {
                        "url": field("string", "The server's WebSocket URL."),
                        "hosted": field(
                            "string", "A hosted server, by name.", enum=list(HOSTED)
                        ),
                        "token_env": field(
                            "string",
                            "The variable holding the server's token.",
                            **secret_env,
                        ),
                    },
                ),
                "reply_mode": field(
                    "string",
                    "Audio replies the server speaks, text the body's voice says, or as the "
                    "activated voice decides.",
                    enum=list(REPLY_MODES),
                    default="auto",
                ),
                "barge_in": field(
                    "boolean",
                    "The person can talk over a reply and cut it.",
                    default=False,
                ),
                "mute_while_speaking": field(
                    "boolean",
                    "The microphone is muted while a reply plays.",
                    default=False,
                ),
                "interrupt_judge": {
                    "type": ["object", "null"],
                    "description": "A model that decides whether speech during a reply is "
                    "an interruption: a WICA agent block (provider, model, its key variable).",
                    "additionalProperties": True,
                    "x-advanced": True,
                },
                "person_entries": field(
                    "array",
                    "The World entries that are the person speaking, sent as their turns.",
                    items={"type": "string"},
                    default=list(DEFAULT_PERSON_ENTRIES),
                    **{"x-advanced": True},
                ),
                "coalescing_window_s": field(
                    "number",
                    "How long entries arriving together are gathered into one turn, in seconds.",
                    default=0.2,
                    minimum=0,
                    **{"x-advanced": True},
                ),
                "session_timeout_s": field(
                    "number",
                    "How long the session waits for the server, in seconds.",
                    default=90.0,
                    exclusiveMinimum=0,
                    **{"x-advanced": True},
                ),
                "audio_rate": field(
                    "integer",
                    "The session's audio rate, in hertz.",
                    enum=list(AUDIO_RATES),
                    default=DEFAULT_AUDIO_RATE,
                ),
                "extra_session": {
                    "type": "object",
                    "description": "Session settings passed to the server as they are.",
                    "additionalProperties": True,
                    "x-advanced": True,
                },
            },
        },
    )


def required_extras(config: dict[str, Any]) -> list[str]:
    return ["wica-interaction[realtime]"]


def check_setup(
    config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    items = [extra_item("realtime", REALTIME_MODULES)]
    token = _block(config, "server").get("token_env")
    if isinstance(token, str) and token:
        items.append(env_item(token, "the realtime server's token"))
    judge = _block(config, "interrupt_judge").get("api_key_env")
    if isinstance(judge, str) and judge and judge != token:
        items.append(env_item(judge, "the interrupt judge's key"))
    return items


def check_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """The agent's own parser on its block."""
    return parse_problems(lambda: parse_settings(config))


def prepare(
    config: dict[str, Any],
    item: str,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    base_dir: str | None = None,
) -> None:
    raise no_item(item)


def options(
    name: str, config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    return []


def probe(config: dict[str, Any], *, base_dir: str | None = None) -> dict[str, Any]:
    server = _block(config, "server")
    where = server.get("url") or server.get("hosted")
    if not where:
        return {
            "ok": False,
            "message": "No server: set 'server.url' or 'server.hosted'.",
            "duration_s": 0,
        }
    return {"ok": True, "message": f"A session would open on {where}.", "duration_s": 0}
