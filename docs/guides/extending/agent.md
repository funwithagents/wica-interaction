# An agent of your own

A session has one agent. It is WICA's own unless the config's `agent` block names another by type ([../reference/configuration.md](../../reference/configuration.md#agent-an-external-agent)); `Session.from_config` then builds that one, and capabilities are added to it the same way.

To write one, subclass `ExternalAgent` (from `wica_interaction.external_agent`):

- **Set `type_name`** and implement the classmethods `parse` (check the settings) and `from_definition` (build it from an `ExternalAgentContext`: the `Wica` that owns the World, the body, the loop). Its own package's lines carry its name and show at INFO with nothing to declare. Name the libraries it drives in `loggers`, each with its default level (`{"acme_arm": logging.INFO}`, a chatty one at `logging.WARNING`), for theirs to do the same ([specs/logging.md](../../../specs/logging.md), "The levels").
- **Say what it takes from the body.** `needs` returns the slots it reads or drives, and `stands_for` the capability types it does the job of: an agent that hears for itself needs the `microphone` and stands for `hearing`. A config that does not fit is refused when it loads.
- **Override the setup calls it supports**: `register_command`, `set_persona_prompt`, `add_prompt_section`, `set_output_command` and the others the session makes. One it leaves alone raises, and the capability that needed it is refused with its line in `session.missing`.
- **Write `start` and `stop`**, and read and write the World through the `Wica` it was given. That `Wica` has no agent of its own: it is the World, the loop and the Events the page reads.

The design is [specs/external-agent.md](../../../specs/external-agent.md); the realtime agent is the worked example ([specs/realtime-agent.md](../../../specs/realtime-agent.md)).

`realtime` is the one this repository ships ([the two agent types](../../architecture/agents.md)). Declared as an entry point, yours is named by a config the same way ([the registry](../library.md#the-registry-your-types-in-a-config)).
