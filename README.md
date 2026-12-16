# wica-interaction

**Talk to an AI agent, and it talks back, sees you, and moves when it has a body.** One command runs the same agent on your computer, in a Reachy Mini, or in a Nao or a Pepper. It is built on the [WICA](https://github.com/funwithagents/wica-framework) agentic framework.

https://github.com/user-attachments/assets/a8a545ef-6e8d-4e8c-93e6-c19f0771d48c

## How it works

```mermaid
flowchart LR
    person(["A person"])

    subgraph body["Embodiment: the computer, a Reachy Mini, a Nao or a Pepper"]
        devices["devices:<br/>microphone, camera, speaker"]
        own["what only this body has:<br/>motors, face detection, touch sensors"]
    end

    subgraph caps["Capabilities"]
        shared["on every body:<br/>hearing, speech, hand_signs"]
        bodycaps["the body's own:<br/>robot_control, people, tracking, touch"]
    end

    subgraph agent["Agent: one of two"]
        direction TB
        own_agent["WICA's own:<br/>World, a language model, Commands"]
        realtime["realtime:<br/>one speech-to-speech session<br/>that hears, thinks and speaks"]
    end

    person <--> devices
    devices <-. "the microphone and the speaker, directly" .-> realtime
    devices <--> shared
    own <--> bodycaps
    shared -- "what was said, a hand sign" --> agent
    bodycaps -- "who is there, a touch" --> agent
    agent -- "say" --> shared
    agent -- "play an emotion, follow a person" --> bodycaps
```

- **An agent** reads what happens and decides what to say and do. It is WICA's own, on any language model, with `hearing` in front of it and `speech` behind it. Or it is one session on a realtime speech-to-speech server, which hears and speaks for itself and keeps every other capability.
- **A body** (an embodiment) is where it lives: the computer, a Reachy Mini, a Nao or a Pepper.
- **Devices** are the body's microphone, camera and speaker.
- **A capability** gives the agent one thing: hearing, a voice, hand signs, a robot's emotions, the people it sees.

A capability is built over a device, not over a body. So the same hearing, voice and hand signs run on a laptop and in a robot, and each robot adds what only it can do. One JSON file says which body, which capabilities and which model.

[docs/architecture.md](docs/architecture.md) has the full picture in diagrams.

## Try it

Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and a [Hugging Face token](https://huggingface.co/settings/tokens) for the model. Speech recognition and the voice run on your machine.

```
git clone https://github.com/funwithagents/wica-interaction.git && cd wica-interaction
uv sync
export WICA_HF_TOKEN=hf_...
uv run wica-interaction --config examples/configs/computer.json
```

Open the address it prints and talk. You see your words as they are recognized, the agent's reply while you hear it, and every action it takes. Show the camera a flat hand and it stops talking.

Now the same agent in a robot, in a simulator that opens on your screen:

```
uv run wica-interaction --config examples/configs/reachy.json
```

Ask it to show you it is happy.

> [!NOTE]
> The first run downloads the speech and hand models, so give it a few minutes. The local speech recognizer needs Apple silicon; on another machine, pick a hosted one ([docs/reference/install.md](docs/reference/install.md#recipes)). Without a key the page still opens, says what to set, and you can type to the agent.

[docs/getting-started.md](docs/getting-started.md) walks through the page, the simulator and a real robot.

## Change one thing

Everything is one config file. Each change below is an edit of that file, not of the code.

| To… | Do this | More |
|---|---|---|
| put the agent in a Reachy Mini | run `examples/configs/reachy.json`: the simulator, or a robot over USB | [the Reachy Mini](docs/guides/embodiments/reachy-mini.md) |
| put it in a Nao or a Pepper | run `examples/configs/naoqi.json` | [the Nao and the Pepper](docs/guides/embodiments/naoqi-robot.md) |
| use a speech-to-speech model | run one of the `examples/configs/*-realtime*.json`: one server hears, thinks and speaks | [the realtime agent](docs/guides/realtime-agent.md) |
| change the model, the recognizer or the voice | edit one block: hosted or local providers for each | [the config file](docs/reference/configuration.md#what-the-templates-run-and-the-other-choices) |
| turn hand signs, the voice or the robot's moves off | remove one name from `activated` | [what runs](docs/reference/configuration.md#activated-what-runs) |
| change who the agent is | edit a Markdown file | [personas](docs/guides/personas.md) |

## Add your own capability

A capability is a few lines of Python. This one gives the agent a dice, on any body:

```python
import random

from wica_interaction import Capability, Session, WicaInteractionConfig


def roll_dice(sides: int = 6) -> str:
    """Roll a dice and return the number it shows."""
    return f"The dice shows {random.randint(1, sides)}."


config = WicaInteractionConfig.from_json_file("examples/configs/computer.json")
session = Session.from_config(config)  # the body, hearing, the voice, hand signs
session.add(
    Capability(
        "dice",
        "Roll a dice",
        commands=(roll_dice,),
        instructions="## Dice\n\nWhen the person asks for a number, call `roll_dice` and say the result.",
    )
)
session.start()
input("Say: roll a dice. Press Enter to quit.\n")
session.close()
```

The same way, you can write a capability for one robot, a device, a body or an agent of your own, and have a config name it ([docs/guides/library.md](docs/guides/library.md)).

## What is in the box

| | |
|---|---|
| **Bodies** | The computer (microphone, speakers, webcam). The Reachy Mini, real or simulated. A Nao or a Pepper, real or simulated |
| **Capabilities, on every body** | `hearing`: live speech recognition, with dictation. `speech`: a voice, hosted or local. `hand_signs`: stop, like, ok, counts, from the camera |
| **Capabilities of the robots** | Emotions, postures, dances and motors. The people in front of the robot, and whom its head follows. A touch on a Nao's or a Pepper's head |
| **Agents** | WICA's own, on any model: Anthropic, OpenAI, Gemini, Mistral, the Hugging Face Hub, or a local server. Or a realtime speech-to-speech session |
| **A page to watch it work** | The conversation with every action live, the camera, what the agent sees and reads, and how long each reaction took and where the time went ([latency](docs/guides/latency.md)) |
| **Robust start** | A missing key, extra or robot is one line on the page, and what still works keeps working ([troubleshooting](docs/guides/troubleshooting.md)) |

## Documentation

| | |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | The first run, step by step: the computer, the simulator, a real robot |
| [docs/architecture.md](docs/architecture.md) | How the agent, the bodies, the devices and the capabilities fit together, in diagrams |
| [docs/index.md](docs/index.md) | Every page, by what you want to do |
| [docs/reference/configuration.md](docs/reference/configuration.md) | The config file, section by section |
| [docs/reference/install.md](docs/reference/install.md) | Installing only what you run: every extra, the platforms |
| [docs/guides/library.md](docs/guides/library.md) | Building your own program on the bodies and the capabilities |

## Project status

> [!WARNING]
> **Under development: the config and the code change**, without a deprecation period. Run on macOS (Apple silicon): the computer, the Reachy Mini in its simulator and a Reachy Mini Lite over USB, a Nao and a Pepper in their simulator (no physical NAOqi robot yet). Linux runs in CI; Windows is untested ([docs/reference/install.md](docs/reference/install.md#platforms)).

> [!TIP]
> **Feedback is welcome: open an issue.** Bug reports, questions, and reports from a platform, a robot or a model the author does not test on go to [the issue tracker](https://github.com/funwithagents/wica-interaction/issues). The project is developed by one person and is not taking pull requests yet ([CONTRIBUTING.md](CONTRIBUTING.md)).

## How it is developed

The project is spec-driven: each concept has one spec under [specs/](specs/_index.md), written before the code, and tests at two levels pin it. It is built on six first-party packages, each pinned to a commit: [wica](https://github.com/funwithagents/wica-framework) (the agent), [asr-engine](https://github.com/funwithagents/asr-engine) (speech in), [tts-engine](https://github.com/funwithagents/tts-engine) (the voices), [vision-modules](https://github.com/funwithagents/vision-modules) (the hand pipeline), [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge) and [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) (the robots). [AGENTS.md](AGENTS.md) is the operating manual for working in the repository, with the project map and the commands of the gate.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Some voice extras pull in differently licensed packages or weights (`tts-piper` is GPL-3.0+); tts-engine's module pages say so.
