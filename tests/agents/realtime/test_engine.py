"""Functional tests for the realtime agent's session logic (`engine.py`), on the fake server with
no device (specs/realtime-agent.md, "Testing")."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from wica import Command, OutputStream

from tests.agents.realtime.harness import Harness, run, settle, until
from wica_interaction.agents.realtime.engine import (
    BACKGROUND_MARKER,
    UNHEARD_NOTE,
    SessionError,
)
from wica_interaction.agents.realtime.judge import InterruptQuestion
from wica_interaction.log_context import current_component, in_component
from wica_interaction.speech_input import SPEECH_INPUT

# --- The instructions ----------------------------------------------------------------------------


def test_the_instructions_hold_the_persona_the_sections_and_the_standing_state() -> (
    None
):
    async def scenario(h: Harness) -> None:
        h.wica.world.update("people_in_view", "Ada is in view.")
        await until(lambda: "Ada is in view." in h.server.instructions)
        assert h.server.instructions.startswith("You are a small robot.")
        h.engine.add_section("game", "## The game\nGuess the drawing.")
        await until(lambda: "Guess the drawing." in h.server.instructions)
        h.wica.world.update("people_in_view", "Nobody is in view.")
        await until(lambda: "Nobody is in view." in h.server.instructions)
        # A standing change asks for no reply.
        assert h.server.sent("response.create") == []

    run(scenario)


# --- World events ---------------------------------------------------------------------------------


def test_a_burst_of_events_is_one_background_item_and_one_request() -> None:
    async def scenario(h: Harness) -> None:
        h.wica.world.update("person_event", "Ada arrived.")
        h.wica.world.update("people_in_view", "Ada is in view.")
        h.wica.world.update("person_event", "Ada waved.")
        await until(lambda: h.server.sent("response.create"))
        await settle()
        assert h.server.user_items() == [f"{BACKGROUND_MARKER} Ada waved."]
        assert len(h.server.sent("response.create")) == 1
        # Text replies: the reply is asked for as text.
        assert h.server.sent("response.create")[0]["response"] == {
            "output_modalities": ["text"]
        }
        assert [e.key for e in h.triggers] == ["person_event"]

    run(scenario)


def test_what_the_person_typed_is_sent_as_their_own_words() -> None:
    async def scenario(h: Harness) -> None:
        h.wica.world.update("typed_input", "Hello there")
        await until(lambda: h.server.sent("response.create"))
        assert h.server.user_items() == ["Hello there"]

    run(scenario)


def test_an_event_whose_reason_lapsed_asks_for_no_reply_and_is_reported_dropped() -> (
    None
):
    async def scenario(h: Harness) -> None:
        h.server.start_response()  # the server is busy answering something
        h.wica.world.update("hand_sign", "Ada shows a stop sign.")
        await until(lambda: h.server.user_items())
        # The sign's time-to-live resets it while the server is busy.
        await until(lambda: h.wica.world.get("hand_sign") is None)
        h.server.finish_response()
        await settle()
        assert h.server.sent("response.create") == []
        assert [e.key for e in h.dropped] == ["hand_sign"]

    run(scenario)


# --- Commands --------------------------------------------------------------------------------------


def _wave(direction: str = "left") -> str:
    """Wave a hand."""
    return f"waved {direction}"


def _fall() -> str:
    """Fall over."""
    raise RuntimeError("the floor is gone")


def test_a_command_runs_outside_the_agents_component() -> None:
    """So that a line its library logs is found by its logger (specs/logging.md)."""
    seen: list[str | None] = []

    def _look() -> str:
        """Look around."""
        seen.append(current_component())
        return "seen"

    async def main() -> None:
        with in_component("agent"):  # as the session starts it
            h = Harness()
            h.engine.register_command(Command(_look))
            await h.start()
        try:
            with in_component("agent"):
                h.server.start_response()
                call = h.server.call("_look", {})
                h.server.finish_response()
            await until(lambda: call in h.server.outputs())
        finally:
            await h.close()

    asyncio.run(main())
    assert seen == [None]


def test_a_tool_call_runs_the_command_and_gets_exactly_one_output() -> None:
    async def scenario(h: Harness) -> None:
        h.server.start_response()
        call = h.server.call("_wave", {"direction": "right"})
        h.server.finish_response()
        await until(lambda: call in h.server.outputs())
        assert h.server.outputs()[call] == "waved right"
        (execution,) = h.commands().values()
        assert execution.state == "complete" and execution.result == "waved right"
        # The output holds the outcome: the World keeps no entry for a finished call.
        assert h.in_world() == {}
        # The completion asks for a reply.
        await until(lambda: h.server.sent("response.create"))
        assert [c.name for c in h.ended] == ["_wave"]
        assert h.ended[0].triggers_step and not h.ended[0].is_output

    async def main() -> None:
        h = Harness()
        h.engine.register_command(Command(_wave))
        h.engine.register_command(Command(_fall))
        await h.start()
        try:
            await scenario(h)
        finally:
            await h.close()

    asyncio.run(main())


def test_a_call_is_in_the_world_while_it_runs_and_retired_once_answered() -> None:
    """A running call is an entry the model can cancel by id; each call, cancelled, failed or
    complete, leaves the World once its output is sent, so finished calls do not pile up."""
    release = asyncio.Event()

    async def _hold() -> str:
        """Hold until released."""
        await release.wait()
        return "released"

    async def main() -> None:
        h = Harness()
        h.engine.register_command(Command(_hold))
        h.engine.register_command(Command(_fall))
        await h.start()
        try:
            h.server.start_response()
            held = h.server.call("_hold", {})
            cut = h.server.call("_hold", {})
            fell = h.server.call("_fall", {})
            h.server.finish_response()
            await until(lambda: fell in h.server.outputs())
            running = h.in_world()
            assert sorted(e.state for e in running.values()) == ["running", "running"]
            (first, second) = sorted(running, key=lambda k: int(k.rsplit("c", 1)[1]))
            await until(
                lambda: "Actions still running, by id:" in h.server.instructions
            )
            assert (
                f"- {first.removeprefix('agent:command:')}: " in h.server.instructions
            )

            assert h.engine.cancel_command(second.removeprefix("agent:command:"))
            await until(lambda: cut in h.server.outputs())
            assert h.server.outputs()[cut] == "cancelled"
            assert list(h.in_world()) == [first]

            release.set()
            await until(lambda: held in h.server.outputs())
            assert h.server.outputs()[held] == "released"
            assert h.in_world() == {}
            await until(lambda: "Actions still running" not in h.server.instructions)
            assert sorted(c.state for c in h.ended) == [
                "cancelled",
                "complete",
                "failed",
            ]
        finally:
            release.set()
            await h.close()

    asyncio.run(main())


def test_a_failing_command_and_an_unknown_one_are_failures_of_the_call() -> None:
    async def main() -> None:
        h = Harness()
        h.engine.register_command(Command(_fall))
        await h.start()
        try:
            h.server.start_response()
            fell = h.server.call("_fall", {})
            ghost = h.server.call("ghost", {})
            unreadable = h.server.call("_fall", "{not json")
            h.server.finish_response()
            await until(lambda: len(h.server.outputs()) == 3)
            outputs = h.server.outputs()
            assert outputs[fell] == "failed: the floor is gone"
            assert outputs[ghost].startswith("failed: ")
            assert outputs[unreadable].startswith("failed: unreadable arguments")
        finally:
            await h.close()

    asyncio.run(main())


def test_commands_are_taken_and_dropped_while_running_and_reserved_names_refused() -> (
    None
):
    """While the session runs, a Command taken or dropped sends the server the tools as they now
    are; a call to a dropped one fails as an unknown Command (specs/activation.md, "With an
    external agent")."""

    async def main() -> None:
        h = Harness()
        with pytest.raises(ValueError, match="realtime agent's own"):
            h.engine.register_command(Command(_wave, name="stop_speaking"))
        await h.start()
        try:
            h.engine.register_command(Command(_wave))
            await until(lambda: "_wave" in [t.get("name") for t in h.server.tools])
            h.server.start_response()
            call = h.server.call("_wave", {"direction": "left"})
            h.server.finish_response()
            await until(lambda: call in h.server.outputs())
            assert h.server.outputs()[call] == "waved left"

            h.engine.unregister_command("_wave")
            await until(lambda: "_wave" not in [t.get("name") for t in h.server.tools])
            h.server.start_response()
            late = h.server.call("_wave", {"direction": "right"})
            h.server.finish_response()
            await until(lambda: late in h.server.outputs())
            assert h.server.outputs()[late].startswith("failed: ")
        finally:
            await h.close()

    asyncio.run(main())


def test_the_voice_can_change_while_text_replies_run() -> None:
    async def scenario(h: Harness) -> None:
        other: list[str] = []

        async def say(text: OutputStream) -> str:
            """Say something aloud, elsewhere."""
            other.append(await text.read())
            return "OK"

        h.engine.set_voice(say)
        h.server.start_response()
        h.server.write("Over here.", item_id="item_resp_1")
        h.server.finish_response()
        await until(lambda: other == ["Over here."])
        assert h.voice.said == []

    run(scenario)


# --- Speaking, text replies -------------------------------------------------------------------


def test_a_reply_goes_to_the_output_command_and_is_complete_when_the_call_returns() -> (
    None
):
    async def scenario(h: Harness) -> None:
        h.voice.holding = True
        h.server.start_response()
        h.server.write("Hello ", done=False)
        h.server.write("there.", item_id="item_resp_1")
        h.server.finish_response()
        await until(lambda: h.voice.said == ["Hello there."])
        (say,) = h.says().values()
        assert say.state == "running" and say.args == {"text": "Hello there."}
        assert list(h.in_world()) == list(h.says())  # in the World while it is said
        h.voice.release.set()
        await until(lambda: next(iter(h.says().values())).state == "complete")
        # Said: the server holds it, and the World no longer does.
        assert h.in_world() == {}
        assert [i.is_output for i in h.started] == [True]
        assert [(e.name, e.state, e.is_output) for e in h.ended] == [
            ("say", "complete", True)
        ]

    run(scenario)


def test_a_reply_the_voice_did_not_say_is_deleted_and_fails_with_why() -> None:
    async def scenario(h: Harness) -> None:
        h.voice.answer = "Not said: app 'follow-me' is playing and runs alone."
        h.voice.holding = True
        h.server.start_response()
        h.server.write("Hello ", done=False)
        await until(lambda: h.says())
        h.voice.release.set()  # the voice answers while the text is still arriving
        await asyncio.sleep(0.05)
        assert h.server.sent("conversation.item.delete") == []  # not mid-response
        h.server.write("there.", item_id="item_resp_1")
        h.server.finish_response()
        await until(lambda: h.server.sent("conversation.item.delete"))
        assert h.server.sent("conversation.item.delete") == [
            {"type": "conversation.item.delete", "item_id": "item_resp_1"}
        ]
        assert h.server.assistant_items() == []  # nothing counted as heard
        (say,) = h.says().values()
        assert say.state == "failed"
        assert say.error == "Not said: app 'follow-me' is playing and runs alone."
        assert [(e.name, e.state) for e in h.ended] == [("say", "failed")]
        # In its place, the model is told why, and asked for no reply.
        assert h.server.user_items() == [
            f"{BACKGROUND_MARKER} {UNHEARD_NOTE}{say.error}"
        ]
        await settle()
        assert h.server.sent("response.create") == []

    run(scenario)


def test_a_reply_refused_after_its_response_is_deleted_at_once() -> None:
    async def scenario(h: Harness) -> None:
        h.voice.answer = "TTS error: the robot is unreachable"
        h.voice.holding = True
        h.server.start_response()
        h.server.write("Hello there.")
        h.server.finish_response()
        await until(lambda: h.voice.said)
        h.voice.release.set()
        await until(lambda: h.server.sent("conversation.item.delete"))
        (say,) = h.says().values()
        assert say.state == "failed"
        assert h.server.user_items() == [
            f"{BACKGROUND_MARKER} {UNHEARD_NOTE}TTS error: the robot is unreachable"
        ]
        await settle()
        assert h.server.sent("response.create") == []

    run(scenario)


def test_a_cut_reply_is_replaced_by_the_words_heard() -> None:
    async def scenario(h: Harness) -> None:
        h.voice.holding = True
        h.server.start_response()
        h.server.write("one two three four five six seven")
        h.server.finish_response()
        await until(lambda: h.voice.said)
        # 10 characters a second from 0.5 s: at 1.4 s, "one two " has been heard.
        h.now = 1.4
        h.server.start_response()
        stop = h.server.call("stop_speaking", {})
        h.server.finish_response()
        await until(lambda: stop in h.server.outputs())
        assert h.server.outputs()[stop] == "You stopped talking."
        assert h.server.sent("conversation.item.delete") == [
            {"type": "conversation.item.delete", "item_id": "item_resp_1"}
        ]
        assert h.server.assistant_items() == ["one two"]
        (say,) = h.says().values()
        assert say.state == "cancelled"
        assert h.in_world() == {}

    run(scenario)


# --- Hearing ----------------------------------------------------------------------------------------


def test_what_the_person_said_is_written_out_of_the_prompt_and_answered() -> None:
    async def scenario(h: Harness) -> None:
        h.server.person_spoke("What is the capital of France?")
        await until(lambda: h.server.sent("response.create"))
        assert h.wica.world.get(SPEECH_INPUT) == "What is the capital of France?"
        assert "capital of France" not in h.server.instructions
        assert [e.key for e in h.triggers] == [SPEECH_INPUT]
        # The server's session was told the agent answers the person itself.
        update = h.server.sent("session.update")[0]["session"]
        assert update["audio"]["input"]["turn_detection"]["create_response"] is False

    run(scenario)


# --- Interrupting -----------------------------------------------------------------------------------


def _judge(answer: bool | Exception, asked: list[InterruptQuestion]) -> Any:
    async def judge(question: InterruptQuestion) -> bool:
        asked.append(question)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return judge


@pytest.mark.parametrize(("answer", "cancelled"), [(True, True), (False, False)])
def test_the_judge_is_asked_while_a_reply_is_generated(
    answer: bool, cancelled: bool
) -> None:
    asked: list[InterruptQuestion] = []

    async def scenario(h: Harness) -> None:
        h.server.start_response()
        h.server.write("Once upon a time", done=False)
        h.wica.world.update("person_event", "Ada shows a stop sign.")
        await until(lambda: asked)
        await settle()
        assert asked[0].events == ["Ada shows a stop sign."]
        assert asked[0].speech == "Once upon a time"
        assert bool(h.server.sent("response.cancel")) is cancelled

    run(scenario, judge=_judge(answer, asked))


def test_a_failing_judge_cuts_nothing_and_an_idle_session_asks_none() -> None:
    asked: list[InterruptQuestion] = []

    async def scenario(h: Harness) -> None:
        h.wica.world.update("person_event", "Ada arrived.")  # nothing being generated
        await until(lambda: h.server.sent("response.create"))
        await settle()
        assert asked == []
        h.server.write("Hello", done=False)
        h.wica.world.update("person_event", "Ada waved.")
        await until(lambda: asked)
        await settle()
        assert h.server.sent("response.cancel") == []

    run(scenario, judge=_judge(RuntimeError("no model"), asked))


@pytest.mark.parametrize("barge_in", [True, False])
def test_the_person_speaking_over_a_reply_cuts_it_with_barge_in_only(
    barge_in: bool,
) -> None:
    async def scenario(h: Harness) -> None:
        h.voice.holding = True
        h.server.start_response()
        h.server.write("A long story.")
        h.server.finish_response()
        await until(lambda: h.voice.said)
        h.now = 1.0
        h.server.person_starts_speaking()
        await settle()
        (say,) = h.says().values()
        assert (say.state == "cancelled") is barge_in

    run(scenario, barge_in=barge_in)


# --- Audio replies ----------------------------------------------------------------------------


def test_with_the_servers_voice_audio_is_played_and_a_cut_is_truncated_where_heard() -> (
    None
):
    async def scenario(h: Harness) -> None:
        h.server.start_response()
        h.server.speak("A long story.", seconds=3.0)
        h.server.finish_response()
        await until(lambda: h.says())
        h.now = 1.25
        assert h.engine.stop_speaking()
        await until(lambda: h.server.sent("conversation.item.truncate"))
        (truncate,) = h.server.sent("conversation.item.truncate")
        assert truncate["audio_end_ms"] == 1250
        (say,) = h.says().values()
        assert say.state == "cancelled" and say.args == {"text": "A long story."}
        # The server answers the person itself.
        update = h.server.sent("session.update")[0]["session"]
        assert update["audio"]["input"]["turn_detection"]["create_response"] is True

    run(scenario, audio_replies=True)


def test_with_the_servers_voice_a_reply_is_complete_once_all_was_played() -> None:
    async def scenario(h: Harness) -> None:
        h.server.start_response()
        h.server.speak("Hi.", seconds=0.5)
        h.server.finish_response()
        await until(lambda: h.says())
        h.now = 0.6
        await until(lambda: next(iter(h.says().values())).state == "complete")

    run(scenario, audio_replies=True)


# --- Reactions ----------------------------------------------------------------------------------


def test_a_reaction_is_recorded_per_response_with_its_trigger_and_its_reply() -> None:
    async def scenario(h: Harness) -> None:
        h.server.person_spoke("Hello")
        await until(lambda: h.server.sent("response.create"))
        h.server.start_response()
        h.server.write("Hi!")
        h.server.finish_response()
        await until(lambda: h.reactions)
        (reaction,) = h.reactions
        assert [t.key for t in reaction.triggers] == [SPEECH_INPUT]
        assert reaction.outcome == "ok" and reaction.text_length == len("Hi!")
        assert len(reaction.command_call_ids) == 1
        assert reaction.first_output_at is not None
        # The prompt the panels show: the instructions, then the items sent since.
        assert h.prompts and "You are a small robot." in h.prompts[0][0].content

    run(scenario)


def _speech_record(
    clock: Any,
    *,
    start_ms: int | None,
    end_ms: int | None,
    metadata: dict[str, str] | None = None,
) -> Any:
    """The latency record of one spoken turn answered, the server placing its speech at
    *start_ms* and *end_ms* of the input audio (or not saying), the engine given *clock*, the
    finished response carrying *metadata*."""
    from wica_interaction.latency import LatencyCollector, install_tracing

    collector = LatencyCollector()
    install_tracing(collector, environ={})
    records: list[Any] = []

    async def scenario(h: Harness) -> None:
        collector.attach(h.wica)
        h.engine.set_audio_clock(clock)
        h.server.person_starts_speaking(audio_start_ms=start_ms)
        h.server.person_spoke("Hello", audio_end_ms=end_ms)
        await until(lambda: h.server.sent("response.create"))
        h.server.start_response()
        h.server.write("Hi!")
        h.server.finish_response(metadata=metadata)
        await until(lambda: collector.snapshot().records)
        records.extend(collector.snapshot().records)

    try:
        run(scenario)
    finally:
        install_tracing(LatencyCollector(), environ={})
    (record,) = records
    return record


def _clock_from(seconds_ago: float) -> Any:
    """A clock whose audio at 0 ms of the stream was captured *seconds_ago*."""
    import time

    base = time.time_ns() - round(seconds_ago * 1e9)
    return lambda ms: base + round(ms * 1_000_000)


def _seconds(step: Any) -> float:
    return (step.ended_at - step.started_at).total_seconds()


def test_where_the_server_placed_the_speech_starts_the_measure_and_shows_the_wait() -> (
    None
):
    record = _speech_record(_clock_from(3.0), start_ms=1000, end_ms=2400)
    head = {s.name: s for s in record.steps}
    assert record.origin_measured
    assert record.origin_at == head["you speaking"].ended_at
    assert _seconds(head["you speaking"]) == pytest.approx(1.4)
    waiting = head["the server confirming the end of your turn"]
    assert (waiting.lane, waiting.kind) == ("Hearing", "wait")
    # From the end of the speech (2.4 s into the stream, 0.6 s ago) to the server's message.
    assert _seconds(waiting) == pytest.approx(0.6, abs=0.1)
    assert head["the server transcribing"].kind == "work"


def test_the_servers_own_account_of_a_turn_replaces_the_single_wait() -> None:
    # As Hugging Face's speech-to-speech server reports a spoken reply.
    latency = {
        "source": "speech",
        "vad_decision_s": 0.10,
        "hold_s": 0.05,
        "stt_s": 0.12,
        "llm_first_tts_s": 0.20,
        "llm_s": 0.9,
        "tts_ttfa_s": 0.08,
        "e2e_s": 0.58,
        "version": 2,
    }
    record = _speech_record(
        _clock_from(3.0),
        start_ms=1000,
        end_ms=2400,
        metadata={"speech_to_speech.turn_latency": json.dumps(latency)},
    )
    steps = [s for s in record.steps if s.started_at >= record.origin_at]
    head = [(s.name, s.lane, s.kind) for s in steps[:6]]
    assert head == [
        ("deciding you had finished", "Hearing", "wait"),
        ("confirming the end of your turn", "Hearing", "wait"),
        ("the server transcribing", "Hearing", "work"),
        ("the server's model", "Agent", "work"),
        ("the server's voice starting", "Voice", "work"),
        ("not reported by the server", "Hearing", "not_measured"),
    ]
    # The server's durations, end to end from the end of the speech; the model's is its time to
    # the first sentence, not its whole generation.
    assert [round(_seconds(s), 2) for s in steps[:5]] == [0.10, 0.05, 0.12, 0.20, 0.08]
    assert steps[0].started_at == record.origin_at
    # What is left of the 0.6 s before the server's events arrived.
    assert _seconds(steps[5]) == pytest.approx(0.05, abs=0.1)
    names = [s.name for s in record.steps]
    assert "the server confirming the end of your turn" not in names
    assert names.count("the server transcribing") == 1
    # The summary counts each stage in its own column, though all come before the server says
    # what it heard: the model's time is the agent's, the voice's start the output's.
    shares = record.shares
    assert shares is not None
    assert shares.input_wait == pytest.approx(0.15, abs=0.01)
    # At least the server's own durations, to within the microsecond the timestamps are rounded to.
    assert shares.agent_work >= 0.20 - 1e-5
    assert shares.output >= 0.08 - 1e-5
    assert shares.input_work == pytest.approx(0.12 + _seconds(steps[5]), abs=0.02)
    assert (
        shares.input_wait
        + shares.input_work
        + shares.agent_wait
        + shares.agent_work
        + shares.output
    ) == pytest.approx(record.total)


def test_a_server_that_places_no_speech_is_measured_from_its_message() -> None:
    record = _speech_record(lambda ms: 0, start_ms=None, end_ms=None)
    names = [s.name for s in record.steps]
    assert "you speaking" not in names
    assert "the server confirming the end of your turn" not in names
    assert names[0] == "the server transcribing"


# --- The session ----------------------------------------------------------------------------------


def test_a_refused_session_fails_the_start() -> None:
    async def main() -> None:
        h = Harness()
        h.server._refuse_session = True
        h.wica.start()
        try:
            with pytest.raises(SessionError, match="refused the session"):
                await h.engine.start()
        finally:
            h.wica.stop()

    asyncio.run(main())


def test_a_session_the_server_closes_is_the_engines_error() -> None:
    async def scenario(h: Harness) -> None:
        await h.server.close()
        await until(lambda: h.engine.error is not None)
        assert h.engine.error == "the server closed the session"

    run(scenario)


def test_tool_schemas_carry_the_commands_and_the_two_built_in_tools() -> None:
    async def main() -> None:
        h = Harness()
        h.engine.register_command(Command(_wave))
        await h.start()
        try:
            names = [tool["name"] for tool in h.server.tools]
            assert names == ["_wave", "stop_speaking", "cancel_command"]
            assert json.dumps(h.server.tools)  # plain JSON, as the wire needs
        finally:
            await h.close()

    asyncio.run(main())


def test_extra_session_fields_are_merged_into_the_set_up_and_the_rate_is_named() -> (
    None
):
    extra = {
        "audio": {
            "input": {
                "transcription": {"model": "gpt-4o-mini-transcribe"},
                "turn_detection": {"type": "semantic_vad"},
            },
            "output": {"voice": "marin"},
        }
    }

    async def scenario(h: Harness) -> None:
        session = h.server.sent("session.update")[0]["session"]
        audio = session["audio"]
        assert audio["input"]["transcription"] == {"model": "gpt-4o-mini-transcribe"}
        assert audio["output"]["voice"] == "marin"
        # Merged, not replaced: the agent's own fields stay.
        assert audio["input"]["turn_detection"] == {
            "type": "semantic_vad",
            "create_response": False,
            "interrupt_response": False,
        }
        assert audio["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
        assert session["instructions"].startswith("You are a small robot.")
        # Only the set-up carries them: a later update changes the instructions alone.
        h.wica.world.update("people_in_view", "Ada is in view.")
        await until(lambda: len(h.server.sent("session.update")) > 1)
        later = h.server.sent("session.update")[-1]["session"]
        assert set(later) == {"type", "instructions"}

    run(scenario, extra_session=extra)


def test_hugging_faces_native_rate_is_sent_as_no_rate() -> None:
    async def scenario(h: Harness) -> None:
        session = h.server.sent("session.update")[0]["session"]
        assert session["audio"]["input"]["format"] == {
            "type": "audio/pcm",
            "rate": None,
        }

    run(scenario, audio_rate=16000)
