# wica-interaction

**Talk to an AI agent, and it talks back, sees you, and moves when its body can.** One command runs the same agent on your computer, in a Reachy Mini, or in a Nao or a Pepper. It is built on the [WICA](https://github.com/funwithagents/wica-framework) agentic framework.

Those bodies, and what the agent can do in them, are plug-ins: wica-interaction runs any embodiment and any capability you install or write, and ships a first set to start from.

https://github.com/user-attachments/assets/a8a545ef-6e8d-4e8c-93e6-c19f0771d48c

## How it works

Four kinds of elements, and one config file that says which ones run. The examples in the diagram are the ones this repository ships; yours plug in the same way.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/overview-dark.png">
  <img src="docs/diagrams/overview.png" alt="A person, an embodiment with its devices, the capabilities built over them, and the agent: the microphone feeds hearing, which writes what was said into the World; the camera feeds hand signs; the agent's say Command goes through speech to the speaker; a robot adds its own capabilities.">
</picture>

| Element | What it does | Shipped here |
|---|---|---|
| **Agent** | Decides. It reads the **World** (the state of what is happening now) and acts by calling **Commands**. A change in the World wakes it: nobody has to prompt it | WICA's own, on any language model. Or `realtime`, one speech-to-speech session |
| **Embodiment** | The agent's body: where it lives. It holds the devices and adds what only it can do | `computer`, `reachy` (a Reachy Mini), `naoqi` (a Nao or a Pepper) |
| **Device** | One piece of hardware of the embodiment | `microphone`, `camera`, `speaker` |
| **Capability** | One thing the agent can perceive or do, as one package: World entries that can wake the agent, Commands, and the instructions to use them | `hearing`, `speech`, `hand_signs` in every embodiment. `robot_control`, `people`, `tracking`, `touch` on the robots |

A capability is built over a device, not over an embodiment. So the same hearing, voice and hand signs run on a laptop and in a robot, and each robot adds what only it can do.

Each element has its page, with a diagram and examples: [docs/architecture.md](docs/architecture.md).

WICA Interaction itself is the part that assembles. It runs any embodiment, device, capability or agent that an installed package declares, from one config file. The ones in this repository are the reference ones: what the project is developed and tested with, and examples to copy. They are planned to move to packages of their own.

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

## Make it yours

Everything shipped here is written against the same four base classes you would use: `Capability`, `Embodiment`, `Device`, `ExternalAgent`. One example shows a capability and an embodiment of your own, whole and runnable: a front door, in [examples/front_door/](examples/front_door/).

### A capability

A capability is more than a tool the model calls. It runs its own perception, keeps the agent informed of a state, and wakes it when something happens.

```
uv run python examples/front_door/capability.py
```

Press Enter to ring. The agent speaks first: someone is at the door, should it open? Answer aloud. It opens only on a yes, and knows the door is open when you later ask it to close it.

What the agent perceives is two World entries, a state and an event. They are declared next to its Commands and its instructions:

<!-- from examples/front_door/capability.py -->
```python
super().__init__(
    "front_door",
    "The front door: its bell, its lock, and whether it is open",
    entries=[
        # A state: in every prompt, so the agent always knows it. A change does not wake it.
        InputEntry("door_state", str, as_text),
        # An event: a change wakes the agent. It lapses after 30 seconds, so an old ring
        # is not read as a new one.
        InputEntry(
            "door_event",
            str,
            as_text,
            triggers_llm_call=True,
            ttl=timedelta(seconds=30),
        ),
    ],
    # What the agent can do.
    commands=[self.open_door, self.close_door],
    # How to use all of it: one section of the agent's prompt.
    instructions=INSTRUCTIONS,
    # What writes the entries while the agent runs: this object, below.
    producer=self,
)
```

The capability watches the bell itself, and its Commands keep the state true:

<!-- from examples/front_door/capability.py -->
```python
def watch_bell(self) -> None:
    while True:
        self.wait_for_ring()
        if not self.watching:
            return
        self.deliver("door_event", "Someone is ringing the doorbell.")


# ...


async def open_door(self) -> str:
    """Unlock and open the front door."""
    self.deliver("door_state", "open")
    return "The door is open."
```

Adding it to a session is one line, next to everything the config file brings:

<!-- from examples/front_door/capability.py -->
```python
session = Session.from_config(config)  # the embodiment and what the file activates
session.add(FrontDoorCapability())
```

The bell and your voice come from two capabilities that never heard of each other; the agent ties them through the World.

More: [a capability of your own](docs/guides/extending/capability.md), over a device, for one robot, or named by a config.

### An embodiment

An embodiment holds devices, connects the hardware, and brings the capabilities that come with it. The same example has the door as a body: its bell is a device, and it brings the front-door capability itself.

```
uv run python examples/front_door/embodiment.py
```

It all happens in the terminal: Enter rings the bell, a typed line is what you say, and the agent's replies are printed.

<!-- from examples/front_door/embodiment.py -->
```python
class DoorEmbodiment(Embodiment):
    """The front door: its bell, and the capability that gives the door to the agent."""

    def __init__(self) -> None:
        super().__init__("front door")
        # Fill the slots: a name of your choice, and a device. No I/O here.
        self.add_device("bell", BellDevice())

    async def connect(self) -> None:
        # Start your hardware here: a raise means "no body". Then add what this body gives the
        # agent: the capability takes the device, not the body.
        bell = self.device("bell", BellDevice)
        self.add_capability(FrontDoorCapability(wait_for_ring=bell.wait))

    async def disconnect(self) -> None:
        """Stop your hardware here."""
```

The capability is the same class as above, unchanged: here it is given the door's bell instead of the keyboard. Whoever runs this body gets the door with it:

<!-- from examples/front_door/embodiment.py -->
```python
body = DoorEmbodiment()
session = Session()
session.enter(body)  # connects the body and opens its devices
session.init_agent(config.wica, persona=PERSONA)
for capability in body.capabilities():  # what the body brings: the front door
    session.add(capability)
```

More: [an embodiment of your own](docs/guides/extending/embodiment.md), its devices and its own capabilities.

### An agent, a package

- **An agent that is not WICA's own**, such as a speech-to-speech session: [an agent of your own](docs/guides/extending/agent.md).
- **A package that a config can name**: declare your classes as entry points, and a config file says `"type": "yours"` ([the registry](docs/guides/library.md#the-registry-your-types-in-a-config)).

## What ships here

The reference elements, all usable as they are.

**Embodiments**

- `computer`: this machine's microphone, speakers and webcam
- `reachy`: a Reachy Mini, real or simulated
- `naoqi`: a Nao or a Pepper, real or simulated

**Capabilities, in any embodiment that has the device**

- `hearing` (a microphone): live speech recognition, with dictation
- `speech` (a speaker): a voice, hosted or local
- `hand_signs` (a camera): stop, like, ok, counts

**Capabilities of the robots**

- `robot_control`: emotions, postures, dances and motors
- `people`: who is in front of the robot
- `tracking`: whom its head follows
- `touch`: a touch on a Nao's or a Pepper's head
- `speech`: the robot's own voice

**Agents**

- WICA's own, on any model: Anthropic, OpenAI, Gemini, Mistral, the Hugging Face Hub, or a local server
- `realtime`: one session on a speech-to-speech server

**The app**

- A page to watch it work: the conversation with every action live, the camera, what the agent sees and reads, and how long each reaction took and where the time went ([latency](docs/guides/latency.md))
- A robust start: a missing key, extra or robot is one line on the page, and what still works keeps working ([troubleshooting](docs/guides/troubleshooting.md))

## Documentation

| | |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | The first run, step by step: the computer, the simulator, a real robot |
| [docs/architecture.md](docs/architecture.md) | The four elements (agent, embodiment, device, capability), one page each, in diagrams |
| [docs/index.md](docs/index.md) | Every page, by what you want to do |
| [docs/reference/configuration.md](docs/reference/configuration.md) | The config file, section by section |
| [docs/reference/install.md](docs/reference/install.md) | Installing only what you run: every extra, the platforms |
| [docs/guides/library.md](docs/guides/library.md) | Building your own program on the embodiments and the capabilities |
| [docs/guides/extending/](docs/guides/extending/capability.md) | Your own [capability](docs/guides/extending/capability.md), [embodiment](docs/guides/extending/embodiment.md) or [agent](docs/guides/extending/agent.md) |

## Project status

> [!WARNING]
> **Under development: the config and the code change**, without a deprecation period. Run on macOS (Apple silicon): the computer, the Reachy Mini in its simulator and a Reachy Mini Lite over USB, a Nao and a Pepper in their simulator (no physical NAOqi robot yet). Linux runs in CI; Windows is untested ([docs/reference/install.md](docs/reference/install.md#platforms)).

> [!TIP]
> **Feedback is welcome: open an issue.** Bug reports, questions, and reports from a platform, a robot or a model the author does not test on go to [the issue tracker](https://github.com/funwithagents/wica-interaction/issues). The project is developed by one person and is not taking pull requests yet ([CONTRIBUTING.md](CONTRIBUTING.md)).

## How it is developed

The project is spec-driven: each concept has one spec under [specs/](specs/_index.md), written before the code, and tests at two levels pin it. It is built on six first-party packages, each pinned to a commit: [wica](https://github.com/funwithagents/wica-framework) (the agent), [asr-engine](https://github.com/funwithagents/asr-engine) (speech in), [tts-engine](https://github.com/funwithagents/tts-engine) (the voices), [vision-modules](https://github.com/funwithagents/vision-modules) (the hand pipeline), [reachy-mini-bridge](https://github.com/funwithagents/reachy-mini-bridge) and [naoqi-bridge](https://github.com/funwithagents/naoqi-bridge) (the robots). [AGENTS.md](AGENTS.md) is the operating manual for working in the repository, with the project map and the commands of the gate.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Some voice extras pull in differently licensed packages or weights (`tts-piper` is GPL-3.0+); tts-engine's module pages say so.
