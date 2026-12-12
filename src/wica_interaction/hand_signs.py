"""The ``hand_signs`` capability type: the hand-sign input, as one capability
(specs/gesture-input.md, "The ``hand_signs`` capability").

It builds a ``GestureInput`` over the body's camera and gives the agent one ``hand_gesture_<n>``
entry per hand and the "Hand signs" section of the persona. Its settings are the app's own small
schema (``vision-modules`` has no config document); there is no ``enabled``: the capability is on
when it is activated.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from wica import Content, TextPart

from wica_interaction.capability import (
    BuildContext,
    Capability,
    Deliver,
    InputEntry,
    ParseContext,
)
from wica_interaction.gesture_input import (
    CameraFeed,
    GestureInput,
    GestureModels,
    hand_signs_prompt_section,
    sign_shown,
)

# One-shot (specs/app.md, "Inputs are transient"): a sign is what the person *did*, not ambient
# state, so the World clears it a second after it lands.
HAND_GESTURE_TTL = timedelta(seconds=1)

_KEYS = frozenset(
    {"threshold", "fps", "max_hands", "hold_s", "release_hold_s", "device"}
)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class HandSignsConfig:
    """The ``hand_signs`` settings. Its defaults are the library's (threshold 0.55, two hands) and
    the app's (10 fps for the camera poll, hand stage and classifier alike; a 0.3 s hold before a
    sign counts and a 0.5 s one before it counts as gone; ``device`` None lets the classifier pick
    mps → cuda → cpu)."""

    threshold: float = 0.55
    fps: float = 10.0
    max_hands: int = 2
    hold_s: float = 0.3
    release_hold_s: float = 0.5
    device: str | None = None

    @classmethod
    def from_dict(
        cls, data: Any, *, path: str, name: str = "hand_signs"
    ) -> HandSignsConfig:
        where = f"config file {path!r}: {name!r}"
        if not isinstance(data, Mapping):
            raise ValueError(f"{where} must be an object")  # noqa: TRY004
        unknown = sorted(set(data) - _KEYS)
        if unknown:
            raise ValueError(
                f"{where} has unknown key(s): {', '.join(repr(k) for k in unknown)}"
            )
        threshold = data.get("threshold", cls.threshold)
        fps = data.get("fps", cls.fps)
        max_hands = data.get("max_hands", cls.max_hands)
        hold_s = data.get("hold_s", cls.hold_s)
        release_hold_s = data.get("release_hold_s", cls.release_hold_s)
        device = data.get("device", cls.device)
        if not _is_number(threshold) or not 0.0 <= threshold <= 1.0:
            raise ValueError(f"{where}: threshold must be a number in [0, 1]")
        if not _is_number(fps) or fps <= 0:
            raise ValueError(f"{where}: fps must be a number > 0")
        if not _is_number(max_hands) or isinstance(max_hands, float) or max_hands < 1:
            raise ValueError(f"{where}: max_hands must be an integer >= 1")
        if not _is_number(hold_s) or hold_s < 0:
            raise ValueError(f"{where}: hold_s must be a number >= 0")
        if not _is_number(release_hold_s) or release_hold_s < 0:
            raise ValueError(f"{where}: release_hold_s must be a number >= 0")
        if device is not None and not isinstance(device, str):
            raise ValueError(f"{where}: device must be a string or null")
        return cls(
            threshold=float(threshold),
            fps=float(fps),
            max_hands=max_hands,
            hold_s=float(hold_s),
            release_hold_s=float(release_hold_s),
            device=device,
        )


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


class HandSignsType:
    """The ``hand_signs`` capability type, declared under the ``wica_interaction.capabilities``
    entry point."""

    type_name = "hand_signs"

    def parse(
        self, settings: Mapping[str, Any], context: ParseContext
    ) -> HandSignsConfig:
        return HandSignsConfig.from_dict(settings, path=context.path)

    def build(
        self, name: str, settings: HandSignsConfig, context: BuildContext
    ) -> Capability:
        """``build_hand_signs`` over the body's camera. A raise here is a programming or config
        error: it costs ``hand_signs`` only."""
        return build_hand_signs(
            context.embodiment.camera(fps=settings.fps),
            settings,
            models=context.gesture_models,
            name=name,
        )


def build_hand_signs(
    camera: CameraFeed,
    settings: HandSignsConfig | None = None,
    *,
    models: GestureModels | None = None,
    name: str = "hand_signs",
) -> Capability:
    """The ``hand_signs`` capability from code (specs/session.md, "Capabilities from code"): a
    ``GestureInput`` over *camera* (a body's ``camera(fps=…)``), with *settings* (the defaults when
    ``None``). Construction loads no model and opens no camera, both happen on start; calling
    ``preload_mediapipe`` and ``preload_transformers`` first is the caller's (specs/gesture-input.md,
    "App integration"). The state is the ``GestureInput``."""
    settings = settings if settings is not None else HandSignsConfig()
    producer = _HandSigns()
    gesture = GestureInput(
        camera,
        on_gesture=producer.on_gesture,
        threshold=settings.threshold,
        fps=settings.fps,
        max_hands=settings.max_hands,
        hold_s=settings.hold_s,
        release_hold_s=settings.release_hold_s,
        device=settings.device,
        models=models,
    )
    producer.gesture = gesture
    # One entry per hand the pipeline can publish, so two hands are two states the agent reads side
    # by side. Coalescing is not bypassed: two hands changing on the same frame make one reasoning
    # step.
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
    return Capability(
        name=name,
        description="See the hand signs a camera detects (stop, like, ok, counts…)",
        entries=entries,
        instructions=hand_signs_prompt_section(),
        producer=producer,
        state=gesture,
    )


HAND_SIGNS = HandSignsType()
