"""What the page shows of a NAOqi robot: its top camera, its posture and its people.

The robot's ``view()`` (specs/naoqi-embodiment.md, "The page view"; specs/embodiment.md, "``view()``
is display-ready"). Everything is read from what the bridge already published — the camera feed,
``posture``, ``people``, ``awareness`` — so a tick is a few attribute reads and a subsample, no
round trip to the robot.

- The frame: the top camera's newest image, mirrored like a selfie. NAOqi's people perception
  gives a person's place around the robot, not a box in the image, so nothing is drawn on it.
- The status: the posture, whom the head follows, then one row per person present.
"""

from __future__ import annotations

from naoqi_bridge import (
    AwarenessReport,
    NaoqiBridge,
    PeopleReport,
    PostureState,
    RobotInfo,
)

from wica_interaction.embodiment import EmbodimentView, display_frame
from wica_interaction.embodiments.naoqi.people import place, rounded, side_of


def robot_view(bridge: NaoqiBridge, *, people: bool) -> EmbodimentView:
    """The page's view of the robot: the top camera's newest frame, mirrored, when that camera is
    on; the posture line; and, when the robot sees people (*people*), the head line and the people
    table."""
    # Which robot it is exists only inside a session: a robot that could not be reached, or a
    # session that ended, shows the rest.
    lines = [
        robot_line(bridge.robot_info) if bridge.running else "",
        posture_line(bridge.posture.value),
    ]
    if people:
        lines.append(people_markdown(bridge.people.value, bridge.awareness.value))
    status = "\n\n".join(line for line in lines if line)
    camera = bridge.cameras["top"].latest()
    if camera is None:
        return EmbodimentView(status=status)
    # Mirrored for display only: what the agent is told keeps the robot's own left and right.
    return EmbodimentView(frame=display_frame(camera.image)[:, ::-1], status=status)


def robot_line(robot: RobotInfo) -> str:
    """Which robot this is, as it says it: its model, else NAOqi's own name for its body, with
    the body's version; empty for a robot that does not say."""
    name = {"nao": "Nao", "pepper": "Pepper"}.get(robot.model or "", robot.body_type)
    if name is None:
        return ""
    version = f" (body {robot.body_version})" if robot.body_version else ""
    return f"**Robot:** {name}{version}"


def posture_line(posture: PostureState | None) -> str:
    if posture is None:
        return ""
    if posture.moving:
        target = f" to {posture.moving_to}" if posture.moving_to else ""
        return f"**Posture:** moving{target}"
    return f"**Posture:** {posture.posture}"


def people_markdown(people: PeopleReport, awareness: AwarenessReport) -> str:
    """The head line, then the people present as a table."""
    following = awareness.active and awareness.running
    followed = awareness.tracked_person_id if following else None
    pinned = awareness.engaged_person_id if following else None
    if not following:
        head = "tracking off"
    elif followed is not None:
        head = f"follows #{followed}" + (", pinned" if pinned == followed else "")
    else:
        head = "watching" + (f", waiting for #{pinned}" if pinned is not None else "")
    lines = ["#### People", f"**Head:** {head}", ""]
    if not people.active:
        lines.append("_People perception is off._")
    elif not people.people:
        lines.append("_Nobody present._")
    else:
        lines += ["| # | seen | where |", "|---|---|---|"]
        for person in sorted(people.people, key=lambda p: p.person_id):
            mark = " ●" if person.person_id == followed else ""
            where = place(side_of(person), rounded(person.distance))
            seen = "yes" if person.visible else "no"
            lines.append(f"| #{person.person_id}{mark} | {seen} | {where} |")
    return "\n".join(lines)
