# Agents

The agent is what decides. It reads the World, the state of what is happening now, and acts by calling Commands. A run has exactly one, of one of two types.

[Back to the four elements](../architecture.md).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/agents-dark.png">
  <img src="../diagrams/agents.png" alt="The two agent types: WICA's own agent, with hearing, a language model and speech as three parts; the realtime agent, one session on a speech-to-speech server that hears, thinks and speaks.">
</picture>

| | WICA's own agent | The `realtime` agent |
|---|---|---|
| **What it is** | a language model called from the app | one session on a server that speaks the OpenAI Realtime protocol |
| **In the config** | the `wica` block | the `agent` block, next to `wica` |
| **Hears through** | the `hearing` capability | the `microphone` device, itself |
| **Speaks through** | `speech`, or the robot's own voice | the server's voice on the `speaker` device, or `speech` reading its text replies |
| **Choose it for** | any model, hosted or local, with the recognizer and the voice you want | the lowest delay, and a model that hears the voice itself |

The World, the Commands, every other capability and the page are the same with both.

## WICA's own agent

A change in a World entry wakes the model. It reads the whole World, then speaks and calls Commands. Each Command is tracked in the World while it runs, and its completion wakes the model again. This is the [WICA](https://github.com/funwithagents/wica-framework) framework's agent, unchanged; [what the agent has](../reference/agent.md) lists its entries, Commands and prompt sections here.

## The realtime agent

The session hears the microphone and answers speech by itself. The app keeps the World and the Commands, and translates them for the server.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/reaction-realtime-dark.png">
  <img src="../diagrams/reaction-realtime.png" alt="The same reaction with the realtime agent in twelve steps: the agent sends the microphone's audio to the server, the server finds the end of the turn and answers by itself, sends what the person said and a tool call, the agent runs the Command and returns its result, the server replies in audio, and the agent plays it on the speaker.">
</picture>

| | What changes with the realtime agent |
|---|---|
| **Who starts a reply** | The server answers speech by itself. For anything else (a hand sign, a person arriving, a Command that ended), the agent sends what happened as an event and asks for a reply, one at a time |
| **What the model reads** | Not the World: the agent turns it into the session's instructions (the persona, the sections, the current situation, what is running) and the Commands into its tools |
| **A reply** | A running `say` in the World, like a Command's call, so it can be cancelled by its id |
| **A cut** | With `barge_in`, the person's voice cuts what is being said. What was not played is dropped, and the server is told how much was heard, so its history holds only that |
| **With text replies** | The reply's text goes to the session's `say` instead of the speaker: the `speech` capability, or the robot's own voice |

The settings, the servers and the templates are in [the realtime agent's guide](../guides/realtime-agent.md).

## External agents

`realtime` is an **external agent**: an agent that is not WICA's own, named in the config by its `type`. An external agent declares which devices it needs and which capability types it stands for, and the config is checked against that: a file that activates `hearing` next to the realtime agent is refused, since the agent hears for itself.

An agent of your own is a subclass of `ExternalAgent` ([the library guide](../guides/library.md#an-agent-of-your-own)).
