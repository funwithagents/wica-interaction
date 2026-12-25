"""Functional tests for the computer embodiment (specs/computer-embodiment.md, "Testing").

Deterministic: no audio device, no camera, no provider. The body is devices only: its
audio-processing wiring runs over a fake coordinator injected through the `coordinator_factory`
seam, and its webcam over a fake capture. The voice is the `speech` capability's, tested
with it over these same devices' contract.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Coroutine
from typing import Any, cast

import numpy as np
import pytest

import wica_interaction.embodiments.computer.embodiment as embodiment_module
import wica_interaction.embodiments.computer.microphone as microphone_module
from tests.embodiments.computer.fakes import FakeCapture, FakeCoordinator
from wica_interaction.camera_device import CameraDevice
from wica_interaction.embodiments.computer.audio_processing import (
    AudioProcessingCoordinator,
)
from wica_interaction.embodiments.computer.camera import ComputerCameraDevice
from wica_interaction.embodiments.computer.config import (
    AskedFormat,
    AudioProcessingConfig,
    CameraConfig,
    ComputerConfig,
    EchoCancellationConfig,
    MicrophoneConfig,
    NoiseSuppressionConfig,
    SpeakerConfig,
)
from wica_interaction.embodiments.computer.embodiment import (
    ComputerEmbodiment,
)
from wica_interaction.embodiments.computer.microphone import FileSource
from wica_interaction.microphone_device import AudioFormat, MicrophoneDevice
from wica_interaction.speaker_device import SpeakerDevice

_FRAME = np.full((4, 4, 3), 200, dtype=np.uint8)
_MODULE_FORMAT = AudioFormat(sample_rate=24000, channels=1, encoding="linear16")


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


ALL = ("microphone", "speaker", "camera")


def _config(
    *,
    aec: bool = False,
    ns: bool = False,
    camera: int | str = 0,
    microphone: MicrophoneConfig | None = None,
    devices: tuple[str, ...] = ALL,
) -> ComputerConfig:
    """A ComputerConfig whose microphone is an input device, the one the processor opens, with
    *devices* the ones the file activates."""
    return ComputerConfig(
        name="computer",
        devices=devices,
        capabilities=(),
        microphone=microphone if microphone is not None else MicrophoneConfig(),
        speaker=SpeakerConfig(device="Desk Speakers"),
        audio_processing=AudioProcessingConfig(
            echo_cancellation=EchoCancellationConfig(enabled=aec),
            noise_suppression=NoiseSuppressionConfig(enabled=ns),
        ),
        camera=CameraConfig(device=camera),
    )


def _entered(config: ComputerConfig, *, factory: Any = None) -> ComputerEmbodiment:
    """Construct the embodiment and enter it on a throwaway loop, as the session does."""
    embodiment = ComputerEmbodiment(
        config, **({"coordinator_factory": factory} if factory is not None else {})
    )
    run(embodiment.enter())
    return embodiment


def _microphone(embodiment: ComputerEmbodiment) -> MicrophoneDevice:
    return embodiment.device("microphone", MicrophoneDevice)


def _speaker(embodiment: ComputerEmbodiment) -> SpeakerDevice:
    return embodiment.device("speaker", SpeakerDevice)


def _with(coordinator: FakeCoordinator) -> Any:
    return lambda _config: cast(AudioProcessingCoordinator, coordinator)


# --- The devices ---------------------------------------------------------------------------------


def test_the_computer_is_its_three_devices_and_no_capability() -> None:
    embodiment = ComputerEmbodiment(
        _config()
    )  # constructed: nothing opened, nothing entered

    assert embodiment.display_name == "computer"
    assert list(embodiment.devices) == ["microphone", "speaker", "camera"]
    assert isinstance(embodiment.devices["camera"], CameraDevice)
    assert embodiment.capabilities() == ()
    assert ComputerEmbodiment.catalogue == {}


@pytest.mark.parametrize("devices", [(), ("speaker", "camera")])
def test_only_the_devices_the_file_activates_fill_their_slot(
    devices: tuple[str, ...],
) -> None:
    config = _config(devices=devices)
    assert list(ComputerEmbodiment(config).devices) == list(devices)
    assert list(config.slots) == list(devices)
    assert set(ComputerEmbodiment.fills) == set(ALL)


def test_with_processing_off_the_microphone_is_a_capture_at_the_preferred_format() -> (
    None
):
    """The default: no coordinator. The recognizer is handed a capture of the configured device,
    declared at its own format, so nothing is converted; the speaker has no sink, so a voice plays
    through its own player on the configured output device."""
    embodiment = _entered(
        _config(microphone=MicrophoneConfig(device="Desk Microphone"))
    )

    source = _microphone(embodiment).capture(_MODULE_FORMAT)
    assert getattr(source, "audio_format", None) == _MODULE_FORMAT
    assert _microphone(embodiment).error is None
    speaker = _speaker(embodiment)
    assert speaker.sink is None and speaker.output_device == "Desk Speakers"
    assert speaker.played == "through the computer's speakers"
    assert embodiment.missing == []


def test_a_format_the_config_sets_for_the_microphone_wins_over_the_preferred_one() -> (
    None
):
    asked = MicrophoneConfig(audio_format=AskedFormat(sample_rate=16000))
    source = _microphone(_entered(_config(microphone=asked))).capture(_MODULE_FORMAT)

    assert getattr(source, "audio_format", None) == AudioFormat(
        sample_rate=16000, channels=1, encoding="linear16"
    )


def test_a_file_as_the_microphone_is_read_at_its_own_rate(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file a test reads in place of a microphone: the local microphone's source for it, at the
    file's rate and channels and the recognizer's encoding."""
    wav = str(tmp_path / "speech.wav")
    monkeypatch.setattr(microphone_module, "read_file_format", lambda _path: (8000, 2))
    config = _config(microphone=MicrophoneConfig(type="file", audio_file=wav))

    source = _microphone(_entered(config)).capture(_MODULE_FORMAT)

    assert isinstance(source, FileSource)
    assert source.audio_format == AudioFormat(
        sample_rate=8000, channels=2, encoding="linear16"
    )


def test_echo_cancellation_gives_the_processed_source_and_the_sink() -> None:
    """Echo cancellation on: the microphone's source is the coordinator's, whatever the recognizer
    prefers, the speaker's sink is its far-end tap, and binding the speaker's rate binds the
    coordinator's."""
    coordinator = FakeCoordinator()
    embodiment = _entered(_config(aec=True), factory=_with(coordinator))

    assert _microphone(embodiment).capture(_MODULE_FORMAT) is coordinator.source
    speaker = _speaker(embodiment)
    assert speaker.sink is coordinator.sink
    assert coordinator.bound == []  # bound by the voice, once it knows its rate
    speaker.bind_rate(44100)
    assert coordinator.bound == [44100]
    assert speaker.output_latency == coordinator.output_latency
    assert embodiment.missing == []


def test_noise_suppression_only_gives_the_source_but_no_sink() -> None:
    """Noise suppression processes the microphone alone: no far-end tap, nothing to bind."""
    coordinator = FakeCoordinator()
    embodiment = _entered(_config(ns=True), factory=_with(coordinator))

    assert _microphone(embodiment).capture(_MODULE_FORMAT) is coordinator.source
    speaker = _speaker(embodiment)
    assert speaker.sink is None
    speaker.bind_rate(44100)
    assert coordinator.bound == []
    assert speaker.output_latency is None


def test_without_the_speaker_echo_cancellation_is_off_and_noise_suppression_runs() -> (
    None
):
    """Nothing to take a reference from: echo cancellation alone builds no coordinator, and with
    noise suppression the microphone is still processed."""
    built: list[ComputerConfig] = []

    def factory(config: ComputerConfig) -> AudioProcessingCoordinator:
        built.append(config)
        return cast(AudioProcessingCoordinator, FakeCoordinator())

    alone = _entered(
        _config(aec=True, devices=("microphone", "camera")), factory=factory
    )
    assert built == [] and alone.missing == []

    coordinator = FakeCoordinator()
    both = _entered(
        _config(aec=True, ns=True, devices=("microphone", "camera")),
        factory=_with(coordinator),
    )
    assert _microphone(both).capture(_MODULE_FORMAT) is coordinator.source
    assert not both._config.echo_cancellation_on


def test_without_the_microphone_nothing_is_processed() -> None:
    built: list[ComputerConfig] = []

    def factory(config: ComputerConfig) -> AudioProcessingCoordinator:
        built.append(config)
        return cast(AudioProcessingCoordinator, FakeCoordinator())

    embodiment = _entered(
        _config(aec=True, ns=True, devices=("speaker", "camera")), factory=factory
    )

    assert built == [] and embodiment.missing == []
    assert _speaker(embodiment).sink is None


def test_a_failing_coordinator_degrades_to_the_plain_devices() -> None:
    """The audio-processing extra absent: one `missing` line, the microphone a plain capture, the
    speaker with no sink."""

    def absent(_config: ComputerConfig) -> AudioProcessingCoordinator:
        raise ImportError("No module named 'aec_audio_processing'")

    embodiment = _entered(_config(aec=True), factory=absent)

    assert embodiment.missing == [
        "Audio processing: No module named 'aec_audio_processing'"
    ]
    source = _microphone(embodiment).capture(_MODULE_FORMAT)
    assert getattr(source, "audio_format", None) == _MODULE_FORMAT
    assert _speaker(embodiment).sink is None


def test_an_unforeseen_processing_build_failure_costs_the_processing_alone() -> None:
    def broken(_config: ComputerConfig) -> AudioProcessingCoordinator:
        raise OSError("no audio backend")

    embodiment = _entered(_config(ns=True), factory=broken)

    assert embodiment.missing == ["Audio processing: no audio backend"]
    assert list(embodiment.devices) == ["microphone", "speaker", "camera"]


def test_the_microphones_error_is_the_coordinators_capture_error() -> None:
    coordinator = FakeCoordinator()
    embodiment = _entered(_config(ns=True), factory=_with(coordinator))

    assert _microphone(embodiment).error is None
    coordinator.capture_error = "mic processing failed: boom"
    assert _microphone(embodiment).error == "mic processing failed: boom"


def test_a_device_format_the_processor_cannot_capture_degrades_the_processing() -> None:
    """The processor opens the microphone itself, at its own 16 kHz. A format asked for the device
    is one the real `build_coordinator` refuses rather than ignores; that `RuntimeError` is a
    `missing` line, not a failed body, and the device is then captured as configured."""
    asked = MicrophoneConfig(audio_format=AskedFormat(sample_rate=48000))
    embodiment = _entered(_config(aec=True, microphone=asked))  # the real build

    assert any(
        m.startswith("Audio processing:") and "16 kHz mono linear16" in m
        for m in embodiment.missing
    )
    source = _microphone(embodiment).capture(_MODULE_FORMAT)
    assert cast(Any, source).audio_format.sample_rate == 48000


def test_a_source_that_is_not_a_device_degrades_the_processing() -> None:
    """Audio processing cleans a microphone it opens. With a file as the body's microphone there
    is none: the processing is reported missing, and the file is read, not silently a mic."""
    config = _config(
        aec=True, microphone=MicrophoneConfig(type="file", audio_file="speech.wav")
    )
    embodiment = _entered(config)

    assert any(
        m.startswith("Audio processing:") and "'input-device'" in m and "'file'" in m
        for m in embodiment.missing
    )


def test_exit_without_processing_releases_nothing_and_never_raises() -> None:
    embodiment = _entered(_config())
    run(embodiment.exit())


def test_exit_closes_the_coordinators_voice_stream() -> None:
    coordinator = FakeCoordinator()
    embodiment = _entered(_config(aec=True), factory=_with(coordinator))

    run(embodiment.exit())

    assert coordinator.closed == 1


# --- The camera: the webcam behind a StreamFeed --------------------------------------------------


def test_the_camera_device_is_the_webcam_behind_a_stream_feed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The camera device hands the gesture input a feed: `open()` opens the device (through the
    module's provider), frames then publish at the paced rate, `close()` releases the device, and
    the feed's `capture_error`, like the device's `error`, is the webcam's own (an unopenable
    device shows through it). Entering the body opens nothing."""
    inner = FakeCapture(_FRAME)
    monkeypatch.setattr(
        embodiment_module,
        "ComputerCameraDevice",
        lambda config: ComputerCameraDevice(config, opener=lambda _device: inner),
    )
    embodiment = _entered(_config(camera=2))
    camera = embodiment.device("camera", CameraDevice)
    assert camera.latest() is None and camera.error is None
    feed = camera.feed(fps=100.0)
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
        assert camera.latest() is _FRAME
    finally:
        feed.close()
    # Released, and not left open: a poll racing the close may open the device once more, and then
    # closes it again, so every open has its close.
    assert inner.closes >= 1 and inner.closes == inner.opens

    # An unopenable device: the webcam's error is the feed's and the device's, and open() does
    # not raise.
    inner.raise_on_open = "device 2 not found"
    failing = camera.feed(fps=100.0)
    failing.open()
    try:
        assert failing.capture_error is not None
        assert "device 2 not found" in failing.capture_error
        assert camera.error == failing.capture_error
    finally:
        failing.close()


def test_the_page_sees_the_webcam_the_gesture_input_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`view()` shows nothing until something built and opened the webcam's feed; then its newest
    frame, as the page shows it: RGB, mirrored like a selfie, a copy — no device of its own."""
    # A frame whose every pixel says where it came from: blue rising left to right, red constant.
    image = np.zeros((4, 6, 3), dtype=np.uint8)
    image[:, :, 0] = np.arange(6) * 40  # B, by column
    image[:, :, 2] = 7  # R
    inner = FakeCapture(image)
    monkeypatch.setattr(
        embodiment_module,
        "ComputerCameraDevice",
        lambda config: ComputerCameraDevice(config, opener=lambda _device: inner),
    )
    embodiment = _entered(_config())
    assert embodiment.view().frame is None  # no feed built: no webcam at all
    feed = embodiment.device("camera", CameraDevice).feed(fps=100.0)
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


def test_without_the_camera_the_page_shows_nothing() -> None:
    assert _entered(_config(devices=("microphone", "speaker"))).view().frame is None
