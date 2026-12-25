"""Which component a log line belongs to (specs/logging.md, "The component of a line"): the step
the session is working for, else the loggers a held component's type claims, else `app`."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Mapping
from typing import Any, ClassVar

import pytest

from tests.fakes import FakeEmbodiment, app_config, scripted_wica_config
from wica_interaction.capability import BuildContext, Capability, ParseContext
from wica_interaction.embodiment import Embodiment
from wica_interaction.log_context import (
    belongs,
    claim,
    component_of,
    current_component,
    in_component,
    owners_of,
    reset,
    type_loggers,
)
from wica_interaction.session import Session


def _record(name: str) -> logging.LogRecord:
    return logging.LogRecord(name, logging.INFO, __file__, 1, "a line", (), None)


# --- The context ----------------------------------------------------------------------------------


def test_a_task_created_under_a_component_keeps_it_and_a_thread_does_not() -> None:
    seen: dict[str, str | None] = {}

    async def main() -> None:
        async def later() -> None:
            await asyncio.sleep(0)
            seen["task"] = current_component()

        with in_component("hearing"):
            task = asyncio.create_task(later())
        seen["after"] = current_component()
        await task

    asyncio.run(main())
    with in_component("hearing"):
        thread = threading.Thread(
            target=lambda: seen.__setitem__("thread", current_component())
        )
        thread.start()
        thread.join()

    assert seen == {"task": "hearing", "after": None, "thread": None}


# --- Claims ---------------------------------------------------------------------------------------


def test_the_longest_claimed_prefix_wins_and_nothing_claimed_is_the_app() -> None:
    claim("naoqi", ["naoqi_sim", "naoqi_bridge"], kind="naoqi")
    claim("recorder", ["naoqi_sim.audio_output"], kind="recorder")

    assert component_of(_record("naoqi_sim.sim")) == "naoqi"
    assert component_of(_record("naoqi_sim")) == "naoqi"
    assert component_of(_record("naoqi_sim.audio_output.player")) == "recorder"
    # A prefix matches whole names only.
    assert component_of(_record("naoqi_simulator")) == "app"
    assert component_of(_record("httpx")) == "app"


def test_a_logger_several_components_claim_gives_all_their_names() -> None:
    """Not the type's name, which a definition is often named after: `hearing` and `dictation`
    both of type hearing would otherwise give `hearing`, as if the line were that one's."""
    claim("hearing", ["asr_engine"], kind="hearing")
    claim("dictation", ["asr_engine"], kind="hearing")
    assert component_of(_record("asr_engine.modules.batch")) == "dictation+hearing"

    claim("other", ["asr_engine"], kind="something_else")
    assert component_of(_record("asr_engine")) == "dictation+hearing+other"


def test_the_step_being_worked_for_wins_over_a_claim_and_reset_forgets() -> None:
    claim("naoqi", ["naoqi_sim"], kind="naoqi")
    with in_component("hand_signs"):
        assert component_of(_record("naoqi_sim.sim")) == "hand_signs"
    reset()
    assert component_of(_record("naoqi_sim.sim")) == "app"


def test_a_logger_claimed_by_an_owner_and_its_own_gives_the_owner() -> None:
    """The realtime agent and the hearing it brings are in one package."""
    belongs("agent.hearing", "agent")
    claim("agent", ["acme_agent"], kind="agent")
    claim("agent.hearing", ["acme_agent", "acme_ears"], kind="hearing")

    assert component_of(_record("acme_agent.engine")) == "agent"
    assert component_of(_record("acme_ears")) == "agent.hearing"

    reset()
    assert owners_of("agent.hearing") == ()


# --- The loggers of a type -----------------------------------------------------------------------


def test_a_types_own_package_is_found_and_its_libraries_come_at_their_levels() -> None:
    from wica_interaction.capabilities.hearing import HearingCapability
    from wica_interaction.capabilities.self_setup import SelfSetupCapability

    assert type_loggers(HearingCapability) == {
        "wica_interaction.capabilities.hearing": logging.INFO,
        "asr_engine": logging.INFO,
    }
    # Nothing declared: its own package all the same.
    assert type_loggers(SelfSetupCapability) == {
        "wica_interaction.capabilities.self_setup": logging.INFO
    }


def test_the_core_is_no_types_own() -> None:
    """A plain capability or body, built from code, must not claim every line of the app."""
    assert type_loggers(Capability) == {}
    assert type_loggers(Embodiment) == {}


def test_a_type_that_extends_another_keeps_its_loggers_and_may_set_its_own_level() -> (
    None
):
    from wica_interaction.capabilities.speech import SpeechCapability

    class Louder(SpeechCapability):
        """In this test's package, `tests`."""

    assert type_loggers(Louder) == {
        "wica_interaction.capabilities.speech": logging.INFO,
        "tests": logging.INFO,
        "tts_engine": logging.INFO,
    }

    class Chatty(SpeechCapability):
        loggers: ClassVar[Mapping[str, int]] = {"tests": logging.DEBUG}

    assert type_loggers(Chatty)["tests"] == logging.DEBUG


# --- The session sets it ----------------------------------------------------------------------------


class _Body(FakeEmbodiment):
    """A body whose entry logs, then logs again from a task it leaves running."""

    loggers: ClassVar[Mapping[str, int]] = {"acme_body": logging.INFO}

    async def enter(self) -> None:
        await super().enter()
        logging.getLogger("tests.body").info("connecting")

        async def pump() -> None:
            await asyncio.sleep(0)
            logging.getLogger("tests.body").info("pumping")

        self.pump = asyncio.create_task(pump())


class _Producer:
    """A producer that logs when started, then from a task it starts."""

    entries: tuple[Any, ...] = ()

    async def start(self, deliver: Any) -> None:
        logging.getLogger("tests.producer").info("started")

        async def run() -> None:
            await asyncio.sleep(0)
            logging.getLogger("tests.producer").info("running")

        self.task = asyncio.create_task(run())

    async def stop(self) -> None:
        self.task.cancel()


class _Waker:
    """A producer whose own task delivers an entry that wakes the agent."""

    async def start(self, deliver: Any) -> None:
        async def run() -> None:
            await asyncio.sleep(0)
            deliver("heard", "hello")

        self.task = asyncio.create_task(run())

    async def stop(self) -> None:
        self.task.cancel()


def _probe_type() -> type[Capability]:
    class _Probe(Capability):
        type_name = "probe"
        description = "A probe"
        loggers: ClassVar[Mapping[str, int]] = {"acme_probe": logging.INFO}

        @classmethod
        def parse(cls, settings: Any, context: ParseContext) -> Any:
            return settings

        @classmethod
        def from_definition(
            cls, name: str, settings: Any, context: BuildContext
        ) -> Capability:
            logging.getLogger("tests.probe").info("building")
            return cls(name, producer=_Producer())

    return _Probe


def test_the_session_names_each_step_and_its_tasks_by_component(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    def _tag(record: logging.LogRecord) -> bool:
        # As the app's handlers do: the component found when the line is written.
        record.component = component_of(record)
        return True

    caplog.handler.addFilter(_tag)
    body = _Body()
    config = app_config(
        scripted_wica_config([]), body=body, extra=(("probe", _probe_type(), {}),)
    )
    session = Session.from_config(config, embodiment=body)
    try:
        session.start()
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0.05), session.loop).result(2)
        name = session.embodiment_name
        by_message = {
            r.getMessage(): r.component  # type: ignore[attr-defined]
            for r in caplog.records
            if r.name.startswith("tests.") or r.name == "acme_probe"
        }
        # Lines written under the context keep it, tasks included.
        assert by_message["connecting"] == name
        assert by_message["pumping"] == name
        assert by_message["building"] == "probe"
        assert by_message["started"] == "probe"
        assert by_message["running"] == "probe"
        # Outside any step, the claimed loggers name their component.
        assert component_of(_record("acme_probe.worker")) == "probe"
        assert component_of(_record("acme_body.thread")) == name
        assert component_of(_record("wica.agent")) == "agent"
    finally:
        session.close()


def test_what_a_producer_delivers_reaches_the_agent_outside_its_component() -> None:
    """WICA carries the writer's context into the trigger and the listeners; the producer's must
    not come with it, or the agent's reaction, its Commands and its voice would log as the
    producer (`[hearing]` for every reaction to speech)."""
    from wica import TextPart

    from wica_interaction.capability import InputEntry

    session = Session()
    try:
        assert session.enter(FakeEmbodiment())
        assert session.init_agent(scripted_wica_config([]))
        wica = session.wica
        assert wica is not None
        waker = Capability(
            "ears",
            "Wakes the agent",
            entries=(
                InputEntry(
                    "heard",
                    str,
                    serialize_fn=lambda v, p: [TextPart(str(v))],
                    triggers_llm_call=True,
                ),
            ),
            producer=_Waker(),
        )
        assert session.add(waker)
        seen: list[str | None] = []
        wica.world.add_listener("heard", lambda entry: seen.append(current_component()))
        session.start()
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0.1), session.loop).result(2)

        assert seen == [None]
    finally:
        session.close()


def test_a_bodys_own_capability_logs_under_its_name_and_belongs_to_the_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    def _tag(record: logging.LogRecord) -> bool:
        record.component = component_of(record)
        return True

    caplog.handler.addFilter(_tag)
    session = Session()
    try:
        assert session.enter(FakeEmbodiment())
        assert session.init_agent(scripted_wica_config([]))
        body = session.embodiment_name
        assert body is not None
        own = Capability("watch", "The body's own", producer=_Producer())
        assert session.add(own, section=f"{body}.watch", body=body)
        session.start()
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0.05), session.loop).result(2)
        owners = owners_of(f"{body}.watch")
    finally:
        session.close()

    components = {
        r.getMessage(): r.component  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "tests.producer"
    }
    assert components == {"started": f"{body}.watch", "running": f"{body}.watch"}
    assert owners == (body,)


def test_a_bodys_own_capability_claims_the_library_it_drives() -> None:
    class Greeter(Capability):
        loggers: ClassVar[Mapping[str, int]] = {"acme_greeter": logging.INFO}

    session = Session()
    try:
        assert session.enter(FakeEmbodiment())
        assert session.init_agent(scripted_wica_config([]))
        body = session.embodiment_name
        assert body is not None
        own = Greeter("greeter", "Greets")
        assert session.add(own, section=f"{body}.greeter", body=body)
        # From a thread the library starts, with no step to name it.
        assert component_of(_record("acme_greeter.client")) == f"{body}.greeter"
    finally:
        session.close()


def test_a_bodys_hooks_log_under_its_name() -> None:
    seen: list[str | None] = []

    class Greeting(FakeEmbodiment):
        async def on_activation(self) -> None:
            seen.append(current_component())

        async def on_deactivation(self) -> None:
            seen.append(current_component())

    session = Session()
    try:
        laptop, robot = Greeting(display_name="laptop"), Greeting(display_name="robot")
        session.add_embodiment("laptop", laptop)
        session.add_embodiment("robot", robot)
        assert session.enter(laptop)
        assert session.init_agent(scripted_wica_config([]))
        session.start()
        assert seen == ["laptop"]
        assert session.switch_embodiment("robot").done
        assert sorted(filter(None, seen[1:])) == ["laptop", "robot"]
    finally:
        session.close()
