"""Functional tests for audio processing (specs/audio-processing.md).

Two tiers, both in the fast suite:

- The ``AudioProcessingCoordinator`` is driven with fakes (a recording processor/player, a scripted
  capture, an identity resampler) — no audio devices, no WebRTC — so the framing, far-end pairing,
  reference tap, and drain behaviour are pinned deterministically.
- ``WebRtcAudioProcessor`` is exercised against synthetic echo and noise, skipping if the optional
  ``aec-audio-processing`` dependency is absent (so the tier stays runnable without it).

The ``audio_processing`` config section is parsed by ``computer/config.py``; its cases are at the
bottom of this file, with the feature they configure.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import types
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from asr_engine.audio import AudioFormat

from wica_interaction.config import WicaInteractionConfig
from wica_interaction.embodiments.computer.audio_processing import (
    FRAME_SAMPLES,
    AudioProcessingCoordinator,
    ContinuousPlayer,
)
from wica_interaction.embodiments.computer.config import (
    AudioProcessingConfig,
    ComputerConfig,
    EchoCancellationConfig,
    NoiseSuppressionConfig,
)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x.astype(np.float64)))))


class RecordingProcessor:
    """Records each (near, far) frame pair and passes the near frame through unchanged."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, bytes]] = []

    def process(self, near: bytes, far: bytes) -> bytes:
        self.calls.append((near, far))
        return near


class RecordingPlayer:
    """An ``AudioSink`` that records fed chunks and drain calls."""

    def __init__(self) -> None:
        self.fed: list[bytes] = []
        self.drained = 0
        self.closed = 0
        self.on_played: Any = None
        # By default a fed chunk is played at once, as far as the coordinator can tell: the
        # reference it taps then lands in the far buffer straight away.
        self.plays_on_feed = True

    def feed(self, chunk: bytes) -> None:
        self.fed.append(chunk)
        if self.plays_on_feed:
            self.on_played(np.frombuffer(chunk, dtype=np.int16))

    def drain(self) -> None:
        self.drained += 1

    def discard(self) -> None:
        self.fed.clear()

    def close(self) -> None:
        self.closed += 1


class ScriptedCapture:
    """An ``AudioSource`` a test feeds by hand: ``push`` puts raw mic chunks on the returned queue."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.started = False
        self.stopped = False

    def start(self) -> asyncio.Queue[bytes]:
        self.started = True
        return self.queue

    def stop(self) -> None:
        self.stopped = True

    async def push(self, chunk: bytes) -> None:
        await self.queue.put(chunk)


class _IdentityResampler:
    """Stands in for the real resampler: returns input samples unchanged (no rate change), so a
    test can predict exactly which reference samples land in the far buffer."""

    def process(self, pcm: bytes) -> np.ndarray:
        return np.frombuffer(pcm, dtype=np.int16).copy()


def _make_coordinator() -> tuple[
    AudioProcessingCoordinator, RecordingProcessor, RecordingPlayer, ScriptedCapture
]:
    processor = RecordingProcessor()
    player = RecordingPlayer()
    capture = ScriptedCapture()

    def make_player(_dev: Any, _rate: int, on_played: Any) -> RecordingPlayer:
        player.on_played = on_played
        return player

    coordinator = AudioProcessingCoordinator(
        processor,
        asr_device=None,
        tts_device=None,
        resampler_factory=lambda _src_rate: _IdentityResampler(),
        player_factory=make_player,
        capture_factory=lambda _dev, _loop, _fmt: capture,
    )
    coordinator.bind_far_rate(44100)
    return coordinator, processor, player, capture


def test_sink_forwards_to_player_and_drain() -> None:
    coordinator, _processor, player, _capture = _make_coordinator()

    chunk = (np.arange(100, dtype=np.int16)).tobytes()
    coordinator.sink.feed(chunk)
    assert player.fed == [chunk]  # user hears the full-quality playback

    coordinator.sink.drain()
    assert player.drained == 1


def test_the_reference_is_what_the_player_played() -> None:
    """The reference is taken as the player sends a block to the device, not when the TTS engine
    hands it a chunk: a fed chunk not yet played queues no reference; once played, it does. So the
    reference cannot run late behind its echo, whatever the size of the chunks."""
    coordinator, _processor, player, _capture = _make_coordinator()
    player.plays_on_feed = False

    coordinator.sink.feed(np.arange(1600, dtype=np.int16).tobytes())
    assert len(coordinator._far) == 0

    player.on_played(np.arange(800, dtype=np.int16))
    assert np.array_equal(coordinator._far, np.arange(800, dtype=np.int16))


def test_close_closes_the_player() -> None:
    coordinator, _processor, player, _capture = _make_coordinator()
    coordinator.close()
    assert player.closed == 1
    coordinator.close()  # once closed, a no-op
    assert player.closed == 1


def _rebinding_coordinator() -> tuple[
    AudioProcessingCoordinator, list[tuple[int, RecordingPlayer]]
]:
    """A coordinator whose player factory records each player it builds, with its rate."""
    built: list[tuple[int, RecordingPlayer]] = []

    def make_player(_dev: Any, rate: int, on_played: Any) -> RecordingPlayer:
        player = RecordingPlayer()
        player.on_played = on_played
        built.append((rate, player))
        return player

    coordinator = AudioProcessingCoordinator(
        RecordingProcessor(),
        asr_device=None,
        tts_device=None,
        resampler_factory=lambda _src_rate: _IdentityResampler(),
        player_factory=make_player,
    )
    return coordinator, built


def test_binding_again_at_the_same_rate_keeps_the_one_stream() -> None:
    """A speaker's `play_stream` binds before each run of speech: the player and its stream stay
    the same, and what is fed after plays through it."""
    coordinator, built = _rebinding_coordinator()
    for _ in range(3):
        coordinator.bind_far_rate(16000)
        coordinator.sink.feed(b"\x01\x00\x02\x00")
        coordinator.sink.drain()

    assert len(built) == 1
    _rate, player = built[0]
    assert player.closed == 0
    assert len(player.fed) == 3


def test_binding_at_another_rate_closes_the_old_stream_first() -> None:
    """Never two streams: the old player is closed before the new one opens, and the sink plays
    through the new one."""
    coordinator, built = _rebinding_coordinator()
    coordinator.bind_far_rate(16000)
    coordinator.bind_far_rate(24000)

    assert [rate for rate, _ in built] == [16000, 24000]
    (_, old), (_, new) = built
    assert old.closed == 1
    assert new.closed == 0
    coordinator.sink.feed(b"\x01\x00")
    assert old.fed == []
    assert new.fed == [b"\x01\x00"]


def test_a_bind_after_close_opens_a_new_stream() -> None:
    coordinator, built = _rebinding_coordinator()
    coordinator.bind_far_rate(16000)
    coordinator.close()
    coordinator.bind_far_rate(16000)

    assert len(built) == 2
    assert built[0][1].closed == 1
    assert built[1][1].closed == 0


# --- ContinuousPlayer, over a fake stream ---------------------------------------------------------


class FakeStream:
    """An output stream a test drives by hand: `pull(frames)` runs the callback as the device would
    and returns what it wrote."""

    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.active = False
        self.closed = False

    def start(self) -> None:
        self.active = True

    def stop(self) -> None:
        self.active = False

    def close(self) -> None:
        self.closed = True

    def pull(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 1), dtype=np.int16)
        self.callback(out, frames, None, None)
        return out[:, 0].copy()


def _player(rate: int = 1000) -> tuple[ContinuousPlayer, FakeStream, list[np.ndarray]]:
    played: list[np.ndarray] = []
    streams: list[FakeStream] = []

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        streams.append(FakeStream(callback))
        return streams[-1]

    player = ContinuousPlayer(None, rate, played.append, stream_factory=factory)
    return player, streams[0], played


def test_the_player_plays_what_is_fed_and_silence_between() -> None:
    """One stream, started at once: a fed chunk goes out block by block, each block handed to
    `on_played`; with nothing queued between utterances it plays silence and reports nothing."""
    player, stream, played = _player()
    assert stream.active

    assert not stream.pull(10).any()  # silence before anything is fed
    assert played == []

    player.feed(
        np.arange(1, 51, dtype=np.int16).tobytes()
    )  # 50 ms at 1 kHz: within the ahead
    first = stream.pull(30)
    assert np.array_equal(first, np.arange(1, 31))
    last = stream.pull(30)
    assert np.array_equal(last[:20], np.arange(31, 51)) and not last[20:].any()
    assert [len(b) for b in played] == [30, 30]
    player.drain()  # the utterance is over
    assert not stream.pull(10).any()  # silence again
    assert len(played) == 2


def test_a_gap_inside_an_utterance_is_reported_the_silence_between_is_not() -> None:
    """The TTS stream running late mid-utterance leaves the queue empty: the silence played then is
    reported, so the reference keeps its place against the mic. Once `drain` has returned the
    utterance is over, and the silence until the next one is not reported."""
    player, stream, played = _player()
    player.feed(np.full(20, 3, dtype=np.int16).tobytes())
    stream.pull(20)
    stream.pull(10)  # the stream late: silence, inside the utterance
    player.feed(np.full(20, 4, dtype=np.int16).tobytes())
    stream.pull(20)
    assert [b.tolist() for b in played] == [[3] * 20, [0] * 10, [4] * 20]

    player.drain()
    played.clear()
    stream.pull(10)  # between utterances
    assert played == []


def test_feed_blocks_until_the_queue_is_within_its_lead() -> None:
    """Feeding more than the lead (100 ms) blocks until the device has played the excess, as a
    blocking write would — so a cancelled utterance stops within that much audio."""
    player, stream, _played = _player()
    done = threading.Event()
    worker = threading.Thread(
        target=lambda: (player.feed(np.ones(300, dtype=np.int16).tobytes()), done.set())
    )
    worker.start()
    assert not done.wait(0.2)  # 300 ms queued, 100 ms allowed
    stream.pull(250)
    assert done.wait(2.0)
    worker.join()


def test_drain_waits_for_the_queue_and_keeps_the_stream_open() -> None:
    player, stream, _played = _player()
    player.feed(np.ones(50, dtype=np.int16).tobytes())
    done = threading.Event()
    worker = threading.Thread(target=lambda: (player.drain(), done.set()))
    worker.start()
    assert not done.wait(0.2)
    stream.pull(50)
    assert done.wait(2.0)
    worker.join()
    assert (
        stream.active and not stream.closed
    )  # the next utterance plays on the same stream

    player.close()
    assert not stream.active and stream.closed


def test_a_stream_that_stopped_does_not_hang_the_tts_worker() -> None:
    """A device gone mid-utterance stops the stream on its own: `drain` returns, dropping what was
    queued, instead of waiting forever."""
    player, stream, _played = _player()
    player.feed(np.ones(50, dtype=np.int16).tobytes())
    stream.active = False
    player.drain()  # returns


def test_feed_before_bind_is_dropped_not_raised() -> None:
    # No bind_far_rate() → no player yet; feeding must not crash the TTS worker.
    coordinator = AudioProcessingCoordinator(
        RecordingProcessor(), asr_device=None, tts_device=None
    )
    coordinator.sink.feed(
        b"\x00\x00" * 10
    )  # returns quietly, nothing to assert but no exception


def test_source_declares_the_processors_working_format() -> None:
    """The cleaned mic is 16 kHz mono linear16 whatever the ASR module is fed: the source says so,
    and the ASR engine converts."""
    coordinator, _processor, _player, _capture = _make_coordinator()

    assert cast(Any, coordinator.source).audio_format == AudioFormat(
        sample_rate=16000, channels=1, encoding="linear16"
    )


def test_source_reframes_chunk_into_160_sample_frames_paired_with_reference() -> None:
    """A 1600-sample mic chunk becomes ten 160-sample frames, each paired with the buffered reference
    (real reference while it lasts, silence once exhausted); output preserves chunk length."""
    coordinator, processor, _player, capture = _make_coordinator()

    # Buffer 320 reference samples (two frames' worth) via the sink before the mic chunk arrives.
    reference = np.arange(1, 321, dtype=np.int16)  # 1..320, all non-zero
    coordinator.sink.feed(reference.tobytes())

    near = np.full(1600, 7, dtype=np.int16)

    async def scenario() -> bytes:
        out_queue = coordinator.source.start()
        await capture.push(near.tobytes())
        return await asyncio.wait_for(out_queue.get(), timeout=1.0)

    processed = run(scenario())

    # Ten frames processed, each 160 near samples of value 7.
    assert len(processor.calls) == 1600 // FRAME_SAMPLES == 10
    for near_bytes, _far_bytes in processor.calls:
        frame = np.frombuffer(near_bytes, dtype=np.int16)
        assert frame.tolist() == [7] * FRAME_SAMPLES

    # Far frames: first two are the buffered reference, the remaining eight are silence.
    far_frames = [np.frombuffer(f, dtype=np.int16) for _n, f in processor.calls]
    assert far_frames[0].tolist() == reference[:160].tolist()
    assert far_frames[1].tolist() == reference[160:320].tolist()
    for silent in far_frames[2:]:
        assert silent.tolist() == [0] * FRAME_SAMPLES

    # Passthrough processor → processed output preserves the input chunk length.
    assert len(np.frombuffer(processed, dtype=np.int16)) == 1600


def test_source_buffers_sub_frame_remainder_across_chunks() -> None:
    """A chunk that isn't a multiple of 160 emits only whole frames; the remainder waits for more."""
    coordinator, processor, _player, capture = _make_coordinator()

    async def scenario() -> tuple[int, int]:
        out_queue = coordinator.source.start()
        await capture.push(
            np.zeros(200, dtype=np.int16).tobytes()
        )  # 200 = 1 frame + 40 leftover
        first = await asyncio.wait_for(out_queue.get(), timeout=1.0)
        await capture.push(
            np.zeros(120, dtype=np.int16).tobytes()
        )  # 40 + 120 = 160 → 1 more frame
        second = await asyncio.wait_for(out_queue.get(), timeout=1.0)
        return len(first), len(second)

    first_len, second_len = run(scenario())
    assert len(processor.calls) == 2  # exactly two whole frames across the two chunks
    assert first_len == FRAME_SAMPLES * 2  # 160 samples → 320 bytes
    assert second_len == FRAME_SAMPLES * 2


def test_a_failing_processor_is_reported_as_the_capture_error_and_a_restart_clears_it() -> (
    None
):
    """A processor that raises ends the pump: nothing reaches the engine any more, which the
    coordinator says through `capture_error` rather than leaving a mic that reads as live. Starting
    the source again clears it and delivers."""
    coordinator, processor, _player, capture = _make_coordinator()
    chunk = np.zeros(FRAME_SAMPLES, dtype=np.int16).tobytes()
    healthy = processor.process

    def boom(_near: bytes, _far: bytes) -> bytes:
        raise RuntimeError("native processor crashed")

    async def scenario() -> tuple[str | None, bool, str | None, int]:
        out_queue = coordinator.source.start()
        assert coordinator.capture_error is None
        processor.process = boom  # type: ignore[method-assign]
        await capture.push(chunk)
        await asyncio.sleep(0.05)
        failed, delivered = coordinator.capture_error, not out_queue.empty()

        coordinator.source.stop()
        processor.process = healthy  # type: ignore[method-assign]
        out_queue = coordinator.source.start()
        await capture.push(chunk)
        again = await asyncio.wait_for(out_queue.get(), timeout=1.0)
        return failed, delivered, coordinator.capture_error, len(again)

    failed, delivered, after_restart, again_len = run(scenario())
    assert failed == "mic processing failed: native processor crashed"
    assert not delivered
    assert after_restart is None
    assert again_len == FRAME_SAMPLES * 2


def test_a_malformed_mic_chunk_is_a_capture_error() -> None:
    """An odd number of bytes is not int16 audio: the pump stops and says why."""
    coordinator, _processor, _player, capture = _make_coordinator()

    async def scenario() -> str | None:
        coordinator.source.start()
        await capture.push(b"\x00\x00\x00")
        await asyncio.sleep(0.05)
        return coordinator.capture_error

    error = run(scenario())
    assert error is not None and error.startswith("mic processing failed:")


def test_a_stalled_engine_loses_the_oldest_audio_not_memory() -> None:
    """With nobody draining it, the processed queue stays at its bound and keeps the newest
    chunks: stale speech is dropped, the pump goes on."""
    processor = RecordingProcessor()
    capture = ScriptedCapture()
    coordinator = AudioProcessingCoordinator(
        processor,
        asr_device=None,
        tts_device=None,
        capture_factory=lambda _dev, _loop, _fmt: capture,
        out_maxsize=3,
    )

    async def scenario() -> list[int]:
        out_queue = coordinator.source.start()
        for value in range(1, 7):  # six chunks into a queue of three
            await capture.push(np.full(FRAME_SAMPLES, value, dtype=np.int16).tobytes())
        await asyncio.sleep(0.05)
        kept = []
        while not out_queue.empty():
            kept.append(int(np.frombuffer(out_queue.get_nowait(), dtype=np.int16)[0]))
        return kept

    assert run(scenario()) == [4, 5, 6]
    assert coordinator.capture_error is None


def test_source_stop_stops_capture() -> None:
    coordinator, _processor, _player, capture = _make_coordinator()

    async def scenario() -> None:
        coordinator.source.start()
        coordinator.source.stop()

    run(scenario())
    assert capture.stopped


# --- WebRTC backend (skips without the optional dependency) ----------------------------------------


def test_webrtc_reduces_echo() -> None:
    pytest.importorskip("aec_audio_processing")
    from wica_interaction.embodiments.computer.audio_processing import (
        WebRtcAudioProcessor,
    )

    processor = WebRtcAudioProcessor(echo_cancellation=True, stream_delay_ms=0)
    sr = 16000
    n = sr * 4
    t = np.arange(n) / sr
    rng = np.random.default_rng(0)
    far = (
        (0.5 * np.sin(2 * np.pi * 320 * t) + 0.2 * rng.standard_normal(n)) * 20000
    ).astype(np.int16)
    delay = int(0.03 * sr)
    echo = np.zeros(n, dtype=np.float32)
    echo[delay:] = 0.5 * far[: n - delay]
    near = echo.astype(np.int16)

    out_frames = []
    for i in range(0, n - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        cleaned = processor.process(
            near[i : i + FRAME_SAMPLES].tobytes(), far[i : i + FRAME_SAMPLES].tobytes()
        )
        out_frames.append(np.frombuffer(cleaned, dtype=np.int16))
    out = np.concatenate(out_frames)

    # Measure steady-state (last second), after the adaptive filter has converged.
    w = sr
    erle = 20.0 * np.log10(_rms(near[-w:]) / max(_rms(out[-w:]), 1e-9))
    assert erle > 6.0, f"expected meaningful echo reduction, got {erle:.1f} dB"


def test_the_echo_stays_cancelled_after_the_voice_runs_dry() -> None:
    """The whole path over the real canceller: the TTS stream runs late twice mid-answer, so the
    player plays silence; the mic hears the room's delayed echo of what actually went out. With the
    gaps in the reference the canceller keeps its alignment, and the echo after them is removed as
    well as before (left out, everything after a gap paired early and the echo came through)."""
    pytest.importorskip("aec_audio_processing")
    from wica_interaction.embodiments.computer.audio_processing import (
        WebRtcAudioProcessor,
    )

    sr = 16000
    rng = np.random.default_rng(0)
    t = np.arange(sr * 6) / sr
    # A voice-like signal: noise shaped by a slow syllable envelope.
    envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 3 * t) ** 2
    voice = (rng.standard_normal(len(t)) * envelope * 6000).astype(np.int16)

    streams: list[FakeStream] = []
    capture = ScriptedCapture()

    def make_player(_dev: Any, rate: int, on_played: Any) -> ContinuousPlayer:
        return ContinuousPlayer(
            None,
            rate,
            on_played,
            stream_factory=lambda _d, _r, cb: (
                streams.append(FakeStream(cb)) or streams[-1]
            ),
        )

    coordinator = AudioProcessingCoordinator(
        WebRtcAudioProcessor(echo_cancellation=True),
        asr_device=None,
        tts_device=None,
        resampler_factory=lambda _src_rate: _IdentityResampler(),
        player_factory=make_player,
        capture_factory=lambda _dev, _loop, _fmt: capture,
    )
    coordinator.bind_far_rate(sr)
    player = cast(Any, coordinator)._player

    # The voice in 100 ms chunks, the stream late five times (20 to 60 ms of silence).
    block, delay = 160, int(0.09 * sr)
    late_after = {8: 320, 16: 480, 24: 640, 32: 800, 40: 960}
    room = np.zeros(
        delay, dtype=np.float32
    )  # what the mic hears: the echo, 90 ms behind
    cleaned: list[np.ndarray] = []
    heard: list[np.ndarray] = []
    pending: list[np.ndarray] = []

    async def scenario() -> None:
        out_queue = coordinator.source.start()
        nonlocal room
        for i, start in enumerate(range(0, len(voice), sr // 10)):
            player.feed(voice[start : start + sr // 10].tobytes())
            gap = late_after.get(i, 0)
            pulled = [streams[0].pull(block) for _ in range((sr // 10 + gap) // block)]
            played = np.concatenate(pulled).astype(np.float32)
            room = np.concatenate([room, played * 0.3])
            near = room[: len(played)]
            room = room[len(played) :]
            # The mic's own buffering: it delivers each chunk a round late, so the reference
            # (taken as it plays) is ahead of the mic, as on a real device.
            pending.append(near.astype(np.int16))
            if len(pending) > 1:
                chunk = pending.pop(0)
                heard.append(chunk)
                await capture.push(chunk.tobytes())
                cleaned.append(np.frombuffer(await out_queue.get(), dtype=np.int16))
        coordinator.source.stop()

    run(scenario())
    out, mic = np.concatenate(cleaned), np.concatenate(heard)
    # Every half second from the first gap on: the echo is removed throughout, the worst moment
    # included (left out of the reference, the gaps let it through at 12 to 16 dB).
    half = sr // 2
    removed = [
        20.0 * np.log10(_rms(mic[i : i + half]) / max(_rms(out[i : i + half]), 1e-9))
        for i in range(sr, len(out) - half + 1, half)
    ]
    assert min(removed) > 17.0, (
        f"echo came through after a gap: {min(removed):.1f} dB removed"
    )


def test_webrtc_preserves_near_speech_with_silent_far() -> None:
    pytest.importorskip("aec_audio_processing")
    from wica_interaction.embodiments.computer.audio_processing import (
        WebRtcAudioProcessor,
    )

    processor = WebRtcAudioProcessor(echo_cancellation=True, stream_delay_ms=0)
    sr = 16000
    n = sr * 2
    t = np.arange(n) / sr
    near = (0.4 * np.sin(2 * np.pi * 220 * t) * 20000).astype(np.int16)
    silence = np.zeros(FRAME_SAMPLES, dtype=np.int16).tobytes()

    out_frames = []
    for i in range(0, n - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        cleaned = processor.process(near[i : i + FRAME_SAMPLES].tobytes(), silence)
        out_frames.append(np.frombuffer(cleaned, dtype=np.int16))
    out = np.concatenate(out_frames)

    # With no far-end to cancel, near-end speech must survive largely intact.
    assert _rms(out[sr // 2 :]) > 0.5 * _rms(near[sr // 2 : len(out)])


def test_webrtc_noise_suppression_only_attenuates_stationary_noise() -> None:
    """Noise suppression works without echo cancellation: stationary noise on the near-end (no
    far-end reference) is attenuated."""
    pytest.importorskip("aec_audio_processing")
    from wica_interaction.embodiments.computer.audio_processing import (
        WebRtcAudioProcessor,
    )

    processor = WebRtcAudioProcessor(
        echo_cancellation=False, noise_suppression=True, ns_level=3
    )
    sr = 16000
    n = sr * 4
    rng = np.random.default_rng(1)
    near = (rng.standard_normal(n) * 6000).astype(
        np.int16
    )  # stationary broadband noise
    silence = np.zeros(FRAME_SAMPLES, dtype=np.int16).tobytes()

    out_frames = []
    for i in range(0, n - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        cleaned = processor.process(near[i : i + FRAME_SAMPLES].tobytes(), silence)
        out_frames.append(np.frombuffer(cleaned, dtype=np.int16))
    out = np.concatenate(out_frames)

    # After the suppressor has learned the noise floor, the tail should be quieter than the input.
    w = sr
    assert _rms(out[-w:]) < 0.9 * _rms(near[-w:]), (
        f"NS did not attenuate noise: in {_rms(near[-w:]):.0f} -> out {_rms(out[-w:]):.0f}"
    )


# --- The `audio_processing` config section (specs/audio-processing.md, "Configuration") --------


def _load_with(tmp_path: Path, section: object | None) -> ComputerConfig:
    """Load a valid computer file whose body carries *section* as its `audio_processing`."""
    body_config: dict[str, Any] = {}
    if section is not None:
        body_config["audio_processing"] = section
    config: dict[str, Any] = {
        "wica": {
            "agent": {
                "provider": "anthropic",
                "model": "claude-sonnet-5",
            }
        },
        "embodiments": {"computer": {"type": "computer", "config": body_config}},
        "capabilities": {
            "hearing": {
                "type": "hearing",
                "config": {"module": {"type": "deepgram-v2"}},
            }
        },
        "activated": {
            "embodiment": {
                "name": "computer",
                "devices": ["microphone", "speaker"],
                "capabilities": [],
            },
            "capabilities": ["hearing"],
        },
    }
    path = tmp_path / "app.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    loaded = WicaInteractionConfig.from_json_file(str(path)).body
    assert isinstance(loaded, ComputerConfig)
    return loaded


def test_audio_processing_absent_defaults_to_disabled(tmp_path: Path) -> None:
    cfg = _load_with(tmp_path, None)
    assert cfg.audio_processing == AudioProcessingConfig()
    assert not cfg.audio_processing.any_enabled


def test_audio_processing_parses_both_features(tmp_path: Path) -> None:
    cfg = _load_with(
        tmp_path,
        {
            "echo_cancellation": {"enabled": True, "stream_delay_ms": 60},
            "noise_suppression": {"enabled": True, "level": 3},
        },
    )
    assert cfg.audio_processing == AudioProcessingConfig(
        echo_cancellation=EchoCancellationConfig(enabled=True, stream_delay_ms=60),
        noise_suppression=NoiseSuppressionConfig(enabled=True, level=3),
    )
    assert cfg.audio_processing.any_enabled


def test_audio_processing_partial_sections_keep_defaults(tmp_path: Path) -> None:
    # Noise suppression enabled alone: echo cancellation and the ns level keep their defaults, and
    # `any_enabled` is still true (the mic is routed through the processor, the sink is not wired).
    cfg = _load_with(tmp_path, {"noise_suppression": {"enabled": True}})
    assert cfg.audio_processing.echo_cancellation == EchoCancellationConfig(
        enabled=False
    )
    assert cfg.audio_processing.noise_suppression == NoiseSuppressionConfig(
        enabled=True, level=2
    )
    assert cfg.audio_processing.any_enabled


def test_audio_processing_not_an_object_raises(tmp_path: Path) -> None:
    with pytest.raises(
        ValueError, match="section 'audio_processing' must be an object"
    ):
        _load_with(tmp_path, "on")


def test_audio_processing_wrong_type_raises(tmp_path: Path) -> None:
    with pytest.raises(
        ValueError,
        match="'audio_processing.echo_cancellation.stream_delay_ms' must be a int",
    ):
        _load_with(tmp_path, {"echo_cancellation": {"stream_delay_ms": "soon"}})


def test_audio_processing_rejects_bool_for_int_field(tmp_path: Path) -> None:
    # bool is an int subclass; stream_delay_ms must not silently accept True/False.
    with pytest.raises(
        ValueError,
        match="'audio_processing.echo_cancellation.stream_delay_ms' must be a int",
    ):
        _load_with(tmp_path, {"echo_cancellation": {"stream_delay_ms": True}})


def test_audio_processing_ns_level_out_of_range_raises(tmp_path: Path) -> None:
    with pytest.raises(
        ValueError, match="'audio_processing.noise_suppression.level' must be 0-3"
    ):
        _load_with(tmp_path, {"noise_suppression": {"level": 5}})


def test_a_misspelt_feature_is_rejected_not_read_as_off(tmp_path: Path) -> None:
    """The costly typo: `echo_cancelation` would otherwise load as "echo cancellation off", and the
    assistant would start answering its own voice with nothing on screen to say why."""
    with pytest.raises(ValueError, match="unknown key.*'echo_cancelation'"):
        _load_with(tmp_path, {"echo_cancelation": {"enabled": True}})


@pytest.mark.parametrize(
    ("section", "offender"),
    [
        ({"echo_cancellation": {"enabled": True, "delay_ms": 50}}, "delay_ms"),
        ({"noise_suppression": {"enable": True}}, "enable"),
    ],
)
def test_an_unknown_key_inside_a_feature_is_rejected(
    tmp_path: Path, section: dict[str, Any], offender: str
) -> None:
    with pytest.raises(ValueError, match=f"unknown key.*'{offender}'"):
        _load_with(tmp_path, section)


def test_a_feature_that_is_not_an_object_is_rejected(tmp_path: Path) -> None:
    """`"echo_cancellation": false` reads like a switch, but it is not the schema — it must not be
    quietly taken for "all defaults"."""
    with pytest.raises(
        ValueError, match="'audio_processing.echo_cancellation' must be an object"
    ):
        _load_with(tmp_path, {"echo_cancellation": False})


def test_a_null_feature_keeps_its_defaults(tmp_path: Path) -> None:
    cfg = _load_with(tmp_path, {"echo_cancellation": None})
    assert cfg.audio_processing == AudioProcessingConfig()


def _reopening(
    fails: list[bool],
) -> tuple[ContinuousPlayer, list[FakeStream]]:
    """A player whose stream factory raises while *fails* holds ``True`` first."""
    streams: list[FakeStream] = []

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        if fails and fails.pop(0):
            raise RuntimeError("no such device")
        streams.append(FakeStream(callback))
        return streams[-1]

    return ContinuousPlayer(None, 1000, lambda _: None, stream_factory=factory), streams


def test_a_stream_that_stopped_on_its_own_is_opened_again_by_the_next_reply() -> None:
    player, streams = _reopening([])
    streams[0].active = False  # unplugged
    chunk = np.arange(1, 51, dtype=np.int16)
    player.feed(chunk.tobytes())
    assert len(streams) == 2 and streams[0].closed and streams[1].active
    assert np.array_equal(streams[1].pull(50), chunk)
    player.close()


def test_a_device_that_cannot_be_opened_again_is_said_and_tried_at_the_next_reply() -> (
    None
):
    player, streams = _reopening([False, True])
    streams[0].active = False
    with pytest.raises(RuntimeError, match="no such device"):
        player.feed(b"\x01\x00")
    player.feed(b"\x01\x00")
    assert streams[-1].pull(1).tolist() == [1]
    player.close()


def test_a_discard_silences_the_stream_from_the_next_block() -> None:
    player, stream, _played = _player()
    player.feed(np.ones(80, dtype=np.int16).tobytes())
    assert stream.pull(20).all()
    player.discard()
    assert not stream.pull(20).any()
    player.close()


def test_the_devices_stream_asks_for_blocks_of_20_ms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Left to PortAudio they can be under a millisecond, which a Python callback cannot follow."""
    asked: dict[str, Any] = {}

    class _Stream(FakeStream):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(kwargs["callback"])
            asked.update(kwargs)

    monkeypatch.setitem(
        sys.modules, "sounddevice", types.SimpleNamespace(OutputStream=_Stream)
    )
    player = ContinuousPlayer(None, 24000, lambda _: None)
    assert asked["blocksize"] / asked["samplerate"] == pytest.approx(0.02)
    player.close()


def test_a_stream_opened_again_while_the_app_closes_does_not_outlive_it() -> None:
    streams: list[FakeStream] = []
    opening, go = threading.Event(), threading.Event()

    def factory(_device: Any, _rate: int, callback: Any) -> FakeStream:
        if streams:
            opening.set()
            go.wait(5)
        streams.append(FakeStream(callback))
        return streams[-1]

    player = ContinuousPlayer(None, 1000, lambda _: None, stream_factory=factory)
    streams[0].active = False
    feeding = threading.Thread(target=player.feed, args=(b"\x01\x00",))
    feeding.start()
    assert opening.wait(3)
    player.close()
    go.set()
    feeding.join(3)
    assert not feeding.is_alive()
    assert [(s.active, s.closed) for s in streams] == [(False, True)] * 2
