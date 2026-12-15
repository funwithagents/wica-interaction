"""A touch on the robot's head, as the agent's input: ``TouchInput``.

A Nao and a Pepper have three tactile sensors on top of its head (front, middle, rear), and the bridge re-emits
each press and release on ``bridge.on_touch``. This module words a press as one World entry,
``touch_event``, one-shot like ``speech_input``, which wakes the agent: a hand on the head is
someone asking for its attention. A stroke presses several sensors in a row; presses closer
together than ``TOUCH_JOIN_S`` are one touch, written together, and wake the agent once. A release
is not an event. See specs/naoqi-embodiment.md, "Touch: ``TouchInput``".
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from naoqi_bridge import NaoqiBridge, TouchEvent
from wica import Content, TextPart

from wica_interaction.capability import Capability, Deliver, InputEntry
from wica_interaction.latency import perception

TOUCH_EVENT = "touch_event"

# How long a touch stays in the World: one-shot, like speech_input.
TOUCH_EVENT_TTL = timedelta(seconds=2)
# Presses closer together than this are one touch (a stroke over the head).
TOUCH_JOIN_S = 1.0

# The bridge's sensor keys, as the places a person touched.
_PLACES = {
    "FrontTactilTouched": "front",
    "MiddleTactilTouched": "top",
    "RearTactilTouched": "back",
}


@dataclass(frozen=True)
class Touch:
    """``touch_event``'s value: where the head was touched, in the order it was."""

    places: tuple[str, ...]
    touch: int  # counts the touches: presses joined into one keep its number


def touch_text(touch: Touch) -> str:
    places = touch.places
    if len(places) == 1:
        where = f"the {places[0]} of your head"
    elif len(places) == len(_PLACES):
        where = "your whole head"
    else:
        where = "the " + " and the ".join(places) + " of your head"
    return f"Someone touched {where}."


def touch_wakes(old: Any, new: Any) -> bool:
    """A new touch wakes the agent; a press joined to the touch in the World does not."""
    return new is not None and (old is None or old.touch != new.touch)


def touch_prompt_section() -> str:
    """The ``touch`` capability's instructions."""
    return (
        "## Touch\n\n"
        "You feel a hand on your head: `touch_event` tells you when someone touches it, and "
        "where. It is someone asking for your attention, or being affectionate: react "
        "briefly, as fits the conversation. While you speak you hear nothing, so a touch on "
        "your head is also how a person interrupts you: when you are touched while speaking "
        "or playing something, stop it with `cancel_command`, then say you stopped."
    )


def _serialize(value: Any, previous: Any) -> Content:
    return [] if value is None else [TextPart(touch_text(value))]


class TouchInput:
    """The head's tactile sensors, as the producer of ``touch_event`` (specs/capability.md)."""

    def __init__(
        self, bridge: NaoqiBridge, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._bridge = bridge
        self._clock = clock
        self._deliver: Deliver | None = None
        self._last: Touch | None = None
        self._last_at = -math.inf
        self._entries = (
            InputEntry(
                TOUCH_EVENT,
                Touch,
                serialize_fn=_serialize,
                triggers_llm_call=True,
                trigger_condition_fn=touch_wakes,
                ttl=TOUCH_EVENT_TTL,
                display_fn=lambda value: f"✋ {touch_text(value)}",
            ),
        )

    @property
    def entries(self) -> Sequence[InputEntry]:
        return self._entries

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver
        self._bridge.on_touch.subscribe(self._on_touch)

    async def stop(self) -> None:
        self._bridge.on_touch.unsubscribe(self._on_touch)
        self._deliver = None

    def _on_touch(self, event: TouchEvent) -> None:
        """Called by the bridge on the app loop, for each press and release."""
        place = _PLACES.get(event.part)
        if not event.touched or place is None or self._deliver is None:
            return
        now = self._clock()
        last = self._last
        if last is not None and now - self._last_at < TOUCH_JOIN_S:
            if place in last.places:
                return
            touch = Touch(last.places + (place,), last.touch)
        else:
            touch = Touch((place,), (last.touch + 1) if last is not None else 1)
        self._last, self._last_at = touch, now
        with perception("touch", time.time_ns()):
            self._deliver(TOUCH_EVENT, touch)


class TouchCapability(Capability):
    """The robot's ``touch`` capability: ``touch_event`` and the producer that writes it, taught
    by "Touch". ``touch`` is the ``TouchInput`` behind it."""

    embodiment = "naoqi"

    def __init__(self, touch: TouchInput, *, name: str = "touch") -> None:
        self.touch = touch
        super().__init__(
            name,
            "Feel a hand on the robot's head",
            entries=touch.entries,
            instructions=touch_prompt_section(),
            producer=touch,
        )
