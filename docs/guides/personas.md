# Personas: the prompt files

The persona is what makes the agent a voice assistant or a small robot: a Markdown file the model reads as its system prompt, with the rules the body needs. This page is about editing those files. What the model then sees and can do is [../reference/agent.md](../reference/agent.md).

## A character and a part per body

| File | What it holds | Selected by |
|---|---|---|
| [prompts/character.md](../../prompts/character.md) | who the agent is, whatever its body | the top-level `persona_file` |
| [prompts/computer.md](../../prompts/computer.md) | the computer's part | `persona_file` in the computer's definition |
| [prompts/reachy.md](../../prompts/reachy.md) | the Reachy Mini's part | `persona_file` in the reachy definition |
| [prompts/naoqi.md](../../prompts/naoqi.md) | a Nao's or a Pepper's part | `persona_file` in the naoqi definition |

The agent's persona is the character, then the part of the body it has; when its body is switched, the part is replaced ([switching-bodies.md](switching-bodies.md)). Either may be left out: a file with only the top-level `persona_file` gives the agent that file whole, whatever its body. The same files serve WICA's own agent and the realtime agent ([realtime-agent.md](realtime-agent.md)). The paths resolve relative to the config file ([../reference/configuration.md](../reference/configuration.md#persona_file-who-the-agent-is)). **A config written before the split** names one of the body files, such as `prompts/computer.md`, as its top-level `persona_file`. That file is now only the body's part: such a config gives the agent no character. Point the top-level `persona_file` at `prompts/character.md` and the body's own at its file, as the templates in `examples/configs/` do.

A character that cannot be read is an `Agent:` banner line: the page opens, the agent does not; a body's part that cannot be read is a line of its own, and the body has no part.

## What the files say

A persona file holds who the agent is and the rules that hold whatever is activated. What states an ability (how it speaks, how it moves, the people it sees) is not in the file: it is the section of the capability that gives the ability, appended only when that capability is activated ("What is appended at startup", below). So an agent with no voice is never told how it speaks, and a robot with `robot_control` off is never told it can move.

The character holds what is true of every body, under two sections:

- **What you can do, and what you know.** The agent can act only through its commands: a request none of them does (look left, open an app) is declined out loud and offered an alternative, never pretended. It knows what it is doing only from the commands it called, their results and the World: it does not claim to follow someone, play an emotion or take dictation unless one of those says so, and a command has not happened until its result says it did.
- **Turns.** One turn at a time: each thing the person says arrives as one complete utterance; reply, then wait. No greeting or sign-off every turn.

Each body's part opens with "What you are": the computer's as *a voice assistant on the computer you run on*, with no hands on it; the Reachy Mini's as *the voice and mind of a Reachy Mini*, in a spoken, physical interaction; the Nao and Pepper's as *the voice and mind of a humanoid robot*, which one being said by its `robot_control` section. Each robot's part adds two sections of its own, rules of behaviour that need no capability to be true:

- **One body: never collide, act in order.** The action rules below.
- **Always answer out loud.** Acting is not answering: do what was asked, then say what was done.

## What is appended at startup

The file is not the whole prompt. Each activated capability's section and WICA's runtime primer are appended when the agent is built, the body's capabilities first, in the order the config activates them: [../reference/agent.md](../reference/agent.md#the-persona-what-is-appended-at-startup). The sections that teach an ability:

- **How you speak** (`speech`). What the agent says is heard, not read, and where it plays (the computer's speakers, the robot's speaker). Replies are short and natural to hear aloud: a sentence or two, no bullet points, headings, code blocks or emoji, numbers spelled out the way one says them. How the agent addresses the person (the `<say>` tag, text outside it private, choosing not to react) is not in this section: WICA's runtime primer teaches it, appended after every section.
- **How you move** (the robot's `robot_control`). `play_emotion` plays a short recorded motion, kept for a real moment, a few times in a conversation at most — most replies have none; the names follow, under "Your emotions". The motors are on: just move, never check first; only if a move reports them off, enable them and play again; rest in `gravity_compensation` or `disabled`. Don't narrate movements. Idle sway happens on its own, with no command for it.
- **Following a person** (the robot's `tracking`): when to start following someone with `start_tracking`, and when to stop.

A Nao or a Pepper has its own text under the same headings, plus "Your body", "What you can play" and "Touch" ([../reference/agent.md](../reference/agent.md#the-persona-what-is-appended-at-startup)).

## The action rules

WICA's primer tells the model that every Command it issues in one response starts at once and runs concurrently, and its speech starts with them. The robot has one body and one speaker, so each robot persona adds three rules the framework cannot know ([../../specs/reachy-embodiment.md](../../specs/reachy-embodiment.md), "Persona"):

1. **No colliding actions in one turn.** Speaking with `play_emotion` (the emotion plays its own sound over the voice and moves the head while it talks), two emotions, a move with a change of the motors' state, a `cancel_command` with the action that replaces what it cancels. When both are wanted: issue the first, then the next in a later turn, once the first is seen complete. Commands that touch different things may go together.
2. **Order matters.** Dependent actions go in order across turns: re-enable the motors before retrying the move that reported them off, stop one thing before starting the next. The end of speech does not wake the agent by itself, so to say something and then act (stop following, an emotion already decided on), the model writes the `<say>` tag and a `<next>` note naming what remains in the same response, and gets its turn once the words have been heard. Most replies carry no `<next>` note.
3. **Spoken feedback for every request.** When the person asks to start, stop, change or cancel something, do it, then say what was done once it is seen done. A request never ends in a silent action. This rides on WICA waking the agent when a Command completes, `cancel_command` included.

They are **prompt rules, not guards**: nothing in the code serializes speech and `play_emotion`, and the tests drive a scripted model that never exercises the model's compliance. A model that keeps colliding is a benchmark finding ([benchmarking.md](benchmarking.md)), and a shared lock is the deferred fix. The hand-sign section's `stop` rule follows the same shape: cancel in one turn, confirm in the next.

## What not to write

Some facts are seeded into the prompt from the config or the code, so the file must not hard-code them, or the two drift:

- **How a dictated passage ends.** It depends on the config's `dictation_default_segmentation_mode` ([dictation.md](dictation.md)), and the engine's `trigger_word` mode runs no timer at all, so a sentence like "delivered when they pause" is wrong against a trigger-word config. `start_dictation`'s reply tells the model the mode in force.
- **How it speaks, how it moves, whom it follows.** Those are the `speech`, `robot_control` and `tracking` sections: a file that said them would say them to an agent without the capability.
- **The emotion names.** They come from the robot's library at session start and are appended as "Your emotions", under "How you move".
- **The hand vocabulary.** The "Hand signs" section is appended only when `hand_signs` is activated, from the same table the classifier's labels map through. A file that described hands would describe them to an agent with no camera.
- **Narrating movements**, or anything about presence, breathing or wobbling: the bridge does those on its own, and a persona that mentions them had the model treating idle aliveness as its job.
- **Dictation.** The "Dictation" section is `hearing`'s, appended only when it is activated: a file that offered dictation would offer it to an agent that hears nothing.
- **The people.** The "The people around you" section is appended when the robot's `people` is activated: what the four people entries say, and that a person's number is not a name; following them is `tracking`'s section. A file that described people would describe them to a robot that sees none.
- **A chatty style.** The replies are heard, not read: markdown, lists and emoji come out of a speaker as noise.

## Editing and language

Edit the file and restart the app; the prompt is composed once, before the agent starts, and lands in the model's cached prefix. For a different persona, copy the file, edit it, and point `persona_file` in your config copy at it.

The committed files are in English. They do not fix the language of the conversation: the model answers in the language the person speaks on its own. What decides which languages are *transcribed* is the speech recognizer's module and model ([../reference/configuration.md](../reference/configuration.md#hearing-speech-in)): the templates' `flux-general-en` is an English model, so a conversation in another language starts with a multilingual recognizer model, such as Deepgram's `nova-3` through the `deepgram-v1` module, and a voice that speaks that language. A persona written in another language works the same way.
