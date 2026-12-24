"""What is being said, and how much of it was heard (specs/realtime-agent.md, "Speaking").

The server sends a reply faster than it is heard, so only what says it knows how far it got:

- with **audio** replies, the server's audio is played by a ``SpeakerPlayer`` on the body's
  speaker, which keeps the clock of what was played (``ClockPlayer``);
- with **text** replies, the reply's text goes to the session's output Command through a
  ``CommandVoice``, which estimates what was heard at a speaking rate (``ClockVoice``): a voice
  reports nothing of its position.

Both answer the same questions the engine asks: what is still unplayed, and, on a cut, how much
of each reply was heard.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
)
from dataclasses import dataclass
from typing import Any, Protocol

from opentelemetry import trace
from wica import OutputStream
from wica.text_output import output_signature

from wica_interaction.log_context import outside_component

_logger = logging.getLogger(__name__)

# The OpenAI Realtime protocol's PCM rate: the session's unless the config says otherwise.
SAMPLE_RATE = 24000
_REMEMBERED_ITEMS = 64

# The voice's estimate: characters a second, and the lead from the call to its first sound.
SPEAKING_RATE = 14.0
SPEAKING_LEAD_S = 0.3


class NotSaid(Exception):
    """An output Command answered something other than ``"OK"``: every voice says why it did not
    speak without raising (``"TTS error: …"``, a body busy with something that plays alone), so
    the reply was not heard. Its message is that answer (specs/realtime-agent.md, "Text
    replies")."""


@dataclass(frozen=True)
class CutItem:
    """A reply dropped before it had all been said: how long it was heard and, for a reply said
    from text, the words counted as heard."""

    item_id: str
    played_ms: int
    heard_text: str | None = None


class Player(Protocol):
    """Where a reply goes, by conversation item: audio (``push``) or text (``say``)."""

    def flush(self, keep: Collection[str] = ()) -> list[CutItem]:
        """Drop what has not been said, except the items in *keep*, which go on from where they
        were. Returns each dropped item with how much of it was heard."""
        ...

    def unplayed(self) -> Collection[str]:
        """The items not yet said to their end."""
        ...

    async def close(self) -> None: ...


# --- Audio: the server's voice ---------------------------------------------------------------


@dataclass
class _Chunk:
    item_id: str
    start: float
    duration: float
    pcm: bytes = b""


class ClockPlayer:
    """The clock of audio played in real time: each chunk "plays" after the one before it.

    Plays nothing itself: ``SpeakerPlayer`` hands the audio to a speaker and keeps this clock, which
    is how it knows what was heard. Used alone, it stands for a speaker in the fast tests."""

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, *, rate: int = SAMPLE_RATE
    ) -> None:
        self._clock = clock
        # 16-bit mono at the session's rate.
        self._bytes_per_second = rate * 2
        self.rate = rate
        self._chunks: list[_Chunk] = []
        # What has already been played of items whose earlier chunks were pruned.
        self._played_before: dict[str, float] = {}

    def push(self, item_id: str, pcm: bytes) -> None:
        """Queue audio of one item (16 kHz, 16-bit mono PCM) behind what is queued."""
        if not pcm:
            return
        now = self._clock()
        self._prune(now)
        start = max(now, self._end())
        self._chunks.append(
            _Chunk(item_id, start, len(pcm) / self._bytes_per_second, pcm)
        )

    def flush(self, keep: Collection[str] = ()) -> list[CutItem]:
        now = self._clock()
        self._prune(now)
        played: dict[str, float] = {}
        kept: list[_Chunk] = []
        cursor = now
        for chunk in self._chunks:
            heard = min(max(now - chunk.start, 0.0), chunk.duration)
            if chunk.item_id in keep:
                rest = chunk.duration - heard
                self._played_before[chunk.item_id] = (
                    self._played_before.get(chunk.item_id, 0.0) + heard
                )
                # Whole samples: what is left starts on a sample boundary.
                heard_bytes = int(heard * self._bytes_per_second) & ~1
                kept.append(
                    _Chunk(chunk.item_id, cursor, rest, chunk.pcm[heard_bytes:])
                )
                cursor += rest
            else:
                played[chunk.item_id] = played.get(chunk.item_id, 0.0) + heard
        self._chunks = kept
        return [
            CutItem(
                item_id,
                round((self._played_before.pop(item_id, 0.0) + heard) * 1000),
            )
            for item_id, heard in played.items()
        ]

    def unplayed(self) -> Collection[str]:
        self._prune(self._clock())
        return {chunk.item_id for chunk in self._chunks}

    async def close(self) -> None:
        self._chunks = []

    def _end(self) -> float:
        return (
            self._chunks[-1].start + self._chunks[-1].duration if self._chunks else 0.0
        )

    def _prune(self, now: float) -> None:
        """Forget chunks that have finished playing, remembering their length: more audio of the
        same item may still arrive, and a cut is measured from the item's start."""
        remaining: list[_Chunk] = []
        for chunk in self._chunks:
            if chunk.start + chunk.duration <= now:
                self._played_before[chunk.item_id] = (
                    self._played_before.get(chunk.item_id, 0.0) + chunk.duration
                )
            else:
                remaining.append(chunk)
        self._chunks = remaining
        while len(self._played_before) > _REMEMBERED_ITEMS:
            del self._played_before[next(iter(self._played_before))]


# What plays a stream of 16-bit mono PCM at a rate, returning once it has been heard: the body's
# speaker (`SpeakerDevice.play_stream`). Cancelling it stops the sound.
PlayStream = Callable[[AsyncIterable[bytes], int], Awaitable[None]]


class SpeakerPlayer(ClockPlayer):
    """The server's audio on a speaker, with ``ClockPlayer``'s clock.

    Audio is handed to one ``play_stream`` call per run of speech as it arrives; a cut cancels
    that call and hands what is kept to a new one. Its methods run on the event loop."""

    def __init__(
        self,
        play_stream: PlayStream,
        *,
        clock: Callable[[], float] = time.monotonic,
        rate: int = SAMPLE_RATE,
        idle_grace_s: float = 0.3,
    ) -> None:
        super().__init__(clock, rate=rate)
        self._play_stream = play_stream
        self._idle_grace_s = idle_grace_s
        self._feed: asyncio.Queue[bytes] | None = None
        self._call: asyncio.Task[None] | None = None
        # The calls that were cut and are still letting go of the speaker.
        self._cut: set[asyncio.Task[None]] = set()
        # Why the speaker last failed, for the agent's error line; None while it plays.
        self.error: str | None = None

    def push(self, item_id: str, pcm: bytes) -> None:
        if not pcm:
            return
        super().push(item_id, pcm)
        self._hand_over(pcm)

    def flush(self, keep: Collection[str] = ()) -> list[CutItem]:
        cuts = super().flush(keep)
        self._stop_call()
        # The speaker dropped everything: what is kept plays again, from where it was.
        for chunk in self._chunks:
            self._hand_over(chunk.pcm)
        return cuts

    async def close(self) -> None:
        call = self._call
        self._stop_call()
        self._chunks = []
        if call is not None:
            await asyncio.gather(call, return_exceptions=True)

    def _hand_over(self, pcm: bytes) -> None:
        if not pcm:
            return
        if self._feed is None:
            self._feed = asyncio.Queue()
            self._call = asyncio.get_running_loop().create_task(
                self._play(self._feed, after=frozenset(self._cut))
            )
        self._feed.put_nowait(pcm)

    def _stop_call(self) -> None:
        if self._call is not None:
            self._call.cancel()
            self._cut.add(self._call)
            self._call.add_done_callback(self._cut.discard)
        self._feed = self._call = None

    async def _play(
        self, feed: asyncio.Queue[bytes], *, after: frozenset[asyncio.Task[None]]
    ) -> None:
        try:
            if after:
                # The calls that were cut let go of the speaker first: what they drop is their own.
                await asyncio.wait(after)
            await self._play_stream(self._run(feed), self.rate)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the speaker failing must not stop the agent
            if self._feed is feed:
                self.error = f"the speaker stopped: {type(exc).__name__}: {exc}"
                _logger.warning("%s", self.error)
                self._feed = self._call = None
                # Nothing queued will be heard: the speaker is silent.
                self._chunks = []

    async def _run(self, feed: asyncio.Queue[bytes]) -> AsyncIterator[bytes]:
        """The audio of one run of speech: it ends once everything has been played and nothing
        more has come for the grace period."""
        playing = False
        while True:
            wait = max(self._end() - self._clock(), 0.0) + self._idle_grace_s
            if playing:
                self.error = None  # the speaker took some and asks for more: it works
            try:
                yield await asyncio.wait_for(feed.get(), wait)
                playing = True
            except TimeoutError:
                if self._feed is feed:
                    self._feed = self._call = None
                return


# --- Text: the session's voice ---------------------------------------------------------------


@dataclass
class _Said:
    item_id: str
    text: str = ""
    finished: bool = False
    # When its first character is heard, on the voice's clock; None until it has text.
    start: float | None = None


class ClockVoice:
    """The estimate of text said aloud: each item's text is heard at *rate* characters a second,
    after the item before it, from *lead_s* after its first text. Says nothing itself."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        *,
        rate: float = SPEAKING_RATE,
        lead_s: float = SPEAKING_LEAD_S,
    ) -> None:
        self._clock = clock
        self._rate = rate
        self._lead_s = lead_s
        self._items: list[_Said] = []
        # What was heard of a kept item before a flush moved it: a later cut counts it.
        self._heard_before: dict[str, str] = {}

    def say(self, item_id: str, text: str) -> None:
        """Add text to an item, behind what is queued."""
        if not text:
            return
        now = self._clock()
        self._prune(now)
        said = self._item(item_id)
        if said is None:
            said = _Said(item_id)
            self._items.append(said)
        if said.start is None:
            said.start = max(now + self._lead_s, self._end_before(said))
        said.text += text

    def finish(self, item_id: str) -> None:
        """The item's text is complete."""
        said = self._item(item_id)
        if said is not None:
            said.finished = True
            self._prune(self._clock())

    def flush(self, keep: Collection[str] = ()) -> list[CutItem]:
        now = self._clock()
        self._prune(now)
        cuts: list[CutItem] = []
        kept: list[_Said] = []
        cursor = now
        for said in self._items:
            heard = self._heard(said, now)
            if said.item_id in keep:
                rest = _Said(said.item_id, said.text[len(heard) :], said.finished, None)
                if rest.text:
                    rest.start = cursor
                    cursor += len(rest.text) / self._rate
                kept.append(rest)
                self._heard_before[said.item_id] = (
                    self._heard_before.get(said.item_id, "") + heard
                )
            else:
                heard = self._heard_before.pop(said.item_id, "") + heard
                cuts.append(
                    CutItem(said.item_id, round(len(heard) / self._rate * 1000), heard)
                )
        self._items = kept
        return cuts

    def unplayed(self) -> Collection[str]:
        self._prune(self._clock())
        return {said.item_id for said in self._items}

    async def close(self) -> None:
        self._items = []

    def _item(self, item_id: str) -> _Said | None:
        return next((said for said in self._items if said.item_id == item_id), None)

    def _end(self, said: _Said) -> float:
        if said.start is None:
            return 0.0
        return said.start + len(said.text) / self._rate

    def _end_before(self, said: _Said) -> float:
        return max(
            (self._end(other) for other in self._items if other is not said),
            default=0.0,
        )

    def _heard(self, said: _Said, now: float) -> str:
        """The text the clock has reached, back to the last whole word."""
        if said.start is None or now <= said.start:
            return ""
        count = int((now - said.start) * self._rate + 1e-6)
        if count >= len(said.text):
            return said.text
        cut = said.text[:count]
        space = cut.rfind(" ")
        return cut[: space + 1] if space >= 0 else ""

    def _prune(self, now: float) -> None:
        self._items = [
            said
            for said in self._items
            if not (said.finished and said.start is not None and self._end(said) <= now)
            and not (said.finished and not said.text)
        ]


class CommandVoice(ClockVoice):
    """Replies in text, said by the session's output Command (text replies).

    Each item is one call of *output*: its text streamed as it arrives (an ``OutputStream``) to a
    Command that takes one, or the whole text, once complete, to one that takes a ``str``. A reply
    has all been said when its call returns: the voice returns once it has spoken. A cut cancels
    the call. ``ClockVoice``'s estimate says how much of a cut reply was heard.

    *span_for* gives the span an item's call runs in (its Command span), so the voice's own spans
    nest under it; *on_said* is told when an item's call has returned, and how: with ``None`` when
    it answered ``"OK"`` (or nothing but a string), a ``NotSaid`` holding any other answer, the
    exception it raised, or the cancel of a cut."""

    def __init__(
        self,
        output: Callable[..., Awaitable[Any]],
        *,
        span_for: Callable[[str], trace.Span | None] = lambda item_id: None,
        on_said: Callable[[str, BaseException | None], None] = lambda item_id, e: None,
        clock: Callable[[], float] = time.monotonic,
        rate: float = SPEAKING_RATE,
        lead_s: float = SPEAKING_LEAD_S,
    ) -> None:
        super().__init__(clock, rate=rate, lead_s=lead_s)
        self._output = output
        self._streams = output_signature(output).streams
        self.span_for = span_for
        self.on_said = on_said
        self._calls: dict[str, asyncio.Task[Any]] = {}
        self._feeds: dict[str, OutputStream] = {}
        self._texts: dict[str, str] = {}

    def say(self, item_id: str, text: str) -> None:
        if not text:
            return
        super().say(item_id, text)
        self._texts[item_id] = self._texts.get(item_id, "") + text
        if not self._streams:
            return  # the whole text goes at `finish`
        feed = self._feeds.get(item_id)
        if feed is None and item_id not in self._calls:
            feed = OutputStream()
            self._feeds[item_id] = feed
            self._start(item_id, feed)
        if feed is not None:
            feed.push(text)

    def finish(self, item_id: str) -> None:
        super().finish(item_id)
        feed = self._feeds.pop(item_id, None)
        if feed is not None:
            feed.close()
        elif not self._streams and item_id not in self._calls:
            text = self._texts.get(item_id, "")
            if text.strip():
                self._start(item_id, text)

    def flush(self, keep: Collection[str] = ()) -> list[CutItem]:
        # A reply whose call has returned was said whole, whatever the estimate says.
        cuts = [
            cut
            for cut in super().flush(keep)
            if not (cut.item_id in self._calls and self._calls[cut.item_id].done())
        ]
        for cut in cuts:
            feed = self._feeds.pop(cut.item_id, None)
            if feed is not None:
                feed.close()
            call = self._calls.get(cut.item_id)
            if call is not None and not call.done():
                call.cancel()
        return cuts

    def unplayed(self) -> Collection[str]:
        """The items whose call has not returned yet, and those whose text is still awaited."""
        waiting = {
            item_id
            for item_id, text in self._texts.items()
            if item_id not in self._calls and text
        }
        return {i for i, call in self._calls.items() if not call.done()} | waiting

    async def close(self) -> None:
        calls = list(self._calls.values())
        for feed in self._feeds.values():
            feed.close()
        for call in calls:
            call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        self._calls.clear()
        self._feeds.clear()
        self._texts.clear()
        await super().close()

    def _start(self, item_id: str, argument: OutputStream | str) -> None:
        # Outside the agent's component: the voice's lines are its own (specs/logging.md).
        with outside_component():
            task = asyncio.get_running_loop().create_task(self._say(item_id, argument))
        self._calls[item_id] = task

    async def _say(self, item_id: str, argument: OutputStream | str) -> None:
        span = self.span_for(item_id)
        error: BaseException | None = None
        try:
            if span is not None:
                with trace.use_span(span, end_on_exit=False):
                    answer = await self._output(argument)
            else:
                answer = await self._output(argument)
            if isinstance(answer, str) and answer != "OK":
                error = NotSaid(answer)
        except asyncio.CancelledError as exc:
            error = exc
        except Exception as exc:  # noqa: BLE001 - a voice failing ends its reply, not the agent
            _logger.warning("the voice failed: %s: %s", type(exc).__name__, exc)
            error = exc
        finally:
            self._texts.pop(item_id, None)
            self._calls.pop(item_id, None)
            # Said, or cut: either way the estimate has nothing more to say of it.
            self._items = [said for said in self._items if said.item_id != item_id]
        self.on_said(item_id, error)
