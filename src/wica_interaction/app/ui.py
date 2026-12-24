"""The Gradio UI: the page layout, the presenters it owns, and the app's own ASR live view.

This is the *presentation* half of the app, split from the wiring in [system.py](system.py). The three
framework-observability panels — Conversation, World state, Reaction (prompt + instrumentation) —
are **not** implemented here: they are WICA's reusable ``wica.contrib.gradio`` components (the
``wica[gradio]`` extra), each a presenter built over the ``Wica`` plus a panel function that creates
the components and owns the timer keeping them live. What this module holds:

- ``display_entry`` — the one hook through which the app injects persona knowledge into those generic
  panels: how a World entry reads to a *person* (`speech_input` → `🗣️ "…"`, a `say` execution →
  the spoken text). The person-facing counterpart of the ``speech_input`` ``serialize_fn`` in
  [system.py](system.py).
- ``entry_display(system)`` — that hook with the capabilities' own entries in front of it: each
  ``InputEntry`` a capability declares carries its ``display_fn``, so its wording reaches the
  transcript without this module knowing the capability.
- ``build_ui(system)`` — builds the presenters (``TranscriptLog`` / ``ReactionLog``, subscribed to
  the agent's Events in their constructors, both given ``entry_display(system)``), lays out the page (the
  Conversation beside the body's camera and the typed-text hatch, then the app's ASR beside its
  Vision, then the debug toggle and the two debug panels side by side, a banner for anything
  missing), and returns the page. The UI wires nothing into the agent: its presenters
  subscribe to the agent's Events themselves.
- ``tick_asr`` — the live view the ASR panel's timer polls; ``tick_view`` — what the camera's
  timer shows of the body (``embodiment.view()``). The app owns these two timers.

The only dependency on ``system`` is the ``AppSystem`` *type* (for annotations), imported under
``TYPE_CHECKING`` so there is no import cycle: ``system`` imports ``build_ui`` from here at runtime,
and this module never imports ``system`` at runtime. See specs/app.md.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import gradio as gr
from wica import CommandExecution, WorldEntry
from wica.contrib.gradio import (
    EntryDisplay,
    ReactionLog,
    TranscriptLog,
    conversation_panel,
    reaction_panel,
    world_state_panel,
)

from wica_interaction.app import latency_view

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    from wica_interaction.app.system import AppSystem
    from wica_interaction.latency import LatencyCollector, ReactionRecord
    from wica_interaction.session import Problem, Session

logger = logging.getLogger(__name__)

# The output Command's name (the embodiment's `say.__name__`): the voice, whose execution item the
# hook titles by channel with the spoken text as body.
_SAY_COMMAND_NAME = "say"

_NO_LIVE_SPEECH = "(no speech yet)"

# The Conversation's height (px): tall enough to follow a few reactions without scrolling.
CONVERSATION_HEIGHT = 640

# The World keys of the per-hand sign entries (`hand_gesture_1`, …) — see specs/gesture-input.md.
_HAND_GESTURE_KEY = re.compile(r"^hand_gesture_(\d+)$")


def _hand_number(key: str) -> int | None:
    """The hand number of a `hand_gesture_<n>` entry key, or `None` for any other key."""
    match = _HAND_GESTURE_KEY.match(key)
    return int(match.group(1)) if match is not None else None


# Default folder for the Vision snapshot buttons: a `snapshots/` folder under the working directory
# (the hand demo defaults to its own script's folder; an app run from its checkout gets the same).
_SNAPSHOT_DIR = Path.cwd() / "snapshots"


def display_entry(entry: WorldEntry) -> EntryDisplay | None:
    """How the app's entries show in the transcript and the reaction labels — the person-facing
    counterpart of the `speech_input` serialize_fn. Anything it doesn't recognise returns None and
    gets the contrib's generic default (`⚡ key = value`, `🦾 name(args)` for a Command)."""
    value = entry.current.value
    if entry.key == "speech_input":
        return EntryDisplay(f'🗣️ "{value}"')
    if entry.key == "typed_input":
        return EntryDisplay(f'⌨️ "{value}"')
    hand = _hand_number(entry.key)
    if hand is not None:
        # The hand-sign inputs: only a sign being shown ever triggers (and so shows in the
        # transcript); a hand going sign-less can still label a reaction whose prompt carried it.
        sign = value if isinstance(value, str) else "no sign"
        return EntryDisplay(f"✋ hand {hand}: {sign}")
    if isinstance(value, CommandExecution) and value.name == _SAY_COMMAND_NAME:
        # The voice: title it by channel and show what the agent set out to say as the body.
        return EntryDisplay("🗣️ say", str(value.args.get("text", "")))
    return None


def _label(
    display: Callable[[WorldEntry], EntryDisplay | None], entry: WorldEntry
) -> str:
    """An entry's one-line label, as the transcript shows it (the generic default otherwise)."""
    shown = display(entry)
    if shown is not None:
        return shown.label
    value = entry.current.value
    if isinstance(value, CommandExecution):
        # A Command's completion waking a follow-up: which Command, and how it ended.
        return f"🦾 {value.name}: {value.state}"
    return f"⚡ {entry.key} = {value}"


def entry_display(system: AppSystem) -> Callable[[WorldEntry], EntryDisplay | None]:
    """The hook both presenters get: a capability's entry labelled by its ``display_fn``
    (``system.input_displays``), any other by ``display_entry``. A ``None`` value — an entry cleared
    by its TTL, still labelling a reaction whose prompt carried it — falls through to the default."""

    def display(entry: WorldEntry) -> EntryDisplay | None:
        # Read at each use: a body made ready brings entries of its own.
        label = system.input_displays.get(entry.key)
        value = entry.current.value
        if label is not None and value is not None:
            return EntryDisplay(label(value))
        return display_entry(entry)

    return display


# --- The ASR live view its timer polls --------------------------------------------------------


# The voice-activity line, per `AsrBridge.status()["vad"]`.
_VAD_LINES = {
    "speech": "**Voice activity:** 🟢 speech detected",
    "silence": "**Voice activity:** ⚪ no speech",
    "failed_open": "**Voice activity:** ⚠️ VAD failed: all audio goes to the recognizer",
    None: "**Voice activity:** — _no VAD (the recognizer ends utterances itself)_",
}


def vad_line(vad: str | None) -> str:
    """The ASR section's voice-activity line: whether the engine's VAD hears speech right now."""
    return _VAD_LINES.get(vad, _VAD_LINES[None])


_MUTED = "🔇 **Muted:** the agent hears nothing until you unmute"


def mute_label(system: AppSystem) -> str:
    """The mute button's label: what a click does (specs/app.md, "The mute button")."""
    muted = system.mic is not None and system.mic.muted
    return "Unmute microphone" if muted else "Mute microphone"


def toggle_mute(system: AppSystem) -> tuple[str, str]:
    """Flip the mute, and return the button's new label and the ASR status line. Nothing to flip
    when the engine reads no microphone."""
    mic = system.mic
    if mic is not None:
        system.set_muted(not mic.muted)
    return mute_label(system), tick_asr(system)[1]


def tick_asr(system: AppSystem) -> tuple[str, str, Any, str]:
    """Refresh the ASR panel: live interim text, a status line, the Stop-dictation button's
    enabled state (interactive only while dictating), and the voice-activity line."""
    bridge = system.bridge
    if bridge is None:
        return (
            _NO_LIVE_SPEECH,
            agent_status(system),
            gr.update(interactive=False),
            "",
        )
    display = bridge.display_text or _NO_LIVE_SPEECH
    status = bridge.status()
    mode = "dictation" if status["dictating"] else "conversation"
    status_md = (
        f"**ASR:** {'running' if status['running'] else 'stopped'} · "
        f"**mode:** {mode} (`{status['segmentation_mode']}`)"
    )
    if status["capture_error"]:
        # The engine can still say "running" while its mic stream is dead — say so plainly.
        status_md += f" · ⚠️ **capture:** {status['capture_error']}"
    elif system.mic is not None and system.mic.muted:
        # Ahead of the voice-activity line, which reads "no speech" while muted: a mute must never
        # read as a dead microphone (a dead one is reported first, as the more urgent fact).
        status_md += f"\n\n{_MUTED}"
    return (
        display,
        status_md,
        gr.update(interactive=bool(status["dictating"])),
        vad_line(status["vad"]),
    )


def _fps(value: float | None) -> str:
    """An achieved rate, or an em dash before the first full sampling window."""
    return f"{value:.1f} fps" if value is not None else "— fps"


def _hand(label: str | None, confidence: float) -> str:
    """One hand on the Vision line: its validated label and score, the raw score of a hand whose top
    class missed the threshold (unvalidated), or "no crop" for a hand at the frame edge."""
    if label is None and confidence == 0.0:
        return "no crop"
    return f"{label if label is not None else 'below threshold'} ({confidence:.2f})"


def _stage_times(status: dict) -> str:
    """The newest classifier result's line (specs/latency-view.md, "The Vision panel's readout"):
    how old its frame is, and each stage's time on it; nothing before the first result."""
    age = status.get("frame_age_s")
    if age is None:
        return ""
    stages = " · ".join(
        f"{name} {ms:.0f} ms" for name, ms in status.get("stage_ms", [])
    )
    return f"\n- **newest result:** frame {age * 1000:.0f} ms old" + (
        f" · {stages}" if stages else ""
    )


def tick_vision(system: AppSystem) -> str:
    """Refresh the pipeline's part of the Vision section, as a few readable lines: first the camera
    feed's achieved rate (its own — the robot's daemon-paced feed, or the paced webcam) and each
    stage's next to the configured target (the hand demo's readout); then, under a "Hand signs"
    subheading, whether the gesture input runs and one table row per hand slot under the configured cap — the hand's raw top label and score (or "no
    hand") and its last delivered sign; then any camera (a failure, a stall) or stage
    error, each on its own line."""
    gesture = system.gesture
    if gesture is None:
        return "_Vision off (`hand_signs` is not activated, or no camera)._"
    status = gesture.status()
    hands = status["hands"]
    signs = status["signs"]
    rows = ["| hand | seen | sign |", "|---|---|---|"]
    for i in range(status["max_hands"]):
        seen = (
            _hand(hands[i]["label"], hands[i]["confidence"])
            if i < len(hands)
            else "no hand"
        )
        sign = signs[i] if i < len(signs) and signs[i] is not None else "—"
        rows.append(f"| #{i + 1} | {seen} | {sign} |")
    target = status["target_fps"]
    lines = [
        (
            f"- **camera:** {_fps(status['stream_fps'])}\n"
            f"- **hand stage:** {_fps(status['hand_fps'])} (target {target:g})\n"
            f"- **classifier:** {_fps(status['classifier_fps'])} (target {target:g})"
            + _stage_times(status)
        ),
        "#### Hand signs",
        (
            f"**Status:** {'running' if status['running'] else 'stopped'} · "
            f"up to {status['max_hands']} hands"
        ),
        "\n".join(rows),
    ]
    if status["capture_error"]:
        lines.append(f"⚠️ **camera:** {status['capture_error']}")
    if status["error"]:
        lines.append(f"⚠️ **error:** {status['error']}")
    return "\n\n".join(lines)


# --- What the page shows of the body: the camera and its status --------------------------------------------------


def tick_view(system: AppSystem) -> tuple[npt.NDArray[np.uint8] | None, str]:
    """Refresh the camera and the body's status from ``embodiment.view()``: the frame (``None`` clears the image)
    and the Markdown under it — the body's status, after a one-line note when there is no frame. A
    body whose view fails shows the failure; the page never breaks on it."""
    body = system.body_in_use
    if body is None:
        return None, "_No body._"
    try:
        view = body.view()
    except Exception as exc:
        logger.exception("the embodiment's view failed")
        return None, f"⚠️ _View unavailable: {html.escape(str(exc))}_"
    if view.frame is None:
        note = "_No camera frame yet._"
        return None, f"{note}\n\n{view.status}" if view.status else note
    return view.frame, view.status


# --- The latency view (specs/latency-view.md, "What the page shows") ---------------------------

# The table of reactions is the app's own markup (`latency_view.table`) in a `gr.HTML`, not a
# Dataframe: redrawn whole on each change, so a new row shows at once, and with browser code of its
# own for what a Dataframe does not do — follow the newest row, keep the place while an older one
# is read, select a row by a click (specs/latency-view.md, "What the page shows").
LATENCY_TABLE_CSS = """
.lv-toolbar { display: flex; justify-content: flex-end; margin-bottom: 4px; }
.lv-latest { padding: 2px 10px; border: 1px solid var(--border-color-primary); border-radius: 4px;
    background: var(--button-secondary-background-fill); cursor: pointer; font-size: 0.85em; }
.lv-scroll { max-height: 360px; overflow: auto; border: 1px solid var(--border-color-primary);
    border-radius: 4px; }
.lv-scroll table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 0.85em; }
.lv-scroll thead th { position: sticky; top: 0; z-index: 1; text-align: left; padding: 4px 8px;
    background: var(--background-fill-secondary); white-space: nowrap; }
.lv-scroll td { padding: 3px 8px; border-top: 1px solid var(--border-color-primary);
    white-space: pre-wrap; vertical-align: top; }
.lv-scroll tr[data-id] { cursor: pointer; }
.lv-scroll tr.lv-selected td { background: var(--color-accent-soft); }
"""

# Follows the newest row while it is the one selected and the table is scrolled to the bottom;
# otherwise keeps the reader's place across redraws. A click selects a row (the newest one means
# "follow the newest"); "Latest" scrolls down and selects the newest.
LATENCY_TABLE_JS = """
let following = true;
let place = 0;
const scroller = () => element.querySelector('.lv-scroll');
element.addEventListener('scroll', (event) => {
    const box = scroller();
    if (!box || event.target !== box) return;
    place = box.scrollTop;
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 4;
    const newest = box.querySelector('tr[data-last]');
    following = atBottom && newest !== null && newest.classList.contains('lv-selected');
}, true);
const settle = () => {
    const box = scroller();
    if (!box) return;
    box.scrollTop = following ? box.scrollHeight : place;
};
const choose = (row) => {
    element.querySelectorAll('tr.lv-selected').forEach((r) => r.classList.remove('lv-selected'));
    if (row) row.classList.add('lv-selected');
};
element.addEventListener('click', (event) => {
    if (event.target.closest('.lv-latest')) {
        following = true;
        choose(element.querySelector('tr[data-last]'));
        settle();
        server.select_reaction(-1);
        return;
    }
    const row = event.target.closest('tr[data-id]');
    if (!row) return;
    const newest = row.hasAttribute('data-last');
    choose(row);
    following = newest && (() => {
        const box = scroller();
        return box !== null && box.scrollHeight - box.scrollTop - box.clientHeight < 4;
    })();
    server.select_reaction(newest ? -1 : Number(row.dataset.id));
});
watch('value', settle);
settle();
"""

_NO_LATENCY = (
    '<div style="opacity:0.7">No agent: there is no reaction to measure.</div>'
)


class LatencyPanel:
    """What the page's latency parts show, read from the collector on the page's timer.

    ``tick`` returns the glance line, the timeline, the summary, the table rows and the waterfall,
    each as ``gr.skip()`` when it is what was last sent — an idle page sends nothing — and the
    Latency tab's three parts skipped while that tab is closed. ``select_reaction`` picks the
    waterfall's reaction; with none picked, the newest is shown and followed."""

    def __init__(self, collector: LatencyCollector | None) -> None:
        self._collector = collector
        self._sent: dict[str, Any] = {}
        self.selected: int | None = None

    def _changed(self, name: str, value: Any) -> Any:
        if self._sent.get(name) == value:
            return gr.skip()
        self._sent[name] = value
        return value

    def _waterfall(self, snapshot: Any) -> str:
        records: tuple[ReactionRecord, ...] = snapshot.records
        chosen = next((r for r in records if r.reaction_id == self.selected), None)
        if chosen is None and records:
            chosen = records[0]
        return latency_view.waterfall(chosen, snapshot)

    def tick(self, tab_open: bool = True) -> tuple[Any, Any, Any, Any, Any]:
        collector = self._collector
        if collector is None:
            values = (_NO_LATENCY, "", "", "", "")
            return tuple(
                self._changed(n, v) for n, v in zip(_PARTS, values, strict=True)
            )  # type: ignore[return-value]
        snapshot = collector.snapshot()
        main = (
            self._changed("glance", latency_view.glance(snapshot)),
            self._changed("timeline", latency_view.timeline(snapshot)),
        )
        if not tab_open:
            return (*main, gr.skip(), gr.skip(), gr.skip())
        return (
            *main,
            self._changed("summary", latency_view.summary(snapshot)),
            self._changed("table", latency_view.table(snapshot, self.selected)),
            self._changed("waterfall", self._waterfall(snapshot)),
        )

    def select_reaction(self, reaction_id: int | None) -> str:
        """Pick the waterfall's reaction (the table's browser code calls this on a click): its
        number, or ``None`` or a negative one to follow the newest. The page shows it on the next
        tick."""
        self.selected = (
            int(reaction_id)
            if reaction_id is not None and int(reaction_id) >= 0
            else None
        )
        return "ok"

    def reset(self) -> None:
        if self._collector is not None:
            self._collector.reset_statistics()
        self._sent.pop("summary", None)


_PARTS = ("glance", "timeline", "summary", "table", "waterfall")


# --- Layout ------------------------------------------------------------------------------------


def agent_status(system: AppSystem) -> str:
    """The speech panel's status without ``hearing``: an external agent that hears by itself says
    so, with why it stopped when it did, and the mute (specs/realtime-agent.md, "Hearing")."""
    session = system.session
    agent = session.external_agent if session is not None else None
    if agent is None:
        return "_ASR unavailable._"
    status = f"**Hearing:** the {agent.type_name} agent's server"
    error = agent.error()
    if error:
        status += f" · ⚠️ {error}"
    elif system.mic is not None and system.mic.muted:
        status += f"\n\n{_MUTED}"
    return status


def agent_line(session: Session | None) -> str:
    """Which agent runs when it is not WICA's own, for the page (specs/external-agent.md, "The
    page"); empty otherwise: the page looks as it did."""
    external = session.external_agent if session is not None else None
    return f"Agent: `{external.type_name}`" if external is not None else ""


def capability_rows(system: AppSystem) -> str:
    """The section "What the agent can do": one row per capability the session holds or could not
    build, what it gives, and its state in plain words (specs/activation.md, "The page")."""
    session = system.session
    if session is None:
        return "_No session._"
    rows = ["| Capability | What it gives | State |", "|---|---|---|"]
    body = session.embodiment_name
    for held in session.held:
        if held.body is not None and held.body != body:
            state = f"comes with {held.body}"
        elif held.suspended is not None:
            state = f"paused: {_one_line(held.suspended)}"
        elif held.unavailable is not None:
            state = f"not available: {_one_line(held.unavailable)}"
        elif held.error:
            state = f"off, could not start: {_one_line(held.error)}"
        elif held.pinned:
            state = "always on"
        else:
            state = "on" if held.activated else "off"
        rows.append(f"| {held.name} | {held.capability.description} | {state} |")
    for name, why in session.unavailable.items():
        if not any(h.name == name for h in session.held):
            rows.append(f"| {name} | | not available: {_one_line(why)} |")
    return "\n".join(rows)


def changeable(system: AppSystem) -> list[tuple[str, str]]:
    """The capabilities the person can turn on and off, as (label, name): every one held but the
    pinned ones."""
    session = system.session
    if session is None:
        return []
    return [(h.name, h.name) for h in session.held if _changeable(session, h)]


def _changeable(session: Session, held: Any) -> bool:
    """Neither pinned, nor another body's own, nor off for other bodies only."""
    return (
        not held.pinned
        and held.unavailable is None
        and (held.body is None or held.body == session.embodiment_name)
    )


def turned_on(system: AppSystem) -> list[str]:
    """Which of them are on now, a suspended one included: the tick boxes' value."""
    session = system.session
    if session is None:
        return []
    return [
        h.name
        for h in session.held
        if (h.activated or h.suspended is not None) and _changeable(session, h)
    ]


def apply_ticks(system: AppSystem, ticked: list[str]) -> tuple[list[str], str]:
    """Turn on what was ticked and off what was unticked, as the person (``by="person"``); returns
    the boxes as they now are and the refusals, one per line (empty when none)."""
    session = system.session
    if session is None:
        return [], ""
    refusals: list[str] = []
    for held in session.held:
        on = held.activated or held.suspended is not None
        if not _changeable(session, held) or (held.name in ticked) == on:
            continue
        if held.name in ticked:
            outcome = session.activate(held.name, by="person")
        else:
            outcome = session.deactivate(held.name, by="person")
        if not outcome.done:
            refusals.append(f"⚠️ {outcome.message}")
    return turned_on(system), "\n\n".join(refusals)


# --- The agent's body (specs/embodiment-switch.md, "The page") ---------------------------------

# A body's state, as the page says it.
_BODY_STATES = {
    "activated": "in use",
    "ready": "ready",
    "defined": "not ready",
    "preparing": "getting ready…",
}


def several_bodies(system: AppSystem) -> bool:
    """Whether the section on the bodies shows: with more than one, or with one that did not
    start, which can be tried again there."""
    session = system.session
    return session is not None and (
        len(session.bodies) + len(session.unavailable_bodies) > 1
        or any(b.state != "activated" for b in session.bodies)
    )


def body_rows(system: AppSystem) -> str:
    """The section "The agent's body": one row per body, what it is, and its state in plain
    words."""
    session = system.session
    if session is None:
        return ""
    rows = ["| Body | What it is | State |", "|---|---|---|"]
    for held in session.bodies:
        state = _BODY_STATES.get(held.state, held.state)
        if held.state == "defined" and held.error:
            state = f"could not start: {_one_line(held.error)}"
        elif held.keep_ready and held.state == "ready":
            state = "ready, kept ready"
        what = held.embodiment.description or held.embodiment.display_name
        rows.append(f"| {held.name} | {what} | {state} |")
    for name, why in session.unavailable_bodies.items():
        rows.append(f"| {name} | | not available: {_one_line(why)} |")
    return "\n".join(rows)


def switchable(system: AppSystem) -> list[str]:
    """The bodies the agent can be switched to: every one held but the one in use."""
    session = system.session
    if session is None:
        return []
    return [b.name for b in session.bodies if b.state != "activated"]


def use_body(system: AppSystem, name: str | None) -> str:
    """Switch the agent's body to *name*, as the person; the refusal, or nothing."""
    session = system.session
    if session is None or not name:
        return ""
    outcome = session.switch_embodiment(name, by="person")
    return "" if outcome.done else f"⚠️ {html.escape(outcome.message)}"


def ready_body(system: AppSystem, name: str | None) -> str:
    """Get *name* ready without switching to it, as the person: connected, a simulator started,
    nothing of it on the agent (specs/embodiment-switch.md, "The page"). The refusal, or
    nothing."""
    session = system.session
    if session is None or not name:
        return ""
    outcome = session.prepare_embodiment(name)
    return "" if outcome.done else f"⚠️ {html.escape(outcome.message)}"


def release_body(system: AppSystem, name: str | None) -> str:
    """Release *name*, ready and not in use, as the person: disconnected, a simulator stopped.
    The refusal, or nothing."""
    session = system.session
    if session is None or not name:
        return ""
    outcome = session.release_embodiment(name)
    return "" if outcome.done else f"⚠️ {html.escape(outcome.message)}"


# What Markdown would read as formatting: a heading or a list at the start; a code span, emphasis,
# a link or a table cell anywhere. An underscore inside a word (a variable's name) is only itself.
_MARKS = re.compile(r"^[#+-]|[\\`*\[\]|]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])")


def _one_line(text: str) -> str:
    """*text* as one line of the page: no HTML, and no line break, heading, list or table cell of
    its own, so an error on several lines stays in its place, and reads as it was written."""
    line = _MARKS.sub(r"\\\g<0>", " ".join(text.split()))
    return html.escape(line, quote=False)


_RESTART = "Fix it, then restart."
_BODY_AGAIN = "Fix it, then try again under “The agent's body”."
_USE_BODY = "Use it under “The agent's body”."
_CAPABILITY_AGAIN = "Fix it, then tick it again under “What the agent can do”."


def _said(problem: Problem, *, named: bool) -> str:
    """One line of the banner: the part when *named*, why, and what to do."""
    reason = _one_line(problem.reason).rstrip(".")
    name = f"`{problem.part}`: " if named else ""
    if problem.ready:
        action = _USE_BODY
    elif problem.retry:
        action = _BODY_AGAIN if problem.kind == "body" else _CAPABILITY_AGAIN
    else:
        action = _RESTART
    return f"{name}{reason}. *{action}*"


def _group(title: str, lines: Sequence[str]) -> str:
    return "\n".join((f"> {title}", *(f"> - {line}" for line in lines)))


def banner(system: AppSystem) -> str:
    """What is on and not working, by kind of part (specs/app.md, "The banner"): the agent, the
    body in use, the capabilities, the app; each with why and what to do. A group with nothing in
    it is left out; empty when everything works. What is not on is ``not_on``'s."""
    session = system.session
    if session is None:
        if not system.missing:
            return ""
        return _group(
            "⛔ **Nothing is running. Fix what this says, then restart.**",
            [_one_line(m) for m in system.missing],
        )
    on = [p for p in session.problems() if p.active]
    groups: list[str] = []

    agent = [p for p in on if p.kind == "agent"]
    if agent:
        title = (
            "⛔ **There is no agent: nothing will answer**"
            if session.agent_down
            else "⚠️ **The agent runs, with something to know**"
        )
        groups.append(
            _group(
                title,
                [
                    _one_line(p.reason) if p.partial else _said(p, named=False)
                    for p in agent
                ],
            )
        )

    body = [p for p in on if p.kind == "body"]
    if body:
        name = html.escape(body[0].part)
        down = session.embodiment_name is None
        title = (
            f"⚠️ **The body, {name}, {'is not in use' if any(p.ready for p in body) else 'could not start'}**"
            if down
            else f"⚠️ **The body in use, {name}, runs with something missing**"
        )
        lines = [_said(p, named=False) for p in body]
        waiting = session.waiting() if down else ()
        if waiting:
            lines.append("Waiting for a body: " + ", ".join(f"`{n}`" for n in waiting))
        groups.append(_group(title, lines))

    capabilities = [p for p in on if p.kind == "capability"]
    if capabilities:
        groups.append(
            _group(
                "⚠️ **Capabilities turned on, but not working**",
                [_said(p, named=True) for p in capabilities],
            )
        )

    app = [p for p in on if p.kind == "app"]
    if app:
        groups.append(
            _group("⚠️ **The app itself**", [_one_line(p.reason) for p in app])
        )
    return "\n>\n".join(groups)


def not_on(system: AppSystem) -> tuple[str, str]:
    """What is wrong with the parts that are not on, the bodies then the capabilities: the folded
    part's title and its lines; both empty with nothing to say."""
    session = system.session
    off = [p for p in session.problems() if not p.active] if session else []
    if not off:
        return "", ""
    kinds = {"body": "Body", "capability": "Capability"}
    off.sort(key=lambda p: p.kind)
    lines = [f"- {kinds.get(p.kind, 'Part')} {_said(p, named=True)}" for p in off]
    return f"Not turned on, with a problem ({len(off)})", "\n".join(lines)


def heading(system: AppSystem) -> str:
    """The page's heading, naming the agent's body now."""
    name = system.body_name
    return (
        f"# Talk to a WICA agent embodied in a {name}"
        if name
        else "# Talk to a WICA agent"
    )


def build_ui(system: AppSystem) -> gr.Blocks:
    """Assemble the page over an already-built (not yet wired, not yet started) system: Conversation
    + ASR as the main surface, World + Reaction behind a debug toggle, a banner for any missing
    credentials, and the typed-text hatch into `typed_input`. Input widgets only touch
    `system.submit_text` / the bridge; the panels refresh on their own timers. With no agent
    (`system.wica is None`) the presenters are built over `None` — the contrib's explore-only mode:
    they subscribe to nothing and render empty."""
    loop = system.loop
    wica = system.wica
    # The presenters subscribe to the agent's Events in their constructors, so the Wica must already
    # exist (it does: build_system ran first). One hook for both, so transcript items and reaction
    # labels read alike.
    display = entry_display(system)
    # The voice's name, read live from whichever agent runs: a `Wica` with an external agent has no
    # agent of its own to read it from (specs/external-agent.md, "The page").
    session = system.session

    def voice_name() -> str | None:
        return session.output_command_name if session is not None else None

    transcript = TranscriptLog(wica, display, output_command_name=voice_name)
    reactions = ReactionLog(wica, display, output_command_name=voice_name)
    if system.latency is not None:
        # The table's "heard / seen" reads like the transcript's labels.
        system.latency.describe = lambda entry: _label(display, entry)
    latency = LatencyPanel(system.latency)

    def on_send(user_text: str) -> str:
        system.submit_text(user_text)  # empty/whitespace is ignored inside
        return ""  # clear the box; the transcript updates via its own timer

    def on_stop_dictation() -> None:
        bridge = system.bridge
        if bridge is not None and loop is not None:
            asyncio.run_coroutine_threadsafe(bridge.stop_dictation(), loop)

    # The snapshot buttons run on the Gradio thread — the caller's thread, as the library's
    # snapshot functions require — and return a status line rather than raising.
    def on_save_detector(folder: str) -> str:
        gesture = system.gesture
        return gesture.save_detector_snapshot(folder) if gesture is not None else ""

    def on_save_classifier(folder: str) -> str:
        gesture = system.gesture
        return gesture.save_classifier_snapshot(folder) if gesture is not None else ""

    # The page is named after the body the app was launched with (specs/embodiment.md) — also when
    # that body failed to enter (the banner says why). Only a config that never loaded has no name.
    name = system.display_name
    title = f"WICA Interaction — {name}" if name else "WICA Interaction"
    with gr.Blocks(title=title) as demo:
        # The heading names the body in use: a switch changes it (the tab's title stays).
        heading_line = gr.Markdown(heading(system))
        runs = agent_line(session)
        if runs:
            gr.Markdown(runs)
        banner_line = gr.Markdown(banner(system))
        off_title, off_lines = not_on(system)
        with gr.Accordion(off_title, open=False, visible=bool(off_title)) as off_fold:
            off_list = gr.Markdown(off_lines)
        # Two tabs (specs/app.md, "The layout"): the interaction and everything live around it,
        # then the latency view's detail — the statistics, one row per reaction, the selected
        # reaction's waterfall — on a tab of its own, read only while it is open.
        with gr.Tabs():
            with gr.Tab("Interaction") as interaction_tab:
                gr.Markdown(
                    "Speak (or type) a turn; the agent reasons over the World and replies with its **🗣️ "
                    "say** voice. It handles **one reasoning call at a time** (v1): input arriving mid-step "
                    "waits for the step after, unless it lapses first. On the left, each step is one collapsible **💬 reaction**; inside it, "
                    "items are labelled by channel — **🗣️ say** (what you heard), **💭 private text** (what "
                    "the model wrote outside its `<say>` tag, never heard), **🦾** commands, **🚫 noop** (it "
                    "chose not to react). Every command item shows its **execution state "
                    "live**: a spinner while it runs, then ✅ complete / ❌ failed / ⏹ cancelled with its result "
                    "and duration."
                )

                # The latency view's main surface, first on the page: the last reaction at a glance, and the
                # last 30 s live (specs/latency-view.md, "What the page shows").
                with gr.Row(), gr.Column():
                    gr.Markdown("### Latency")
                    latency_glance = gr.HTML(latency_view.legend())
                    latency_timeline = gr.HTML("")

                # The main surface, two rows of two equal columns (specs/app.md, "The layout"): the
                # Conversation beside the body's camera and the typed-text box; then ASR beside Vision.
                with gr.Row(equal_height=False):
                    with gr.Column(scale=1):
                        # The contrib transcript: its own timer, pushed only when the transcript changed.
                        conversation_panel(transcript, height=CONVERSATION_HEIGHT)
                    with gr.Column(scale=1):
                        # The body's camera, its faces drawn (embodiment.view(); its status is Vision's).
                        camera = gr.Image(
                            label="Camera (mirrored)",
                            type="numpy",
                            interactive=False,
                            show_label=False,
                        )
                        with gr.Row():
                            # gradio's dynamic event methods (.click/.submit/.change/.tick) aren't in the
                            # stubs, hence the narrow ignores below.
                            msg = gr.Textbox(
                                placeholder="Type a turn (works with no mic / no ASR key)…",
                                show_label=False,
                                scale=5,
                            )
                            send = gr.Button("Send", variant="primary", scale=1)

                with gr.Row(equal_height=False):
                    with gr.Column(scale=1):
                        gr.Markdown("### ASR")
                        asr_status = gr.Markdown("_ASR status…_")
                        asr_vad = gr.Markdown("_Voice activity…_")
                        asr_live = gr.Textbox(
                            label="Live speech (interim)",
                            value=_NO_LIVE_SPEECH,
                            interactive=False,
                            lines=2,
                        )
                        with gr.Row():
                            stop_dictation = gr.Button(
                                "Stop dictation", interactive=False
                            )
                            # The mute (specs/app.md, "The mute button"): the app's, so every tab
                            # follows it on the ASR timer.
                            mute = gr.Button(
                                mute_label(system), visible=system.mic is not None
                            )
                    with gr.Column(scale=1):
                        gr.Markdown("### Vision")
                        vision_status = gr.Markdown("_Vision status…_")
                        # What the body knows of what it sees: on the robot, whom the head follows and
                        # the people present.
                        camera_status = gr.Markdown("_No camera frame yet._")
                        # Shown while hand signs are there, which a switch of body can change.
                        with gr.Column(visible=system.gesture is not None) as snapshots:
                            # As in the vision-modules hand demo: save what each stage last consumed.
                            snapshot_folder = gr.Textbox(
                                value=str(_SNAPSHOT_DIR), label="Snapshot folder"
                            )
                            with gr.Row():
                                save_detector = gr.Button("Save detector snapshot")
                                save_classifier = gr.Button("Save classifier snapshot")
                            snapshot_status = gr.Markdown("")
                            save_detector.click(  # pyright: ignore[reportAttributeAccessIssue]
                                on_save_detector,
                                inputs=snapshot_folder,
                                outputs=snapshot_status,
                            )
                            save_classifier.click(  # pyright: ignore[reportAttributeAccessIssue]
                                on_save_classifier,
                                inputs=snapshot_folder,
                                outputs=snapshot_status,
                            )

                # The agent's body: each body's state, and a choice to switch to another
                # (specs/embodiment-switch.md, "The page").
                with gr.Group(visible=several_bodies(system)):
                    gr.Markdown("### The agent's body")
                    bodies_table = gr.Markdown(body_rows(system))
                    with gr.Row():
                        body_choice = gr.Dropdown(
                            choices=switchable(system),
                            label="Switch to",
                            scale=3,
                        )
                        use_this_body = gr.Button("Use this body", scale=1)
                        # Getting a body ready ahead makes the switch to it quick; releasing it
                        # frees the robot or the simulator.
                        get_body_ready = gr.Button("Get ready", scale=1)
                        release_body_button = gr.Button("Release", scale=1)
                    body_refused = gr.Markdown("")

                # What the agent can do: each capability's state, and a box to turn it on or off
                # (specs/activation.md, "The page").
                gr.Markdown("### What the agent can do")
                abilities = gr.Markdown(capability_rows(system))
                ticks = gr.CheckboxGroup(
                    choices=changeable(system),
                    value=turned_on(system),
                    label="On",
                    visible=bool(changeable(system)),
                )
                refused = gr.Markdown("")

                # Debug surface last, on one line: the toggle, then World state and Reaction side by side.
                # The toggle is visibility only: the contrib panels own their timers and keep ticking while
                # hidden (see specs/app.md, "Refresh cost").
                show_debug = gr.Checkbox(label="Show debug panels", value=False)
                with gr.Row(visible=False, equal_height=False) as debug_panels:
                    with gr.Column():
                        gr.Markdown("### World state (live)")
                        if wica is not None:
                            world_state_panel(wica.world)
                        else:
                            gr.Markdown("_No agent — there is no World to show._")
                    with gr.Column():
                        gr.Markdown("### Reaction (prompt + instrumentation)")
                        reaction_panel(reactions)
            with gr.Tab("Latency") as latency_tab:
                gr.Markdown("### Latency, reaction by reaction")
                with gr.Row():
                    latency_summary = gr.Markdown("")
                    latency_reset = gr.Button("Reset statistics", scale=0)

                # A plain function: Gradio marks a server function with an attribute, which a bound
                # method cannot carry. Its name is the one the table's browser code calls.
                def select_reaction(reaction_id: int | None) -> str:
                    return latency.select_reaction(reaction_id)

                latency_table = gr.HTML(
                    "",
                    css_template=LATENCY_TABLE_CSS,
                    js_on_load=LATENCY_TABLE_JS,
                    server_functions=[select_reaction],
                    elem_id="latency-table",
                )
                latency_waterfall = gr.HTML("")
        # Which tab is open: the latency detail is read only while its tab is.
        latency_open = gr.State(False)
        interaction_tab.select(lambda: False, outputs=latency_open)  # pyright: ignore[reportAttributeAccessIssue]
        latency_tab.select(lambda: True, outputs=latency_open)  # pyright: ignore[reportAttributeAccessIssue]

        send.click(on_send, inputs=msg, outputs=msg)  # pyright: ignore[reportAttributeAccessIssue]
        msg.submit(on_send, inputs=msg, outputs=msg)  # pyright: ignore[reportAttributeAccessIssue]
        stop_dictation.click(on_stop_dictation)  # pyright: ignore[reportAttributeAccessIssue]
        mute.click(lambda: toggle_mute(system), outputs=[mute, asr_status])  # pyright: ignore[reportAttributeAccessIssue]
        show_debug.change(  # pyright: ignore[reportAttributeAccessIssue]
            lambda show: gr.update(visible=show),
            inputs=show_debug,
            outputs=debug_panels,
        )

        # Only the person's own clicks change anything; the timer below brings the boxes back to
        # what the session holds when the agent or another tab changed it.
        ticks.input(  # pyright: ignore[reportAttributeAccessIssue]
            lambda ticked: apply_ticks(system, ticked),
            inputs=ticks,
            outputs=[ticks, refused],
        )
        # The switch blocks until the body is ready, in its own worker: the page stays usable.
        use_this_body.click(  # pyright: ignore[reportAttributeAccessIssue]
            lambda name: use_body(system, name),
            inputs=body_choice,
            outputs=body_refused,
        )
        get_body_ready.click(  # pyright: ignore[reportAttributeAccessIssue]
            lambda name: ready_body(system, name),
            inputs=body_choice,
            outputs=body_refused,
        )
        release_body_button.click(  # pyright: ignore[reportAttributeAccessIssue]
            lambda name: release_body(system, name),
            inputs=body_choice,
            outputs=body_refused,
        )

        def off_now() -> tuple[Any, str]:
            title, lines = not_on(system)
            return gr.update(label=title, visible=bool(title)), lines

        abilities_timer = gr.Timer(0.5)
        abilities_timer.tick(  # pyright: ignore[reportAttributeAccessIssue]
            lambda: (
                capability_rows(system),
                gr.update(choices=changeable(system), value=turned_on(system)),
                body_rows(system),
                gr.update(choices=switchable(system)),
                heading(system),
                banner(system),
                *off_now(),
            ),
            outputs=[
                abilities,
                ticks,
                bodies_table,
                body_choice,
                heading_line,
                banner_line,
                off_fold,
                off_list,
            ],
        )

        latency_reset.click(latency.reset)  # pyright: ignore[reportAttributeAccessIssue]
        # The latency view's own timer: the glance line and the timeline always, the detail only
        # while its tab is open; an unchanged part is not sent.
        latency_timer = gr.Timer(0.2)
        latency_timer.tick(  # pyright: ignore[reportAttributeAccessIssue]
            latency.tick,
            inputs=latency_open,
            outputs=[
                latency_glance,
                latency_timeline,
                latency_summary,
                latency_table,
                latency_waterfall,
            ],
        )

        # The app's two timers: one reads the ASR bridge and the gesture input (the status lines
        # and the live text), the other the body's view, on its own so a frame's encoding never
        # delays the live text (the contrib panels above each own theirs).
        asr_timer = gr.Timer(0.2)
        asr_timer.tick(
            lambda: (
                *tick_asr(system),
                gr.update(value=mute_label(system), visible=system.mic is not None),
                tick_vision(system),
                gr.update(visible=system.gesture is not None),
            ),
            outputs=[
                asr_live,
                asr_status,
                stop_dictation,
                asr_vad,
                mute,
                vision_status,
                snapshots,
            ],
        )  # pyright: ignore[reportAttributeAccessIssue]
        view_timer = gr.Timer(0.2)
        view_timer.tick(  # pyright: ignore[reportAttributeAccessIssue]
            lambda: tick_view(system), outputs=[camera, camera_status]
        )

    return demo
