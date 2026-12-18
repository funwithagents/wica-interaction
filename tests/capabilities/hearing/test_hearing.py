"""Functional tests for the ``hearing`` capability type (specs/asr-bridge.md, "The ``hearing``
capability"): its settings take the body's microphone, and the capability it builds wires the
recognizer over the body's mic and delivers each final as ``speech_input``. The engine and the
bridge themselves are tested in ``tests/test_asr_bridge.py`` and ``tests/test_system.py``."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from asr_engine.audio import AudioFormat
from asr_engine.config import ASREngineConfig
from asr_engine.engine import ASREngine
from asr_engine.segmenter import SpeechSegment
from wica import TextPart

from tests.fakes import (
    FakeASREngine,
    FakeAudioSource,
    FakeBodyConfig,
    FakeEmbodiment,
    FakeMicrophoneDevice,
    asr_factory,
    fake_hearing,
)
from wica_interaction.capabilities.hearing.capability import (
    DICTATION_SECTION,
    SPEECH_INPUT,
    HearingCapability,
    build_asr_engine,
)
from wica_interaction.capabilities.hearing.mic import MutableMic
from wica_interaction.capability import BuildContext, ParseContext
from wica_interaction.device import MicrophoneDevice


def _parse(settings: dict) -> Any:
    return HearingCapability.parse(
        settings, ParseContext(path="app.json", body=FakeBodyConfig())
    )


def test_parse_reads_the_recognizers_block_and_adds_nothing_to_it() -> None:
    """The settings are asr-engine's block without its microphone, which is the body's: nothing is
    added at load, the recognizer is handed the microphone device's source at build."""
    settings = _parse({"module": {"type": "deepgram-v2"}})
    assert settings.module.type == "deepgram-v2"
    assert HearingCapability.needs == {"microphone": MicrophoneDevice}


def test_parse_refuses_a_microphone_of_its_own() -> None:
    with pytest.raises(ValueError, match="the microphone is the body's.*'fake'"):
        _parse({"module": {"type": "deepgram-v2"}, "audio_source": {"type": "custom"}})


def test_parse_refuses_settings_that_are_not_an_object() -> None:
    with pytest.raises(ValueError, match="'hearing' must be an object"):
        _parse("deepgram")  # type: ignore[arg-type]


def _context(body: FakeEmbodiment) -> BuildContext:
    return BuildContext(
        embodiment=body, loop=asyncio.new_event_loop(), latency=None, base_dir="."
    )


def _build(body: FakeEmbodiment, engine: FakeASREngine) -> Any:
    """The type's own ``from_definition``, over a fake recognizer (``fake_hearing``)."""
    return fake_hearing(engine).from_definition(
        "hearing", _parse({"module": {"type": "deepgram-v2"}}), _context(body)
    )


def test_build_wires_the_recognizer_over_the_bodys_mic_through_the_mute() -> None:
    mic = FakeAudioSource()
    engine = FakeASREngine()
    capability = _build(FakeEmbodiment(mic=mic), engine)

    assert isinstance(engine.audio_source, MutableMic)
    assert capability.mic is engine.audio_source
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
    """The real recognizer, its key unset: the type's ``from_definition`` raises."""
    settings = _parse(
        {"module": {"type": "deepgram-v2", "api_key_env": "WICA_TEST_UNSET_ASR_KEY"}}
    )
    with pytest.raises(ValueError, match="WICA_TEST_UNSET_ASR_KEY"):
        HearingCapability.from_definition(
            "hearing", settings, _context(FakeEmbodiment(mic=FakeAudioSource()))
        )


def test_the_constructor_reads_the_microphone_it_is_given() -> None:
    """What an app calls without a config: the engine reads the device's source through the mute,
    the capability takes the given name, and a final is delivered as for the type."""
    mic = FakeAudioSource()
    engine = FakeASREngine()
    capability = HearingCapability(
        _parse({"module": {"type": "deepgram-v2"}}),
        microphone=FakeMicrophoneDevice(mic),
        engine_factory=asr_factory(engine),
        name="ears",
    )
    assert capability.name == "ears"
    assert isinstance(engine.audio_source, MutableMic)
    assert capability.mic is engine.audio_source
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


class _Mic16k:
    """A microphone with a format of its own, like the robot's and the computer's processed one."""

    audio_format = AudioFormat(sample_rate=16000, channels=1, encoding="linear16")

    def start(self) -> asyncio.Queue[bytes]:
        return asyncio.Queue()

    def stop(self) -> None:
        pass


def _engine_fed_24k() -> ASREngineConfig:
    """A real engine config whose module is fed 24 kHz, a rate neither body's microphone gives."""
    return ASREngineConfig.from_dict(
        {"module": {"type": "fake", "audio_format": {"sample_rate": 24000}}}
    )


def _recording_real_engines() -> tuple[list[ASREngine], Any]:
    engines: list[ASREngine] = []

    def factory(config: ASREngineConfig, mic: MutableMic) -> ASREngine:
        engines.append(build_asr_engine(config, mic))
        return engines[-1]

    return engines, factory


def test_the_microphone_is_asked_for_its_source_at_the_recognizers_format() -> None:
    """The device is asked once, with the module's own format, and the engine is built with a
    source handed to it (`custom`), whatever the settings say of a device."""
    engines, factory = _recording_real_engines()
    device = FakeMicrophoneDevice()

    HearingCapability(_engine_fed_24k(), microphone=device, engine_factory=factory)

    (asked,) = device.asked
    assert asked.sample_rate == 24000
    # A source that declares nothing produces the engine's format: built once, nothing converted.
    (engine,) = engines
    assert engine.audio_format.sample_rate == 24000


def test_a_microphone_with_a_format_of_its_own_is_converted_not_refused() -> None:
    """A source that declares another format than the engine took has the engine built again over
    it: its 16 kHz is the engine's source format, converted for a module fed 24 kHz."""
    engines, factory = _recording_real_engines()
    device = FakeMicrophoneDevice(_Mic16k())

    capability = HearingCapability(
        _engine_fed_24k(), microphone=device, engine_factory=factory
    )

    assert len(engines) == 2
    assert engines[-1].audio_format.sample_rate == 16000
    assert engines[-1].module_audio_format.sample_rate == 24000
    assert capability.mic.encoding == "linear16"
    assert capability.mic.audio_format == _Mic16k.audio_format


def test_the_microphones_health_reaches_the_bridges_status() -> None:
    device = FakeMicrophoneDevice()
    capability = HearingCapability(
        _parse({"module": {"type": "deepgram-v2"}}),
        microphone=device,
        engine_factory=asr_factory(FakeASREngine()),
    )
    assert capability.bridge.status()["capture_error"] is None
    device.fault = "mic stream ended"
    assert capability.bridge.status()["capture_error"] == "mic stream ended"


def test_an_empty_microphone_slot_raises_from_the_definition() -> None:
    """A microphone that failed to open left its slot empty: `hearing` is not built, which costs
    it alone."""
    body = FakeEmbodiment(devices=("camera", "speaker"))
    with pytest.raises(LookupError, match="no microphone"):
        fake_hearing(FakeASREngine()).from_definition(
            "hearing", _parse({"module": {"type": "deepgram-v2"}}), _context(body)
        )


# --- Changing body (specs/embodiment-switch.md, "Rebinding a capability") -------------------------


def test_rebound_it_reads_the_new_microphone_through_the_same_bridge_and_mute() -> None:
    engine = FakeASREngine()
    calls: list[Any] = []
    first, second = FakeAudioSource(), FakeAudioSource()
    capability = fake_hearing(engine, calls).from_definition(
        "hearing",
        _parse({"module": {"type": "deepgram-v2"}}),
        _context(FakeEmbodiment(mic=first)),
    )
    bridge = capability.bridge
    capability.mic.muted = True
    robot = FakeEmbodiment(mic=second, mic_error="robot microphone lost")

    async def scenario() -> None:
        await capability.rebind(_context(robot))
        capability.mic.start()
        capability.mic.stop()

    asyncio.run(scenario())
    assert capability.bridge is bridge and bridge.engine is engine
    assert len(calls) == 1  # the recognizer was kept: the format is the same
    assert capability.mic.muted
    assert (first.starts, second.starts) == (0, 1)
    assert bridge.status()["capture_error"] == "robot microphone lost"


def test_rebound_to_a_microphone_of_another_format_the_engine_is_built_again() -> None:
    engines, factory = _recording_real_engines()
    capability = HearingCapability(
        _engine_fed_24k(), microphone=FakeMicrophoneDevice(), engine_factory=factory
    )
    bridge = capability.bridge
    robot = FakeEmbodiment(mic=_Mic16k())
    asyncio.run(capability.rebind(_context(robot)))
    assert capability.bridge is bridge
    assert bridge.engine is engines[-1]
    assert engines[-1].audio_format.sample_rate == 16000
    assert [getattr(c, "__name__", "") for c in capability.commands] == [
        "start_dictation",
        "stop_dictation",
    ]
