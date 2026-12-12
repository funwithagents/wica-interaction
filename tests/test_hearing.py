"""Functional tests for the ``hearing`` capability type (specs/asr-bridge.md, "The ``hearing``
capability"): its settings take the body's microphone, and the capability it builds wires the
recognizer over the body's mic and delivers each final as ``speech_input``. The engine and the
bridge themselves are tested in ``tests/test_asr_bridge.py`` and ``tests/test_system.py``."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from asr_engine.segmenter import SpeechSegment
from wica import TextPart

from tests.fakes import (
    FakeASREngine,
    FakeAudioSource,
    FakeBodyConfig,
    FakeEmbodiment,
    asr_factory,
)
from wica_interaction.capability import BuildContext, ParseContext
from wica_interaction.hearing import (
    DICTATION_SECTION,
    HEARING,
    SPEECH_INPUT,
    HearingState,
    build_hearing,
)
from wica_interaction.mic import MutableMic


def _parse(settings: dict, audio_source: dict | None = None) -> Any:
    body = FakeBodyConfig(audio_source=audio_source or {"type": "custom"})
    return HEARING.parse(settings, ParseContext(path="app.json", body=body))


def test_parse_takes_the_bodys_microphone() -> None:
    robot = _parse({"module": {"type": "deepgram-v2"}})
    assert robot.audio_source.type == "custom"
    computer = _parse(
        {"module": {"type": "deepgram-v2"}},
        {"type": "input-device", "device": "BlackHole 2ch"},
    )
    assert computer.audio_source.type == "input-device"
    assert computer.audio_source.device == "BlackHole 2ch"


def test_parse_refuses_a_microphone_of_its_own() -> None:
    with pytest.raises(ValueError, match="the microphone is the body's.*'fake'"):
        _parse({"module": {"type": "deepgram-v2"}, "audio_source": {"type": "custom"}})


def test_parse_refuses_settings_that_are_not_an_object() -> None:
    with pytest.raises(ValueError, match="'hearing' must be an object"):
        _parse("deepgram")  # type: ignore[arg-type]


def _build(body: FakeEmbodiment, engine: FakeASREngine) -> Any:
    loop = asyncio.new_event_loop()
    context = BuildContext(
        embodiment=body,
        loop=loop,
        latency=None,
        base_dir=".",
        asr_engine_factory=asr_factory(engine),
    )
    return HEARING.build(
        "hearing", _parse({"module": {"type": "deepgram-v2"}}), context
    )


def test_build_wires_the_recognizer_over_the_bodys_mic_through_the_mute() -> None:
    mic = FakeAudioSource()
    engine = FakeASREngine()
    capability = _build(FakeEmbodiment(mic=mic), engine)

    assert isinstance(engine.audio_source, MutableMic)
    assert engine.audio_source.wraps_a_source
    state = capability.state
    assert isinstance(state, HearingState) and state.mic is engine.audio_source
    assert [c.__name__ for c in capability.commands] == [
        "start_dictation",
        "stop_dictation",
    ]
    assert capability.instructions == DICTATION_SECTION
    (entry,) = capability.entries
    assert entry.key == SPEECH_INPUT and entry.triggers_llm_call


def test_a_final_reaches_speech_input_only_while_started() -> None:
    engine = FakeASREngine()
    capability = _build(FakeEmbodiment(mic=FakeAudioSource()), engine)
    delivered: list[tuple[str, Any]] = []

    async def scenario() -> None:
        final = SpeechSegment(
            transcript="hello", is_final=True, end_reason="utterance", utterances=[]
        )
        await engine.on_speech_segment(final)  # before start: dropped
        await capability.producer.start(lambda k, v: delivered.append((k, v)))
        assert engine.started
        await engine.on_speech_segment(final)
        await capability.producer.stop()
        assert not engine.started

    asyncio.run(scenario())
    assert delivered == [(SPEECH_INPUT, "hello")]


def test_speech_input_renders_what_was_heard() -> None:
    capability = _build(FakeEmbodiment(), FakeASREngine())
    (entry,) = capability.entries
    (part,) = entry.serialize_fn("hi", None)
    assert isinstance(part, TextPart) and part.text == 'You hear someone say: "hi"'
    assert entry.serialize_fn(None, "hi") == []


def test_an_engine_that_cannot_be_built_raises_from_build() -> None:
    def broken(_config: Any, _mic: Any) -> Any:
        raise ValueError("DEEPGRAM_API_KEY is not set")

    context = BuildContext(
        embodiment=FakeEmbodiment(),
        loop=asyncio.new_event_loop(),
        latency=None,
        base_dir=".",
        asr_engine_factory=broken,
    )
    with pytest.raises(ValueError, match="DEEPGRAM_API_KEY"):
        HEARING.build("hearing", _parse({"module": {"type": "deepgram-v2"}}), context)


def test_build_hearing_from_code_reads_the_mic_it_is_given() -> None:
    """The factory an app calls without a config: the engine reads the given mic through the mute,
    the capability takes the given name, and a final is delivered as for the type."""
    mic = FakeAudioSource()
    engine = FakeASREngine()
    capability = build_hearing(
        _parse({"module": {"type": "deepgram-v2"}}),
        mic=mic,
        engine_factory=asr_factory(engine),
        name="ears",
    )
    assert capability.name == "ears"
    assert isinstance(engine.audio_source, MutableMic)
    assert engine.audio_source.wraps_a_source
    state = capability.state
    assert isinstance(state, HearingState) and state.mic is engine.audio_source
    delivered: list[tuple[str, Any]] = []
    producer = capability.producer
    assert producer is not None

    async def scenario() -> None:
        await producer.start(lambda k, v: delivered.append((k, v)))
        await engine.on_speech_segment(
            SpeechSegment(
                transcript="hi", is_final=True, end_reason="utterance", utterances=[]
            )
        )
        await producer.stop()

    asyncio.run(scenario())
    assert delivered == [(SPEECH_INPUT, "hi")]
