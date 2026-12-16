"""A touch on the robot's head, as the agent's input: ``TouchInput``.

A Nao and a Pepper have three tactile sensors on top of its head (front, middle, rear), and the bridge re-emits
each press and release on ``bridge.on_touch``. This module words a press as one World entry,
``touch_event``, one-shot like ``speech_input``, which wakes the agent: a hand on the head is
someone asking for its attention. A stroke presses several sensors in a row; presses closer
together than ``TOUCH_JOIN_S`` are one touch, written together, and wake the agent once. A release
is not an event, but the input keeps which sensors are down: the three down together are a hand
laid on the head (``whole_head``), a touch of its own. A hand lands on the three a few
milliseconds apart, so a new touch is held for ``HAND_HOLD_S`` before it is written, and a hand is
written once, as a whole head. What a touch means is the persona's, not this section's. See
specs/naoqi-embodiment.md, "Touch: ``TouchInput``".
"""

from __future__ import annotations

import asyncio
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

# How long a touch stays in the World: one-shot, like a hand sign, and as long, so a touch felt
# while the agent is in a step (a hand laid on the head to stop it) still holds when that step
# ends, and is answered.
TOUCH_EVENT_TTL = timedelta(seconds=3)
# Presses closer together than this are one touch (a stroke over the head).
TOUCH_JOIN_S = 1.0
# How long a new touch waits before it is written, so a hand landing on the three sensors a few
# milliseconds apart is written once, as a whole head.
HAND_HOLD_S = 0.15

# The bridge's sensor keys, as the places a person touched.
_PLACES = {
    "FrontTactilTouched": "front",
    "MiddleTactilTouched": "top",
    "RearTactilTouched": "back",
}
_ALL = tuple(_PLACES.values())


@dataclass(frozen=True)
class Touch:
    """``touch_event``'s value: where the head was touched, in the order it was."""

    places: tuple[str, ...]
    touch: int  # counts the touches: presses joined into one keep its number
    whole_head: bool = False  # the three sensors down together: a hand laid on the head


def touch_text(touch: Touch) -> str:
    if touch.whole_head:
        return (
            "Someone laid a hand on your head, over all three of its sensors at once."
        )
    places = touch.places
    if len(places) == 1:
        where = f"the {places[0]} of your head"
    else:
        where = "the " + ", the ".join(places[:-1]) + " and the " + places[-1]
        where += " of your head"
    return f"Someone touched {where}."


def touch_wakes(old: Any, new: Any) -> bool:
    """A new touch wakes the agent; a press joined to the touch in the World does not."""
    return new is not None and (old is None or old.touch != new.touch)


def touch_prompt_section() -> str:
    """The ``touch`` capability's instructions."""
    return (
        "## Touch\n\n"
        "You feel touches on your head: `touch_event` tells you when someone touches it, and "
        "where — the front, the top or the back, several of them in a row when someone strokes "
        "it. A hand laid on your head presses all three at once, and `touch_event` says so."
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
        # The sensors down now, from the presses and the releases.
        self._down: set[str] = set()
        # The new touch held before it is written, and when its first press came.
        self._held: asyncio.TimerHandle | None = None
        self._first_press_ns = 0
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
        if self._held is not None:
            self._held.cancel()
            self._held = None
        self._deliver = None
        self._down.clear()

    def _on_touch(self, event: TouchEvent) -> None:
        """Called by the bridge on the app loop, for each press and release."""
        place = _PLACES.get(event.part)
        if place is None or self._deliver is None:
            return
        if not event.touched:
            self._down.discard(place)
            return
        self._down.add(place)
        now = self._clock()
        last = self._last
        whole = len(self._down) == len(_PLACES)
        joined = last is not None and now - self._last_at < TOUCH_JOIN_S
        if joined and last is not None and place in last.places and not whole:
            return
        if not joined or last is None:
            number = (last.touch + 1) if last is not None else 1
            touch = (
                Touch(_ALL, number, whole_head=True)
                if whole
                else Touch((place,), number)
            )
            self._first_press_ns = time.time_ns()
        elif last.whole_head:
            return  # a hand already on the head: nothing new
        elif whole and self._held is None:
            # The three down together, after a stroke already written: a touch of its own.
            touch = Touch(_ALL, last.touch + 1, whole_head=True)
            self._first_press_ns = time.time_ns()
        else:
            places = last.places if place in last.places else last.places + (place,)
            touch = Touch(_ALL if whole else places, last.touch, whole_head=whole)
        self._last, self._last_at = touch, now
        if touch.whole_head:
            self._write()  # nothing to wait for
        elif self._held is None and (last is None or touch.touch != last.touch):
            self._held = asyncio.get_running_loop().call_later(HAND_HOLD_S, self._write)
        elif self._held is None:
            self._write()  # a press joined to a touch already written

    def _write(self) -> None:
        """Write the touch as it stands, in a perception span from its first press."""
        if self._held is not None:
            self._held.cancel()
            self._held = None
        touch = self._last
        if touch is None or self._deliver is None:
            return
        with perception("touch", self._first_press_ns):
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
