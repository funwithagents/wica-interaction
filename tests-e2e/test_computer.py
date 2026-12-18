"""The end-to-end tier on the computer embodiment (specs/e2e.md): the real app — Deepgram Flux,
Claude Haiku, phonon, the hand models — with the cable as its mic and an image file as its webcam,
its echo cancellation on when the room plays its voice back. The scenarios are `scenarios.py`'s,
shared with the robot."""

from __future__ import annotations

import scenarios
from support import E2E, wait_until


def test_startup(computer: E2E) -> None:
    scenarios.startup(computer)


def test_a_spoken_turn_is_heard_and_answered(computer: E2E) -> None:
    scenarios.question(computer)


def test_each_hand_sign_reaches_the_agent(computer: E2E) -> None:
    scenarios.hand_signs(computer)


def test_nothing_is_heard_while_muted(computer: E2E) -> None:
    scenarios.muted(computer)


def _speech_on(e2e: E2E) -> bool:
    session = e2e.system.session
    assert session is not None
    return any(h.name == "speech" and h.activated for h in session.held)


def test_asked_out_loud_the_agent_turns_its_voice_on_then_off(
    computer_self_setup: E2E,
) -> None:
    """Started with its voice ready and off, the agent is asked out loud to speak: it turns
    `speech` on and its reply is played; asked to stop speaking aloud, it turns it off and its
    reply is shown as text (specs/activation.md, "Testing")."""
    e2e = computer_self_setup
    scenarios.startup(e2e)
    assert not _speech_on(e2e)

    since = scenarios.begin(e2e, "turn the voice on")
    e2e.person.say("Please turn on your voice, then say hello to me out loud.")
    turned = e2e.run.expect_action(
        "activate_capability",
        where={"name": "speech"},
        within=scenarios.REPLY_WITHIN_S,
    )
    assert turned.ok, turned.detail
    assert wait_until(lambda: _speech_on(e2e), scenarios.REPLY_WITHIN_S)
    spoken = e2e.run.expect_action(
        "say", state="complete", within=scenarios.SPOKEN_WITHIN_S
    )
    assert spoken.ok, spoken.detail
    assert e2e.system.session is not None
    assert e2e.system.session.output_holder == "speech"
    scenarios.assert_checks(e2e, since=since)

    since = scenarios.begin(e2e, "turn the voice off")
    e2e.person.say("Thank you. Now turn your voice off, and just write to me.")
    off = e2e.run.expect_action(
        "deactivate_capability",
        where={"name": "speech"},
        within=scenarios.REPLY_WITHIN_S,
    )
    assert off.ok, off.detail
    assert wait_until(lambda: not _speech_on(e2e), scenarios.REPLY_WITHIN_S)
    assert e2e.system.session.output_holder == "page"


class TestConversation:
    """One conversation on one running app, a step per test, in order (specs/e2e.md, "The
    conversation")."""

    def test_1_ready(self, computer_conversation: E2E) -> None:
        scenarios.startup(computer_conversation)

    def test_2_a_question_is_answered(self, computer_conversation: E2E) -> None:
        scenarios.question(computer_conversation)

    def test_3_a_sign_reaches_the_agent(self, computer_conversation: E2E) -> None:
        scenarios.sign(computer_conversation)

    def test_5_a_spoken_stop_interrupts(self, computer_conversation: E2E) -> None:
        scenarios.spoken_stop(computer_conversation)

    def test_6_a_shown_stop_interrupts(self, computer_conversation: E2E) -> None:
        scenarios.shown_stop(computer_conversation)

    def test_7_a_note_is_dictated(self, computer_conversation: E2E) -> None:
        scenarios.note(computer_conversation)

    def test_8_the_app_never_heard_itself(self, computer_conversation: E2E) -> None:
        scenarios.never_heard_itself(computer_conversation)
