"""The end-to-end tier of the body switch (specs/embodiment-switch.md, "Testing"; specs/e2e.md): the
real app from one file defining the computer and the sim's Reachy Mini, the cable as both bodies'
microphone. The agent is asked out loud to switch to the robot and back; only audio is needed."""

from __future__ import annotations

import pytest
import scenarios
from support import E2E

pytestmark = pytest.mark.requires("audio")


def test_the_agent_switches_to_the_robot_and_back(computer_and_reachy: E2E) -> None:
    scenarios.switching(computer_and_reachy)


def test_the_agent_switches_to_a_robot_kept_ready_and_back(
    computer_and_kept_reachy: E2E,
) -> None:
    scenarios.switching_with_a_body_kept_ready(computer_and_kept_reachy)
