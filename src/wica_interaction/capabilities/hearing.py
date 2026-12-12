"""The ``hearing`` capability: speech in (specs/asr-bridge.md, specs/session.md).

``HearingCapability`` builds the ASR engine over a microphone (through the mic the person can
mute) and the ``AsrBridge`` over the engine, and gives the agent ``speech_input``, the dictation
Commands and the "Dictation" section of the persona. From a config, its settings are asr-engine's
``engine`` block without ``audio_source``: which microphone is read is the body's, so ``parse``
takes it from the body.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from asr_engine.audio import AudioCapture, AudioFormat, AudioSource
from asr_engine.config import ASREngineConfig, AudioSourceConfig
from asr_engine.engine import ASREngine
from wica import Content, TextPart

from wica_interaction.asr_bridge import AsrBridge, DictatedPassage
from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)
from wica_interaction.mic import MutableMic

if TYPE_CHECKING:
    from wica_interaction.latency import LatencyCollector

SPEECH_INPUT = "speech_input"

# One-shot (specs/app.md, "Inputs are transient"): the step an utterance triggers observes it
# (the coalescing window is ~200 ms), then the World clears it, so a step woken by something else
# never re-reads it as if it were current.
SPEECH_INPUT_TTL = timedelta(seconds=2)

DICTATION_SECTION = """## Dictation

Normally the person speaks in short conversational turns. If they want to dictate something longer — a message, a note, a paragraph — call `start_dictation`: their speech will then arrive as one longer passage instead of sentence by sentence. Its reply tells you what will end the passage — a pause, or a word they say — which is for you to know, not something to announce: just let them dictate. Dictation ends on its own after that one passage. Use it only when they clearly want to dictate; stay in normal conversation otherwise. If a dictated passage arrives empty (`""`), it ended with nothing in it — tell them briefly that nothing came through and offer to try again."""

# Builds the ASR engine over the mutable mic wrapping the body's mic (specs/asr-bridge.md, "Muting
# the microphone"). A seam so the lifecycle tests can hand in a fake *and* see which source it was
# given — the hand-off that decides whether the robot listens through its own echo-cancelled mic.
AsrEngineFactory = Callable[[ASREngineConfig, MutableMic], ASREngine]


def listens_through(config: ASREngineConfig, mic: MutableMic) -> bool:
    """Whether the engine reads *mic*: it wraps the body's mic, or the config names an input
    device, which the mic then opens itself. Otherwise (a file, with no body mic) the engine reads
    its source itself and there is nothing to mute."""
    return mic.wraps_a_source or config.audio_source.type == "input-device"


def build_asr_engine(config: ASREngineConfig, mic: MutableMic) -> ASREngine:
    """The engine over *mic* (specs/asr-bridge.md, "Muting the microphone").

    With no body mic, *mic* opens the configured input device at each start, in the format the
    engine would have opened it at: each field of ``audio_source.audio_format`` the config sets,
    else the module's. That format is known only once the module is built, so when the config sets
    one that differs, the engine is built again over a mic declaring it, and converts as before.
    """
    if not listens_through(config, mic):
        return ASREngine(config)
    engine = ASREngine(asr_config_for(config, mic), audio_source=mic)
    if not mic.wraps_a_source:
        module = engine.module_audio_format
        asked = config.audio_source.audio_format
        device_format = AudioFormat(
            sample_rate=asked.sample_rate or module.sample_rate,
            channels=asked.channels or module.channels,
            encoding=asked.encoding or module.encoding,
        )
        device = config.audio_source.device
        mic.use(
            lambda: AudioCapture(device, asyncio.get_running_loop(), device_format),
            device_format,
        )
        if device_format != engine.audio_format:
            engine = ASREngine(asr_config_for(config, mic), audio_source=mic)
    mic.encoding = engine.audio_format.encoding
    return engine


def asr_config_for(
    config: ASREngineConfig, audio_source: AudioSource | None
) -> ASREngineConfig:
    """The engine config for the mic the body supplies (specs/asr-bridge.md, "The mic is the
    embodiment's").

    The engine checks ``audio_source.type`` against how it is built: a source handed to it needs
    ``"custom"``. An ``"input-device"`` block names a device, and whether the engine opens it
    itself or the body opens it and hands over what it made of it (the computer's echo canceller)
    is the body's decision, taken at ``enter()`` — so with a mic supplied, that block becomes
    ``"custom"`` here. Any other type is left as written: ``"custom"`` already fits, and a
    ``"file"`` next to a supplied mic is the engine's own error, not silently overridden.
    """
    if audio_source is None or config.audio_source.type != "input-device":
        return config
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
    ``mic`` the mic the engine reads, the person's mute (``None`` when the engine reads a file)."""

    type_name = "hearing"

    def __init__(
        self,
        engine_config: ASREngineConfig,
        *,
        mic: AudioSource | None,
        mic_error: Callable[[], str | None] | None = None,
        latency: LatencyCollector | None = None,
        engine_factory: AsrEngineFactory = build_asr_engine,
        name: str = "hearing",
    ) -> None:
        """The engine reads *mic* (a body's mic) through the mutable mic the person can mute;
        with *mic* ``None``, the mutable mic opens the input device *engine_config* names.
        *mic_error* says why capture died (a body's ``mic_error``), *latency* receives the
        person's speech for the latency view. An engine that cannot be built (a key unset, a
        module's extra missing) raises."""
        producer = _Hearing()
        wrapper = MutableMic(mic)
        engine = engine_factory(engine_config, wrapper)
        self.bridge = AsrBridge(
            engine,
            on_final_segment=producer.final,
            mic_error=mic_error,
            # The engine keeps its trigger words private; `start_dictation`'s reply names them.
            trigger_words=engine_config.segmentation.trigger_words,
            # The person speaking, for the latency timeline's You row.
            on_speech=latency.speech if latency is not None else None,
        )
        producer.bridge = self.bridge
        self.mic: MutableMic | None = (
            wrapper if listens_through(engine_config, wrapper) else None
        )
        super().__init__(
            name,
            "Hear what people say, and take a longer dictated passage on request",
            entries=(
                InputEntry(
                    key=SPEECH_INPUT,
                    type=str,
                    serialize_fn=_speech_input,
                    triggers_llm_call=True,
                    ttl=SPEECH_INPUT_TTL,
                    display_fn=lambda value: f'🗣️ "{value}"',
                ),
            ),
            commands=(self.bridge.start_dictation, self.bridge.stop_dictation),
            instructions=DICTATION_SECTION,
            producer=producer,
        )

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
        block = {**settings, "audio_source": dict(context.body.audio_source)}
        return ASREngineConfig.from_dict(block)

    @classmethod
    def from_definition(
        cls, name: str, settings: ASREngineConfig, context: BuildContext
    ) -> HearingCapability:
        """Over the body's mic. A raise costs ``hearing`` only."""
        body = context.embodiment
        return cls(
            settings,
            mic=body.mic,
            mic_error=lambda: body.mic_error,
            latency=context.latency,
            engine_factory=context.asr_engine_factory or build_asr_engine,
            name=name,
        )
