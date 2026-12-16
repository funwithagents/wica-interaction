"""Functional tests for the ``page`` capability (specs/capability.md, "``page``"): typed text as
the page's own one-shot input, and the text-only ``say`` it provides when no other capability has
a voice. How they reach the agent through the lifecycle is in ``tests/test_system.py``."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from wica import TextPart
from wica.text_output import output_signature

from tests.fakes import utterance
from wica_interaction.capabilities.page.capability import (
    EMPTY_TEXT,
    TEXT_ONLY_SECTION,
    TYPED_INPUT,
    TYPED_INPUT_TTL,
    TYPED_TEXT_SECTION,
    PageCapability,
    TypedText,
)


def test_without_a_fallback_the_page_adds_only_typed_text() -> None:
    page = PageCapability(fallback=False)
    assert page.output is None and page.fallback is None
    assert page.pinned
    assert page.instructions == TYPED_TEXT_SECTION
    (entry,) = page.entries
    assert entry.key == TYPED_INPUT
    assert entry.triggers_llm_call and entry.ttl == TYPED_INPUT_TTL


def test_the_pages_fallback_is_a_text_voice_that_says_its_replies_are_read() -> None:
    page = PageCapability()
    assert (
        page.output is None
    )  # only a fallback: the session uses it while no voice is on
    assert page.fallback is not None
    voice = page.fallback.output
    assert voice.__name__ == "say"  # the tag the persona teaches
    assert output_signature(voice).streams
    doc = voice.__doc__ or ""
    assert "text" in doc and "spoken aloud to the user" not in doc  # read, not heard
    assert page.fallback.instructions == TEXT_ONLY_SECTION
    assert page.instructions == TYPED_TEXT_SECTION
    assert "<say>" not in TEXT_ONLY_SECTION and "tag" not in TEXT_ONLY_SECTION
    assert (
        asyncio.run(asyncio.wait_for(voice(utterance("hello", " there")), 2.0)) == "OK"
    )


@pytest.mark.parametrize("pieces", [(), ("",), ("  \n",)])
def test_the_text_only_say_answers_an_empty_tag_with_an_error(
    pieces: tuple[str, ...],
) -> None:
    fallback = PageCapability().fallback
    assert fallback is not None
    voice = fallback.output
    assert asyncio.run(asyncio.wait_for(voice(utterance(*pieces)), 2.0)) == EMPTY_TEXT


def test_a_typed_line_renders_as_typed_and_none_renders_nothing() -> None:
    (entry,) = PageCapability().entries
    (part,) = entry.serialize_fn("hello", None)
    assert isinstance(part, TextPart) and part.text == 'Someone typed: "hello"'
    assert entry.serialize_fn(None, "hello") == []
    assert entry.display_fn is not None and entry.display_fn("hi") == '⌨️ "hi"'


def test_typed_text_delivers_stripped_lines_only_while_started() -> None:
    delivered: list[tuple[str, Any]] = []
    typed = TypedText()
    typed.submit("too early")  # before start: dropped

    asyncio.run(typed.start(lambda key, value: delivered.append((key, value))))
    typed.submit("  hi  ")
    typed.submit("   ")  # empty: ignored
    typed.submit("")
    asyncio.run(typed.stop())
    typed.submit("too late")

    assert delivered == [(TYPED_INPUT, "hi")]
