# The front door: a capability and an embodiment of your own

Two files, each runnable, with every part a capability and an embodiment can have.

| File | What it shows | Run it |
|---|---|---|
| [capability.py](capability.py) | A capability: a state the agent always knows, an event that wakes it, two Commands, instructions, and a producer that watches the bell | `uv run python examples/front_door/capability.py` |
| [embodiment.py](embodiment.py) | An embodiment: one device of a kind of its own (the bell), and the capability above, which it brings itself, built over that bell | `uv run python examples/front_door/embodiment.py` |

Both read the example's own [config.json](config.json): the agent (it needs `WICA_HF_TOKEN`, as [the templates](../configs/README.md) do), the persona in [persona.md](persona.md), and the computer with its microphone and speakers, which `capability.py` runs on. Pass another config file as the first argument.

## The capability

| Part | In the example | What it does |
|---|---|---|
| a state | `door_state` | open or closed, in every prompt: the agent always knows it |
| an event | `door_event` | the bell: a change wakes the agent |
| Commands | `open_door`, `close_door` | what the agent can do; each updates the state |
| instructions | "The front door" | the section of the prompt that ties them |
| a producer | `start`, `watch_bell`, `stop` | the capability's own perception, running while the agent runs |

`capability.py` adds it to the computer: its microphone, its speakers, and whatever else the config activates. Press Enter to ring. The agent speaks first: someone is at the door, should it open? Answer aloud. It opens only on a yes, and knows the door is open when you later ask it to close it. Ctrl-C quits.

The keyboard stands in for the bell's driver: `FrontDoorCapability(wait_for_ring=…)` takes any function that blocks until the bell rings.

## The embodiment

`embodiment.py` runs in the terminal alone, with no microphone and no speaker: Enter rings the bell, a typed line is what you say to the agent, and its replies are printed.

The capability is the same class. The door brings it itself, built over its own bell device instead of the keyboard: whoever runs this embodiment gets the door with it.

## Read more

- [docs/guides/extending/capability.md](../../docs/guides/extending/capability.md) walks through the capability.
- [docs/guides/extending/embodiment.md](../../docs/guides/extending/embodiment.md) walks through the embodiment and its devices.
- `tests/examples/` runs both on a scripted agent, and `tests-e2e/test_front_door.py` runs the embodiment with a real model.
