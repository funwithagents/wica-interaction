"""Functional tests for ``AsrBridge`` — driven against a fake ``ASREngine`` (no audio, no network).

Tests push real ``SpeechSegment``s through ``bridge._on_segment`` (the engine's segment callback) and
assert on the display view, the ``on_final_segment`` callback, and the dictation commands' non-raising
string contract, plus the `capture_error` it reads back from the embodiment. The mic sources
themselves are tested with their embodiments. See specs/asr-bridge.md ("Testing").

The bridge's methods are coroutines; tests drive them with ``asyncio.run`` (no async-test plugin
required). State lives on the bridge/engine objects, so independent event loops across calls are fine.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from asr_engine import SegmentTiming
from asr_engine.engine import ASREngine
from asr_engine.segment_timing import to_ns
from asr_engine.segmenter import SpeechSegment
from asr_engine.vad.gate import VadState
from opentelemetry import trace

from wica_interaction.capabilities.hearing.asr_bridge import AsrBridge, DictatedPassage
from wica_interaction.latency import (
    ATTR_TRIGGER,
    SPAN_PERCEPTION,
    LatencyCollector,
    install_tracing,
)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


class FakeASREngine:
    """Minimal stand-in exposing only what ``AsrBridge`` reads/calls.

    ``start_dictation`` / ``stop_dictation`` record their calls and update ``dictating`` /
    ``segmentation_mode``; set ``raise_on_start_dictation`` / ``raise_on_stop_dictation`` to a message
    to exercise the bridge's error path.
    """

    def __init__(
        self, *, running: bool = True, segmentation_mode: str = "utterance"
    ) -> None:
        # AsrBridge.__init__ overwrites this with its own _on_segment.
        self.on_speech_segment = None
        self._running = running
        self.dictating = False
        self.segmentation_mode = segmentation_mode
        self.start_dictation_calls: list[dict] = []
        self.stop_dictation_calls = 0
        self.raise_on_start_dictation: str | None = None
        self.raise_on_stop_dictation: str | None = None
        self.vad_state: VadState | None = None  # no VAD configured; a test sets one

    def status(self) -> dict:
        return {"running": self._running, "connected": True}

    async def start(self) -> None:
        self._running = True

    async def stop(self) -> None:
        self._running = False

    async def start_dictation(
        self, end_on_final_segment: bool = True, segmentation_mode: str | None = None
    ) -> None:
        self.start_dictation_calls.append(
            {
                "end_on_final_segment": end_on_final_segment,
                "segmentation_mode": segmentation_mode,
            }
        )
        if self.raise_on_start_dictation is not None:
            raise ValueError(self.raise_on_start_dictation)
        self.dictating = True
        self.segmentation_mode = segmentation_mode or "timeout"

    async def stop_dictation(self) -> None:
        self.stop_dictation_calls += 1
        if self.raise_on_stop_dictation is not None:
            raise ValueError(self.raise_on_stop_dictation)
        self.dictating = False
        self.segmentation_mode = "utterance"


def _make_bridge(engine: FakeASREngine) -> tuple[AsrBridge, list[str]]:
    """Build a bridge over *engine* with a recording ``on_final_segment``; return both."""
    finals: list[str] = []
    bridge = AsrBridge(cast(ASREngine, engine), on_final_segment=finals.append)
    return bridge, finals


def _segment(transcript: str, *, is_final: bool) -> SpeechSegment:
    return SpeechSegment(
        transcript=transcript,
        is_final=is_final,
        end_reason="utterance" if is_final else None,
        utterances=[],
    )


def test_interim_segment_is_visible_but_inert() -> None:
    engine = FakeASREngine()
    bridge, finals = _make_bridge(engine)

    run(bridge._on_segment(_segment("hello wor", is_final=False)))

    assert bridge.display_text == "hello wor"
    assert finals == []  # the World is not touched — the agent is not triggered


def test_interim_interim_final_yields_one_call_with_final_text() -> None:
    engine = FakeASREngine()
    bridge, finals = _make_bridge(engine)

    run(bridge._on_segment(_segment("hel", is_final=False)))
    run(bridge._on_segment(_segment("hello wor", is_final=False)))
    run(bridge._on_segment(_segment("hello world", is_final=True)))

    assert finals == ["hello world"]  # exactly one utterance, once
    assert bridge.display_text == ""


def test_a_final_closing_a_dictation_is_marked_as_a_dictated_passage() -> None:
    """A final closed by dictation's segmentation (a trigger word, a timeout) arrives as a
    `DictatedPassage` — the same text — while a conversational final stays a plain string."""
    engine = FakeASREngine()
    bridge, finals = _make_bridge(engine)

    run(bridge._on_segment(_segment("hello", is_final=True)))
    for reason in ("trigger_word", "end_of_speech_timeout", "initial_silence_timeout"):
        run(
            bridge._on_segment(
                SpeechSegment(
                    transcript="buy milk",
                    is_final=True,
                    end_reason=reason,
                    utterances=[],
                )
            )
        )

    assert finals == ["hello", "buy milk", "buy milk", "buy milk"]
    assert not isinstance(finals[0], DictatedPassage)
    assert all(isinstance(f, DictatedPassage) for f in finals[1:])


def test_empty_final_still_fires() -> None:
    """A final that closes on silence still wakes the agent (with "")."""
    engine = FakeASREngine()
    bridge, finals = _make_bridge(engine)

    run(bridge._on_segment(_segment("", is_final=True)))

    assert finals == [""]
    assert bridge.display_text == ""


def test_start_dictation_wires_engine_and_reports_mode() -> None:
    engine = FakeASREngine()
    bridge, _ = _make_bridge(engine)

    result = run(bridge.start_dictation("timeout"))

    assert engine.start_dictation_calls == [
        {"end_on_final_segment": True, "segmentation_mode": "timeout"}
    ]
    assert "timeout" in result
    assert bridge.status() == {
        "running": True,
        "dictating": True,
        "segmentation_mode": "timeout",
        "capture_error": None,
        "vad": None,
    }


def test_the_dictation_reply_says_a_pause_ends_a_timeout_passage() -> None:
    """The model cannot know the config's segmentation mode from its persona: the reply is where it
    learns what closes the passage (to understand what it then receives, not to announce it)."""
    bridge, _ = _make_bridge(FakeASREngine())

    result = run(bridge.start_dictation("timeout"))

    assert "stops speaking" in result
    assert "says" not in result  # no trigger word is asked for in this mode


def test_the_dictation_reply_names_the_trigger_words_and_rules_out_a_pause() -> None:
    """`trigger_word` mode runs no timer at all, so a person told to "just pause" would wait forever:
    the reply names the configured words and says a pause does not end the passage."""
    engine = FakeASREngine()
    bridge = AsrBridge(
        cast(ASREngine, engine),
        on_final_segment=lambda _text: None,
        trigger_words=["submit", "envoyer"],
    )

    result = run(bridge.start_dictation("trigger_word"))

    assert '"submit", "envoyer"' in result
    assert "a pause does not end it" in result


def test_the_dictation_reply_follows_the_engines_resolved_default_mode() -> None:
    """With no mode passed, the reply describes the mode the engine resolved (its configured
    default), not the argument."""
    bridge, _ = _make_bridge(FakeASREngine())

    result = run(bridge.start_dictation())  # the fake resolves None to "timeout"

    assert result.startswith("Dictation started (timeout mode)")


def test_start_dictation_catches_error() -> None:
    engine = FakeASREngine()
    engine.raise_on_start_dictation = "ASR is not running."
    bridge, _ = _make_bridge(engine)

    result = run(bridge.start_dictation())

    assert "ASR is not running." in result  # readable string, not an exception
    assert not bridge.status()["dictating"]


def test_stop_dictation_happy_and_error_paths() -> None:
    engine = FakeASREngine()
    engine.dictating = True
    bridge, _ = _make_bridge(engine)

    assert run(bridge.stop_dictation()) == "Dictation stopped."
    assert engine.stop_dictation_calls == 1
    assert not bridge.status()["dictating"]

    engine.raise_on_stop_dictation = "No dictation in progress."
    result = run(bridge.stop_dictation())
    assert "No dictation in progress." in result


def test_status_composes_engine_accessors() -> None:
    engine = FakeASREngine(running=False, segmentation_mode="trigger_word")
    engine.dictating = True
    bridge, _ = _make_bridge(engine)

    assert bridge.status() == {
        "running": False,
        "dictating": True,
        "segmentation_mode": "trigger_word",
        "capture_error": None,  # no mic_error callable handed to the bridge
        "vad": None,  # no VAD configured
    }


def test_status_reads_the_capture_health_back_from_the_embodiment() -> None:
    """`capture_error` is whatever the injected callable returns *at that moment*: the engine can
    keep reporting `running` while the mic stream has died, and the ASR panel must show that."""
    engine = FakeASREngine(running=True)
    error: str | None = None
    bridge = AsrBridge(
        cast(ASREngine, engine),
        on_final_segment=lambda _t: None,
        mic_error=lambda: error,
    )

    assert bridge.status()["capture_error"] is None

    error = "mic stream failed: usb unplugged"
    status = bridge.status()
    assert status["running"] is True  # the engine still thinks it is capturing …
    assert status["capture_error"] == error  # … while the source says why it is not


def test_status_says_whether_the_engines_vad_hears_speech() -> None:
    """`vad` follows the engine's VAD gate as it is polled: speech while the gate is open, silence
    while it is shut, failed open when the VAD broke; none when the engine has no VAD at all."""
    engine = FakeASREngine()
    bridge, _ = _make_bridge(engine)
    assert bridge.status()["vad"] is None
    engine.vad_state = VadState()
    assert bridge.status()["vad"] == "silence"
    engine.vad_state = VadState(speaking=True)
    assert bridge.status()["vad"] == "speech"
    engine.vad_state = VadState(speaking=True, failed_open=True)
    assert bridge.status()["vad"] == "failed_open"


# --- The person's speech, for the latency timeline ------------------------------------------------


def _timed(
    *, is_final: bool, start: datetime | None, end: datetime | None
) -> SpeechSegment:
    now = datetime.now(UTC)
    return SpeechSegment(
        transcript="hi",
        is_final=is_final,
        end_reason="utterance" if is_final else None,
        timing=SegmentTiming(
            start, end if is_final else None, None, None, now, now if is_final else None
        ),
    )


def test_the_speech_is_reported_from_its_first_interim_to_its_final() -> None:
    engine = FakeASREngine()
    spoken: list[tuple[datetime, datetime | None]] = []
    AsrBridge(
        cast(ASREngine, engine),
        on_final_segment=lambda _t: None,
        on_speech=lambda s, e: spoken.append((s, e)),
    )
    start, end = (
        datetime(2026, 11, 23, 12, 0, tzinfo=UTC),
        datetime(2026, 11, 23, 12, 0, 2, tzinfo=UTC),
    )
    assert engine.on_speech_segment is not None
    asyncio.run(engine.on_speech_segment(_timed(is_final=False, start=start, end=None)))
    asyncio.run(engine.on_speech_segment(_timed(is_final=True, start=start, end=end)))
    # Without a VAD there is no speech stamp, and nothing is reported.
    asyncio.run(engine.on_speech_segment(_timed(is_final=True, start=None, end=None)))
    assert spoken == [(start, None), (start, end)]


def test_a_final_is_written_inside_its_perception_under_the_recognizers_span() -> None:
    """What the latency view reads: the reaction the write causes joins a perception starting at
    the end of the speech, which knows when the first partial came and the configured silence."""
    install_tracing(LatencyCollector(), environ={})
    engine = FakeASREngine()
    written: list[Any] = []
    AsrBridge(
        cast(ASREngine, engine),
        on_final_segment=lambda _t: written.append(trace.get_current_span()),
        gate_silence_ms=300,
    )
    end = datetime.now(UTC) - timedelta(seconds=1)
    start = end - timedelta(seconds=2)
    deliver: Any = engine.on_speech_segment

    async def scenario() -> Any:
        await deliver(_timed(is_final=False, start=start, end=None))
        await deliver(_timed(is_final=False, start=start, end=None))
        with trace.get_tracer("test").start_as_current_span("the recognizer") as span:
            await deliver(_timed(is_final=True, start=start, end=end))
        return span

    above = asyncio.run(scenario())
    (span,) = written
    assert span.name == SPAN_PERCEPTION
    assert span.attributes[ATTR_TRIGGER] == "speech"
    assert span.start_time == to_ns(end)
    assert span.parent.span_id == above.get_span_context().span_id


def test_a_timing_that_cannot_be_read_does_not_cost_the_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("no such stamp")

    monkeypatch.setattr(
        "wica_interaction.capabilities.hearing.asr_bridge.spoken_input", broken
    )
    engine = FakeASREngine()
    heard: list[str] = []
    AsrBridge(cast(ASREngine, engine), on_final_segment=heard.append)
    assert engine.on_speech_segment is not None
    asyncio.run(engine.on_speech_segment(_timed(is_final=True, start=None, end=None)))
    assert heard == ["hi"]
