# Config templates

One file stands up the app: `uv run wica-interaction --config <file>`. These are templates: copy the one for what you have **next to it**, as `<name>.local.json` (git ignores `*.local.json`), and point the command at your copy. Kept in this folder, a copy keeps the `persona_file` path working, since a file's relative paths resolve against its own folder (`../../prompts/…`). Every field is in [docs/reference/configuration.md](../../docs/reference/configuration.md).

Each body's block starts from a preset its type ships (`"extends": "computer:laptop"`, `"naoqi:robot"`, `"reachy:sim-desktop"`) and says only what differs from it. A preset is a file you can read, every field written out, in `src/wica_interaction/embodiments/<body>/presets/`; `uv run wica-interaction check --resolved --config <file>` prints your file with every preset merged in. A machine's own setup (a webcam index, a robot's address) can be a file of yours that each config extends ([presets](../../docs/reference/configuration.md#extends-presets-and-shared-files)).

| Template | Body | Agent | Keys |
|---|---|---|---|
| [computer.json](computer.json) | this computer: its microphone, speaker and webcam | WICA's, on the Hugging Face Hub; speech in and the voice on this machine | `WICA_HF_TOKEN` |
| [computer-self-setup.json](computer-self-setup.json) | this computer | as above; it starts hearing only, and turns its voice and the hand signs on and off when asked | `WICA_HF_TOKEN` |
| [computer-and-reachy.json](computer-and-reachy.json) | this computer, and a Reachy Mini in its simulator: the agent starts in the computer and switches body when asked | as above; the computer's voice, the robot's own; the hand signs with the robot's camera | `WICA_HF_TOKEN` |
| [reachy.json](reachy.json) | a Reachy Mini, in its simulator | as above | `WICA_HF_TOKEN` |
| [naoqi.json](naoqi.json) | a Nao or a Pepper, at the address you set | as above, the robot's own voice | `WICA_HF_TOKEN` |
| [computer-realtime.json](computer-realtime.json) | this computer | the realtime agent, on a speech-to-speech server on this machine | none |
| [computer-realtime-openai.json](computer-realtime-openai.json) | this computer | the realtime agent, on OpenAI's Realtime API, with an interrupt judge | `WICA_OPENAI_API_KEY` |
| [reachy-realtime.json](reachy-realtime.json) | a Reachy Mini, in its simulator | the realtime agent, on a speech-to-speech server on this machine | none |
| [reachy-realtime-hosted.json](reachy-realtime-hosted.json) | a Reachy Mini, in its simulator | the realtime agent, on Hugging Face's hosted speech-to-speech server | `HF_TOKEN` |
| [naoqi-realtime.json](naoqi-realtime.json) | a Nao or a Pepper | the realtime agent, on a speech-to-speech server on this machine; the robot's own voice | none |

How to run each body is in [docs/guides/embodiments/](../../docs/guides/embodiments/), the realtime agent in [docs/guides/realtime-agent.md](../../docs/guides/realtime-agent.md).
