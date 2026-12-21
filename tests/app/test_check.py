"""Functional tests for `wica-interaction check` (specs/activation.md, "The check that reports"):
what it prints of a file and its exit code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wica_interaction.app.check import check, main

REPO = Path(__file__).resolve().parents[2]


def test_a_good_file_lists_what_it_describes_and_exits_with_zero() -> None:
    text, code = check(str(REPO / "examples/configs/computer-self-setup.json"))
    assert code == 0
    assert "Body: computer (computer)" in text
    assert "ready       speech" in text
    assert "activated   hearing" in text
    assert text.endswith("No problem.")


def test_a_file_with_two_problems_lists_both_and_exits_with_one(tmp_path: Path) -> None:
    config = json.loads((REPO / "examples/configs/computer.json").read_text("utf-8"))
    config["capabilities"]["hearing"]["config"] = {"module": "not even valid"}
    config["capabilities"]["hand_signs"]["config"]["fps"] = "fast"
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    text, code = check(str(path))
    assert code == 1
    assert "Problems (2):" in text
    assert "  capabilities.hearing: " in text
    assert "  capabilities.hand_signs: " in text


def test_an_activation_file_replaces_the_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    on = tmp_path / "on.json"
    on.write_text(
        json.dumps(
            {
                "embodiment": {"name": "computer", "devices": ["microphone"]},
                "capabilities": ["hearing"],
            }
        ),
        encoding="utf-8",
    )
    code = main(
        [
            "--config",
            str(REPO / "examples/configs/computer.json"),
            "--activated",
            str(on),
        ]
    )
    printed = capsys.readouterr().out
    assert code == 0
    assert "Devices: microphone (off: speaker, camera)" in printed
    assert "unavailable speech" in printed and "needs a speaker" in printed


def test_an_unreadable_file_is_a_problem(tmp_path: Path) -> None:
    text, code = check(str(tmp_path / "missing.json"))
    assert code == 1
    assert "could not read config file" in text


def test_a_file_with_two_bodies_prints_a_block_per_body() -> None:
    text, code = check(str(REPO / "examples/configs/computer-and-reachy.json"))
    assert code == 0, text
    assert "Body: computer (computer)" in text
    assert "Body: reachy (reachy), defined" in text
    assert "suspended   hand_signs" in text
    assert "activated   reachy.speech" in text


def test_a_body_kept_ready_is_printed_so(tmp_path: Path) -> None:
    source = REPO / "examples/configs/computer-and-reachy.json"
    config = json.loads(source.read_text())
    config["embodiments"]["reachy"]["keep_ready"] = True
    # The persona files stay where the template has them.
    config["persona_file"] = str(source.parent / config["persona_file"])
    for body in config["embodiments"].values():
        if "persona_file" in body:
            body["persona_file"] = str(source.parent / body["persona_file"])
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    text, code = check(str(path))
    assert code == 0, text
    assert (
        "Body: reachy (reachy), kept ready (connected at start, while another body is the "
        "agent's)" in text
    )


# --- extends (specs/configuration.md, "`extends`") -------------------------------------------------


def test_a_body_over_a_machines_file_shows_its_chain(tmp_path: Path) -> None:
    (tmp_path / "presets").mkdir()
    (tmp_path / "presets" / "desk.json").write_text(
        json.dumps({"extends": "computer:laptop", "camera": {"device": 1}})
    )
    config = json.loads((REPO / "examples/configs/computer.json").read_text("utf-8"))
    config["embodiments"]["computer"]["config"] = {"extends": "presets/desk.json"}
    path = tmp_path / "app.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    text, code = check(str(path))

    assert code == 0
    lines = text.splitlines()
    body = lines.index("Body: computer (computer)")
    assert lines[body + 1] == "Extends: presets/desk.json, then computer:laptop"


def test_an_unresolved_extends_is_one_problem_and_the_others_are_still_listed(
    tmp_path: Path,
) -> None:
    config = json.loads((REPO / "examples/configs/computer.json").read_text("utf-8"))
    config["embodiments"]["computer"]["config"] = {"extends": "computer:desk"}
    config["capabilities"]["hand_signs"]["config"]["fps"] = "fast"
    path = tmp_path / "app.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    text, code = check(str(path))

    assert code == 1
    assert "Problems (2):" in text
    assert (
        "  embodiments.computer.config.extends: unknown preset 'computer:desk'; "
        "'computer' has laptop"
    ) in text
    assert "  capabilities.hand_signs: " in text


def test_resolved_prints_the_merged_file_and_the_problem_when_it_cannot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["--config", str(REPO / "examples/configs/computer.json"), "--resolved"]
    )
    printed = json.loads(capsys.readouterr().out)
    assert code == 0
    body = printed["embodiments"]["computer"]["config"]
    assert "extends" not in body
    assert body["audio_processing"]["echo_cancellation"] == {
        "enabled": True,
        "stream_delay_ms": 50,
    }

    config = json.loads((REPO / "examples/configs/computer.json").read_text("utf-8"))
    config["embodiments"]["computer"]["config"] = {"extends": "gone.json"}
    path = tmp_path / "app.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    text, code = check(str(path), resolved=True)
    assert code == 1
    assert "embodiments.computer.config.extends: gone.json" in text
