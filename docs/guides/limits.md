# What v1 does not do

The boundaries of the app as it stands, so a behaviour you meet is read as a known limit rather than a bug. They are written for WICA's own agent, the default; where the realtime agent differs, the section says so, and its own limits are on its page ([realtime-agent.md](realtime-agent.md#what-it-does-not-do-yet)). Most follow from WICA's own v1 model, which has its own page: [what WICA v1 does not do yet](https://github.com/funwithagents/wica-framework/blob/main/docs/guides/limits.md). The design records each as a deferral in the spec it belongs to.

## One reasoning step at a time

The agent handles one model call at a time. A trigger that arrives while a call is in flight **waits for it**: an utterance that closes, or a sign that is shown, while the model is still thinking is answered once it is free, together with anything else that arrived meanwhile. It waits only as long as the input lasts in the World (5 s for speech and typed text, 3 s for a sign): past that it lapses, and the person says it again or shows the sign again.

A running `say` is a tracked execution, like a **Command**, not a step: once the model has answered and the voice is playing, the agent is free again, so speech or a sign during playback does wake it. The transcript makes the difference visible: a reaction still spinning is the window in which input waits; a 🗣️ say item still spinning is not ([../reference/agent.md](../reference/agent.md#what-the-transcript-shows)).

Because inputs are transient ([../reference/agent.md](../reference/agent.md#inputs-are-transient)), an utterance that arrives while the agent is thinking is answered once it is free if that comes within 5 s, and gone otherwise, rather than answered late by the next unrelated step.

## No barge-in

Two things are often meant by barge-in. **Echo** is handled, per body: the Reachy Mini's XVF3800 cancels the robot's own voice in firmware, the computer's echo canceller subtracts the voice's playback from the mic ([embodiments/computer.md](embodiments/computer.md#echo-cancellation)), and a Nao or a Pepper, where nothing cancels it, feeds its recognizer silence while the robot speaks, so it hears nothing you say over its voice ([embodiments/naoqi-robot.md](embodiments/naoqi-robot.md#the-voice-and-why-the-robot-does-not-hear-you-while-it-speaks)). So the agent does not answer itself, short of the bursts the computer's canceller can still let through ([troubleshooting.md](troubleshooting.md#the-agent-hears-itself)).

**Talking over the agent** is handled only as a reaction. Speech that closes while `say` is playing starts a new step with the running `say` visible in the World. If the model answers out loud, its new `<say>` cuts off the one still playing: one voice at a time, enforced by WICA. If it does not answer (`<noop/>`), or only acts, the first keeps playing. An explicit stop works too: the `stop` hand sign, or a spoken "stop", wakes the agent, which cancels the running Command with `cancel_command` and confirms in the next turn, as the persona and the hand-sign section instruct ([hand-signs.md](hand-signs.md)). Either way the cut comes after a reaction's latency, not the moment the person starts talking.

The realtime agent is the exception: with `barge_in` on, your voice cuts its reply as you start talking, and an interrupt judge can decide whether what you said was meant to stop it ([realtime-agent.md](realtime-agent.md#the-settings)).

## Speech streams, the page does not

`say` speaks a `<say>` tag from its first words, while the model is still writing the rest, on every body, and stays `running` until playback ends. WICA holds back the first 80 characters (or a shorter tag whole) to check them for garbled text, a model degenerating into dots or repetition, so that is the earliest speech can start. A reply that turns garbled mid-speech is cut off and retried. What is short of garbled is cleaned before the voice says it: runs of ellipses become one, tag fragments, Markdown, emoji and blank lines are dropped, and a tag with nothing sayable left is not spoken at all. Symbols are not turned into words (`3:20`, `%`, `&`); the persona asks the model to spell them out. The transcript shows what the model wrote, not the cleaned text. The page does not follow along: the transcript shows the 🗣️ say item with its whole text once the tag is complete. After a cut (a new reply, a stop), the model remembers the whole text it wrote, not only the part that was heard.

## No persistence

The World starts empty each run, and so does the history: the agent remembers nothing from a previous session. Within a session the history is WICA's only memory, unbounded by default and bounded by `history_reactions` or `history_budget` when the config sets them ([../reference/configuration.md](../reference/configuration.md#wica-the-agent)); anything older than the bound is gone for the model. State that must outlive it has no home in v1.

## Hand slots, not identities

`hand_gesture_1` and `hand_gesture_2` are **slots**, numbered in the order the hands appeared in view, not left and right. When hand 1 leaves while hand 2 stays, the remaining hand becomes hand 1: on the page and in the prompt, hand 1 takes hand 2's sign and hand 2 reads no sign. The agent is told the numbers are not left and right and nothing more. Two hands are two entries: `three` and `two` are not a `five`, unless the model decides so.

A sign the person keeps holding is delivered once, when it is first held long enough, and reads as no sign after a second until the hand changes ([hand-signs.md](hand-signs.md#tuning)).

## No manual movement

The agent has no gaze pose, head or body command. On the Reachy Mini it can play a recorded emotion, set its motors' state and, when the robot sees people, choose whom its head follows; on a Nao or a Pepper it can wake up and rest, stand and sit, set the eyes' colour, play what the robot has installed and choose whom its head follows. Nothing else, and it does not walk ([../reference/agent.md](../reference/agent.md#the-commands)). On the Reachy Mini, where the head aims while it follows someone, breathing between actions and swaying with the voice are the bridge's motion loop, configured in the `motion` block ([../reference/configuration.md](../reference/configuration.md#reachy-the-robot)) and invisible to the model. Following is framed as whom the robot pays attention to, deliberately: when tracking was an on/off switch for the agent, the model treated idle aliveness as its own job.

## A person is a number, not a name

The robot tells the agent about *a person* in view under a number, and nothing more: it does not recognise anyone. The same person coming back after a break, or hidden for more than two seconds in view, gets a new number, and the agent is told a person left and another came into view. The agent is woken only by whom it attends to: a person arriving while its head follows nobody, and the person it follows leaving; every other arrival and departure only changes who is in view ([agent.md](../reference/agent.md#the-world)).

## What the page shows of a body

The page has the same layout for every body. What a body adds is its camera picture and a few lines in the Vision section: the faces a robot detects, whom its head follows and who is present, a Nao or a Pepper's posture. It does not show the robot's connection, its motor state, or whether the computer's echo cancellation is on or degraded. What there is for those: the **banner** at the top for anything that could not start, and the `⚠️` tails of the ASR and Vision lines for a mic or a camera that died ([troubleshooting.md](troubleshooting.md)). A capability bringing a panel of its own is an open question of the design, not a plan.

## Fixed for a run

The agent, and what the config file defines: another body, capability or model needs an edit of the file and a restart. Among what the file defines, capabilities are turned on and off ([turning-capabilities-on-and-off.md](turning-capabilities-on-and-off.md)) and the agent changes body ([switching-bodies.md](switching-bodies.md)) while it runs. A body's devices do not change while it is in use ([../architecture.md](../architecture.md#what-is-fixed-for-a-run)).
