# Where the server placed the person's speech, on the latency view

**Status:** Done

Builds [specs/realtime-agent.md](../specs/realtime-agent.md) "What the page shows" (the perception span from the end of the speech as the server placed it, its steps, the microphone's clock) and [specs/latency-view.md](../specs/latency-view.md) "The perception span" (a step's optional lane and detail).

**Why.** A reply to speech through the realtime agent was measured from the server's `speech_stopped` message, which arrives after the server's own end-of-turn silence: the waterfall had no *you speaking* and no *waiting for end of turn*, unlike the local recognizer's. Both servers run report where speech started and stopped in the input audio (`audio_start_ms`, `audio_end_ms`), which the microphone's continuous stream lets the agent turn back into times.

## Steps

1. **`audio.py`**: `AudioClock`, a position in the audio sent to when it was captured (each chunk's last sample at its read time, never faster than real time across a burst; the last 20 000 chunks kept); `Microphone.clock`, fed per chunk sent.
2. **`engine.py`**: `set_audio_clock`; `audio_start_ms` kept from `speech_started`; at `speech_stopped`, the perception span from the end of the speech when both the position and the clock give a time no later than now, with *you speaking* (lane *You*); else from the message, as before. The steps from there to the server's message are written when the reply to the turn ends: the server's own stages when the finished response carries them, else one *wait* step and the transcription.
   - **`huggingface.py`**: `server_stages`, the server's account of a turn (`speech_to_speech.turn_latency`) as stages with their kind and lane; `None` for anything that says nothing of the hearing.
3. **`agent.py`**: the engine given the microphone's clock at `start()`.
4. **`latency.py`**: `ATTR_STEP_LANE` and `ATTR_STEP_DETAIL`, read by the perception head; a perception's own lane is *Hearing* for `speech`, *Seeing* otherwise.
5. **`fake_server.py`**: the two positions reported, from the audio it heard.
6. **Docs**: `docs/guides/latency.md`, the realtime agent's head.

## Tests

`tests/agents/realtime/test_audio.py`: a position to its capture time, a burst never faster than real time, what is no longer kept, the microphone feeding its clock. `test_engine.py`: the measure starting where the server placed the end, with both steps; the server's own account replacing the single wait, its durations end to end; a server that places nothing, measured from its message. `test_huggingface.py`: the account of a spoken reply and of a tool call, as captured from the hosted server, and the records that give none. `test_agent.py`: in a real session on the fake server, the head of a spoken reaction: *you speaking* the tone's 0.3 s, ending at the origin, then the wait.
