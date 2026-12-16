"""The ``realtime`` agent: a session on a server speaking the OpenAI Realtime protocol
(specs/realtime-agent.md). Imports only the core of WICA Interaction."""

from wica_interaction.agents.realtime.agent import RealtimeAgent

__all__ = ["RealtimeAgent"]
