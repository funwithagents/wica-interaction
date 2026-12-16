# The front door: a capability and an embodiment of your own

Two files, each runnable, with every part a capability and an embodiment can have.

| File | What it shows | Run it |
|---|---|---|
| [front_door.py](front_door.py) | A capability: a state the agent always knows, an event that wakes it, two Commands, instructions, and a producer that watches the bell | `uv run python examples/front_door/front_door.py` |
| [embodiment.py](embodiment.py) | An embodiment: two devices of kinds of its own (a bell, a screen), a capability only it provides (the screen as the agent's voice), and the capability above built over its bell | `uv run python examples/front_door/embodiment.py` |

Both use the agent of [../configs/computer.json](../configs/computer.json), with the key that file needs ([../configs/README.md](../configs/README.md)). Pass another config file as the first argument.

## The capability

| Part | In the example | What it does |
|---|---|---|
| a state | `door_state` | open or closed, in every prompt: the agent always knows it |
| an event | `door_event` | the bell: a change wakes the agent |
| Commands | `open_door`, `close_door` | what the agent can do; each updates the state |
| instructions | "The front door" | the section of the prompt that ties them |
| a producer | `start`, `watch_bell`, `stop` | the capability's own perception, running while the agent runs |

`front_door.py` adds it to the computer: its microphone, its speakers, and whatever else the config activates. Press Enter to ring. The agent speaks first: someone is at the door, should it open? Answer aloud. It opens only on a yes, and knows the door is open when you later ask it to close it. Ctrl-C quits.

The keyboard stands in for the bell's driver: `FrontDoorCapability(wait_for_ring=…)` takes any function that blocks until the bell rings.

## The embodiment

`embodiment.py` runs in the terminal alone, with no microphone and no speaker: Enter rings the bell, a typed line is what you say to the agent, and its replies are printed as the door's screen shows them.

The capability is the same class. It is given the door's bell device instead of the keyboard, which is the point of devices: a capability runs in any embodiment that has the device it asks for.

## Read more

- [docs/guides/extending/capability.md](../../docs/guides/extending/capability.md) walks through the capability.
- [docs/guides/extending/embodiment.md](../../docs/guides/extending/embodiment.md) walks through the embodiment and its devices.
- `tests/examples/` runs both on a scripted agent, and `tests-e2e/test_front_door.py` runs the embodiment with a real model.
