# Turning capabilities on and off

What the agent can perceive and do is not fixed when the app starts: its voice, its hearing, the hand signs, a robot's emotions or the people it sees can each be turned on and off while you talk, by you on the page or by the agent when you ask it. The design is [specs/activation.md](../../specs/activation.md).

## On, ready, not available

Every capability your config file lists is in one of three states while the app runs:

| State | What it means |
|---|---|
| **on** | the agent has it: its Commands, what it perceives, the part of its prompt that teaches it |
| **off**, ready | built when the app started, but the agent does not have it. Turning it on takes a moment, and builds or downloads nothing |
| **not available** | it could not be built, or cannot run with this body, and the page says why: a key unset, a device off, a robot whose config runs no face detection. It stays so until you fix it and restart |

What is on when the app starts is the file's `activated` block ([configuration.md](../reference/configuration.md#activated-what-runs)); everything else the file lists is ready. A robot's own capabilities count too: a Reachy Mini whose file activates only its voice still has its emotions ready.

Two capabilities are always on and have no box: the page's own typed text, and `self_setup` (below).

## From the page

The Interaction tab has a section **What the agent can do**: one row per capability with what it gives and its state, and a box for each one you can turn on or off. Tick a box and the agent has it from its next step; untick it and it is gone. When a change is refused, the reason shows under the boxes and the box goes back to how it was:

- `tracking needs people; turn people on first`: following a person needs the people the robot sees;
- `hearing_cloud is on and is a hearing too; turn it off first`: one capability of a kind at a time, so swapping recognizers is unticking one, then ticking the other;
- `a dictation is in progress; stop it first`: hearing is not turned off in the middle of a passage.

Turning the voice off leaves the agent's replies as text on the page; turning it back on, they are spoken again. A capability turned off stops what it runs: the recognizer stops listening, the hand models stop, and a Command of it still running (an emotion playing) is cancelled.

## By asking the agent

Add `self_setup` to your file and activate it ([configuration.md](../reference/configuration.md#self_setup-the-agent-turns-its-abilities-on-and-off)): the agent then knows what is on and what is ready, and turns one on or off when you ask ("can you speak out loud?", "stop watching my hands"). Its prompt tells it to turn one on when you ask for what it gives, and not to turn one off unless you ask. When you change something from the page, it is told, and it says something only if there is something to say.

[computer-self-setup.json](../../examples/configs/computer-self-setup.json) starts the computer with hearing only: the voice and the hand signs are ready. Ask it to talk to you out loud.

To keep a capability out of the agent's hands, name it in `self_setup`'s `locked` list: the agent cannot change it, and you still can from the page. The robot's voice on a stand, or the recognizer on a body with no keyboard, are good candidates.

## Keeping two of a kind at hand

Two definitions of one type can wait in the same file, a local and a hosted recognizer for instance. Activate one; the other is ready. To swap, turn the first off and the second on, from the page or by asking. The agent keeps its history: it is the same conversation.

## Checking a file before running it

`uv run wica-interaction check --config my.local.json` prints what the file describes, each capability with the state it will start in, and every problem at once, without starting anything ([configuration.md](../reference/configuration.md#checking-a-file)). An activation file, `--activated on.local.json`, replaces the file's `activated` block, for the app and for the check alike.

## What is not there yet

- A capability that could not be built (a key you have since set) is not rebuilt while the app runs: restart it.
- A device of the body cannot be turned on or off while the app runs.
- A change is not written back to the file: the next start is the file's `activated` again.

Switching the agent to another body while it runs is its own page: [switching-bodies.md](switching-bodies.md).
