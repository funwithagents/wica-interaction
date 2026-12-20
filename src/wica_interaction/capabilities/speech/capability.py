"""The ``speech`` capability: a voice, as the output Command (specs/device.md, "``speech``").

A TTS engine playing through the body's speaker device: the capability a config defines with
type ``speech``, like ``hearing`` over the microphone. The speaker is the body's, so the voice's
settings are tts-engine's ``engine`` block without ``player``. A body whose bridge speaks through
its own synthesizer keeps a voice of its own (the robot's); both share "How you speak" and the
cleaning of what the model wrote (``wica_interaction.voice``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar

from tts_engine.config import TTSEngineConfig
from tts_engine.engine import TTSEngine
from tts_engine.modules.base import TTSError
from tts_engine.utterance import (
    ATTR_OUTPUT_LATENCY_SECONDS,
    EVENT_FIRST_AUDIO,
    EVENT_PLAYBACK_STARTED,
)
from tts_engine.utterance import SPAN_NAME as UTTERANCE_SPAN
from wica import OutputStream

from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.device import Device, SpeakerDevice
from wica_interaction.latency import EffectStart
from wica_interaction.voice import EMPTY_UTTERANCE, speakable, speaking_prompt_section

if TYPE_CHECKING:
    from tts_engine.audio import AudioSink

# Builds the TTS engine, over the speaker's sink when it has one. A seam so a test hands in a
# fake and sees what it was built with.
TtsEngineFactory = Callable[[TTSEngineConfig, "AudioSink | None"], TTSEngine]


def build_tts_engine(config: TTSEngineConfig, sink: AudioSink | None) -> TTSEngine:
    """The engine playing through *sink*, or through its own player without one."""
    return TTSEngine(config, sink=sink)


_logger = logging.getLogger(__name__)


class SpeechCapability(Capability):
    """Speech out, as a capability. The constructor builds it from code; a config definition of
    type ``speech`` goes through ``parse`` and ``from_definition``, which end here.

    ``engine`` is the ``TTSEngine`` and ``voice`` its ``say``, the output Command."""

    type_name = "speech"
    loggers = (
        "wica_interaction.capabilities.speech",
        "tts_engine",
    )
    description = "Speak aloud"
    needs: ClassVar[Mapping[str, type[Device]]] = {"speaker": SpeakerDevice}

    def __init__(
        self,
        engine_config: TTSEngineConfig,
        *,
        speaker: SpeakerDevice,
        engine_factory: TtsEngineFactory = build_tts_engine,
        name: str = "speech",
    ) -> None:
        """The engine plays through *speaker*: through its sink when it has one (a body's echo
        canceller takes its reference there), whose rate is bound once the engine is built; else
        through the engine's own player on the speaker's output device. An engine that cannot be
        built (a key unset, a provider's extra missing) raises."""
        self._engine_config = engine_config
        self._engine_factory = engine_factory
        self.engine = self._engine_over(speaker)

        async def say(text: OutputStream) -> str:
            words = await speakable(text)
            if words is None:
                return EMPTY_UTTERANCE
            try:
                # Synthesis starts on the first words and plays as the model writes the rest;
                # returns once the whole utterance has been played (the engine drains its sink).
                # The engine is read here: a switch of body gives the voice another one.
                await self.engine.say_stream(words)
            except TTSError as exc:
                return f"TTS error: {exc}"
            return "OK"

        self.voice = say
        super().__init__(name, output=say)
        self._speak_from(speaker)

    def _engine_over(self, speaker: SpeakerDevice) -> TTSEngine:
        sink = speaker.sink
        engine_config = self._engine_config
        if sink is None:
            engine_config = replace(
                engine_config,
                player=replace(engine_config.player, device=speaker.output_device),
            )
        engine = self._engine_factory(engine_config, sink)
        if sink is not None:
            # Two-step: the sink's player and resampler need the voice's rate, known only now.
            speaker.bind_rate(engine.sample_rate)
        return engine

    def _speak_from(self, speaker: SpeakerDevice) -> None:
        """What the agent reads of where the voice comes out, and its first sound."""
        # The docstring is what the model reads as the voice's description.
        self.voice.__doc__ = (
            f"Your voice: spoken aloud to the person, {speaker.played}."
        )
        self.description = f"Speak aloud {speaker.played}"
        self.instructions = speaking_prompt_section(speaker.played)
        self.effects = {
            "say": _first_sound(speaker, through_sink=speaker.sink is not None)
        }

    async def rebind(self, context: BuildContext) -> None:
        """Play through the speaker of the body in *context*: the engine, which cannot change where
        it plays, built again over it behind the same ``say``, the old one closed; the section and
        the voice's description say the new place (specs/embodiment-switch.md, "Rebinding a
        capability")."""
        speaker = context.device("speaker", SpeakerDevice)
        old = self.engine
        self.engine = self._engine_over(speaker)
        self._speak_from(speaker)
        close = getattr(old, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:
                _logger.exception("closing the old voice failed")

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], context: ParseContext
    ) -> TTSEngineConfig:
        """tts-engine's ``engine`` block, without ``player``: the speaker is the body's."""
        if not isinstance(settings, Mapping):
            # ValueError (not TypeError) keeps one uniform error surface for a malformed file.
            message = (
                f"config file {context.path!r}: the config of a 'speech' capability must be an "
                "object (tts-engine's engine block)"
            )
            raise ValueError(message)  # noqa: TRY004
        if "player" in settings:
            raise ValueError(
                f"config file {context.path!r}: 'player' is not a setting of 'speech': the "
                f"speaker is the body's, set in the definition of {context.body.name!r}"
            )
        return TTSEngineConfig.from_dict(dict(settings))

    @classmethod
    def from_definition(
        cls, name: str, settings: TTSEngineConfig, context: BuildContext
    ) -> SpeechCapability:
        """Over the body's speaker. A raise costs ``speech`` only: the page then provides its
        text-only ``say``."""
        return cls(
            settings, speaker=context.device("speaker", SpeakerDevice), name=name
        )


def _first_sound(speaker: SpeakerDevice, *, through_sink: bool) -> EffectStart:
    """The voice's first sound (specs/latency-view.md, "`EffectStart`"). Through the engine's own
    player, the moment it started the device plus the latency the device reports. Through a body's
    sink, which the engine does not stamp: the first audio queued there, plus the latency the
    speaker reports for it."""
    if through_sink:
        return EffectStart(
            UTTERANCE_SPAN,
            EVENT_FIRST_AUDIO,
            latency_s=speaker.output_latency,
            label="the first sound",
            note="the first audio queued on the body's open stream, plus its reported latency",
        )
    return EffectStart(
        UTTERANCE_SPAN,
        EVENT_PLAYBACK_STARTED,
        latency_attribute=ATTR_OUTPUT_LATENCY_SECONDS,
        label="the first sound",
        note="the audio device started, plus the latency it reports",
    )
