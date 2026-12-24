"""Functional tests for an external agent (specs/external-agent.md, "Testing"): the base class, the
registry's third group, the config's `agent` block and its rules, and a session built and driven
over one. The agent is `FakeExternalAgent`, which records what it is given."""

from __future__ import annotations

import json
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest
from wica import WicaConfig

from tests.fakes import (
    FakeEmbodiment,
    FakeExternalAgent,
    app_config,
    fake_agent,
)
from wica_interaction.capability import Capability, Deliver, InputEntry
from wica_interaction.config import WicaInteractionConfig, config_problems
from wica_interaction.external_agent import ExternalAgent
from wica_interaction.log_context import owners_of
from wica_interaction.registry import AGENTS_GROUP, Registry
from wica_interaction.session import Session

# --- The base class ------------------------------------------------------------------------------


def test_a_type_name_without_parse_is_refused_when_the_class_is_defined() -> None:
    with pytest.raises(TypeError, match="does not implement parse and from_definition"):

        class _Broken(ExternalAgent):  # pyright: ignore[reportUnusedClass]
            type_name = "broken"


def test_a_call_an_agent_does_not_support_names_the_agent_and_what_it_lacks() -> None:
    class _Listener(ExternalAgent):
        """Defines nothing: every setup call is unsupported."""

    agent = _Listener()

    with pytest.raises(ValueError, match="the _Listener agent has no response guards"):
        agent.add_response_guard(lambda response: None)
    with pytest.raises(ValueError, match="has no Commands"):
        agent.register_command(lambda: None)
    assert agent.output_command_name is None and list(agent.capabilities()) == []


# --- The registry --------------------------------------------------------------------------------


def test_an_agent_type_another_package_declares_is_found_by_name() -> None:
    entry = EntryPoint("fake_agent", "tests.fakes:FakeExternalAgent", AGENTS_GROUP)
    registry = Registry(agents=[entry])

    assert registry.agent_names == ("fake_agent",)
    assert registry.agent("fake_agent") is FakeExternalAgent
    with pytest.raises(
        ValueError, match=r"unknown agent type 'echo' \(installed: 'fake_agent'\)"
    ):
        registry.agent("echo")


def test_an_agent_type_declared_twice_is_refused_until_one_is_added_from_code() -> None:
    first = EntryPoint("fake_agent", "tests.fakes:FakeExternalAgent", AGENTS_GROUP)
    second = EntryPoint("fake_agent", "tests.fakes:FakeEmbodiment", AGENTS_GROUP)
    registry = Registry(agents=[first, second])

    with pytest.raises(ValueError, match="declared by two installed packages"):
        registry.agent("fake_agent")
    registry.add_agent(FakeExternalAgent)
    assert registry.agent("fake_agent") is FakeExternalAgent


def test_the_installed_registry_reads_the_agents_group() -> None:
    # No agent type ships yet; the group is read like the two others.
    registry = Registry.installed()
    assert isinstance(registry.agent_names, tuple)


# --- The config ----------------------------------------------------------------------------------


def _registry() -> Registry:
    registry = Registry.installed()
    registry.add_agent(FakeExternalAgent)
    return registry


def _computer(agent: dict[str, Any] | None, **activated: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "embodiments": {"laptop": {"type": "computer", "config": {}}},
        "capabilities": {
            "hearing": {
                "type": "hearing",
                "config": {
                    "module": {"type": "deepgram-v2", "api_key_env": "UNSET_KEY"}
                },
            },
        },
        "activated": {
            "embodiment": {
                "name": "laptop",
                "devices": activated.get("devices", ["microphone", "speaker"]),
                "capabilities": [],
            },
            "capabilities": activated.get("capabilities", []),
        },
    }
    if agent is not None:
        document["agent"] = agent
    return document


def _load(tmp_path: Path, document: dict[str, Any]) -> WicaInteractionConfig:
    path = tmp_path / "app.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return WicaInteractionConfig.from_json_file(str(path), registry=_registry())


def test_an_agent_block_names_an_external_agent_and_wica_may_be_left_out(
    tmp_path: Path,
) -> None:
    config = _load(
        tmp_path,
        _computer({"type": "fake_agent", "config": {"needs": ["microphone"]}}),
    )

    assert config.agent is not None
    assert config.agent.type is FakeExternalAgent
    assert config.agent.settings.needs == ("microphone",)
    assert config.wica.agent is None  # a Wica with no agent of its own


def test_two_agents_are_refused(tmp_path: Path) -> None:
    document = _computer({"type": "fake_agent"})
    document["wica"] = {
        "agent": {"provider": "anthropic", "model": "m", "api_key_env": "UNSET_KEY"}
    }

    problems = config_problems(document, registry=_registry())

    assert problems == [
        (
            "two agents: 'wica.agent' configures WICA's own and 'agent' names a "
            "'fake_agent' one; keep one"
        )
    ]
    with pytest.raises(ValueError, match="two agents"):
        _load(tmp_path, document)


def test_wica_stays_required_without_an_agent_block() -> None:
    assert "'wica' is required" in config_problems(
        _computer(None), registry=_registry()
    )


@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        ({"type": "echo"}, "agent has an unknown type 'echo'"),
        ({"type": "fake_agent", "extra": 1}, "'agent' has unknown key(s): 'extra'"),
        ({"config": {}}, "'agent' needs a 'type', a string"),
    ],
)
def test_a_broken_agent_block_is_named(agent: dict[str, Any], expected: str) -> None:
    problems = config_problems(_computer(agent), registry=_registry())
    assert any(expected in problem for problem in problems), problems


def test_an_agent_needing_a_device_the_body_does_not_activate_is_refused(
    tmp_path: Path,
) -> None:
    document = _computer(
        {"type": "fake_agent", "config": {"needs": ["microphone"]}}, devices=["speaker"]
    )
    with pytest.raises(
        ValueError,
        match="agent 'fake_agent' needs a microphone; embodiment 'laptop' has none",
    ):
        _load(tmp_path, document)


def test_a_capability_the_agent_does_the_job_of_cannot_be_activated_with_it(
    tmp_path: Path,
) -> None:
    document = _computer(
        {"type": "fake_agent", "config": {"stands_for": ["hearing"]}},
        capabilities=["hearing"],
    )
    with pytest.raises(
        ValueError,
        match="agent 'fake_agent' does the job of 'hearing' itself; 'hearing' cannot be "
        "activated with it",
    ):
        _load(tmp_path, document)
    # Left unactivated, the same definition is fine.
    del document["activated"]["capabilities"]
    assert _load(tmp_path, document).agent is not None


def test_a_bodys_own_capability_the_agent_does_the_job_of_is_refused_by_its_name(
    tmp_path: Path,
) -> None:
    document = {
        "agent": {"type": "fake_agent", "config": {"stands_for": ["speech"]}},
        "embodiments": {
            "robot": {
                "type": "reachy",
                "config": {"backend": "fake", "tts": {"module": {"type": "phonon"}}},
            }
        },
        "activated": {
            "embodiment": {
                "name": "robot",
                "devices": ["microphone"],
                "capabilities": ["speech"],
            }
        },
    }
    with pytest.raises(
        ValueError,
        match="agent 'fake_agent' does the job of 'speech' itself; 'robot.speech' cannot be "
        "activated with it",
    ):
        _load(tmp_path, document)


def test_an_agent_settings_error_names_the_agent(tmp_path: Path) -> None:
    document = _computer({"type": "fake_agent", "config": {"volume": 3}})
    with pytest.raises(ValueError, match="agent 'fake_agent': unknown key"):
        _load(tmp_path, document)


# --- The session ---------------------------------------------------------------------------------


class _Recording:
    """A producer recording its start."""

    def __init__(self) -> None:
        self.started = False

    async def start(self, deliver: Deliver) -> None:
        self.started = True

    async def stop(self) -> None:
        return None


def test_a_session_over_an_external_agent_wires_it_and_keeps_the_world_in_wica() -> (
    None
):
    body = FakeEmbodiment(prompt_addendum="Wave when greeted.")
    config = app_config(
        WicaConfig(),
        body=body,
        persona="You are a careful host.",
        agent=fake_agent(needs=["microphone"]),
    )
    session = Session.from_config(config, embodiment=body)
    try:
        agent = session.external_agent
        assert isinstance(agent, FakeExternalAgent)
        assert session.missing == []
        # WICA owns the World and has no agent of its own.
        assert session.wica is not None and session.wica.agent is None
        assert agent.wica is session.wica
        assert agent.persona == "You are a careful host."
        assert "microphone" in agent.devices
        # The agent's own capabilities first, then the body's.
        assert [a.capability.name for a in session.capabilities] == [
            "heard",
            "speech",
            "actions",
        ]
        # What the agent brings logs under its own name, with the agent's `logs`.
        assert owners_of("agent.heard") == ("agent",)
        # Entries in WICA's World; Commands, sections and the output on the agent.
        assert "agent_heard" in list(session.wica.world.keys())
        assert "wave" in agent.commands
        assert agent.sections["fake.actions"] == "Wave when greeted."
        assert agent.output is not None
        assert session.output_command_name == agent.output_command_name == "say"
    finally:
        session.close()


def test_a_capability_with_a_guard_is_refused_by_an_agent_without_guards() -> None:
    body = FakeEmbodiment()
    session = Session.from_config(
        app_config(WicaConfig(), body=body, agent=fake_agent()), embodiment=body
    )
    try:
        agent = session.external_agent
        assert isinstance(agent, FakeExternalAgent)

        def jump() -> str:
            """Jump."""
            return "jumped"

        guarded = Capability(
            "guarded",
            "Checks what is said",
            entries=[InputEntry("guarded_state", str, lambda v, p: [])],
            commands=[jump],
            guards=[lambda response: None],
        )

        assert not session.add(guarded)
        assert session.missing == [
            "guarded: the fake_agent agent has no response guards"
        ]
        # What it had registered is undone on both sides.
        assert "jump" not in agent.commands
        assert session.wica is not None
        assert "guarded_state" not in list(session.wica.world.keys())
    finally:
        session.close()


def test_what_the_agent_does_the_job_of_meets_a_capabilitys_requires() -> None:
    body = FakeEmbodiment()
    session = Session.from_config(
        app_config(WicaConfig(), body=body, agent=fake_agent(stands_for=["hearing"])),
        embodiment=body,
    )
    try:
        follower = Capability(
            "transcript", "Reads what was heard", requires=("hearing",)
        )
        assert session.add(follower)
        assert session.missing == []
    finally:
        session.close()


def test_start_and_close_drive_the_agent_around_the_producers() -> None:
    body = FakeEmbodiment()
    session = Session.from_config(
        app_config(WicaConfig(), body=body, agent=fake_agent()), embodiment=body
    )
    producer = _Recording()
    session.add(Capability("sensor", "A sensor", producer=producer))
    agent = session.external_agent
    assert isinstance(agent, FakeExternalAgent)

    session.start()
    assert agent.log == ["start"] and producer.started
    assert session.wica is not None and session.wica.is_running
    session.close()

    assert agent.log == ["start", "stop"]


def test_an_agent_that_fails_to_start_is_one_line_and_nothing_runs() -> None:
    body = FakeEmbodiment()
    session = Session.from_config(
        app_config(WicaConfig(), body=body, agent=fake_agent(fail_start=True)),
        embodiment=body,
    )
    producer = _Recording()
    session.add(Capability("sensor", "A sensor", producer=producer))
    try:
        session.start()

        assert session.missing == ["Agent: the server refused the session"]
        assert session.agent_down == "the server refused the session"
        assert not producer.started
        assert session.wica is not None and not session.wica.is_running
    finally:
        session.close()


def test_an_agent_that_fails_to_build_is_one_line_and_no_agent() -> None:
    body = FakeEmbodiment()
    session = Session.from_config(
        app_config(WicaConfig(), body=body, agent=fake_agent(fail_build=True)),
        embodiment=body,
    )
    try:
        assert session.missing == ["Agent: no server to reach"]
        assert session.external_agent is None and session.wica is None
        # The body's capabilities are still held, for the page.
        assert [a.capability.name for a in session.capabilities] == [
            "speech",
            "actions",
        ]
    finally:
        session.close()
