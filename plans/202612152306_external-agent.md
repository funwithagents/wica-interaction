# An external agent in the session

**Status:** Done

Implements `specs/external-agent.md`: the interface the session calls, the `ExternalAgent` base class, the `agent` block and its rules, the third registry group, the session building and driving either agent, the page given the output Command's name. It builds no agent type: a fake one in the tests proves the seam. The realtime agent is the next plan (`202612152307_realtime-agent.md`).

**Not to start before** `specs/external-agent.md` is `Stable` (done, 15 December). WICA is pinned to the framework's branch `wica-without-agent` (its PR #44) while this is built, and back on `main` once #44 merges, before this plan's PR merges (done, 16 December).

## Scope

- `pyproject.toml`, `uv.lock` — WICA's source on the branch `wica-without-agent`, then back on `main` once #44 merges
- `src/wica_interaction/external_agent.py` — new: `AgentSetup`, `ExternalAgent`, `ExternalAgentContext`
- `src/wica_interaction/registry.py` — the `wica_interaction.agents` group: `agent_names`, `agent`, `add_agent`
- `src/wica_interaction/config.py` — the `agent` definition, `wica` optional with it, the four rules, `AgentDefinition` on `WicaInteractionConfig`
- `src/wica_interaction/session.py` — `external_agent`, `init_external_agent`, `add` calling either, `start`/`close`, `from_config` step 4, `requires` counting what the agent stands for
- `src/wica_interaction/app/system.py`, `app/ui.py` — the panels given the output Command's name; the page saying which agent runs; an agent's `error()` on the page
- `src/wica_interaction/__init__.py` — the new public names
- `pyproject.toml` — nothing for the `wica_interaction.agents` group yet: an entry-point table cannot be declared empty; the realtime agent's plan adds its first entry
- `tests/fakes.py` — a fake agent type recording what it is given
- `tests/test_external_agent.py` (new), `tests/test_config.py`, `tests/test_registry.py`, `tests/test_session.py`, the tests that read `wica.agent` (narrowed with `agent_of`, `agent_config_of`)
- `specs/session.md`, `configuration.md`, `device.md`, `capability.md`, `app.md`, `project.md`, `testing.md` — the edits `specs/external-agent.md` lists ("What changes in the other specs"), each set to `Updated` when this plan starts and back to `Implemented` when it is done
- `docs/reference/configuration.md` — the `agent` block and what a loader rejects
- `AGENTS.md` — the map row for `external_agent.py`, the updated rows

## Steps

1. Relock WICA; run the whole fast tier unchanged on it (the `agent` of a `WicaConfig` is now optional: narrow where the app reads `config.wica.agent`).
2. `external_agent.py`: the protocol, the base class (each setup call raising `ValueError` naming the agent's type), `AgentContext`. `type_name` checked when a subclass is defined, as for a capability.
3. The registry's third group, with the two others' cases.
4. The config: parse `agent` through its class; refuse both blocks; `wica` left out; the needed slots against the body's activated devices; the types stood for against the body's own activated capabilities and the activated definitions; `config_problems` listing each.
5. The session: `init_external_agent` (a `Wica` from a config with no `agent` block, on the session's loop); `add` through `self.external_agent or self.wica`; the output Command's name from either; `start`, `close`; the agent's own capabilities added first, under `agent.<name>`; `from_config`.
6. The app: `output_command_name=` to WICA's `TranscriptLog` and `ReactionLog`; a line under the heading when an external agent runs (WICA's own agent keeps no provider or model the page can read, so the page is unchanged with it). The agent's `error()` on the page waits for an agent that can stop by itself (the realtime agent's plan).
7. Specs, docs, the project map, the statuses.

## Verification

- The tests `specs/external-agent.md` lists ("Testing"), each on the fake agent type.
- **Every existing test passes unchanged**: a config with `wica.agent` builds what it built before.
- `uv run ruff check .`, `uv run ruff format .`, `uv run pyright`, `uv run pytest`.
- The live tier is not concerned by this plan alone.
