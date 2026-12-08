"""The NAOqi embodiment's config: the shared sections plus ``naoqi``.

``load_config`` reads the file once, validates the shared part through
``wica_interaction.config.load_app_config`` (which also rejects any section outside this
embodiment's set), and parses the one section of its own. ``naoqi`` wraps the bridge's config the
way the bridge's own servers do — ``{"bridge": …, "voice": …, "hearing": …}``: ``bridge`` is handed
whole to ``NaoqiBridgeConfig.from_dict``, so every field, default and validation rule is the
bridge's own, and the two small blocks next to it are this app's. The streams this body cannot run
without are switched on whatever the file says (``with_required_streams``). See
specs/naoqi-embodiment.md, "Configuration".
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field, replace
from typing import Any

from naoqi_bridge import NaoqiBridgeConfig

from wica_interaction.config import (
    SHARED_SECTIONS,
    AppConfig,
    load_app_config,
    read_config_file,
)

logger = logging.getLogger(__name__)

# Every top-level key a naoqi config file may carry.
SECTIONS = SHARED_SECTIONS | {"naoqi"}

_NAOQI_KEYS = frozenset({"bridge", "voice", "hearing"})
_VOICE_KEYS = frozenset({"language"})
_HEARING_KEYS = frozenset({"while_speaking", "resume_after_s"})


@dataclass(frozen=True)
class VoiceConfig:
    """The `naoqi.voice` block: the robot's own text-to-speech. ``language`` is one the robot has
    installed (``"English"``, ``"French"``); ``None`` keeps the one it is set to."""

    language: str | None = None


@dataclass(frozen=True)
class HearingConfig:
    """The `naoqi.hearing` block: what the recognizer is fed while the robot speaks. A Nao's
    microphones hear its own loudspeakers and nothing cancels that echo, so by default the
    recognizer is fed silence from the first word of a reply until ``resume_after_s`` after its
    last. ``while_speaking`` keeps the microphone open instead: for a robot whose voice is muted or
    played elsewhere."""

    while_speaking: bool = False
    resume_after_s: float = 0.5


@dataclass
class NaoqiConfig:
    """This embodiment's whole config: the shared sections plus the robot's."""

    app: AppConfig
    bridge: NaoqiBridgeConfig
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    hearing: HearingConfig = field(default_factory=HearingConfig)


def load_config(path: str) -> NaoqiConfig:
    """Load the composed config at *path* for the NAOqi embodiment.

    Raises ``ValueError`` if the file is missing, is not a JSON object, lacks a required section, or
    carries a section this embodiment does not know. Field-level errors propagate from the owners'
    loaders unchanged (the bridge's ``ConfigError`` is a ``ValueError`` subclass, so the one error
    type holds for ``naoqi.bridge`` too).
    """
    data = read_config_file(path)
    app = load_app_config(data, path=path, sections=SECTIONS)
    section = _object(data.get("naoqi", {}), "naoqi", _NAOQI_KEYS, path=path)
    bridge = (
        NaoqiBridgeConfig.from_dict(section["bridge"])
        if "bridge" in section
        else NaoqiBridgeConfig()
    )
    vision = app.vision is not None and app.vision.enabled
    return NaoqiConfig(
        app=app,
        bridge=with_required_streams(bridge, camera=vision),
        voice=_voice(section.get("voice", {}), path=path),
        hearing=_hearing(section.get("hearing", {}), path=path),
    )


def with_required_streams(
    bridge: NaoqiBridgeConfig, *, camera: bool
) -> NaoqiBridgeConfig:
    """*bridge* with the streams this body cannot run without: the microphone always (it is the
    app's only ear), the top camera when *camera* (the hand signs read it). A stream the file left
    off is switched on and logged, since that overrides the file; its other fields are kept."""
    streams = bridge.streams
    if not streams.audio.enabled:
        logger.info(
            "naoqi.bridge.streams.audio switched on: it is the app's microphone"
        )
        streams = replace(streams, audio=replace(streams.audio, enabled=True))
    if camera and not streams.cameras.top.enabled:
        logger.info("naoqi.bridge.streams.cameras.top switched on: vision reads it")
        top = replace(streams.cameras.top, enabled=True)
        streams = replace(streams, cameras=replace(streams.cameras, top=top))
    return replace(bridge, streams=streams)


def _object(value: Any, name: str, keys: frozenset[str], *, path: str) -> dict:
    """*value* as the object the block *name* must be, holding only *keys*."""
    if not isinstance(value, dict):
        raise ValueError(f"config file {path!r}: section {name!r} must be an object")  # noqa: TRY004
    unknown = sorted(set(value) - keys)
    if unknown:
        raise ValueError(
            f"config file {path!r}: section {name!r} has unknown key(s): "
            f"{', '.join(repr(k) for k in unknown)}"
        )
    return value


def _voice(value: Any, *, path: str) -> VoiceConfig:
    block = _object(value, "naoqi.voice", _VOICE_KEYS, path=path)
    language = block.get("language")
    if language is not None and (not isinstance(language, str) or not language):
        raise ValueError(
            f"config file {path!r}: naoqi.voice.language must be a language name or null"
        )
    return VoiceConfig(language=language)


def _hearing(value: Any, *, path: str) -> HearingConfig:
    block = _object(value, "naoqi.hearing", _HEARING_KEYS, path=path)
    while_speaking = block.get("while_speaking", HearingConfig.while_speaking)
    resume_after_s = block.get("resume_after_s", HearingConfig.resume_after_s)
    if not isinstance(while_speaking, bool):
        message = (
            f"config file {path!r}: naoqi.hearing.while_speaking must be a boolean"
        )
        raise ValueError(message)  # noqa: TRY004
    if (
        isinstance(resume_after_s, bool)
        or not isinstance(resume_after_s, int | float)
        or not math.isfinite(resume_after_s)
        or resume_after_s < 0
    ):
        raise ValueError(
            f"config file {path!r}: naoqi.hearing.resume_after_s must be a number >= 0"
        )
    return HearingConfig(
        while_speaking=while_speaking, resume_after_s=float(resume_after_s)
    )
