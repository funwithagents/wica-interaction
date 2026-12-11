"""Functional tests for the computer embodiment (specs/computer-embodiment.md, "Testing").

Deterministic: no audio device, no camera, no provider. The voice runs over an injected fake
`TTSEngine`, the audio-processing wiring over a fake coordinator injected through the
`coordinator_factory` seam, and the webcam over a fake `OpenCVSource`.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Coroutine
from typing import Any, cast

import numpy as np
import pytest
import tts_engine.utterance as tts_utterance
from asr_engine.config import ASREngineConfig
from tts_engine.config import ConfigError as TTSConfigError
from tts_engine.config import TTSEngineConfig
from tts_engine.engine import TTSEngine
from vision_modules import FrameSource
from wica.text_output import output_signature

import wica_interaction.computer.embodiment as embodiment_module
from tests.computer.fakes import FakeCoordinator, FakeOpenCVSource, FakeTTSEngine
from tests.fakes import utterance
from wica_interaction import latency
from wica_interaction.computer.audio_processing import AudioProcessingCoordinator
from wica_interaction.computer.config import (
    AudioProcessingConfig,
    CameraConfig,
    ComputerConfig,
    EchoCancellationConfig,
    NoiseSuppressionConfig,
)
from wica_interaction.computer.embodiment import ComputerEmbodiment, WebcamSource
from wica_interaction.config import AppConfig

_FRAME = np.full((4, 4, 3), 200, dtype=np.uint8)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _config(
    *, aec: bool = False, ns: bool = False, camera: int | str = 0, tts: bool = True
) -> ComputerConfig:
    """A ComputerConfig whose ASR section reads an input device, the one the processor opens.
    `tts=False` is a file with no `tts` section."""
    return ComputerConfig(
        app=AppConfig(
            wica=cast(Any, None),
            asr_engine=ASREngineConfig.from_dict(
                {
                    "module": {"type": "deepgram-v2"},
                    "audio_source": {"type": "input-device", "device": None},
                }
            ),
        ),
        tts_engine=(
            TTSEngineConfig.from_dict({"module": {"type": "elevenlabs"}})
            if tts
            else None
        ),
        audio_processing=AudioProcessingConfig(
            echo_cancellation=EchoCancellationConfig(enabled=aec),
            noise_suppression=NoiseSuppressionConfig(enabled=ns),
        ),
        camera=CameraConfig(device=camera),
    )


def _entered(
    config: ComputerConfig,
    *,
    engine: FakeTTSEngine | None = None,
    factory: Any = None,
) -> ComputerEmbodiment:
    """Construct the embodiment and enter it on a throwaway loop, as build_system does. A config
    with no `tts` section gets no fake engine either: nothing is injected, as in the real app."""
    if engine is None and config.tts_engine is not None:
        engine = FakeTTSEngine()
    embodiment = ComputerEmbodiment(
        config,
        tts_engine=cast(TTSEngine, engine) if engine is not None else None,
        **({"coordinator_factory": factory} if factory is not None else {}),
    )
    run(embodiment.enter())
    return embodiment


# --- enter() and the protocol members ------------------------------------------------------------


def test_with_processing_off_the_voice_is_wired_and_the_mic_is_the_engines_own() -> (
    None
):
    """The default: no coordinator, so the ASR engine opens its own capture (`mic is None`) and the
    TTS engine gets no sink."""
    engine = FakeTTSEngine()
    embodiment = _entered(_config(), engine=engine)

    assert embodiment.voice is not None
    assert embodiment.mic is None
    assert embodiment.mic_error is None
    assert embodiment.commands() == ()  # nothing to act with
    assert embodiment.prompt_addendum == ""
    assert embodiment.missing == []


def test_echo_cancellation_wires_the_sink_the_source_and_binds_the_far_rate() -> None:
    """AEC on: the coordinator's source is the mic, its sink taps the engine's playback, and the
    far rate is bound with the module's own rate — the two-step specs/audio-processing.md
    describes."""
    coordinator = FakeCoordinator()
    built: list[Any] = []

    def factory(config: ComputerConfig) -> AudioProcessingCoordinator:
        built.append(config)
        return cast(AudioProcessingCoordinator, coordinator)

    # No injected engine: the embodiment must build one *with the sink*, so a recording double
    # stands in for the real TTSEngine constructor.
    engines: list[FakeTTSEngine] = []

    class _Embodiment(ComputerEmbodiment):
        pass

    embodiment = _Embodiment(
        _config(aec=True),
        tts_engine=None,
        coordinator_factory=factory,
    )
    # Patch the constructor the embodiment calls, recording the sink it was handed.
    import wica_interaction.computer.embodiment as module

    original = module.TTSEngine
    module.TTSEngine = lambda _c, *, sink=None: (
        engines.append(  # type: ignore[assignment]
            FakeTTSEngine(sink=sink)
        )
        or engines[-1]
    )
    try:
        run(embodiment.enter())
    finally:
        module.TTSEngine = original  # type: ignore[assignment]

    assert built == [embodiment._config]  # pyright: ignore[reportPrivateUsage]
    assert embodiment.mic is coordinator.source
    assert engines[0].sink is coordinator.sink
    assert coordinator.bound == [FakeTTSEngine.sample_rate]
    assert embodiment.missing == []


def test_noise_suppression_only_wires_the_source_but_no_sink() -> None:
    """NS on, AEC off: the mic is processed, but there is no playback reference to tap and no rate
    to bind."""
    coordinator = FakeCoordinator()
    engine = FakeTTSEngine()
    embodiment = _entered(
        _config(ns=True),
        engine=engine,
        factory=lambda _c: cast(AudioProcessingCoordinator, coordinator),
    )

    assert embodiment.mic is coordinator.source  # the mic is processed …
    assert coordinator.bound == []  # … but nothing binds the far rate


def test_a_failing_coordinator_degrades_to_direct_wiring() -> None:
    """A missing dependency is one `missing` line: no coordinator, the mic goes straight to ASR, and
    the voice still works."""

    def boom(_config: ComputerConfig) -> AudioProcessingCoordinator:
        raise ImportError("No module named 'aec_audio_processing'")

    engine = FakeTTSEngine()
    embodiment = _entered(_config(aec=True), engine=engine, factory=boom)

    assert any(
        m.startswith("Audio processing:") and "aec_audio_processing" in m
        for m in embodiment.missing
    )
    assert embodiment.mic is None  # degraded to the engine's own capture
    assert embodiment.voice is not None  # the voice is unaffected
    assert run(embodiment.say(utterance("hello"))) == "OK"


def test_an_unforeseen_processing_build_failure_costs_the_processing_alone() -> None:
    """Not one of the foreseen causes: whatever a native audio dependency raises while the
    coordinator is built is still an `Audio processing: …` line — never the whole body, which
    `build_system` would otherwise drop."""

    def boom(_config: ComputerConfig) -> AudioProcessingCoordinator:
        raise OSError("PortAudio library not found")

    embodiment = _entered(_config(aec=True), engine=FakeTTSEngine(), factory=boom)

    assert embodiment.missing == ["Audio processing: PortAudio library not found"]
    assert embodiment.mic is None
    assert run(embodiment.say(utterance("hello"))) == "OK"


def test_mic_error_is_the_coordinators_capture_error() -> None:
    """The processed mic's health reaches the ASR line: `mic_error` is what the coordinator
    reports, as it changes."""
    coordinator = FakeCoordinator()
    embodiment = _entered(
        _config(aec=True),
        engine=FakeTTSEngine(),
        factory=lambda _config: cast(AudioProcessingCoordinator, coordinator),
    )

    assert embodiment.mic_error is None
    coordinator.capture_error = "mic processing failed: boom"
    assert embodiment.mic_error == "mic processing failed: boom"


def test_a_device_format_the_processor_cannot_capture_degrades_the_processing() -> None:
    """The processor opens the microphone itself, at its own 16 kHz. A format asked for the device
    is one the real `build_coordinator` refuses rather than ignores; that `RuntimeError` is a
    `missing` line, not a failed body, and the engine then opens the device as configured."""
    config = _config(aec=True)
    config.app.asr_engine = ASREngineConfig.from_dict(
        {
            "module": {"type": "deepgram-v2"},
            "audio_source": {
                "type": "input-device",
                "audio_format": {"sample_rate": 48000},
            },
        }
    )
    embodiment = _entered(config)  # the default factory: the real build_coordinator

    assert any(
        m.startswith("Audio processing:") and "16 kHz mono linear16" in m
        for m in embodiment.missing
    )
    assert embodiment.mic is None
    assert embodiment.voice is not None


def test_a_source_that_is_not_a_device_degrades_the_processing() -> None:
    """Audio processing cleans a microphone it opens. With a file as the ASR's source there is
    none: the processing is reported missing and the engine plays the file, not silently a mic."""
    config = _config(aec=True)
    config.app.asr_engine = ASREngineConfig.from_dict(
        {
            "module": {"type": "deepgram-v2"},
            "audio_source": {"type": "file", "audio_file": "speech.wav"},
        }
    )
    embodiment = _entered(config)

    assert any(
        m.startswith("Audio processing:") and "'input-device'" in m and "'file'" in m
        for m in embodiment.missing
    )
    assert embodiment.mic is None


@pytest.mark.parametrize(
    "failure",
    [
        TTSConfigError("ELEVENLABS_API_KEY is not set"),
        ImportError("no sdk"),
        # Not a config or import error: whatever a provider's constructor raises (a local model
        # that fails to load) must still cost the voice alone, never the whole body.
        RuntimeError("model weights could not be loaded"),
    ],
)
def test_a_failed_voice_build_leaves_the_body_up_with_a_say_that_reports_it(
    failure: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key unset, a provider extra absent or any other build failure degrades to `TTS: …` — and
    the voice keeps the robot's contract: `say` stays wired (the persona says "speak through `say`")
    and answers with the TTS error, so the model sees why nothing was heard. The rest of the body
    (its mic, its camera) is untouched."""

    def boom(_config: Any, *, sink: Any = None) -> Any:
        raise failure

    monkeypatch.setattr(embodiment_module, "TTSEngine", boom)
    embodiment = ComputerEmbodiment(_config())
    run(embodiment.enter())

    assert any(m.startswith("TTS:") and str(failure) in m for m in embodiment.missing)
    assert embodiment.voice == embodiment.say  # still wired as the output Command
    assert run(embodiment.say(utterance("hello"))) == f"TTS error: {failure}"
    assert embodiment.camera(fps=5.0) is not None  # the camera does not need the voice


def test_exit_without_processing_releases_nothing_and_never_raises() -> None:
    """With no coordinator there is no voice stream of the app's own to close."""
    embodiment = _entered(_config())
    run(embodiment.exit())  # must not raise


def test_exit_closes_the_coordinators_voice_stream() -> None:
    """The coordinator's player keeps one stream open for the app's lifetime; `exit()` closes it
    (specs/audio-processing.md, "Teardown")."""
    coordinator = FakeCoordinator()
    embodiment = _entered(_config(ns=True), factory=lambda _c: cast(Any, coordinator))
    run(embodiment.exit())
    assert coordinator.closed == 1


# --- say ------------------------------------------------------------------------------------------


def test_say_speaks_through_the_engine_and_returns_ok() -> None:
    engine = FakeTTSEngine()
    embodiment = _entered(_config(), engine=engine)

    assert run(embodiment.say(utterance("hello", " there"))) == "OK"
    assert engine.said == ["hello there"]


def test_the_voice_is_a_streaming_output_command() -> None:
    """WICA reads the voice's signature to decide how to hand it the text: an `OutputStream`
    annotation is what makes it call the voice at the tag's first words instead of at its end."""
    embodiment = _entered(_config(), engine=FakeTTSEngine())
    assert embodiment.voice is not None
    assert output_signature(embodiment.voice).streams


def test_say_starts_speaking_before_the_tag_closes() -> None:
    """The voice streams: the engine has the first words while the model is still writing the
    rest, and `say` returns only once the whole utterance was spoken."""
    engine = FakeTTSEngine()
    embodiment = _entered(_config(), engine=engine)

    async def scenario() -> tuple[list[str], bool, str]:
        text = utterance("Hello,", close=False)
        speaking = asyncio.create_task(embodiment.say(text))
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
    embodiment = _entered(_config(), engine=engine)

    assert (
        run(embodiment.say(utterance(*pieces))) == "TTS error: text must not be empty"
    )
    assert engine.said == []


def test_the_engine_receives_the_cleaned_text() -> None:
    """What the model wrote reaches the engine as sayable text: the ellipsis run collapsed, the
    blank lines and leading whitespace gone (specs/embodiment.md, "What reaches a TTS is
    sayable")."""
    engine = FakeTTSEngine()
    embodiment = _entered(_config(), engine=engine)

    assert run(embodiment.say(utterance(" ", "Sorry… ", "… \n we", " …\n"))) == "OK"
    assert engine.said == ["Sorry… we…"]


def test_a_synthesis_failure_is_mapped_not_raised() -> None:
    engine = FakeTTSEngine(raise_message="voice unavailable")
    embodiment = _entered(_config(), engine=engine)

    result = run(embodiment.say(utterance("hi")))

    assert result == "TTS error: voice unavailable"
    assert engine.said == ["hi"]  # it did attempt to speak before failing


# --- camera(): the webcam behind a StreamFeed ----------------------------------------------------


def test_camera_is_the_webcam_behind_a_stream_feed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`camera(fps=…)` hands the gesture input a feed: `open()` opens the device (through the
    module's provider), frames then publish at the paced rate, `close()` releases the device, and
    `capture_error` is the webcam's own (an unopenable device shows through it)."""
    inner = FakeOpenCVSource(_FRAME)
    monkeypatch.setattr(embodiment_module, "OpenCVSource", lambda _device: inner)
    embodiment = _entered(_config(camera=2), engine=FakeTTSEngine())
    feed = embodiment.camera(fps=100.0)
    assert inner.opens == 0  # nothing opened until the gesture input opens the feed
    assert feed.latest() is None and feed.capture_error is None
    feed.open()
    try:
        assert inner.opens == 1
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and feed.published_count < 3:
            time.sleep(0.005)
        assert feed.published_count >= 3
        frame = feed.latest()
        assert frame is not None and frame.image is _FRAME
    finally:
        feed.close()
    # Released, and not left open: a poll racing the close may open the device once more, and then
    # closes it again, so every open has its close.
    assert inner.closes >= 1 and inner.closes == inner.opens

    # An unopenable device: the webcam's error is the feed's, and open() does not raise.
    inner.raise_on_open = "device 2 not found"
    failing = embodiment.camera(fps=100.0)
    failing.open()
    try:
        assert failing.capture_error is not None
        assert "device 2 not found" in failing.capture_error
    finally:
        failing.close()


def test_the_page_sees_the_webcam_the_gesture_input_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`view()` shows nothing until vision built and opened the webcam; then its newest frame, as
    the page shows it: RGB, mirrored like a selfie, a copy — no device of its own."""
    # A frame whose every pixel says where it came from: blue rising left to right, red constant.
    image = np.zeros((4, 6, 3), dtype=np.uint8)
    image[:, :, 0] = np.arange(6) * 40  # B, by column
    image[:, :, 2] = 7  # R
    inner = FakeOpenCVSource(image)
    monkeypatch.setattr(embodiment_module, "OpenCVSource", lambda _device: inner)
    embodiment = _entered(_config(), engine=FakeTTSEngine())
    assert embodiment.view().frame is None  # vision off: no webcam at all
    feed = embodiment.camera(fps=100.0)
    assert embodiment.view().frame is None  # built, not opened
    feed.open()
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and embodiment.view().frame is None:
            time.sleep(0.005)
        frame = embodiment.view().frame
        assert frame is not None
        assert frame.shape == image.shape
        assert (frame[:, :, 0] == 7).all()  # RGB: red first
        # Mirrored: the device's rightmost column shows on the left.
        assert list(frame[0, :, 2]) == [200, 160, 120, 80, 40, 0]
        assert inner.opens == 1  # the gesture input's device, not one of the page's
        assert embodiment.view().status == ""
    finally:
        feed.close()


# --- WebcamSource ---------------------------------------------------------------------------------


def _webcam(inner: FakeOpenCVSource, *, fps: float = 100.0) -> WebcamSource:
    return WebcamSource(0, fps=fps, opener=lambda _device: cast(FrameSource, inner))


def test_webcam_reads_frames_and_paces_them_to_fps() -> None:
    inner = FakeOpenCVSource(_FRAME)
    source = _webcam(inner, fps=50.0)
    source.open()
    try:
        assert source.fps() == 50.0  # the protocol's nominal rate is the poll rate
        t0 = time.monotonic()
        for _ in range(6):
            assert source.read() is _FRAME
        elapsed = time.monotonic() - t0
        assert (
            elapsed >= 5 * 0.02 * 0.9
        )  # 6 reads span at least 5 intervals (with slack)
        assert inner.opens == 1  # opened once, not per read
    finally:
        source.close()


def test_webcam_waits_before_it_reads_so_the_frame_is_fresh() -> None:
    """The interval is waited out before the device is polled, not after: the first read returns
    at once, and the second returns what the device holds when the interval ends, not a frame
    captured at its start and held back."""
    inner = FakeOpenCVSource(_FRAME)
    source = _webcam(inner, fps=2.0)  # a 0.5 s interval
    later = np.full_like(_FRAME, 7)
    source.open()
    try:
        t0 = time.monotonic()
        assert source.read() is _FRAME
        assert time.monotonic() - t0 < 0.25  # the first frame is not paced
        threading.Timer(0.1, lambda: setattr(inner, "frame", later)).start()
        assert source.read() is later  # captured at the end of the interval
        assert time.monotonic() - t0 >= 0.5 * 0.9
    finally:
        source.close()


def test_a_device_that_cannot_be_opened_is_visible_and_heals() -> None:
    """An unplugged webcam shows on the Vision line and keeps retrying at the poll rate; `open()`
    never raises, and a later success clears the error."""
    inner = FakeOpenCVSource(_FRAME)
    inner.raise_on_open = "device 0 not found"
    source = _webcam(inner)

    source.open()  # must not raise
    assert source.capture_error is not None
    assert "camera open failed" in source.capture_error
    assert "device 0 not found" in source.capture_error

    threading.Timer(0.05, lambda: setattr(inner, "raise_on_open", None)).start()
    try:
        frame = source.read()  # blocks through the failed opens, returns once it works
        assert frame is _FRAME
        assert source.capture_error is None  # cleared by the success
        assert inner.opens > 1  # it kept retrying the open
    finally:
        source.close()


def test_a_failing_read_is_recorded_and_retried() -> None:
    inner = FakeOpenCVSource(_FRAME)
    source = _webcam(inner)
    source.open()
    try:
        inner.raise_on_read = "device disappeared"
        threading.Timer(0.05, lambda: setattr(inner, "raise_on_read", None)).start()
        assert source.read() is _FRAME  # it polled through the failure
        assert source.capture_error is None
    finally:
        source.close()


def test_a_missing_frame_is_not_the_end_of_the_stream() -> None:
    """The provider ends for good on a `None`, so "nothing yet" must wait and poll again."""
    inner = FakeOpenCVSource(_FRAME)
    inner.frame = None
    source = _webcam(inner)
    source.open()
    threading.Timer(0.05, lambda: setattr(inner, "frame", _FRAME)).start()
    try:
        assert source.read() is _FRAME
        assert inner.reads >= 2
        assert inner.opens == 1  # a device warming up is polled, not reopened
    finally:
        source.close()


def test_a_stream_that_ended_is_reopened_in_the_same_poll() -> None:
    """OpenCV reads an image file once and then returns no frame without raising: the source
    reopens it within the poll, so the file loops with no gap and no error."""
    inner = FakeOpenCVSource(_FRAME)
    inner.frames_per_open = 1
    source = _webcam(inner)
    source.open()
    try:
        for _ in range(4):
            assert source.read() is _FRAME
        assert source.capture_error is None
        assert inner.opens == 4  # one per frame
        assert inner.closes == 3  # each ended stream released before its reopen
    finally:
        source.close()


def test_a_stream_that_ended_and_cannot_be_reopened_is_visible() -> None:
    """A webcam unplugged mid-stream: OpenCV stops returning frames and the reopen fails, so the
    Vision line says so instead of going silent with a clean status."""
    inner = FakeOpenCVSource(_FRAME)
    inner.frames_per_open = 1
    source = _webcam(inner)
    source.open()
    try:
        assert source.read() is _FRAME
        inner.raise_on_open = "device 0 not found"
        frames: list[np.ndarray | None] = []
        reader = threading.Thread(target=lambda: frames.append(source.read()))
        reader.start()  # the stream has ended: the reopen fails, and the poll keeps retrying
        time.sleep(0.05)
        error = source.capture_error
        assert error is not None and "camera open failed" in error
        inner.raise_on_open = None
        reader.join(2.0)
        assert len(frames) == 1 and frames[0] is _FRAME
        assert source.capture_error is None  # healed once the device came back
    finally:
        source.close()


def test_close_unblocks_read_and_releases_the_device() -> None:
    inner = FakeOpenCVSource(_FRAME)
    inner.frame = None
    source = _webcam(inner, fps=1.0)
    source.open()
    threading.Timer(0.05, source.close).start()

    t0 = time.monotonic()
    assert source.read() is None  # only close() makes read() return None
    assert time.monotonic() - t0 < 0.5  # did not wait out the 1 s interval
    assert inner.closes == 1


def test_an_open_that_completes_after_close_is_closed_again() -> None:
    """The retry-open runs on the capture thread while `close()` runs on the main one. When the
    close lands *during* the open it finds nothing to close — so the device the open then yields
    must be released, not kept past the source's life."""
    inner = FakeOpenCVSource()
    source = _webcam(inner)
    real_open = inner.open

    def open_while_closing() -> None:
        real_open()
        source.close()  # teardown arrives while the device is still opening

    inner.open = open_while_closing  # type: ignore[method-assign]
    source.open()

    assert inner.opens == 1
    assert inner.closes == 1  # released, even though close() itself saw it unopened
    assert source.read() is None


def test_a_non_positive_fps_is_rejected() -> None:
    with pytest.raises(ValueError, match="fps must be > 0"):
        WebcamSource(
            0, fps=0.0, opener=lambda _d: cast(FrameSource, FakeOpenCVSource())
        )


# --- No `tts` section: the replies are text on the page ----------------------------------------


def test_without_tts_the_voice_is_a_text_only_say_and_nothing_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file with no `tts` section is a choice, not a failure: no engine is built, no banner
    line is added, and the output Command is still the `say` tag, streaming, answering `OK`."""

    def no_engine(*_args: Any, **_kwargs: Any) -> TTSEngine:
        raise AssertionError("no TTS engine is built without a tts section")

    monkeypatch.setattr(embodiment_module, "TTSEngine", no_engine)
    embodiment = _entered(_config(tts=False))

    assert embodiment.missing == []
    voice = embodiment.voice
    assert voice is not None
    assert voice.__name__ == "say"  # the tag the persona teaches
    assert output_signature(voice).streams
    assert "text" in (voice.__doc__ or "") and "spoken aloud to the user" not in (
        voice.__doc__ or ""
    )  # what the model is taught: read, not heard
    assert run(asyncio.wait_for(voice(utterance("hello", " there")), 2.0)) == "OK"


@pytest.mark.parametrize("pieces", [(), ("",), ("  \n",)])
def test_without_tts_an_empty_tag_is_an_error_that_names_no_tts(
    pieces: tuple[str, ...],
) -> None:
    voice = _entered(_config(tts=False)).voice
    assert voice is not None
    result = run(asyncio.wait_for(voice(utterance(*pieces)), 2.0))
    assert result == "Error: text must not be empty"


def test_without_tts_the_persona_is_told_its_replies_are_read() -> None:
    assert "shown to them as text" in _entered(_config(tts=False)).prompt_addendum
    assert _entered(_config()).prompt_addendum == ""


def test_without_tts_the_text_is_the_effect_so_nothing_is_declared() -> None:
    assert _entered(_config(tts=False)).effects() == {}


def test_without_tts_echo_cancellation_is_off_and_builds_no_coordinator() -> None:
    """Nothing is played, so there is no echo: the coordinator is not built for echo cancellation
    alone, and the mic is the ASR engine's own."""
    built: list[ComputerConfig] = []

    def factory(config: ComputerConfig) -> AudioProcessingCoordinator:
        built.append(config)
        return cast(AudioProcessingCoordinator, FakeCoordinator())

    embodiment = _entered(_config(aec=True, tts=False), factory=factory)

    assert built == []
    assert embodiment.mic is None
    assert embodiment.missing == []


def test_without_tts_noise_suppression_still_processes_the_mic() -> None:
    coordinator = FakeCoordinator()
    embodiment = _entered(
        _config(aec=True, ns=True, tts=False),
        factory=lambda _c: cast(AudioProcessingCoordinator, coordinator),
    )

    assert embodiment.mic is coordinator.source
    assert coordinator.bound == []  # no voice, so no far rate to bind
    assert embodiment.missing == []
    run(embodiment.exit())
    assert coordinator.closed == 1


# --- The latency view's declaration (specs/latency-view.md, "`EffectStart`") --------------------


def test_the_voices_effect_is_the_first_sound_of_the_engines_player() -> None:
    effect = _entered(_config()).effects()["say"]
    assert (effect.span, effect.event) == (
        tts_utterance.SPAN_NAME,
        tts_utterance.EVENT_PLAYBACK_STARTED,
    )
    assert effect.latency_attribute == tts_utterance.ATTR_OUTPUT_LATENCY_SECONDS


def test_with_echo_cancellation_the_effect_is_the_first_audio_on_the_apps_stream() -> (
    None
):
    coordinator = FakeCoordinator()
    embodiment = _entered(
        _config(aec=True),
        factory=lambda _c: cast(AudioProcessingCoordinator, coordinator),
    )
    effect = embodiment.effects()["say"]
    assert (effect.span, effect.event) == (
        tts_utterance.SPAN_NAME,
        tts_utterance.EVENT_FIRST_AUDIO,
    )
    assert effect.latency_s == 0.03  # the app's stream's reported latency


def test_the_collectors_queued_flag_reads_the_engines_published_names() -> None:
    assert latency.TTS_UTTERANCE_SPAN == tts_utterance.SPAN_NAME
    assert latency.TTS_ADMITTED_EVENT == tts_utterance.EVENT_ADMITTED
