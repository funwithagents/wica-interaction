# wica-interaction

**Talk to an AI agent, and it talks back, sees you, and moves when its body can.** One command runs the same agent on your computer, in a Reachy Mini, or in a Nao or a Pepper. It is built on the [WICA](https://github.com/funwithagents/wica-framework) agentic framework.

https://github.com/user-attachments/assets/a8a545ef-6e8d-4e8c-93e6-c19f0771d48c

## How it works

Four kinds of elements, and one config file that says which ones run.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/overview-dark.png">
  <img src="docs/diagrams/overview.png" alt="A person, an embodiment with its devices, the capabilities built over them, and the agent: the microphone feeds hearing, which writes what was said into the World; the camera feeds hand signs; the agent's say Command goes through speech to the speaker; a robot adds its own capabilities.">
</picture>

| Element | What it does | What exists |
|---|---|---|
| **Agent** | Decides. It reads the **World** (the state of what is happening now) and acts by calling **Commands**. A change in the World wakes it: nobody has to prompt it | WICA's own, on any language model. Or `realtime`, one speech-to-speech session |
| **Embodiment** | The agent's body: where it lives. It holds the devices and adds what only it can do | `computer`, `reachy` (a Reachy Mini), `naoqi` (a Nao or a Pepper) |
| **Device** | One piece of hardware of the embodiment | `microphone`, `camera`, `speaker` |
| **Capability** | One thing the agent can perceive or do, as one package: World entries that can wake the agent, Commands, and the instructions to use them | `hearing`, `speech`, `hand_signs` in every embodiment. `robot_control`, `people`, `tracking`, `touch` on the robots. Yours |

A capability is built over a device, not over an embodiment. So the same hearing, voice and hand signs run on a laptop and in a robot, and each robot adds what only it can do.

Each element has its page, with a diagram and examples: [docs/architecture.md](docs/architecture.md).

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

A capability is more than a tool the model calls. It can also perceive, and wake the agent when something happens. This timer has all three parts: a Command, a World entry that wakes the agent, and the instructions to use them.

```python
import asyncio

from wica_interaction import Capability, InputEntry, Session, WicaInteractionConfig


class Timer(Capability):
    def __init__(self) -> None:
        super().__init__(
            "timer",
            "A timer the agent starts, and that wakes it when it rings",
            # What the agent perceives: an entry that wakes it when it changes.
            entries=[
                InputEntry(
                    "timer_event", str, lambda value, _: value, triggers_llm_call=True
                )
            ],
            # What the agent can do.
            commands=[self.start_timer],
            # How to use both: a section of its prompt.
            instructions="## Timer\n\nCall `start_timer` when asked. When `timer_event` says one rang, tell the person.",
            producer=self,
        )

    async def start(self, deliver) -> None:
        self.ring = deliver  # how the capability writes its own entries

    async def stop(self) -> None: ...

    async def start_timer(self, seconds: int, label: str) -> str:
        """Start a timer that rings after a number of seconds."""
        loop = asyncio.get_running_loop()
        loop.call_later(seconds, self.ring, "timer_event", f"The {label} timer rang.")
        return f"Started: {label}, {seconds} seconds."


config = WicaInteractionConfig.from_json_file("examples/configs/computer.json")
session = Session.from_config(config)  # the embodiment, hearing, the voice, hand signs
session.add(Timer())
session.start()
input("Say: set a timer for ten seconds, for my tea. Press Enter to quit.\n")
session.close()
```

Ask for the timer and the agent confirms. Ten seconds later it speaks first, with nobody asking: the entry changed, and that woke it. `hearing` works the same way (the entry is what you said), and so does a robot's `people` (the entry is who just arrived).

The same way, you can write a capability for one robot, a device, an embodiment or an agent of your own, and have a config name it ([docs/guides/library.md](docs/guides/library.md)).

## What is in the box

| | |
|---|---|
| **Embodiments** | The computer (microphone, speakers, webcam). The Reachy Mini, real or simulated. A Nao or a Pepper, real or simulated |
| **Capabilities, in every embodiment** | `hearing`: live speech recognition, with dictation. `speech`: a voice, hosted or local. `hand_signs`: stop, like, ok, counts, from the camera |
| **Capabilities of the robots** | Emotions, postures, dances and motors. The people in front of the robot, and whom its head follows. A touch on a Nao's or a Pepper's head |
| **Agents** | WICA's own, on any model: Anthropic, OpenAI, Gemini, Mistral, the Hugging Face Hub, or a local server. Or a realtime speech-to-speech session |
| **A page to watch it work** | The conversation with every action live, the camera, what the agent sees and reads, and how long each reaction took and where the time went ([latency](docs/guides/latency.md)) |
| **Robust start** | A missing key, extra or robot is one line on the page, and what still works keeps working ([troubleshooting](docs/guides/troubleshooting.md)) |

## Documentation

| | |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | The first run, step by step: the computer, the simulator, a real robot |
| [docs/architecture.md](docs/architecture.md) | The four elements (agent, embodiment, device, capability), one page each, in diagrams |
| [docs/index.md](docs/index.md) | Every page, by what you want to do |
| [docs/reference/configuration.md](docs/reference/configuration.md) | The config file, section by section |
| [docs/reference/install.md](docs/reference/install.md) | Installing only what you run: every extra, the platforms |
| [docs/guides/library.md](docs/guides/library.md) | Building your own program on the embodiments and the capabilities |

## Project status

> [!WARNING]
> **Under development: the config and the code change**, without a deprecation period. Run on macOS (Apple silicon): the computer, the Reachy Mini in its simulator and a Reachy Mini Lite over USB, a Nao and a Pepper in their simulator (no physical NAOqi robot yet). Linux runs in CI; Windows is untested ([docs/reference/install.md](docs/reference/install.md#platforms)).

> [!TIP]
> **Feedback is welcome: open an issue.** Bug reports, questions, and reports from a platform, a robot or a model the author does not test on go to [the issue tracker](https://github.com/funwithagents/wica-interaction/issues). The project is developed by one person and is not taking pull requests yet ([CONTRIBUTING.md](CONTRIBUTING.md)).

## How it is developed

The project is spec-driven: each concept has one spec under [specs/](specs/_index.md), written before the code, and tests at two levels pin it. It is built on six first-party packages, each pinned to a commit: [wica](https://github.com/funwithagents/wica-framework) (the agent), [asr-engine](https://github.com/funwithagents/asr-engine) (speech in), [tts-engine](https://github.com/funwithagents/tts-engine) (the voices), [vision-modules](https://github.com/funwithagents/vision-modules) (the hand pipeline), [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge) and [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) (the robots). [AGENTS.md](AGENTS.md) is the operating manual for working in the repository, with the project map and the commands of the gate.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Some voice extras pull in differently licensed packages or weights (`tts-piper` is GPL-3.0+); tts-engine's module pages say so.
