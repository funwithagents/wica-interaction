# Capabilities

A capability is one thing the agent can perceive or do, as one package. It is more than a tool: a tool is something the model calls, while a capability can also **perceive**, and wake the agent by itself.

[Back to the four elements](../architecture.md).

## What a capability packages

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../diagrams/capability-dark.png">
  <img src="../diagrams/capability.png" alt="The seven parts of a capability and where each goes: a producer reads a device and writes World entries; entries are registered in the World; Commands become the agent's Commands; an output Command becomes its voice; instructions become a section of its prompt; response guards join the checks on each response; effects are declared to the latency view.">
</picture>

The three parts that matter most:

| Part | What it is | In `hearing` | In the Reachy Mini's `people` |
|---|---|---|---|
| **World entries** | what the agent perceives. An entry can wake the agent when it changes | `speech_input` | `person_event`, `people_in_view`, `personal_space`, `tracked_person` |
| **Commands** | what the agent can do | `start_dictation`, `stop_dictation` | none |
| **Instructions** | a section of the prompt that says how to use them | "Dictation" | "The people around you" |

Behind them, a **producer** runs while the agent runs and writes the entries: the recognizer reading the microphone, the robot's face detection.

Every part is optional. A capability with only a Command is valid, and so is one with only instructions. A capability that is not activated brings no entry, no Command and no line of the prompt ([what the agent has](../reference/agent.md)).

## The capabilities shipped here

A capability is a class any package can provide. These are the reference ones.

| Capability | What the agent gets | Needs | Runs in |
|---|---|---|---|
| `hearing` | what the person said; dictation | the `microphone` slot | every embodiment |
| `hand_signs` | the sign each hand shows | the `camera` slot | every embodiment |
| `speech` | a voice | the `speaker` slot | the computer (a robot uses its own voice) |
| `page` | what the person typed | nothing; the app always adds it | every embodiment |
| a robot's `speech`, `robot_control`, `people`, `tracking`, `touch` | its voice, its moves, who is there, whom it follows, a touch | that robot | that robot |

Guides: [hand signs](../guides/hand-signs.md), [dictation](../guides/dictation.md), and each robot's page under [embodiments](embodiments.md).

## Three rules

Checked when the config file loads ([reference](../reference/configuration.md#activated-what-runs)):

1. A capability whose slot the embodiment does not fill is refused.
2. One capability of a type on at a time: a `speech` definition next to a robot's own `speech` is held ready, and the robot's is used; it can be turned on once the robot's is off ([guide](../guides/turning-capabilities-on-and-off.md)).
3. A capability written for another embodiment type is refused.

## In the config

```json
"capabilities": {
  "hearing": {
    "type": "hearing",
    "config": { }
  }
},
"activated": {
  "capabilities": ["hearing"]
}
```

A definition is a `type` and that capability's own `config`. It runs only when `activated` names it.

## A capability of your own

- **A few lines of Python** make one with an entry that wakes the agent, a Command and its instructions: [a capability of your own](../guides/extending/capability.md).
- **Written for one embodiment**, it reads the robot through its bridge and is held by the body next to the body's own, without changing the robot's code ([written for one embodiment](../guides/extending/capability.md#written-for-one-embodiment)).
- **Named by a config**, it declares a `type_name` and an entry point ([the library guide](../guides/library.md#the-registry-your-types-in-a-config)).
