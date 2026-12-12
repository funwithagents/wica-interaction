"""The ``speech`` capability: the body's voice (specs/capability.md, specs/embodiment.md).

Every body speaks its own way (a TTS engine through the machine's speakers, tied to its echo
canceller; the robot's own speaker), so each body builds its ``SpeechCapability`` over its own
``say``. What they share is the shape: the voice as the output Command, the "How you speak"
instructions, and the effect the latency view measures.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from wica_interaction.capability import Capability

if TYPE_CHECKING:
    from wica_interaction.embodiment import Voice
    from wica_interaction.latency import EffectStart


def speaking_prompt_section(played: str) -> str:
    """A body's ``speech`` instructions: how the agent speaks, *played* saying where its voice
    comes out (``"out of the robot's speaker"``). Both bodies' voices share it
    (specs/embodiment.md, "Member by member")."""
    return (
        "## How you speak\n\n"
        f"Everything the person hears from you goes through your voice, `say`, played {played}: "
        "**write what you want said inside a `<say>…</say>` tag in your response.** Any text "
        "outside the tag is only private thinking; it is never heard. If you have nothing to add, "
        "do not force a reply — you may choose not to react.\n\n"
        "Keep replies short and natural to hear aloud: a sentence or two, plain spoken language, "
        "no bullet points, headings, code blocks, or emoji. Spell things out the way you would "
        'say them (say "twenty past three", not "3:20 PM").'
    )


class SpeechCapability(Capability):
    """A body's voice: *voice* (its ``say``) as the output Command, taught by "How you speak",
    *played* saying where the voice comes out (``"out of the robot's speaker"``), and *effects*
    the first sound for the latency view. ``voice`` is kept for a UI or a test."""

    def __init__(
        self,
        voice: Voice,
        *,
        played: str,
        description: str,
        effects: Mapping[str, EffectStart] | None = None,
        name: str = "speech",
    ) -> None:
        self.voice = voice
        super().__init__(
            name,
            description,
            output=voice,
            instructions=speaking_prompt_section(played),
            effects=effects,
        )
