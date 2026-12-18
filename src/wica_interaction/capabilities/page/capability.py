"""The ``page`` capability: what the page itself gives the agent (specs/capability.md, "``page``").

In WICA Interaction's app the page is the process's shell, so ``PageCapability`` is built by the
app always and is never listed in the config; another app with a page of its own may add it too. It gives the agent two things:

- **Typed text**: the typed-text box writes ``typed_input``, the page's own one-shot input, so a
  typed line is never told to the model as heard.
- **The fallback output**: a ``say`` that plays nothing, which the session makes the output
  Command while no activated capability carries one (no ``speech``), so the model still has a way
  to address the person (WICA teaches it) and the replies are read on the page, whatever the body
  (specs/activation.md, "The fallback output").
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from wica import Content, OutputStream, TextPart

from wica_interaction.capability import Capability, Deliver, Fallback, InputEntry

TYPED_INPUT = "typed_input"

# One-shot, like what is heard (specs/app.md, "Inputs are transient"): the step the line triggers
# observes it, then the World clears it and it is gone from every later prompt.
# As for speech: what was typed while the agent is in a step is answered after it.
TYPED_INPUT_TTL = timedelta(seconds=5)

# What the text-only `say` answers for a tag with nothing in it.
EMPTY_TEXT = "Error: text must not be empty"

TYPED_TEXT_SECTION = """## Typed text

The person may also type to you instead of speaking. A typed line arrives as `typed_input`, and it is \
gone again a moment later, like what you hear. Answer it as you would answer the same words said \
out loud."""

# The persona files describe a spoken conversation: without a voice, the model must know its replies
# are read.
TEXT_ONLY_SECTION = """## Your replies are shown as text

You have no voice here. The person still talks to you out loud, but what you say to them is \
shown as text on their screen, not spoken. Write it to be read: keep it short and plain, with no \
headings, bullet points or code blocks, and write numbers and times the usual written way \
("3:20 PM")."""


def _typed_input(value: Any, previous: Any) -> Content:
    """A typed line as the prompt carries it; ``None`` (nothing typed yet, or the line expired)
    renders nothing, so the entry is omitted."""
    if value is None:
        return []
    return [TextPart(f'Someone typed: "{value}"')]


class TextVoice:
    """The output Command when no capability has a voice: a ``say`` that speaks nothing. The page
    already shows what the agent set out to say, from the Command's own text. Its own class because
    its docstring is what WICA tells the model the output Command does, which must not say "spoken
    aloud"."""

    async def say(self, text: OutputStream) -> str:
        """Your replies to the user: shown as text on their screen. Nothing is spoken aloud."""
        if not (await text.read()).strip():
            return EMPTY_TEXT
        return "OK"


class TypedText:
    """The typed-text box's producer: it holds the ``deliver`` the lifecycle gives it at start, and
    ``submit`` writes a line through it. Before start and after stop a line is dropped, as every
    input of the app is while the agent is not running."""

    def __init__(self) -> None:
        self._deliver: Deliver | None = None

    async def start(self, deliver: Deliver) -> None:
        self._deliver = deliver

    async def stop(self) -> None:
        self._deliver = None

    def submit(self, text: str) -> None:
        """Deliver *text* as ``typed_input``, stripped; an empty or whitespace line is ignored."""
        text = text.strip()
        deliver = self._deliver
        if text and deliver is not None:
            deliver(TYPED_INPUT, text)


class PageCapability(Capability):
    """Typed text from a page, and the replies shown there. ``typed`` is the producer the page's
    text box writes through (``submit``)."""

    description = "Typed text from the page, and the replies shown there"
    pinned = True

    def __init__(self, *, fallback: bool = True, name: str = "page") -> None:
        """With *fallback* (the default), it carries the text-only ``say`` as its fallback, with
        the section telling the model its replies are read: the session uses it while no activated
        capability has a voice. Without, it gives typed text only (an external agent that plays its
        replies itself)."""
        self.typed = TypedText()
        super().__init__(
            name,
            entries=(
                InputEntry(
                    key=TYPED_INPUT,
                    type=str,
                    serialize_fn=_typed_input,
                    triggers_llm_call=True,
                    ttl=TYPED_INPUT_TTL,
                    display_fn=lambda value: f'⌨️ "{value}"',
                ),
            ),
            instructions=TYPED_TEXT_SECTION,
            producer=self.typed,
            fallback=Fallback(TextVoice().say, TEXT_ONLY_SECTION) if fallback else None,
        )

    def submit(self, text: str) -> None:
        """A typed line: delivered as ``typed_input``, stripped; an empty line is ignored, and a
        line is dropped while the agent is not running."""
        self.typed.submit(text)
