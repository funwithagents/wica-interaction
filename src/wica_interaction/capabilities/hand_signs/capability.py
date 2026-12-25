"""The ``hand_signs`` capability: the hand-sign input (specs/gesture-input.md, "The ``hand_signs``
capability"; specs/session.md).

``HandSignsCapability`` builds a ``GestureInput`` over a camera and gives the agent one
``hand_gesture_<n>`` entry per hand and the "Hand signs" section of the persona. Its settings are
the app's own small schema (``vision-modules`` has no config document); there is no ``enabled``:
the capability is on when it is activated.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any, ClassVar

from wica import Content, TextPart

from wica_interaction.camera_device import CameraDevice, CameraFeed
from wica_interaction.capabilities.hand_signs.config import HandSignsConfig
from wica_interaction.capabilities.hand_signs.gesture_input import (
    GestureInput,
    GestureModels,
    hand_signs_prompt_section,
    sign_shown,
)
from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)
from wica_interaction.device import Device

# One-shot (specs/app.md, "Inputs are transient"): a sign is what the person *did*, not ambient
# state, so the World clears it a few seconds after it lands.
# Long enough for a sign shown while the agent is in a step to still hold when that step ends,
# so it is answered (specs/gesture-input.md).
HAND_GESTURE_TTL = timedelta(seconds=3)


def _hand_gesture(hand: int) -> Callable[[Any, Any], Content]:
    """The ``serialize_fn`` of hand *hand*'s entry — present in a prompt only while the entry holds a
    sign (specs/gesture-input.md, "In the prompt"). ``None`` — no sign delivered yet, the hand
    dropped, or the sign expired — renders nothing. What a sign *means* is deliberately not said
    (except `stop`, in the persona): the agent reads it from the interaction. It says a gesture was
    *detected*, not that the person made it: the camera cannot tell whose hand it is."""

    def serialize(value: Any, previous: Any) -> Content:
        if value is None:
            return []
        return [TextPart(f'Hand gesture detected on hand {hand}: "{value}".')]

    return serialize


class _HandSigns:
    """The producer: runs the gesture input once the agent runs, and delivers each hand's change.
    The pipeline is threads, so starting and joining it run off the loop."""

    def __init__(self) -> None:
        self.gesture: GestureInput | None = None
        self._deliver: Deliver | None = None

    def on_gesture(self, hand: int, value: str | None) -> None:
        # Per-hand change-only deliveries from the watcher thread; the entries' trigger predicate
        # keeps only a sign being shown waking the agent. Dropped before start and after stop.
        deliver = self._deliver
        if deliver is not None:
            deliver(f"hand_gesture_{hand}", value)

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver
        assert self.gesture is not None
        await asyncio.to_thread(self.gesture.start)

    async def stop(self) -> None:
        self._deliver = None
        if self.gesture is not None:
            await asyncio.to_thread(self.gesture.stop)


class _SwitchableFeed:
    """A camera feed whose source changes between a stop and a start: what the gesture input is
    built over, so that it stays one object when the capability changes body."""

    def __init__(self, feed: CameraFeed) -> None:
        self.feed = feed

    def open(self) -> None:
        self.feed.open()

    def close(self) -> None:
        self.feed.close()

    def latest(self) -> Any:
        return self.feed.latest()

    @property
    def published_count(self) -> int:
        return self.feed.published_count

    @property
    def capture_error(self) -> str | None:
        return self.feed.capture_error

    def __getattr__(self, name: str) -> Any:
        return getattr(self.feed, name)


class HandSignsCapability(Capability):
    """The hand signs a camera sees, as a capability. The constructor builds it from code; a
    config definition of type ``hand_signs`` goes through ``parse`` and ``from_definition``, which
    end here. ``gesture`` is the ``GestureInput`` (its status, the last sign of each hand)."""

    type_name = "hand_signs"
    loggers: ClassVar[Mapping[str, int]] = {"vision_modules": logging.INFO}
    description = "See the hand signs a camera detects (stop, like, ok, counts…)"
    needs: ClassVar[Mapping[str, type[Device]]] = {"camera": CameraDevice}

    def __init__(
        self,
        camera: CameraDevice,
        settings: HandSignsConfig | None = None,
        *,
        models: GestureModels | None = None,
        name: str = "hand_signs",
    ) -> None:
        """A ``GestureInput`` over the feed of *camera* (a body's camera device), with *settings* (the
        defaults when ``None``). It loads no model and opens no camera: both happen on start."""
        settings = settings if settings is not None else HandSignsConfig()
        producer = _HandSigns()
        self._settings = settings
        self._feed = _SwitchableFeed(camera.feed(fps=settings.fps))
        self.gesture = GestureInput(
            self._feed,
            on_gesture=producer.on_gesture,
            threshold=settings.threshold,
            fps=settings.fps,
            max_hands=settings.max_hands,
            hold_s=settings.hold_s,
            release_hold_s=settings.release_hold_s,
            models=models,
        )
        producer.gesture = self.gesture
        # One entry per hand the pipeline can publish, so two hands are two states the agent reads
        # side by side. Coalescing is not bypassed: two hands changing on the same frame make one
        # reasoning step.
        entries = tuple(
            InputEntry(
                key=f"hand_gesture_{hand}",
                type=str,
                serialize_fn=_hand_gesture(hand),
                triggers_llm_call=True,
                trigger_condition_fn=sign_shown,
                ttl=HAND_GESTURE_TTL,
                display_fn=lambda value, hand=hand: f"✋ hand {hand}: {value}",
            )
            for hand in range(1, settings.max_hands + 1)
        )
        super().__init__(
            name,
            entries=entries,
            instructions=hand_signs_prompt_section(),
            producer=producer,
        )

    async def rebind(self, context: BuildContext) -> None:
        """Read the camera of the body in *context*: the gesture input, stopped, given that camera's
        feed; the settings and the entries kept (specs/embodiment-switch.md,
        "Rebinding a capability")."""
        camera = context.device("camera", CameraDevice)
        self._feed.feed = camera.feed(fps=self._settings.fps)

    @classmethod
    def parse(
        cls, settings: Mapping[str, Any], context: ParseContext
    ) -> HandSignsConfig:
        return HandSignsConfig.from_dict(settings, path=context.path)

    @classmethod
    def from_definition(
        cls, name: str, settings: HandSignsConfig, context: BuildContext
    ) -> HandSignsCapability:
        """Over the body's camera. A raise is a programming or config error: it costs
        ``hand_signs`` only."""
        return cls(context.device("camera", CameraDevice), settings, name=name)
