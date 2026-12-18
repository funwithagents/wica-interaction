"""Functional tests for the ``speech`` capability (specs/device.md, "``speech``"): a TTS engine
playing through a speaker device, as the output Command.

Deterministic: no audio device, no provider. The voice runs over a fake `TTSEngine` handed in
through the capability's `engine_factory`, and the speaker is a fake device.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any

import pytest
import tts_engine.utterance as tts_utterance
from tts_engine.config import ConfigError as TTSConfigError
from tts_engine.config import TTSEngineConfig
from wica.text_output import output_signature

from tests.fakes import (
    FakeBodyConfig,
    FakeEmbodiment,
    FakeSpeakerDevice,
    FakeTTSEngine,
    fake_speech,
    utterance,
)
from wica_interaction import latency
from wica_interaction.capabilities.speech.capability import SpeechCapability
from wica_interaction.capability import BuildContext, ParseContext
from wica_interaction.device import SpeakerDevice


def run[T](awaitable: Awaitable[T]) -> T:
    async def result() -> T:
        return await awaitable

    return asyncio.run(result())


def _settings(**player: Any) -> TTSEngineConfig:
    block: dict[str, Any] = {"module": {"type": "elevenlabs"}}
    if player:
        block["player"] = player
    return TTSEngineConfig.from_dict(block)


def _speech(
    engine: FakeTTSEngine | None = None,
    *,
    speaker: FakeSpeakerDevice | None = None,
    built: list[tuple[TTSEngineConfig, Any]] | None = None,
) -> SpeechCapability:
    return fake_speech(engine, built)(
        _settings(), speaker=speaker if speaker is not None else FakeSpeakerDevice()
    )


def _say(capability: SpeechCapability, *pieces: str) -> str:
    assert capability.output is not None
    return run(capability.output(utterance(*pieces)))


# --- The capability -------------------------------------------------------------------------------


def test_speech_is_the_voice_and_says_how_to_speak_to_be_heard() -> None:
    capability = _speech()

    assert capability.name == "speech"
    assert capability.output is capability.voice
    assert capability.commands == () and capability.entries == ()
    assert capability.instructions.startswith("## How you speak")
    assert "spoken aloud" in capability.instructions
    # The mechanism (a tag, or a tool call) is WICA's primer's: the section never names it, so it
    # cannot contradict the primer whichever way the output Command is bound.
    assert "<say>" not in capability.instructions
    assert "tag" not in capability.instructions
    # Where the voice comes out is the speaker's to say, to the model as well.
    assert "through the fake speaker" in capability.instructions
    assert "through the fake speaker" in (capability.voice.__doc__ or "")
    assert SpeechCapability.needs == {"speaker": SpeakerDevice}


def test_the_voice_is_a_streaming_output_command() -> None:
    """WICA reads the voice's signature to decide how to hand it the text: an `OutputStream`
    annotation is what makes it call the voice at the tag's first words instead of at its end."""
    voice = _speech().output
    assert voice is not None
    assert output_signature(voice).streams


# --- The speaker ----------------------------------------------------------------------------------


def test_without_a_sink_the_engine_plays_on_the_speakers_output_device() -> None:
    """The speaker is the body's: the engine's own player opens the device the speaker names."""
    built: list[tuple[TTSEngineConfig, Any]] = []
    speaker = FakeSpeakerDevice(output_device="Desk Speakers")
    _speech(speaker=speaker, built=built)

    ((config, sink),) = built
    assert sink is None
    assert config.player.device == "Desk Speakers"
    assert speaker.bound == []  # no sink, no rate to bind


def test_with_a_sink_the_engine_plays_through_it_and_binds_its_rate() -> None:
    """A body that plays the voice itself (the computer's echo canceller): the engine is built
    over the speaker's sink, then the sink is told the engine's rate."""
    built: list[tuple[TTSEngineConfig, Any]] = []
    tap = object()
    speaker = FakeSpeakerDevice(sink=tap)
    engine = FakeTTSEngine()
    _speech(engine, speaker=speaker, built=built)

    ((_config, sink),) = built
    assert sink is tap and engine.sink is tap
    assert speaker.bound == [engine.sample_rate]


def test_an_engine_that_cannot_be_built_raises() -> None:
    def broken(_config: TTSEngineConfig, _sink: Any) -> Any:
        raise TTSConfigError("ELEVENLABS_API_KEY is not set")

    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        SpeechCapability(
            _settings(), speaker=FakeSpeakerDevice(), engine_factory=broken
        )


# --- say ------------------------------------------------------------------------------------------


def test_say_speaks_through_the_engine_and_returns_ok() -> None:
    engine = FakeTTSEngine()
    assert _say(_speech(engine), "hello", " there") == "OK"
    assert engine.said == ["hello there"]


def test_say_starts_speaking_before_the_tag_closes() -> None:
    """The voice streams: the engine has the first words while the model is still writing the
    rest, and `say` returns only once the whole utterance was spoken."""
    engine = FakeTTSEngine()
    voice = _speech(engine).output
    assert voice is not None

    async def scenario() -> tuple[list[str], bool, str]:
        text = utterance("Hello,", close=False)
        speaking = asyncio.ensure_future(voice(text))
        while engine.streaming != ["Hello"]:
            await asyncio.sleep(0.01)
        early, done_early = list(engine.streaming), speaking.done()
        text.push(" how are you?")
        text.close()
        return early, done_early, await speaking

    early, done_early, result = run(asyncio.wait_for(scenario(), timeout=2.0))
    assert early == ["Hello"] and not done_early  # spoken before the tag closed
    assert result == "OK"
    assert engine.said == ["Hello, how are you?"]


@pytest.mark.parametrize(
    "pieces", [(), ("",), ("  ", "\n"), ("… ", "...\n", "…"), ("</", "say>")]
)
def test_an_empty_utterance_is_guarded_without_calling_the_engine(
    pieces: tuple[str, ...],
) -> None:
    engine = FakeTTSEngine()
    assert _say(_speech(engine), *pieces) == "TTS error: text must not be empty"
    assert engine.said == []


def test_the_engine_receives_the_cleaned_text() -> None:
    """What the model wrote reaches the engine as sayable text: the ellipsis run collapsed, the
    blank lines and leading whitespace gone (specs/embodiment.md, "What reaches a TTS is
    sayable")."""
    engine = FakeTTSEngine()
    assert _say(_speech(engine), " ", "Sorry… ", "… \n we", " …\n") == "OK"
    assert engine.said == ["Sorry… we…"]


def test_a_synthesis_failure_is_mapped_not_raised() -> None:
    engine = FakeTTSEngine(raise_message="voice unavailable")
    assert _say(_speech(engine), "hi") == "TTS error: voice unavailable"
    assert engine.said == ["hi"]  # it did attempt to speak before failing


# --- The latency view's declaration (specs/latency-view.md, "`EffectStart`") --------------------


def test_the_voices_effect_is_the_first_sound_of_the_engines_player() -> None:
    effect = _speech().effects["say"]
    assert (effect.span, effect.event) == (
        tts_utterance.SPAN_NAME,
        tts_utterance.EVENT_PLAYBACK_STARTED,
    )
    assert effect.latency_attribute == tts_utterance.ATTR_OUTPUT_LATENCY_SECONDS


def test_through_a_sink_the_effect_is_the_first_audio_plus_the_speakers_latency() -> (
    None
):
    speaker = FakeSpeakerDevice(sink=object(), output_latency=0.03)
    effect = _speech(speaker=speaker).effects["say"]
    assert (effect.span, effect.event) == (
        tts_utterance.SPAN_NAME,
        tts_utterance.EVENT_FIRST_AUDIO,
    )
    assert effect.latency_s == 0.03  # the body's stream's reported latency


def test_the_collectors_queued_flag_reads_the_engines_published_names() -> None:
    assert latency.TTS_UTTERANCE_SPAN == tts_utterance.SPAN_NAME
    assert latency.TTS_ADMITTED_EVENT == tts_utterance.EVENT_ADMITTED


# --- The config path ------------------------------------------------------------------------------


def _context() -> ParseContext:
    return ParseContext(path="app.json", body=FakeBodyConfig())


def test_parse_reads_a_tts_engine_block() -> None:
    settings = SpeechCapability.parse(
        {"module": {"type": "phonon", "voice": "Miles"}}, _context()
    )
    assert settings.module["type"] == "phonon"


def test_parse_refuses_a_player_of_its_own() -> None:
    with pytest.raises(ValueError, match="the speaker is the body's.*'fake'"):
        SpeechCapability.parse(
            {"module": {"type": "phonon"}, "player": {"device": "x"}}, _context()
        )


def test_parse_refuses_settings_that_are_not_an_object() -> None:
    with pytest.raises(ValueError, match="'speech' capability must be an object"):
        SpeechCapability.parse("phonon", _context())  # type: ignore[arg-type]


def test_from_definition_builds_the_voice_over_the_bodys_speaker() -> None:
    body = FakeEmbodiment()
    built: list[tuple[TTSEngineConfig, Any]] = []
    body.speaker.output_device = "Desk Speakers"
    context = BuildContext(
        embodiment=body, loop=asyncio.new_event_loop(), latency=None, base_dir="."
    )
    capability = fake_speech(built=built).from_definition("voice", _settings(), context)

    assert capability.name == "voice"
    ((config, _sink),) = built
    assert config.player.device == "Desk Speakers"


def test_from_definition_without_a_speaker_raises() -> None:
    body = FakeEmbodiment(devices=("microphone", "camera"))
    context = BuildContext(
        embodiment=body, loop=asyncio.new_event_loop(), latency=None, base_dir="."
    )
    with pytest.raises(LookupError, match="no speaker"):
        fake_speech().from_definition("speech", _settings(), context)


# --- Changing body (specs/embodiment-switch.md, "Rebinding a capability") -------------------------


class _Robot(FakeSpeakerDevice):
    played = "out of the robot's speaker"


def test_rebound_it_plays_through_the_new_speaker_behind_the_same_say() -> None:
    built: list[tuple[TTSEngineConfig, Any]] = []
    first = FakeSpeakerDevice(output_device=3)
    capability = _speech(speaker=first, built=built)
    say = capability.output
    robot = FakeEmbodiment()
    robot.remove_device("speaker")
    sink = object()
    robot.add_device("speaker", _Robot(sink=sink))
    run(
        capability.rebind(
            BuildContext(
                embodiment=robot,
                loop=asyncio.new_event_loop(),
                latency=None,
                base_dir=".",
            )
        )
    )
    assert capability.output is say
    assert built[-1][1] is sink
    assert "out of the robot's speaker" in capability.instructions
    assert say is not None and "out of the robot's speaker" in (say.__doc__ or "")
    assert _say(capability, "<say>hello</say>") == "OK"
