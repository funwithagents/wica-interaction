"""Functional tests for the Gradio presentation layer's view logic (`app_ui`) — no browser.

Covers the app's `display_entry` hook (how its World entries read to a person in the contrib panels)
and the ASR status line. The three observability panels themselves are WICA's `wica.contrib.gradio`
components, tested in WICA's own suite, not here. See specs/app.md ("What the user sees").
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import gradio as gr
import numpy as np
import pytest
from asr_engine.engine import ASREngine
from asr_engine.vad.gate import VadState
from wica import CommandExecution
from wica.contrib.gradio import EntryDisplay
from wica.events import Event
from wica.world import WorldEntry, WorldEntryVersion

from tests.fakes import FakeEmbodiment
from tests.test_latency import reaction_trace
from wica_interaction.app.system import AppSystem
from wica_interaction.app.ui import (
    LatencyPanel,
    _label,
    apply_ticks,
    build_ui,
    capability_rows,
    changeable,
    display_entry,
    entry_display,
    mute_label,
    tick_asr,
    tick_view,
    tick_vision,
    toggle_mute,
    turned_on,
)
from wica_interaction.capabilities.hand_signs.gesture_input import GestureInput
from wica_interaction.capabilities.hearing.asr_bridge import AsrBridge
from wica_interaction.embodiment import EmbodimentView
from wica_interaction.latency import LatencyCollector
from wica_interaction.microphone_device import MicrophoneDevice
from wica_interaction.session import Session


def _entry(key: str, value: Any) -> WorldEntry:
    return WorldEntry(
        key=key,
        type=type(value),
        bypass_coalescing=False,
        current=WorldEntryVersion(id=1, value=value, timestamp=datetime.now(UTC)),
        previous=None,
    )


def _command_entry(call_id: str, name: str, args: dict[str, Any]) -> WorldEntry:
    return _entry(
        f"agent:command:{call_id}",
        CommandExecution(name=name, args=args, state="running"),
    )


def test_display_entry_labels_the_app_entries() -> None:
    """The person-facing rendering of the app's entries: the speech input as what was said, the
    voice titled by channel with the spoken text as body, everything else left to the generic
    default (None)."""
    assert display_entry(_entry("speech_input", "hi")) == EntryDisplay('🗣️ "hi"')
    # An empty final (closed on silence) still reads as speech — an empty quote, not a blank.
    assert display_entry(_entry("speech_input", "")) == EntryDisplay('🗣️ ""')
    assert display_entry(
        _command_entry("c1", "say", {"text": "hi there"})
    ) == EntryDisplay("🗣️ say", "hi there")
    assert (
        display_entry(_command_entry("c2", "play_emotion", {"name": "happy"})) is None
    )
    assert display_entry(_entry("something_else", "value")) is None


@dataclass(frozen=True)
class _Shown(AppSystem):
    """A system showing the parts it is given, which `AppSystem` looks up in its session."""

    input_displays: Any = None  # pyright: ignore[reportIncompatibleMethodOverride]
    bridge: AsrBridge | None = None  # pyright: ignore[reportIncompatibleMethodOverride]
    gesture: GestureInput | None = None  # pyright: ignore[reportIncompatibleMethodOverride]


def test_entry_display_labels_the_bodys_entries_by_their_own_wording() -> None:
    """An embodiment's entry is labelled by its own `display_fn` (the robot's `👤 …`); a cleared one
    (`None`, still labelling a reaction whose prompt carried it) and every app entry fall through to
    `display_entry`, so the app's labels are unchanged."""
    system = _Shown(
        loop=None,
        display_name="fake body",
        embodiment=None,
        wica=None,
        missing=[],
        input_displays={"person_event": lambda value: f"👤 {value}"},
    )
    display = entry_display(system)
    assert display(_entry("person_event", "A person came into view.")) == EntryDisplay(
        "👤 A person came into view."
    )
    assert display(_entry("person_event", None)) is None
    assert display(_entry("speech_input", "hi")) == EntryDisplay('🗣️ "hi"')
    assert display(_entry("something_else", "value")) is None


class _FakeEngine:
    """The slice of `ASREngine` the bridge's `status()` reads."""

    def __init__(self) -> None:
        self.on_speech_segment: Any = None
        self.dictating = False
        self.segmentation_mode = "utterance"
        self.vad_state: VadState | None = None  # no VAD configured

    def status(self) -> dict[str, Any]:
        return {"running": True}


def _system_with_mic(
    capture_error: str | None, session: Session | None = None
) -> AppSystem:
    bridge = AsrBridge(
        cast(ASREngine, _FakeEngine()),
        on_final_segment=lambda _text: None,
        mic_error=lambda: capture_error,
    )
    return _system(bridge=bridge, session=session)


def _system(
    *,
    bridge: AsrBridge | None = None,
    gesture: GestureInput | None = None,
    embodiment: FakeEmbodiment | None = None,
    display_name: str | None = None,
    session: Session | None = None,
) -> AppSystem:
    """A bare `AppSystem` carrying only what the view under test reads. `display_name` defaults to
    the body's, as `build_system` sets it; pass it alone for a body that failed to enter."""
    if display_name is None and embodiment is not None:
        display_name = embodiment.display_name
    return _Shown(
        loop=None,
        display_name=display_name,
        embodiment=embodiment,
        wica=None,
        bridge=bridge,
        gesture=gesture,
        missing=[],
        session=session,
    )


@pytest.fixture
def heard() -> Iterator[Session]:
    """A session whose body in use has a microphone, and nothing that listens to it."""
    session = Session()
    assert session.enter(FakeEmbodiment())
    yield session
    session.close()


def test_the_mute_button_flips_the_mic_and_says_what_a_click_does(
    heard: Session,
) -> None:
    """A click mutes the body's microphone, whatever listens to it, and the status says so; a
    second click unmutes."""
    assert heard.embodiment is not None
    microphone = heard.embodiment.device("microphone", MicrophoneDevice)
    system = _system_with_mic(None, heard)
    assert system.can_mute
    assert mute_label(system) == "Mute microphone"
    assert "Muted" not in tick_asr(system)[1]

    label, status = toggle_mute(system)
    assert microphone.muted
    assert label == "Unmute microphone" and mute_label(system) == label
    assert "Muted" in status and "hears nothing" in status

    label, status = toggle_mute(system)
    assert not microphone.muted
    assert label == "Mute microphone"
    assert "Muted" not in status


def test_a_dead_mic_is_reported_ahead_of_the_mute(heard: Session) -> None:
    heard.mute(True)
    status = tick_asr(_system_with_mic("mic stream ended", heard))[1]
    assert "mic stream ended" in status
    assert "Muted" not in status


def test_on_a_body_without_a_microphone_the_mute_does_nothing() -> None:
    session = Session()
    try:
        assert session.enter(FakeEmbodiment(devices=("camera", "speaker")))
        system = _system_with_mic(None, session)
        assert not system.can_mute
        assert toggle_mute(system)[0] == "Mute microphone"
        assert not session.muted and "Muted" not in tick_asr(system)[1]
    finally:
        session.close()


def test_asr_status_line_flags_a_dead_mic_stream() -> None:
    """The engine still says "running", but the status line tells the user capture has stalled."""
    _, healthy, _, _ = tick_asr(_system_with_mic(None))
    assert "running" in healthy and "capture" not in healthy

    _, stalled, _, _ = tick_asr(_system_with_mic("mic stream ended"))
    assert "running" in stalled
    assert "capture" in stalled and "mic stream ended" in stalled


def test_the_asr_section_says_whether_speech_is_detected() -> None:
    engine = _FakeEngine()
    system = _system(
        bridge=AsrBridge(cast(ASREngine, engine), on_final_segment=lambda _t: None)
    )
    assert "no VAD" in tick_asr(system)[3]
    engine.vad_state = VadState()
    assert tick_asr(system)[3] == "**Voice activity:** ⚪ no speech"
    engine.vad_state = VadState(speaking=True)
    assert tick_asr(system)[3] == "**Voice activity:** 🟢 speech detected"
    engine.vad_state = VadState(speaking=True, failed_open=True)
    assert "VAD failed" in tick_asr(system)[3]
    assert tick_asr(_system())[3] == ""  # no ASR at all: no line


# --- The Vision line (specs/app.md, "Vision line"; specs/gesture-input.md) --------------------


class _Gesture:
    """Stands in for a `GestureInput` — only `status()` is read."""

    def __init__(self, **status: Any) -> None:
        base = {
            "running": True,
            "signs": [None, None],
            "hands": [],
            "max_hands": 2,
            "target_fps": 5.0,
            "stream_fps": None,
            "hand_fps": None,
            "classifier_fps": None,
            "capture_error": None,
            "error": None,
        }
        self._status = {**base, **status}

    def status(self) -> dict[str, Any]:
        return dict(self._status)


def _system_with_gesture(gesture: _Gesture | None) -> AppSystem:
    return _system(gesture=cast(GestureInput, gesture) if gesture is not None else None)


def test_display_entry_labels_each_hand_sign_input() -> None:
    assert display_entry(_entry("hand_gesture_1", "stop")) == EntryDisplay(
        "✋ hand 1: stop"
    )
    assert display_entry(_entry("hand_gesture_2", "two")) == EntryDisplay(
        "✋ hand 2: two"
    )
    assert display_entry(_entry("hand_gesture_1", None)) == EntryDisplay(
        "✋ hand 1: no sign"
    )
    # A key that only looks like one: the generic default (None) still applies.
    assert display_entry(_entry("hand_gesture_left", "stop")) is None


def test_vision_line_without_gesture_input_says_off() -> None:
    assert "off" in tick_vision(_system_with_gesture(None))


def test_vision_shows_each_hand_slot_as_a_row_and_the_rates_as_a_list() -> None:
    no_hand = tick_vision(_system_with_gesture(_Gesture()))
    assert "#### Hand signs\n\n**Status:** running · up to 2 hands" in no_hand
    assert "| #1 | no hand | — |" in no_hand and "| #2 | no hand | — |" in no_hand
    # Before the first sampling window the achieved rates are a placeholder; the stages show their
    # target, the camera (which runs at its own rate) none.
    assert "- **camera:** — fps\n" in no_hand
    assert "- **hand stage:** — fps (target 5)" in no_hand
    assert "- **classifier:** — fps (target 5)" in no_hand
    # The rates come first, above the hand signs' subheading.
    assert no_hand.startswith("- **camera:**")
    assert no_hand.index("- **classifier:**") < no_hand.index("#### Hand signs")

    rates = tick_vision(
        _system_with_gesture(
            _Gesture(stream_fps=5.02, hand_fps=4.93, classifier_fps=2.5, target_fps=5.0)
        )
    )
    assert "- **camera:** 5.0 fps\n" in rates
    assert "- **hand stage:** 4.9 fps (target 5)" in rates
    assert "- **classifier:** 2.5 fps (target 5)" in rates

    # What the hand shows, beside the sign it last delivered.
    signing = tick_vision(
        _system_with_gesture(
            _Gesture(
                signs=["stop", None], hands=[{"label": "fist", "confidence": 0.87}]
            )
        )
    )
    assert "| #1 | fist (0.87) | stop |" in signing

    # A hand whose top class missed the threshold: the raw score shows, unvalidated, no sign.
    weak = tick_vision(
        _system_with_gesture(_Gesture(hands=[{"label": None, "confidence": 0.5}]))
    )
    assert "| #1 | below threshold (0.50) | — |" in weak


def test_vision_lists_every_hand_in_slot_order() -> None:
    """Three slots: each hand shows under its number — a hand classified outside the vocabulary, a
    fist on the second, a hand at the frame edge with no crop — under the configured cap."""
    text = tick_vision(
        _system_with_gesture(
            _Gesture(
                signs=[None, "stop", None],
                max_hands=3,
                hands=[
                    {"label": "call", "confidence": 0.91},
                    {"label": "fist", "confidence": 0.77},
                    {"label": None, "confidence": 0.0},
                ],
            )
        )
    )
    assert "up to 3 hands" in text
    assert (
        "| #1 | call (0.91) | — |\n| #2 | fist (0.77) | stop |\n| #3 | no crop | — |"
        in (text)
    )


def test_vision_line_flags_camera_and_stage_errors() -> None:
    camera = tick_vision(
        _system_with_gesture(_Gesture(capture_error="camera read failed: no camera"))
    )
    assert "camera" in camera and "no camera" in camera

    stalled = tick_vision(
        _system_with_gesture(_Gesture(capture_error="no camera frame for 3 s"))
    )
    # Each problem on a line of its own, after the rates.
    assert stalled.endswith("\n\n⚠️ **camera:** no camera frame for 3 s")

    stage = tick_vision(_system_with_gesture(_Gesture(error="model download failed")))
    assert "error" in stage and "model download failed" in stage

    stopped = tick_vision(_system_with_gesture(_Gesture(running=False)))
    assert "stopped" in stopped


# --- The page (specs/app.md, "What the user sees") --------------------------------------------


def test_the_page_is_named_after_the_body() -> None:
    """The one place the shared page differs per embodiment: its title and heading name the body the
    app was launched with (specs/embodiment.md, `display_name`)."""
    page = build_ui(_system(embodiment=FakeEmbodiment()))
    assert page.title == "WICA Interaction — fake body"

    # A body that failed to enter is still the body the app was launched for: the page keeps its
    # name (the banner says why it is absent).
    failed = build_ui(_system(display_name="fake body"))
    assert failed.title == "WICA Interaction — fake body"

    # Only a config that never loaded has no body to name: a neutral title, not a made-up one.
    assert build_ui(_system()).title == "WICA Interaction"


# --- The Camera panel ------------------------------------------------------------------------------


def test_the_camera_panel_shows_the_bodys_view() -> None:
    """The frame and the status come from the body's `view()`; without a frame yet, a note before
    the status; with no body, a note alone."""
    assert tick_view(_system()) == (None, "_No body._")
    body = FakeEmbodiment(view=EmbodimentView(status="**Head:** tracking off"))
    system = _system(embodiment=body)
    assert tick_view(system) == (
        None,
        "_No camera frame yet._\n\n**Head:** tracking off",
    )
    frame = np.zeros((2, 3, 3), dtype=np.uint8)
    body.shown = EmbodimentView(frame=frame, status="**Head:** follows #4")
    shown, status = tick_view(system)
    assert shown is frame and status == "**Head:** follows #4"


def test_a_failing_view_is_a_line_on_the_page_not_a_crash() -> None:
    class Broken(FakeEmbodiment):
        def view(self) -> EmbodimentView:
            raise RuntimeError("camera <gone>")

    frame, status = tick_view(_system(embodiment=Broken()))
    assert frame is None
    assert status == "⚠️ _View unavailable: camera &lt;gone&gt;_"


# --- The latency view (specs/latency-view.md, "What the page shows") ------------------------------


def _collector_with(*rids: int) -> LatencyCollector:
    """A collector that has seen typed reactions *rids*, each speaking from 0.5 s after its write."""
    collector = LatencyCollector()
    wica = _Events()
    collector.attach(wica)  # type: ignore[arg-type]
    for rid in rids:
        wica.on_agent_reaction_ended.emit(reaction_trace(rid, written=float(rid)))
    return collector


class _Events:
    def __init__(self) -> None:
        self.on_agent_reaction_ended: Event[Any] = Event()
        self.on_agent_command_ended: Event[Any] = Event()
        self.on_agent_trigger: Event[Any] = Event()
        self.on_agent_trigger_dropped: Event[Any] = Event()


def test_the_latency_panel_sends_only_what_changed() -> None:
    panel = LatencyPanel(_collector_with(1, 2))
    first = panel.tick(True)
    assert all(not isinstance(part, type(gr.skip())) for part in first)
    # The table, oldest first: every row is in the markup, the newest marked and selected.
    assert first[3].index('data-id="1"') < first[3].index('data-id="2"')
    assert '<tr data-id="2" data-last="" class="lv-selected">' in first[3]
    # Nothing new: nothing is sent. The timeline's window slides, so it alone may change.
    again = panel.tick(True)
    assert [again[i] == gr.skip() for i in (0, 2, 3, 4)] == [True] * 4


def test_the_detail_is_not_read_while_its_tab_is_closed() -> None:
    panel = LatencyPanel(_collector_with(1))
    hidden = panel.tick(False)
    assert hidden[2:] == (gr.skip(), gr.skip(), gr.skip())


def test_a_selected_reaction_picks_the_waterfall_and_a_negative_one_follows_the_newest() -> (
    None
):
    panel = LatencyPanel(_collector_with(1, 2, 3))
    assert "reaction 3 " in panel.tick(True)[4]  # none picked: the newest
    panel.select_reaction(2)
    table, waterfall = panel.tick(True)[3:]
    assert "reaction 2 " in waterfall
    assert '<tr data-id="2" class="lv-selected">' in table
    panel.select_reaction(-1)  # "Latest", or a click on the newest row
    assert panel.selected is None and "reaction 3 " in panel.tick(True)[4]


def test_with_no_agent_the_latency_parts_say_so() -> None:
    glance, *_ = LatencyPanel(None).tick(True)
    assert "No agent" in glance


def test_the_vision_panel_shows_the_newest_results_age_and_stage_times() -> None:
    line = tick_vision(
        _system_with_gesture(
            _Gesture(
                frame_age_s=0.123,
                stage_ms=[("hand detection", 34.6), ("classification", 18.2)],
            )
        )
    )
    assert (
        "- **newest result:** frame 123 ms old · hand detection 35 ms · classification 18 ms"
        in line
    )
    assert "newest result" not in tick_vision(_system_with_gesture(_Gesture()))


def test_a_follow_ups_label_names_the_command_that_woke_it() -> None:
    entry = _command_entry("c2", "play_emotion", {"name": "happy"})
    assert _label(display_entry, entry).startswith("🦾 play_emotion: ")
    assert "CommandExecution" not in _label(display_entry, entry)


def test_the_page_has_an_interaction_tab_and_a_latency_tab() -> None:
    config = build_ui(_system()).get_config_file()
    tabs = [
        c["props"].get("label") for c in config["components"] if c["type"] == "tabitem"
    ]
    assert tabs[0] == "Interaction" and tabs[-1] == "Latency"


class _AgentSession:
    can_mute = True

    """A session holding an external agent that hears by itself, as the page reads it."""

    def __init__(self, error: str | None = None) -> None:
        self.external_agent = _HearingAgent(error)
        self.muted = False

    def mute(self, muted: bool) -> None:
        self.muted = muted


class _HearingAgent:
    type_name = "realtime"

    def __init__(self, error: str | None) -> None:
        self._error = error

    def error(self) -> str | None:
        return self._error


def test_an_agent_that_hears_by_itself_says_so_with_its_error_and_its_mute() -> None:
    system = _Shown(
        loop=None,
        display_name=None,
        embodiment=None,
        wica=None,
        missing=[],
        session=cast(Any, _AgentSession()),
    )
    assert tick_asr(system)[1] == "**Hearing:** the realtime agent's server"
    label, status = toggle_mute(system)
    assert system.muted and label == "Unmute microphone" and "Muted" in status
    stopped = _Shown(
        loop=None,
        display_name=None,
        embodiment=None,
        wica=None,
        missing=[],
        session=cast(Any, _AgentSession("the server closed the session")),
    )
    assert "⚠️ the server closed the session" in tick_asr(stopped)[1]


# --- What the agent can do (specs/activation.md, "The page") -------------------------------------


def _with_session() -> tuple[AppSystem, Any]:
    from tests.fakes import scripted_wica_config
    from wica_interaction.capabilities.page.capability import PageCapability
    from wica_interaction.capability import Capability
    from wica_interaction.session import Session

    session = Session()
    body = FakeEmbodiment()
    assert session.enter(body)
    assert session.init_agent(scripted_wica_config([]), persona="A test.")
    for capability in body.capabilities():
        session.add(capability, section=f"fake.{capability.name}")
    session.add(Capability("eyes", "See things"), activated=False)
    session.add(Capability("leader", "Lead"), activated=False)
    session.add(Capability("follower", "Follow", requires=("leader",)), activated=False)
    session.add(PageCapability())
    session.unavailable["ears"] = "no key set"
    system = AppSystem(
        loop=session.loop,
        display_name=body.display_name,
        embodiment=body,
        wica=session.wica,
        missing=session.missing,
        session=session,
    )
    return system, session


def test_the_page_lists_each_capability_with_its_state_in_plain_words() -> None:
    system, session = _with_session()
    try:
        rows = capability_rows(system).splitlines()
        assert "| fake.speech | Speak | on |" in rows
        assert "| eyes | See things | off |" in rows
        assert (
            "| page | Typed text from the page, and the replies shown there | always on |"
            in rows
        )
        assert "| ears | | not available: no key set |" in rows
        assert [value for _label, value in changeable(system)] == [
            "fake.speech",
            "fake.actions",
            "eyes",
            "leader",
            "follower",
        ]
        assert turned_on(system) == ["fake.speech", "fake.actions"]
    finally:
        session.close()


def test_a_tick_turns_one_on_and_a_refusal_is_shown_with_the_box_restored() -> None:
    system, session = _with_session()
    try:
        value, refused = apply_ticks(system, ["fake.speech", "fake.actions", "eyes"])
        assert value == ["fake.speech", "fake.actions", "eyes"] and refused == ""
        value, refused = apply_ticks(system, ["fake.speech", "eyes", "follower"])
        # fake.actions off, follower refused: it needs leader.
        assert value == ["fake.speech", "eyes"]
        assert refused == "⚠️ follower needs leader; turn leader on first"
    finally:
        session.close()


# --- The agent's body (specs/embodiment-switch.md, "The page") ----------------------------------


def _two_bodies(
    *, keep_ready: bool = False
) -> tuple[AppSystem, FakeEmbodiment, FakeEmbodiment]:
    from wica_interaction.capability import Capability
    from wica_interaction.session import Session

    laptop = FakeEmbodiment(
        display_name="laptop",
        voice=False,
        commands=(),
        view=EmbodimentView(status="laptop view"),
    )
    robot = FakeEmbodiment(
        display_name="robot", view=EmbodimentView(status="robot view")
    )
    robot.description = "A small robot."  # type: ignore[misc]
    session = Session()
    session.add_embodiment("laptop", laptop)
    session.add_embodiment("robot", robot, keep_ready=keep_ready)
    assert session.enter(laptop)
    assert session.add(Capability("speech", "Speak aloud", output=laptop.say))
    system = AppSystem(
        loop=session.loop,
        display_name="laptop",
        embodiment=laptop,
        wica=None,
        missing=[],
        session=session,
    )
    return system, laptop, robot


def test_the_bodies_are_listed_in_plain_words_and_one_can_be_used() -> None:
    from wica_interaction.app.ui import (
        body_rows,
        heading,
        several_bodies,
        switchable,
        use_body,
    )

    system, _laptop, _robot = _two_bodies()
    assert system.session is not None
    try:
        assert several_bodies(system)
        rows = body_rows(system)
        assert "| laptop | laptop | in use |" in rows
        assert "| robot | A small robot. | not ready |" in rows
        assert switchable(system) == ["robot"]
        assert heading(system) == "# Talk to a WICA agent embodied in a laptop"
        assert tick_view(system)[1] == "_No camera frame yet._\n\nlaptop view"

        assert use_body(system, "robot") == ""
        assert "| robot | A small robot. | in use |" in body_rows(system)
        assert heading(system) == "# Talk to a WICA agent embodied in a robot"
        assert tick_view(system)[1] == "_No camera frame yet._\n\nrobot view"
        assert "| speech | Speak aloud | paused: robot's own speech is on |" in (
            capability_rows(system)
        )
        assert "speech" in turned_on(system)

        robot_rows = capability_rows(system)
        assert "| robot.actions | Act | on |" in robot_rows
        assert use_body(system, "laptop") == ""
        assert "| robot.actions | Act | comes with robot |" in capability_rows(system)
        assert ("robot.actions", "robot.actions") not in changeable(system)
    finally:
        system.session.close()


def test_a_body_can_be_got_ready_and_released_from_the_page() -> None:
    from wica_interaction.app.ui import body_rows, ready_body, release_body

    system, _laptop, robot = _two_bodies()
    assert system.session is not None
    try:
        assert ready_body(system, "robot") == ""
        assert "| robot | A small robot. | ready |" in body_rows(system)
        assert robot.connects == 1 and not robot.running
        assert release_body(system, "robot") == ""
        assert "| robot | A small robot. | not ready |" in body_rows(system)
        assert robot.exited
        # The body in use cannot be released; one that cannot connect says why.
        assert release_body(system, "laptop") == "⚠️ laptop is the activated body"
        robot._raise_on_enter = "the robot is off"
        assert (
            ready_body(system, "robot") == "⚠️ could not start robot: the robot is off"
        )
    finally:
        system.session.close()


def test_a_body_kept_ready_is_said_so() -> None:
    from wica_interaction.app.ui import body_rows

    system, _laptop, _robot = _two_bodies(keep_ready=True)
    assert system.session is not None
    try:
        assert system.session.prepare_embodiment("robot").done
        assert "| robot | A small robot. | ready, kept ready |" in body_rows(system)
    finally:
        system.session.close()


def test_a_refused_switch_is_shown() -> None:
    from wica_interaction.app.ui import body_rows, use_body

    system, _, robot = _two_bodies()
    assert system.session is not None
    try:
        robot._raise_on_enter = "the robot is off"
        assert use_body(system, "robot") == "⚠️ could not start robot: the robot is off"
        assert "| robot | A small robot. | could not start: the robot is off |" in (
            body_rows(system)
        )
    finally:
        system.session.close()
