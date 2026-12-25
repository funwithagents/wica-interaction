"""What a spoken input took, from the timing the recognizer gives its final segment
(specs/latency-view.md, "The perception span"): where its measure starts and its steps, for the
perception span the ASR bridge opens. The only reader of asr-engine's timing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from asr_engine import SegmentTiming
from asr_engine.segment_timing import now_ns, to_ns

from wica_interaction.latency import PerceptionStep

# The reason a segment closed by dictation's silence timer gives.
_SILENCE_TIMER = "end_of_speech_timeout"


@dataclass(frozen=True)
class SpokenInput:
    """A spoken input as a perception: its origin, whether that is the true one (the end of the
    speech) or the final transcript for want of it, and its steps, in order."""

    origin_ns: int
    origin_measured: bool
    steps: tuple[PerceptionStep, ...]


def spoken_input(
    timing: SegmentTiming | None,
    *,
    end_reason: str | None = None,
    partial_at: datetime | None = None,
    gate_silence_ms: float | None = None,
    dictation_timeout_s: float | None = None,
) -> SpokenInput:
    """The person speaking, the recognizer transcribing as they speak (context, from
    *partial_at*, its first partial), the wait for the end of their turn, the final transcript.
    *gate_silence_ms* is the silence the voice gate waits for, *dictation_timeout_s* the one that
    closes a dictation."""
    finalized = to_ns(timing.emitted_at) if timing is not None else now_ns()
    spoke = _ns(timing.speech_started_at) if timing is not None else None
    ended = _ns(timing.speech_ended_at) if timing is not None else None
    decided = _ns(timing.end_decided_at) if timing is not None else None
    decided_by = timing.end_decided_by if timing is not None else None
    partial = _ns(partial_at)
    origin = ended if ended is not None else finalized
    steps: list[PerceptionStep] = []

    if ended is not None and spoke is not None:
        steps.append(
            PerceptionStep(
                "you speaking",
                "work",
                spoke,
                ended,
                lane="You",
                detail="the voice detector heard speech",
            )
        )
    if partial is not None and partial < finalized:
        steps.append(
            PerceptionStep(
                "transcribing as you speak",
                "work",
                partial,
                finalized,
                detail="from the recognizer's first partial transcript; context, not part of "
                "the total",
                context=True,
            )
        )
    final_from = origin
    if ended is None:
        steps.append(
            PerceptionStep(
                "before the final transcript",
                "not_measured",
                origin,
                origin,
                detail="no voice detector stamped the end of speech",
            )
        )
    elif decided is not None:
        if decided_by != "vad_gate":
            who = "the recognizer's end of turn"
        elif gate_silence_ms is not None:
            who = f"silence {gate_silence_ms:g} ms"
        else:
            who = "silence"
        steps.append(
            PerceptionStep(
                "waiting for end of turn", "wait", ended, decided, detail=who
            )
        )
        final_from = decided

    if decided_by == "module":
        detail = "arrives with the recognizer's end of turn"
    elif partial is None:
        detail = "the whole transcription: no partial came before"
    else:
        detail = "what was left to transcribe after the end of turn"
    timer_from: int | None = None
    if end_reason == _SILENCE_TIMER and dictation_timeout_s:
        timer_from = max(final_from, finalized - round(dictation_timeout_s * 1e9))
    if timer_from is None or timer_from > final_from:
        steps.append(
            PerceptionStep(
                "final transcript",
                "work",
                final_from,
                finalized if timer_from is None else timer_from,
                detail=detail,
            )
        )
    if timer_from is not None:
        steps.append(
            PerceptionStep(
                "dictation silence timer",
                "wait",
                timer_from,
                finalized,
                detail=f"{dictation_timeout_s:g} s of silence closes the passage",
            )
        )
    return SpokenInput(origin, ended is not None, tuple(steps))


def _ns(moment: datetime | None) -> int | None:
    return to_ns(moment) if moment is not None else None
