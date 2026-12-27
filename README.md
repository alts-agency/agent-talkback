# Agent Talkback

**Hear your AI agents.** Talkback reads each reply out loud when an agent finishes, in a different voice for each project.

Free and open source, for Windows 10 and 11. Works with Claude Code, Codex, Cursor, Grok Build, Hermes Agent or your own script.

![The Agent Talkback mark, then three animated agents speaking in turn, with their words on screen: "Human, can you hear me?", "I said I'm done.", "Hey! It's Claude.", "Anyone else out there?", "Oh, hi Claude! It's Gemini.", "You too?", "Cursor in the house!", "Now they hear us the second we're done." It ends back on the mark.](docs/images/demo.gif)

## Install

Paste this line into PowerShell. Run it again to update.

```powershell
irm https://raw.githubusercontent.com/alts-agency/agent-talkback/main/install.ps1 | iex
```

Then tell your agent:

> Set up Talkback for me: https://github.com/alts-agency/agent-talkback

If you are that agent, follow [the steps for agents](docs/agents.md#for-an-agent-setting-this-up).

[The script](install.ps1) downloads about 100 MB. If you have no Python 3.11 or newer, it installs Python 3.12 with `winget`
and accepts winget's agreements for you. [Install by hand or uninstall](docs/settings.md#install-by-hand).

## What you get

- **A voice on your PC.** It needs no key, has no daily limit, and your replies stay on your computer.
- **A voice for each project.** You know who is speaking without looking.
- **The part worth hearing.** You hear the summary and what the agent needs from you, without the code and tables.
- **What needs you first.** An agent that waits for you is heard before the others.
- **Hold replies.** Click the tray icon while you are busy, and click again to hear what waited.
- **Your other computers.** Their agents can speak on this PC, through [Tailscale](docs/agents.md#an-agent-on-another-computer).
- **Skip.** F9 goes on to the next reply.

![The setup window on its first tab, Voices. The other tabs are Playback, Agents and General. The voice order lists four providers: Phonon (on your PC), OpenRouter, Gemini and Groq, each with its model, key and voice](docs/images/setup-window.png)

## Use other voices

Add a key for OpenRouter, Groq, Gemini, Cartesia or any OpenAI-compatible speech service, and Talkback speaks with its voices.
Your reply text then goes to that service, sometimes for a reply that you never hear. On Gemini's free tier,
[Google may use that text to improve its products](https://ai.google.dev/gemini-api/docs/pricing).

## Guides

[Connect your agents](docs/agents.md) · [Settings](docs/settings.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Credits

Made by [Max Tiong](https://github.com/mkraeborn) and [Alts Agency](https://alts.agency). The voice is
[Phonon](https://huggingface.co/gradium/phonon-31m-en) by Gradium (Apache 2.0). The room tone in the clip is
["Room Tone abandoned studio.wav" by speedygonzo](https://freesound.org/people/speedygonzo/sounds/257662),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), looped and raised by 10 dB.

[MIT licence](LICENSE).
