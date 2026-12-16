"""What was heard, as one World entry: its key, how long it stays, how the page labels it.

Shared by whatever hears the person: the ``hearing`` capability (specs/asr-bridge.md) and an
external agent that hears by itself (specs/realtime-agent.md, "Hearing"). Each registers the
entry with its own serializer and triggering: ``hearing`` wakes WICA's agent with it, the realtime
agent keeps it out of the prompt, since its server already holds what was said.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

SPEECH_INPUT = "speech_input"

# One-shot (specs/app.md, "Inputs are transient"): the step an utterance triggers observes it
# (the coalescing window is ~200 ms), then the World clears it, so a step woken by something else
# never re-reads it as if it were current.
# Long enough for words said while the agent is in a step to still hold when it ends, so they
# are answered (specs/app.md, "Inputs are transient").
SPEECH_INPUT_TTL = timedelta(seconds=5)


def speech_input_label(value: Any) -> str:
    """How the page's transcript labels what was heard."""
    return f'🗣️ "{value}"'
