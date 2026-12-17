# Documentation

Three ways in, then every page by what you want to do.

| | |
|---|---|
| **Run it** | [Getting started](getting-started.md): the app on your computer in a few commands, then in a simulated robot, then in a real one |
| **Understand it** | [Architecture](architecture.md): the four elements, then one page each: [agents](architecture/agents.md), [embodiments](architecture/embodiments.md), [devices](architecture/devices.md), [capabilities](architecture/capabilities.md), and [a run from the config file to a reaction](architecture/a-run.md) |
| **Build on it** | Your own [capability](guides/extending/capability.md), [embodiment and devices](guides/extending/embodiment.md) or [agent](guides/extending/agent.md), and [the library](guides/library.md) for your own program. What ships here is the reference set, built the same way |

## By task

**Choose a body**

| I want to… | Read |
|---|---|
| run it on my computer: devices, echo, noise, the webcam | [guides/embodiments/computer.md](guides/embodiments/computer.md) |
| run it in a Reachy Mini: the simulator, a Lite over USB, the people it sees and follows | [guides/embodiments/reachy-mini.md](guides/embodiments/reachy-mini.md) |
| run it in a Nao or a Pepper: the simulator, a robot on the network, its moves | [guides/embodiments/naoqi-robot.md](guides/embodiments/naoqi-robot.md) |
| let the agent switch body while it talks: from the computer to a robot and back | [guides/switching-bodies.md](guides/switching-bodies.md) |

**Choose and shape the agent**

| I want to… | Read |
|---|---|
| choose the model, the speech recognizer or the voice | [reference/configuration.md](reference/configuration.md#what-the-templates-run-and-the-other-choices) |
| talk to a speech-to-speech server instead of a recognizer, a model and a voice | [guides/realtime-agent.md](guides/realtime-agent.md) |
| change what the agent is, says or does | [guides/personas.md](guides/personas.md) |
| know exactly what the model sees and can do | [reference/agent.md](reference/agent.md) |

**Use what it can do**

| I want to… | Read |
|---|---|
| show the agent hand signs | [guides/hand-signs.md](guides/hand-signs.md) |
| turn the agent's voice, hearing, hand signs or a robot's abilities on and off while it runs, or let the agent do it when asked | [guides/turning-capabilities-on-and-off.md](guides/turning-capabilities-on-and-off.md) |
| dictate a longer passage | [guides/dictation.md](guides/dictation.md) |
| see how long the agent takes to react, and where the time goes | [guides/latency.md](guides/latency.md) |
| compare models on this app (planned, not built yet) | [guides/benchmarking.md](guides/benchmarking.md) |

**Set it up and fix it**

| I want to… | Read |
|---|---|
| install only what I run, or know what my platform supports | [reference/install.md](reference/install.md) |
| understand or change a field of the config file | [reference/configuration.md](reference/configuration.md) |
| find out why nothing happens, or what a banner line means | [guides/troubleshooting.md](guides/troubleshooting.md) |
| know what it does not do yet | [guides/limits.md](guides/limits.md) |

## Beyond the user documentation

- [specs/](../specs/_index.md) is the normative design: every guarantee with its rationale, one spec per concept, each with a status; [specs/_overview.md](../specs/_overview.md) is the design in one page.
- [plans/](../plans/_index.md) records what was built, and what is being built.
- [AGENTS.md](../AGENTS.md) is the operating manual for working in the repository.
