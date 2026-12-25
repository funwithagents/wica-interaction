"""The agent embodied in the machine it runs on: a body of devices only.

The local microphone — optionally cleaned by [audio processing](audio_processing.py) (WebRTC echo
cancellation and noise suppression) — the local speakers and a webcam, each a device in its slot
(specs/device.md), each when the file activates it. What the agent hears, sees and says through
them are the app's capabilities, built over these devices; the body provides none of its own and
imports no recognizer, voice or vision library. See specs/computer-embodiment.md.

Construction does no I/O and opens no device: ``connect()`` builds the coordinator (when a
processing feature is on), recording its failure in ``missing`` rather than raising, and the
devices read it at use — the source for the cleaned microphone, the sink for the far-end reference.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from wica_interaction.device import Device
from wica_interaction.embodiment import Embodiment
from wica_interaction.embodiments.computer.audio_processing import (
    AudioProcessingCoordinator,
    build_coordinator,
)
from wica_interaction.embodiments.computer.camera import ComputerCameraDevice
from wica_interaction.embodiments.computer.config import (
    DEVICES,
    ComputerConfig,
    from_definition,
)
from wica_interaction.embodiments.computer.microphone import ComputerMicrophoneDevice
from wica_interaction.embodiments.computer.speaker import ComputerSpeakerDevice

logger = logging.getLogger(__name__)


class ComputerEmbodiment(Embodiment):
    """The agent embodied in the machine the app runs on (specs/computer-embodiment.md): a body of
    devices only, its microphone, its speakers and its webcam, each when the file activates it.
    It provides no capability of its own."""

    type_name = "computer"
    fills: ClassVar[Mapping[str, type[Device]]] = DEVICES
    description: ClassVar[str] = "the computer you run on"

    def __init__(
        self,
        config: ComputerConfig,
        *,
        coordinator_factory: Callable[
            [ComputerConfig], AudioProcessingCoordinator
        ] = build_coordinator,
    ) -> None:
        super().__init__("computer")
        self._config = config
        self._factory = coordinator_factory
        self._coordinator: AudioProcessingCoordinator | None = None
        built: dict[str, Device] = {
            "microphone": ComputerMicrophoneDevice(config.microphone, self._processing),
            "speaker": ComputerSpeakerDevice(
                config.speaker,
                self._processing,
                echo_cancellation=config.echo_cancellation_on,
            ),
            "camera": ComputerCameraDevice(config.camera),
        }
        # Only the devices the file activates fill their slot.
        for slot in config.devices:
            self.add_device(slot, built[slot])

    def _processing(self) -> AudioProcessingCoordinator | None:
        """The coordinator, for the devices: read at use, since it exists only once connected."""
        return self._coordinator

    async def connect(self) -> None:
        """Build the audio-processing coordinator, when a feature is on, on the app loop. Its
        failure is not fatal: one ``missing`` line, and the microphone goes straight to the
        recognizer, a voice straight to its own player. It never raises: the computer is always
        there."""
        ap = self._config.audio_processing
        if ap.echo_cancellation.enabled and not self._config.echo_cancellation_on:
            logger.info(
                "echo cancellation is off: it needs both the microphone and the speaker"
            )
        if self._config.processing_on:
            try:
                self._coordinator = self._factory(self._config)
            except Exception as exc:  # noqa: BLE001 - processing degrades alone, whatever broke it
                # The extra absent (ImportError), a microphone the processor cannot capture
                # (RuntimeError), or anything else a native audio dependency raises: the body is
                # up, its microphone going straight to the recognizer.
                self.missing.append(f"Audio processing: {exc}")

    async def disconnect(self) -> None:
        """Close the coordinator's voice stream, kept open for the app's lifetime so the echo's delay
        stays put (specs/audio-processing.md); stopping the ASR bridge has already stopped the
        capture and its pump."""
        if self._coordinator is not None:
            self._coordinator.close()

    @classmethod
    def parse(
        cls,
        name: str,
        config: Mapping[str, Any],
        *,
        devices: tuple[str, ...],
        capabilities: tuple[str, ...],
        path: str,
    ) -> ComputerConfig:
        """Its definition's *config*, checked when the file loads (``computer/config.py``)."""
        return from_definition(
            name, config, devices=devices, capabilities=capabilities, path=path
        )

    @classmethod
    def from_config(cls, config: ComputerConfig) -> ComputerEmbodiment:
        return cls(config)
