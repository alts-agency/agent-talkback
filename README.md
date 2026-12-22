# Agent Talkback

**Hear your AI agents.** Talkback reads each reply out loud when an agent finishes, in a different voice for each project.
You can run several agents and know which one is done without looking.

Free, open source, for Windows 10 and 11. Works with Claude Code, Codex, Cursor, Grok Build, Hermes Agent or your own script.

![The Agent Talkback mark, then three animated agents speaking in turn, with their words on screen: "Human, can you hear me?", "I said I'm done.", "Hey! It's Claude.", "Anyone else out there?", "Oh, hi Claude! It's Gemini.", "You too?", "Cursor in the house!", "Now they hear us the second we're done." It ends back on the mark.](docs/images/demo.gif)

## Install

Paste this line into PowerShell:

```powershell
irm https://raw.githubusercontent.com/alts-agency/agent-talkback/main/install.ps1 | iex
```

Then tell your agent:

> Set up Talkback for me: https://github.com/alts-agency/agent-talkback

It asks which of your agents should speak, connects them and plays a test. **If you are that agent,** follow
[the steps for agents](docs/agents.md#for-an-agent-setting-this-up).

[The script](install.ps1) downloads about 100 MB, most of it the voice, and installs into
`%LOCALAPPDATA%\Programs\AgentTalkback`. If you have no Python 3.11 or newer, it first installs Python 3.12 for your
account with `winget` and accepts winget's agreements for you. You need no account, key or administrator rights. Run
the same line again to update; your settings stay. [Install by hand or uninstall](docs/settings.md#install-by-hand).

## What you get

- **A voice on your PC.** It starts speaking almost at once, has no daily limit, and your replies stay on your computer.
- **A voice for each project.** Talkback says the agent's name, then the reply. There are 30 English voices. A small
  `.talkback.json` in each project folder keeps its voice.
- **The part worth hearing.** Talkback speaks the summary and what the agent needs from you. It leaves out code and tables.
- **A chime when an agent waits for you:** Claude Code, Codex, Grok Build and Hermes Agent can report it.
- **Skip and mute.** F9 skips a reply. One click on the tray icon turns speaking off. Music and other apps go quieter while
  Talkback speaks.

![The setup window: the voice providers and the switches](docs/images/setup-window.png)

![Voices by Agent: four folders, each with its voice, a Custom switch and an Active switch](docs/images/voices-by-agent.png)

## Use other voices

Talkback also speaks with voices from OpenRouter, Groq, Gemini, Cartesia or any OpenAI-compatible speech service. Open the setup
window from the tray icon and click **Add key**. Some of these services have free models with daily limits. When one refuses,
Talkback tries the next voice in your list.

Your reply text goes to a service only when you add its key and it speaks the reply. On Gemini's free tier,
[Google may use that text to improve its products](https://ai.google.dev/gemini-api/docs/pricing).

## Guides

| To do this | Read |
|---|---|
| Connect an agent, choose which ones speak, hear when one waits | [Connect your agents](docs/agents.md) |
| Change voices, keys and settings, or use the HTTP interface | [Settings](docs/settings.md) |
| See what Talkback sends and stores, or report a security problem | [Security](SECURITY.md) |
| Report a bug or send a change | [Contributing](CONTRIBUTING.md) |

## Credits

Made by [Max Tiong](https://github.com/mkraeborn) and [Alts Agency](https://alts.agency). The voice is
[Phonon](https://huggingface.co/gradium/phonon-31m-en) by Gradium (Apache 2.0). The room tone in the clip is
["Room Tone abandoned studio.wav" by speedygonzo](https://freesound.org/people/speedygonzo/sounds/257662),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), looped and raised by 10 dB.

[MIT licence](LICENSE).
