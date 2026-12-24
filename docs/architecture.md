# Architecture: the four elements

WICA Interaction is made of four kinds of elements. This page names them and shows how they connect. Each has a page of its own, with one diagram and its examples.

WICA Interaction itself is the part that assembles. It runs any embodiment, device, capability or agent that an installed package declares, from one config file. The ones in this repository are the reference ones: what the project is developed and tested with, and examples to copy. They are planned to move to packages of their own.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="diagrams/overview-dark.png">
  <img src="diagrams/overview.png" alt="A person, an embodiment with its devices, the capabilities built over them, and the agent: the microphone feeds hearing, which writes what was said into the World; the camera feeds hand signs; the agent's say Command goes through speech to the speaker; a robot adds its own capabilities.">
</picture>

| Element | What it is | Shipped here | Its page |
|---|---|---|---|
| **Agent** | What decides. It reads the World, the state of what is happening now, and acts by calling Commands. One per run | WICA's own, on any language model; `realtime`, a speech-to-speech session | [agents](architecture/agents.md) |
| **Embodiment** | The agent's body: where it lives. It holds the devices and brings the capabilities only it can provide. One at a time | `computer`, `reachy` (a Reachy Mini), `naoqi` (a Nao or a Pepper) | [embodiments](architecture/embodiments.md) |
| **Device** | One piece of hardware of the embodiment, of a known kind, in a named slot | `microphone`, `camera`, `speaker` | [devices](architecture/devices.md) |
| **Capability** | One thing the agent can perceive or do, as one package: its World entries, its Commands, its instructions, and what feeds the entries | `hearing`, `speech`, `hand_signs`, `page`; a robot's `robot_control`, `people`, `tracking`, `touch` | [capabilities](architecture/capabilities.md) |

"Embodiment" is the name used in the config file and the code (`embodiments`, `Embodiment`). The docs also say "the body" for the one a run uses.

## Two rules

- **A capability knows devices, not embodiments.** `hearing` asks for a microphone device and works in any embodiment that has one. That is why the same recognizer, voice and hand-sign pipeline run on a laptop and in a robot.
- **Everything the agent perceives and does goes through the World and Commands.** A capability writes World entries and offers Commands. It never calls the model, and it knows no other capability.

## How a run works

[A run, from the config file to a reaction](architecture/a-run.md) shows what each block of the config file becomes, the order things start in, and one reaction step by step.

## In the code

The package is laid out as the elements are. The core imports none of the other areas, and an embodiment, a capability or an external agent imports only the core, so each can be reused, replaced, or shipped by another package ([guides/library.md](guides/library.md)).

| Area | What it holds | Built on |
|---|---|---|
| the core | `Session`, `Registry`, the config, and the base classes `Embodiment`, `Device`, `Capability`, `ExternalAgent` | [wica](https://github.com/funwithagents/wica-framework) |
| `embodiments/` | `computer`, `reachy`, `naoqi` | [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge), [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) |
| `capabilities/` | `hearing`, `speech`, `hand_signs`, `page` | [asr-engine](https://github.com/funwithagents/asr-engine), [tts-engine](https://github.com/funwithagents/tts-engine), [vision-modules](https://github.com/funwithagents/vision-modules) |
| `agents/` | `realtime` | |
| `app/` | the page: the conversation, the camera, the latency view | |

## What is fixed for a run

| | Today |
|---|---|
| The embodiment | one at a time, among those the file defines: the one it activates at start, another when the person, the agent or your code switches ([guide](guides/switching-bodies.md)) |
| The agent | one, chosen by the file |
| The capabilities | every one the file lists, built at start: those it activates on, the others ready; turned on and off while the agent runs, from the page, from code, or by the agent itself with `self_setup` ([guide](guides/turning-capabilities-on-and-off.md)) |
| Not offered yet | changing an embodiment's devices while it is in use |

The design, with every guarantee and its rationale, is in the [specs](../specs/_index.md).
