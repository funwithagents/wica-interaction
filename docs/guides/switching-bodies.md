# Switching the agent's body

The agent can change body while you talk to it: start in the computer, switch to a Reachy Mini when you ask, and come back. It is the same conversation: what was said before the switch is still in its history. The design is [specs/embodiment-switch.md](../../specs/embodiment-switch.md).

## Several bodies in one file

A config file may define several bodies under `embodiments`, each with its own `config` and its own part of the persona. One of them is the agent's body at start; the others wait until you switch to them.

```
uv run wica-interaction --config examples/configs/computer-and-reachy.local.json
```

[examples/configs/computer-and-reachy.json](../../examples/configs/computer-and-reachy.json) is the template: the computer and a Reachy Mini in its simulator, the agent starting in the computer, `self_setup` on so that it switches when asked. It needs the Reachy Mini's extra as well as the computer's ([../reference/install.md](../reference/install.md#extras)). The `activated` block names the starting body and lists, for each body, its devices and its own capabilities ([../reference/configuration.md](../reference/configuration.md#several-bodies-switching-the-agents-body)).

`uv run wica-interaction check --config <file>` prints a block per body, with what each capability does with that body.

## What a switch does

| Body | State |
|---|---|
| **in use** | the agent's body: what it hears through, speaks through and acts with |
| **ready** | connected (a robot reached, its devices open) and doing nothing: not moving, not listening, not the agent's body. A switch to it is quick |
| **not ready** | defined in the file; made ready when you switch to it, or when you get it ready |
| **could not start** | it was tried and failed, with why (a robot that does not answer). Choose it again once that is fixed |
| **not available** | it cannot be started in this run: its extra is not installed, or its config is wrong. Fix what the row says, then restart |

When you switch, the new body is connected first, while the agent still has the old one, with its voice. A robot that cannot be reached costs nothing: the agent says why and keeps its body. Then the new body is started: a robot's microphone and camera stream, its behaviours begin, and its bridge sets its state (a Nao or a Pepper woken and standing, when its config says so). A body that fails to start refuses the switch. If the switch is refused (something the old body does cannot be interrupted, or is still running after ten seconds), the body it connected is stopped and let go again, unless it is kept ready: a robot is not left running for nothing. Once the new body runs, the switch waits for what the old body is doing to end (a sentence being said, an emotion playing), up to ten seconds, then happens at once: the old body's own abilities go, the new body's come, and the agent's next step sees the new body whole. The old body is stopped and let go afterwards, unless it is kept ready: it then stays connected, and a switch back to it is quick.

What each capability does:

- **A body's own** (the robot's voice, its emotions, the people it sees) comes and goes with its body. If you turned one off, it is still off when you come back to that body.
- **One that reads a device** (hearing, the hand signs, a voice of your own) follows the agent: it reads the new body's microphone, camera or speaker. The recognizer is kept; the hand models are loaded again, from the disk.
- **One that cannot run with the new body is suspended**, and comes back by itself with a body where it can: the hand signs on a body with no camera, the computer's voice on a robot whose own voice is on, a definition whose `embodiments` names other bodies. The page shows it as *paused*, with why.
- **One for some bodies only** (`embodiments` in its definition) is on with those bodies and paused with the others. That is how each body gets its own recognizer or voice ([the config](../reference/configuration.md#several-bodies-switching-the-agents-body)).

The persona's body part is replaced: the agent knows which body it has.

## From the page

With several bodies, or one that did not start, the Interaction tab shows **The agent's body** above "What the agent can do": each body with what it is and its state ("in use", "ready", "not ready", "getting ready…", "could not start: …"). Choose a body and press **Use this body**; the page stays usable while the body gets ready. A refusal shows under it. A body that did not start with the app is tried again the same way, and everything the file turns on comes on with it. The heading and the camera view follow the body in use.

**Get ready** connects the chosen body ahead, without switching to it (a simulator started, a robot reached), so the switch to it later is quick. **Release** lets a ready body go again: disconnected, a simulator stopped. Neither is possible during a switch, and a body getting ready cannot be released until it is ready. A body marked `keep_ready` in the file is connected as soon as the app runs and stays connected when you switch away from it; its row reads "ready, kept ready" ([the config](../reference/configuration.md#several-bodies-switching-the-agents-body)).

## By asking the agent

With `self_setup` on and several bodies, the agent has one more Command, `switch_embodiment`, and its prompt lists its body and the ones it can switch to ([../reference/agent.md](../reference/agent.md#the-commands)). Ask it: "switch to the robot", "come back to the computer". It says it is switching, calls the Command, and speaks with its new body once it is done. A body named in `self_setup`'s `locked` cannot be switched to or from by the agent; the page can still do it. When you switch its body from the page, the agent is told (`embodiment_change`).

## What each body does when it becomes the agent's

- **The computer**: nothing.
- **A Reachy Mini** plays a short welcoming emotion, when its library has one. It goes to sleep when the app lets go of it, not while it is kept ready.
- **A Nao or a Pepper**: nothing of the app's own. Its state is its bridge's config, the `state` block: what it sets when the robot becomes the agent's body (woken, standing, breathing, how the head follows) and, by default, the state found then put back when it stops being it ([../reference/configuration.md](../reference/configuration.md#naoqi-the-nao-and-the-pepper)). Left out, the robot is left as found, and the agent wakes it when it needs to move.

## Things to know

- **The simulated Reachy Mini uses this computer's microphone and webcam.** The template leaves the computer's camera off, so the hand signs run with the robot's camera; with the cable of the end-to-end tests, both bodies' microphones were open together without trouble.
- **A history that mixes bodies**: the agent reads calls to Commands it no longer has; models take it, but watch how yours behaves.
- **With the realtime agent**, the server's session stays open across a switch: in `"auto"` its replies are the server's audio on a body with a speaker and no voice, and text said by the body's voice elsewhere ([realtime-agent.md](realtime-agent.md)).
