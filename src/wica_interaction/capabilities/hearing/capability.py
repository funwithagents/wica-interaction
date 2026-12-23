"""The ``hearing`` capability: speech in (specs/asr-bridge.md, specs/session.md).

``HearingCapability`` builds the ASR engine over the source of a microphone device (through the
mic the person can mute) and the ``AsrBridge`` over the engine, and gives the agent
``speech_input``, the dictation Commands and the "Dictation" section of the persona. From a
config, its settings are asr-engine's ``engine`` block without ``audio_source``: which microphone
is read is the body's, so the recognizer is always handed the device's source.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar

from asr_engine.audio import DEFAULT_AUDIO_FORMAT
from asr_engine.config import ASREngineConfig, AudioSourceConfig
from asr_engine.engine import ASREngine
from wica import Content, TextPart

from wica_interaction.capabilities.hearing.asr_bridge import AsrBridge, DictatedPassage
from wica_interaction.capabilities.hearing.mic import MutableMic
from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)
from wica_interaction.device import Device, MicrophoneDevice
from wica_interaction.speech_input import (
    SPEECH_INPUT,
    SPEECH_INPUT_TTL,
    speech_input_label,
)

if TYPE_CHECKING:
    from wica_interaction.latency import LatencyCollector

DICTATION_SECTION = """## Dictation

Normally the person speaks in short conversational turns. If they want to dictate something longer — a message, a note, a paragraph — call `start_dictation`: their speech will then arrive as one longer passage instead of sentence by sentence. Its reply tells you what will end the passage — a pause, or a word they say — which is for you to know, not something to announce: just let them dictate. Dictation ends on its own after that one passage. Use it only when they clearly want to dictate; stay in normal conversation otherwise. If a dictated passage arrives empty (`""`), it ended with nothing in it — tell them briefly that nothing came through and offer to try again."""

# Builds the ASR engine over the mutable mic wrapping the body's mic (specs/asr-bridge.md, "Muting
# the microphone"). A seam so the lifecycle tests can hand in a fake *and* see which source it was
# given — the hand-off that decides whether the robot listens through its own echo-cancelled mic.
AsrEngineFactory = Callable[[ASREngineConfig, MutableMic], ASREngine]


def build_asr_engine(config: ASREngineConfig, mic: MutableMic) -> ASREngine:
    """The engine over *mic*, the mutable mic wrapping the microphone device's source."""
    return ASREngine(config, audio_source=mic)


def asr_config_for(config: ASREngineConfig) -> ASREngineConfig:
    """The engine config for a source handed to it (specs/asr-bridge.md, "The mic is the
    embodiment's"): the engine checks ``audio_source.type`` against how it is built, and a source
    handed over needs ``"custom"``. The recognizer never opens a microphone itself."""
    return replace(config, audio_source=AudioSourceConfig(type="custom"))


def _speech_input(value: Any, previous: Any) -> Content:
    """What was heard, as the prompt carries it.

    It says what was *heard*, not who said it: the mic cannot tell the person in front of the app
    from anyone else in the room. A ``DictatedPassage`` says the dictation is over and the passage
    whole, so the model reads it as the note it asked for, not one more sentence of it. An empty
    string — a final that closed on silence, delivered verbatim — is a real value, rendered as
    ``""``. ``None`` — nothing said yet, or the utterance expired — renders nothing, so the entry
    is omitted."""
    if value is None:
        return []
    if isinstance(value, DictatedPassage):
        return [
            TextPart(
                f'Dictation is over. You heard this complete dictated passage: "{value}"'
            )
        ]
    return [TextPart(f'You hear someone say: "{value}"')]


class _Hearing:
    """The producer: starts the bridge once the agent runs, and delivers each final it closes."""

    def __init__(self) -> None:
        self.bridge: AsrBridge | None = None
        self._deliver: Deliver | None = None

    def final(self, text: str) -> None:
        # Every closed segment, verbatim — an empty one included, so the agent can react to the
        # person saying nothing (specs/asr-bridge.md). Dropped before start and after stop.
        deliver = self._deliver
        if deliver is not None:
            deliver(SPEECH_INPUT, text)

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver
        assert self.bridge is not None
        await self.bridge.start()

    async def stop(self) -> None:
        self._deliver = None
        # Only a running bridge is stopped: this keeps teardown off the engine's behaviour on a
        # never-started engine.
        if self.bridge is not None and self.bridge.status()["running"]:
            await self.bridge.stop()


class HearingCapability(Capability):
    """Speech in, as a capability. The constructor builds it from code; a config definition of type
    ``hearing`` goes through ``parse`` and ``from_definition``, which end here.

    ``bridge`` is the ``AsrBridge`` (the partial text, the status, the stop-dictation button) and
    ``mic`` the mic the engine reads, the person's mute."""

    type_name = "hearing"
    loggers: ClassVar[Mapping[str, int]] = {
        "asr_engine": logging.INFO,
        # Every interim and final transcript is an INFO line there; the page shows them.
        "asr_engine.engine": logging.WARNING,
    }
    needs: ClassVar[Mapping[str, type[Device]]] = {"microphone": MicrophoneDevice}
    description = "Hear what people say, and take a longer dictated passage on request"

    def __init__(
        self,
        engine_config: ASREngineConfig,
        *,
        microphone: MicrophoneDevice,
        latency: LatencyCollector | None = None,
        engine_factory: AsrEngineFactory = build_asr_engine,
        name: str = "hearing",
    ) -> None:
        """The engine reads *microphone*'s source through the mutable mic the person can mute.
        *latency* receives the person's speech for the latency view. An engine that cannot be
        built (a key unset, a module's extra missing) raises.

        The source is asked for at the recognizer module's own format, which is known only once
        the engine exists: the engine is built over the mutable mic first, then the mic is given
        the source. A source that declares another format than the engine took (a microphone with
        a format of its own, a file) has the engine built again over it, so that it converts."""
        producer = _Hearing()
        config = asr_config_for(engine_config)
        wrapper = MutableMic()
        self._config = config
        self._engine_factory = engine_factory
        self.mic: MutableMic = wrapper
        self._microphone = microphone
        engine = self._take(microphone, engine_factory(config, wrapper))
        self.bridge = AsrBridge(
            engine,
            on_final_segment=producer.final,
            mic_error=lambda: self._microphone.error,
            # The engine keeps its trigger words private; `start_dictation`'s reply names them.
            trigger_words=engine_config.segmentation.trigger_words,
            # The person speaking, for the latency timeline's You row.
            on_speech=latency.speech if latency is not None else None,
        )
        producer.bridge = self.bridge
        super().__init__(
            name,
            entries=(
                InputEntry(
                    key=SPEECH_INPUT,
                    type=str,
                    serialize_fn=_speech_input,
                    triggers_llm_call=True,
                    ttl=SPEECH_INPUT_TTL,
                    display_fn=speech_input_label,
                ),
            ),
            commands=(self.bridge.start_dictation, self.bridge.stop_dictation),
            instructions=DICTATION_SECTION,
            producer=producer,
        )

    def _take(self, microphone: MicrophoneDevice, engine: Any) -> Any:
        """Give the mutable mic *microphone*'s source, asked at *engine*'s module format; returns
        the engine that reads it: *engine*, or one built again when the source declares another
        format than *engine* took, so that it converts."""
        wrapper = self.mic
        preferred = getattr(engine, "module_audio_format", None) or DEFAULT_AUDIO_FORMAT
        source = microphone.source(preferred)
        wrapper.wrap(source)
        took = getattr(engine, "audio_format", None)
        declared = getattr(source, "audio_format", None)
        if took is not None and declared is not None and declared != took:
            engine = self._engine_factory(self._config, wrapper)
            took = getattr(engine, "audio_format", took)
        if took is not None:
            wrapper.encoding = took.encoding
        return engine

    async def rebind(self, context: BuildContext) -> None:
        """Read the microphone of the body in *context*: its source behind the same mutable mic,
        the mute kept; the recognizer kept, unless the new source declares another format, when
        it is built again behind the same bridge and its dictation Commands
        (specs/embodiment-switch.md, "Rebinding a capability")."""
        microphone = context.device("microphone", MicrophoneDevice)
        engine = self._take(microphone, self.bridge.engine)
        self._microphone = microphone
        if engine is not self.bridge.engine:
            self.bridge.replace_engine(engine)

    def refuses_deactivation(self) -> str | None:
        """While a dictation runs: turning hearing off would lose the passage."""
        if self.bridge.status().get("dictating"):
            return "a dictation is in progress; stop it first"
        return None

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], context: ParseContext
    ) -> ASREngineConfig:
        if not isinstance(settings, Mapping):
            raise ValueError(  # noqa: TRY004 - one error type for a bad file
                f"config file {context.path!r}: 'hearing' must be an object (asr-engine's "
                "engine block)"
            )
        if "audio_source" in settings:
            raise ValueError(
                f"config file {context.path!r}: 'hearing' has no 'audio_source': the "
                f"microphone is the body's, set in the definition of {context.body.name!r}"
            )
        return ASREngineConfig.from_dict(dict(settings))

    @classmethod
    def from_definition(
        cls, name: str, settings: ASREngineConfig, context: BuildContext
    ) -> HearingCapability:
        """Over the body's microphone device. A raise costs ``hearing`` only."""
        return cls(
            settings,
            microphone=context.device("microphone", MicrophoneDevice),
            latency=context.latency,
            name=name,
        )
