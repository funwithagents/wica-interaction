# Switch fallbacks and the NAOqi wake on activation

**Status:** Done

Implements the changes to [specs/embodiment-switch.md](../specs/embodiment-switch.md) ("Decided", "Without `rebind`: built again", "With an external agent", "The hooks"), [specs/capability.md](../specs/capability.md) ("Changing body: `rebind`"), [specs/external-agent.md](../specs/external-agent.md) ("A switch of body") and [specs/naoqi-embodiment.md](../specs/naoqi-embodiment.md) ("Configuration", "Waking on activation"). `rebind` and `change_embodiment` become optional: without them the session builds the capability, or the agent, again from its definition. A NAOqi body can wake its robot when it becomes the agent's body. It leaves out a way for `tts-engine` to change where it plays without being built again.

## Scope

- `src/wica_interaction/capability.py` — the `rebind` check removed from `__init_subclass__`; `rebind`'s docstring says it is optional
- `src/wica_interaction/external_agent.py` — the `change_embodiment` check removed; the docstring says what happens without it
- `src/wica_interaction/session.py` — `_Slot.definition`; `_bind` choosing between `rebind` and a rebuild (`_rebuild`); a capability that cannot change body suspended in the plan and refused at `activate`; `_change_agent` building the agent again without `change_embodiment` (`_rebuild_agent`), the agent's own capabilities replaced, every capability that is on wired into the new agent
- `src/wica_interaction/embodiments/naoqi/config.py` — `wake_on_activation`
- `src/wica_interaction/embodiments/naoqi/embodiment.py` — `on_activation` starting the wake in the background, `on_deactivation` and `disconnect` cancelling it
- `src/wica_interaction/embodiments/naoqi/robot_control.py` — "How you move" with the option
- `tests/test_capability.py`, `tests/test_external_agent.py` — the classes once refused are accepted
- `tests/test_session.py` — a capability without `rebind` built again at a switch and at `activate`, on again with its Commands and output; one with no definition suspended; a build that raises suspended; an agent without `change_embodiment` built again, its own capabilities replaced, the others wired into it, started again; one that fails to build
- `tests/embodiments/naoqi/test_config.py`, `tests/embodiments/naoqi/test_embodiment.py` — the option parsed and refused when not a boolean; the robot woken on activation with it and not without; a wake in progress cancelled at deactivation; the section's wording
- `docs/` — the reference config page and the library guide; the Nao's page
- the specs' statuses back to `Implemented`

## Steps

1. Remove both checks at class definition; adjust the docstrings.
2. `_Slot` keeps its definition (from `_Built`). `_changeable(slot)`: its class overrides `rebind`, or it has a definition. `_plan` and `aactivate` turn a capability that needs a rebind and is not changeable into a misfit, `cannot change body: it has no rebind and no definition to build it from`.
3. `_bind`: `rebind` when the class overrides it; else `_rebuild`: producer stopped, taken off when on (`_deactivate`, no fallback), built through `from_definition` under the definition's name with the body's context, swapped into the slot, labels refreshed, put on again (`_activate`) when it was on. A raise leaves the slot off and the caller suspends it.
4. `_change_agent`: `change_embodiment` when the class overrides it; else, when `needs` of its settings is not empty, `_rebuild_agent`: the agent's own slots (recorded when added) taken off, the agent stopped, built again over the same `Wica` with the new body's context, its persona set, every capability that is on wired into it (`_rewire`: Commands, guards, section; the output Command and a fallback's section), its own capabilities swapped into their slots by name and put on, started when the session was. A failure is the `Agent: could not change body: <why>` line and no agent.
5. NAOqi: the option in the config, the background wake, its cancel, the section's wording.
6. Tests, docs, statuses.

## Verification

`uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`; the live switch test (`tests-e2e/test_switch.py`), which uses the built-in capabilities' `rebind`, as a regression.

## Afterwards

- `wake_on_activation` was removed on review the same day: what the robot does when it is brought up belongs to its bridge's own config ([202612170848_release-on-refusal-and-no-app-wake.md](202612170848_release-on-refusal-and-no-app-wake.md)).
