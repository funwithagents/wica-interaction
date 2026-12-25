"""What a spoken input took, from the recognizer's timing (specs/latency-view.md, "The perception
span"): the origin and the steps, pure."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from asr_engine import SegmentTiming

from wica_interaction.capabilities.hearing.timing import SpokenInput, spoken_input

T0 = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
_NS0 = int(T0.timestamp()) * 1_000_000_000


def _at(seconds: float | None) -> datetime | None:
    return None if seconds is None else T0 + timedelta(seconds=seconds)


def _timing(
    *,
    started: float | None = -1.0,
    ended: float | None = 0.0,
    decided: float | None = 0.3,
    by: Any = "vad_gate",
    finalized: float = 0.5,
) -> SegmentTiming:
    done = T0 + timedelta(seconds=finalized)
    return SegmentTiming(
        _at(started), _at(ended), _at(decided), by if decided else None, done, done
    )


def _steps(spoken: SpokenInput) -> list[tuple[str, str, float, float]]:
    return [
        (s.name, s.kind, (s.started_ns - _NS0) / 1e9, (s.ended_ns - _NS0) / 1e9)
        for s in spoken.steps
    ]


def _detail(spoken: SpokenInput, name: str) -> str:
    return next(s.detail for s in spoken.steps if s.name == name)


def test_a_turn_starts_at_the_end_of_speech_and_waits_for_the_gate() -> None:
    spoken = spoken_input(_timing(), gate_silence_ms=300)
    assert (spoken.origin_ns, spoken.origin_measured) == (_NS0, True)
    assert _steps(spoken) == [
        ("you speaking", "work", -1.0, 0.0),
        ("waiting for end of turn", "wait", 0.0, 0.3),
        ("final transcript", "work", 0.3, 0.5),
    ]
    assert spoken.steps[0].lane == "You"
    assert _detail(spoken, "waiting for end of turn") == "silence 300 ms"
    # No partial before the end of turn: the recognizer transcribed it all afterwards.
    assert "the whole transcription" in _detail(spoken, "final transcript")


def test_a_streaming_recognizer_transcribes_as_the_person_speaks() -> None:
    spoken = spoken_input(_timing(), partial_at=_at(-0.4))
    bar = spoken.steps[1]
    assert _steps(spoken)[1] == ("transcribing as you speak", "work", -0.4, 0.5)
    assert bar.context and not any(s.context for s in spoken.steps if s is not bar)
    assert "what was left" in _detail(spoken, "final transcript")


def test_a_recognizer_that_ends_the_turn_itself_is_named() -> None:
    spoken = spoken_input(_timing(by="module"), gate_silence_ms=300)
    assert _detail(spoken, "waiting for end of turn") == "the recognizer's end of turn"
    assert "arrives with" in _detail(spoken, "final transcript")


def test_without_an_end_of_speech_the_origin_is_the_final_transcript() -> None:
    for timing in (
        _timing(started=None, ended=None, decided=None),
        _timing(ended=None),  # speech heard, its end not
    ):
        spoken = spoken_input(timing)
        assert (spoken.origin_ns, spoken.origin_measured) == (_NS0 + 500_000_000, False)
        assert _steps(spoken)[0] == (
            "before the final transcript",
            "not_measured",
            0.5,
            0.5,
        )
        assert "waiting for end of turn" not in [s.name for s in spoken.steps]


def test_a_dictation_closed_by_its_timer_shows_the_timer_as_a_wait() -> None:
    spoken = spoken_input(
        _timing(finalized=2.6),
        end_reason="end_of_speech_timeout",
        dictation_timeout_s=2.0,
    )
    assert _steps(spoken)[-2:] == [
        ("final transcript", "work", 0.3, 0.6),
        ("dictation silence timer", "wait", 0.6, 2.6),
    ]
    # The timer spans everything after the end of turn: no transcript step before it.
    late = spoken_input(
        _timing(finalized=2.2),
        end_reason="end_of_speech_timeout",
        dictation_timeout_s=2.0,
    )
    assert _steps(late)[-1] == ("dictation silence timer", "wait", 0.3, 2.2)
    assert "final transcript" not in [s.name for s in late.steps]


def test_another_end_of_a_dictation_shows_no_timer() -> None:
    spoken = spoken_input(_timing(), end_reason="trigger_word", dictation_timeout_s=2.0)
    assert _steps(spoken)[-1][0] == "final transcript"


def test_a_segment_with_no_timing_is_measured_from_now() -> None:
    before = datetime.now(UTC).timestamp()
    spoken = spoken_input(None)
    assert spoken.origin_ns / 1e9 >= before - 0.01 and not spoken.origin_measured
