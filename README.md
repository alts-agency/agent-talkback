# Agent Talkback

![Agent Talkback: speaks your agents' replies on Windows](assets/social-preview.png)

Agent Talkback reads your AI agents' replies out loud on Windows 10 and 11. Your agent sends the reply text when it
finishes a turn. Talkback picks the part worth hearing, picks the voice, and speaks it. You switch it off from the tray
when you are in a meeting. If you run several agents, each folder an agent works in can have its own voice.

It works with any AI agent that can run a command or send an HTTP request when it finishes a turn: Claude Code, Codex,
Cursor, Grok Build, Hermes Agent, your own scripts. An agent that reads this README can set it up for you
([Set up your agents](#set-up-your-agents)). Your reply text goes only to your text-to-speech
providers: the one you choose, and the ones it falls back to if that fails.

The three providers it ships with that take a key have free voice models: HeyGen Voice on OpenRouter, Orpheus on Groq,
and Gemini's two TTS models (Flash and Flash-Lite) on Google AI Studio's free tier. **On the free tier, Google may use the text to improve
its products** (Google's [pricing page](https://ai.google.dev/gemini-api/docs/pricing), row "Used to improve our
products": Yes). OpenRouter caps its free models at 50 requests a day, or 1,000 once your account has bought at least
$10 of credits ([OpenRouter pricing](https://openrouter.ai/pricing)). Making more API keys does not raise
[its limits](https://openrouter.ai/docs/api-reference/limits). Google sets the free tier's requests per minute and per
day for each project; yours are on [AI Studio's rate-limit page](https://aistudio.google.com/rate-limit). When a
provider answers "too many requests", the next voice speaks.

One key from any of the three is enough. With no key at all, Microsoft Edge's voice speaks for free.

## What it looks like

Talkback lives in the tray. The setup window holds your voices, your providers and the switches:

![The setup window: a primary voice, a backup voice, the voice providers and the switches](docs/images/setup-window.png)

**Voices by Agent** gives each project folder its own voice, and turns a folder off with **Active**:

![Voices by Agent: four folders, each with its voice, a Custom switch and an Active switch](docs/images/voices-by-agent.png)

## Install

You need Windows 10 or 11, [Git](https://git-scm.com/download/win) and
[Python 3.10 or newer](https://www.python.org/downloads/windows/) from python.org (its `tkinter` draws the setup
window). In PowerShell or Command Prompt:

```bat
git clone https://github.com/alts-agency/agent-talkback.git C:\tools\talkback
cd C:\tools\talkback
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python console.py
```

The examples below use `C:\tools\talkback`. If you clone somewhere else, change the paths to match.

To update an existing install, run `git pull` in the Talkback folder, then quit Talkback from the tray and start it
again. Your settings and keys stay as they are.

The last command opens the setup window:

1. In the provider table, click **Edit** on OpenRouter, Groq or Gemini and paste your key from
   [openrouter.ai](https://openrouter.ai/keys), [console.groq.com](https://console.groq.com/keys) or
   [Google AI Studio](https://aistudio.google.com/apikey). The key is saved in `secrets\`, never in `settings.json`.
   For Groq or Gemini, then click **Set as primary** on its row. Skip this step to use only the free Microsoft voice.
2. Under **Primary voice**, click **Change** and press **Test** on a few voices. Click a voice to use it.
3. Turn on **Start with Windows** if you want Talkback running after every login.
4. Close the window. Talkback stays in the tray. Its menu item **Open console** brings the window back.

To start Talkback without the window, run `.venv\Scripts\pythonw talkback.py`.

## Set up your agents

After installing, tell your agent: "Set up Talkback." Give it the Talkback folder, or the link to this README,
which an agent can read. It asks which of your agents should speak, connects those, keeps their helpers quiet and
tests the result. To connect one by hand, see [Use with your agent](#use-with-your-agent).

### For an agent setting this up

If you are an AI agent asked to set up Talkback, install it as in [Install](#install) if `send.py` is not there yet.
Then:

1. Ask the user which agents should speak. List Claude Code, Codex, Cursor, Grok Build, Hermes Agent and any other
   agent you find on the machine, and get a yes or no for each. Connect only the ones they say yes to. If one they say
   no to already runs Talkback, remove Talkback's own hook from it and leave its other hooks.
2. Add a hook for each yes, in that agent's config file, as its section under
   [Use with your agent](#use-with-your-agent) shows. For another agent, find the hook it runs when a turn ends and
   point it at `send.py` with the Python inside `.venv` and `--source <its name>`. If the hook passes JSON, check which
   field holds the final reply; if it is not one of the names listed there, add `--field <path>`. An agent with no such
   hook can run `send.py --text "<its reply>"` itself at the end of each turn.
3. Keep its helpers quiet. Helpers, sub-agents and background sessions should not speak. Set this up as in
   [Helpers](#helpers) and the agent's own section, and tell the user what you did and how to keep a new helper quiet.
4. Add the reply format to its instructions file (`CLAUDE.md`, `AGENTS.md` or the like). Put the line from
   [Choose what is spoken](#choose-what-is-spoken) first, as the way the agent answers.
5. Test it. Tell the user first: they will hear it, and their voice provider counts it. Run
   `send.py --source <name> --text "Talkback is connected."` and read the last line of `talkback.log`. Then let the
   agent finish a real turn and check that a new line appears. Last, have it start one helper and check that the
   helper adds no line. If it does, use the other way in [Helpers](#helpers).

## Choose which agents speak

| To choose by | Do this | What happens to a reply you left out |
|---|---|---|
| Agent family | Add Talkback's hook only to the agents that should speak ([Use with your agent](#use-with-your-agent)) | It never reaches Talkback |
| Folder | In the setup window, open **Voices by Agent** and switch **Active** off | Talkback receives it and logs one line with the folder's name. No voice provider is called, so it uses no credits |
| Helper | Use one of the two ways under [Helpers](#helpers) | `send.py` sends nothing |
| Everything | Switch speaking off from [the tray icon](#the-tray-icon) | Talkback drops it. No voice provider is called |

To let a whole agent family speak except in some folders, add its hook, then switch those folders off. A folder is
listed after its first spoken reply, so a new one is heard until you switch it off. The switch goes by folder: two
agents working in the same folder share it. A reply sent over [HTTP](#http-interface) without a `talker` has no folder
to switch off.

### Helpers

A helper is a session that another agent or a tool starts. There are two ways to keep one quiet, the same for every
agent:

- A variable: start the helper with `TALKBACK_QUIET=1` in its environment. `send.py` then sends nothing,
  `--text` included. This works when the agent passes its environment on to its hooks. In PowerShell, this affects
  everything you start from that window afterwards:

  ```powershell
  $env:TALKBACK_QUIET = "1"
  ```

- A marker file: create an empty file named after the helper's session id, with no extension, before its first
  turn ends. Delete it when you no longer need it.

  ```powershell
  New-Item -ItemType File -Force "$env:USERPROFILE\.talkback\quiet\<session id>"
  ```

  This works when the hook's JSON carries the id as `session_id`, `sessionId` or `session-id`, at the top level or
  under `extra`. The id can use letters, digits, `.`, `_` and `-`, up to 128 characters.

A sub-agent that runs inside its parent's session may share its environment and session id, so check which event it
raises. Where an agent has a separate event for sub-agents, such as `SubagentStop`, do not add Talkback to it.

## Use with your agent

Your agent runs `send.py` when it finishes a reply and hands it the text. `send.py` posts the text to Talkback, starts
Talkback if it is not running, and exits. It never blocks your agent and never makes it fail. If speaking is off,
the reply is dropped.

Talkback saves the Python it runs on as `pythonw` in `settings.json`, and `send.py` starts it with that one. After
Talkback has started once, any Python can run `send.py`. Before then, `send.py` uses the `pythonw.exe` next to the
Python that ran it, which needs the packages, so the examples below use the Python inside `.venv`.

`send.py` takes the reply in four ways:

- `--text "the reply"` on the command line
- plain text on stdin
- hook JSON on stdin, or as the last argument (what Codex sends). The reply is read from the first of
  `last_assistant_message`, `assistant_response`, `response`, `message` or `text`, at the top level or under `extra`,
  in any spelling: `lastAssistantMessage` and `last-assistant-message` are the same name
- hook JSON with the reply anywhere else: name it with `--field`, as a dotted path (`--field result.final_text`)

### Claude Code

Add a Stop hook to `%USERPROFILE%\.claude\settings.json`, or to a project's `.claude\settings.json`. Claude Code sends
the reply on stdin as `last_assistant_message`.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe",
            "args": ["C:\\tools\\talkback\\send.py", "--source", "claude"],
            "timeout": 15,
            "async": true
          }
        ]
      }
    ]
  }
}
```

If the file already has a `hooks` section, add the `Stop` entry to it.

Helpers: Claude Code runs hooks with its own environment, so a session started with `TALKBACK_QUIET=1` is quiet. A
finished sub-agent raises `SubagentStop`, a separate event: add Talkback to `Stop` only. A background session
(`claude --bg`) is run by a separate process, so test it. If you hear it, use the [marker file](#helpers) with its
session id.

### Codex

Add this line to `%USERPROFILE%\.codex\config.toml`, above any `[section]`. Codex runs the `notify` command after each
turn and passes the reply as a JSON argument. It allows one `notify` command, so this replaces any you already have.

```toml
notify = ['C:\tools\talkback\.venv\Scripts\python.exe', 'C:\tools\talkback\send.py', '--source', 'codex']
```

Helpers: start them with [`TALKBACK_QUIET=1`](#helpers), then check that one stays quiet: this works when Codex
passes its environment to the `notify` command. The marker file does not work with `notify`, which calls its id
`thread-id`.

### Cursor

Add an `afterAgentResponse` hook to `%USERPROFILE%\.cursor\hooks.json`, or to a project's `.cursor\hooks.json`.
Cursor sends the finished reply on stdin as `text`.

```json
{
  "version": 1,
  "hooks": {
    "afterAgentResponse": [
      { "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe C:\\tools\\talkback\\send.py --source cursor" }
    ]
  }
}
```

Helpers: use [`TALKBACK_QUIET=1`](#helpers). A Cursor `sessionStart` hook can set it: its input has
`is_background_agent`, and the variables it returns under `env` reach the session's later hooks
([Cursor's hooks](https://cursor.com/docs/agent/hooks)).

### Grok Build

Put a `Stop` hook in `%USERPROFILE%\.grok\hooks\talkback.json`. Grok sends the turn's event as JSON on stdin, and
`send.py` reads the reply from it.

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [{ "type": "command", "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe C:\\tools\\talkback\\send.py --source grok", "timeout": 15 }] }
    ]
  }
}
```

Helpers: Grok's hook JSON has `sessionId`, so the [marker file](#helpers) works. Inside a sub-agent, Grok's stop
gate is `SubagentStop`: add Talkback to `Stop` only.

### Hermes Agent

[Hermes Agent](https://github.com/NousResearch/hermes-agent) runs
[shell hooks](https://hermes-agent.nousresearch.com/docs/user-guide/features/hooks) from the `hooks:` block in
`%USERPROFILE%\.hermes\config.yaml`. Its `post_llm_call` event fires once per finished turn and pipes the reply to the
hook as `extra.assistant_response`.

```yaml
hooks:
  post_llm_call:
    - command: 'C:\tools\talkback\.venv\Scripts\python.exe C:\tools\talkback\send.py --source hermes'
      timeout: 15
```

The first time `hermes chat` sees a new hook it asks you to approve it. The gateway never asks, so if you only run
the gateway, start it once with `--accept-hooks`.

Helpers: the hook's JSON has `session_id`, so the [marker file](#helpers) works. When you test, include a delegated
task.

### Any other agent or script

Keep its helpers quiet in one of [the same two ways](#helpers). Run `send.py` with the text:

```bat
C:\tools\talkback\.venv\Scripts\python.exe C:\tools\talkback\send.py --source myagent --text "Build finished, all tests pass."
```

Or post to Talkback directly. It answers `202` when the reply is queued:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:47800/say -ContentType application/json `
  -Body '{"text": "Build finished, all tests pass.", "source": "ci"}'
```

### Choose what is spoken

Talkback asks agents to answer in one format: a short `**In short:**` paragraph first, then a `**From you:**`
paragraph when they need something from you. You hear what happened and what you have to do. Put this line first in
your agent's instructions file (`AGENTS.md`, `CLAUDE.md` or similar):

> Start every reply with a one-paragraph `**In short:**` summary. Add a `**From you:**` paragraph when you need
> something from me.

Talkback speaks from the `**In short:**` paragraph to the end of the `**From you:**` paragraph after it. A reply
without that header is spoken whole when it is short and plain. Otherwise Talkback speaks its first sentence or two.
Replies are spoken one at a time.

### What each agent sends

| Agent | How the reply arrives | Folder that gets the voice |
|---|---|---|
| Claude Code | hook JSON on stdin, `last_assistant_message` | the project folder (`CLAUDE_PROJECT_DIR`) |
| Codex | hook JSON as the last argument, `last-assistant-message` | the `cwd` in the JSON, else the current folder |
| Hermes Agent | hook JSON on stdin, `extra.assistant_response` | the `cwd` in the JSON, else the current folder |
| Your script | `--text` | the current folder |
| Plain HTTP | `text` in `POST /say` | none, unless you add `talker` |

If `CLAUDE_PROJECT_DIR` is set, any hook uses it.

## A voice for each agent folder

The first time `send.py` sends from a folder, it writes `.talkback.json` there:

```json
{"id": "<a new random UUID>", "name": "<the folder's name>"}
```

Open **Voices by Agent** in the setup window and click **Change** to see your folders. A folder appears after its first
spoken reply, shown by the last two parts of its path, with the most recent first.


- With its **Active** switch off, a folder is silent ([Choose which agents speak](#choose-which-agents-speak)). Its
  voice choice stays. Switch **Active** on to hear it again.
- With its **Custom** switch off, a folder gets an automatic voice. Talkback picks it from the `voices` list of
  the primary provider's voice set in use, based on the id, so it stays the same. It differs from your primary voice
  when the list has another voice. Two folders can get the same one, and changing the list changes the picks.
- With **Custom** on, you choose any provider, model and voice from the menu, your primary voice included. The menu
  plays no sample. The choice stays when you change the primary voice. Replies go to that provider first. If it fails,
  the usual order follows. If you remove the provider, model or voice, the folder goes back to the automatic voice and
  the window says so. Switching off forgets the choice.

`send.py` never rewrites the file, so the id survives a folder rename. Commit the file to git if you want the same
project to keep one voice on two computers. Leave it out (add it to `.gitignore`) and each clone or worktree counts as
a new agent. If the folder cannot be written, or the file cannot be read, the reply uses your primary voice and the
file is left as it is. When you send by hand, a subfolder counts as its own agent.

Talkback keeps the list in `settings.json` as `talkers`. Past 200 folders, it drops the one unheard for longest, never
one you changed.

## The tray icon

The icon is the Alts Agency chevron: white when Talkback speaks, grey when it is off.

- Left-click switches speaking on or off at once. While it is off, replies are dropped, not saved for later. It stays
  as you left it after a restart. Hover over the icon to see the voice in use and whether it is on.
- Right-click opens the menu. **Agent Talkback** is ticked while it speaks; click it to switch. Below it are
  `Running` or `Not running`, **Primary Voice** (provider, voice set, voice), **Open console**,
  **Interrupt current**, **Reload settings** and **Quit**. The provider and voice in use are ticked. The Microsoft
  backup voice is chosen in the console, not in the tray.
- **F9** also stops the reply being spoken.
- If you start Talkback while it is already running, the second copy says so and points to the tray icon. A copy
  started by `send.py` stays silent (`--quiet`), so your agent never waits on a message box.

## The setup window

`console.py` follows Windows' light or dark mode.

- **Primary voice** is tried first for every reply. **Change** shows its voices as tiles, three to a line. Click a tile
  to use that voice; it is tinted and ticked. The **Test** strip at the foot of a tile speaks a line in that voice
  without choosing it.
- **Backup voice** is Microsoft Edge's voice engine. It needs no key and speaks when the primary voice fails.
  **Change** shows Microsoft's English (`en-`) voices as the same tiles, with a box to filter them.
- The provider table lists your providers by name. **Set as primary** makes a provider speak first. **Edit** opens its
  name, endpoint, key and **Models**. **+ Add provider** adds any OpenAI-compatible speech endpoint.
- **+ Add model**, in the Edit dialog, adds another voice model on the same endpoint and key, such as
  `fish-audio/s2.1-pro-free:free` on OpenRouter. Each model has **Edit** and **Remove** (the last one cannot be removed).
  Nothing is saved until you press **Save**. The table then shows `+1` after the model, and **Change** has a tab for each
  model, with `(Primary)` on the one in use.
- **Voices by Agent** is for people who run several agents: see [A voice for each agent folder](#a-voice-for-each-agent-folder).
- **Talkback Voice** switches speaking on and off, the same as the tray icon. **Start with Windows** starts Talkback
  when you log in. **Desktop shortcut** puts a shortcut to this window on your desktop, and switching it off
  deletes the shortcut again.
- **alts.agency** at the top right opens our website.

The window has a fixed size. Accent colours were checked for contrast in light and dark mode.

## Keys

Keys live in `secrets\`, one file per provider, named after it (`openrouter.local`, `groq.local`,
`gemini.local`). The folder is in `.gitignore`, so no key is in this repository. Keys never go into `settings.json`, the log or the status page.
Talkback reads the key file at every reply, so a new key works without a restart. To keep a key in an environment
variable instead, set the provider's `key` to `env:NAME`.

## Voices in settings.json

`settings.json` is created on first start. Its `sources` list holds the providers. A source is one endpoint and one
key. Its `sets` are voice sets: one model each, with the voice in use and the voices the tray offers.

```json
{"id": "groq", "label": "Groq", "engine": "openai", "set": "Orpheus",
 "base_url": "https://api.groq.com/openai/v1", "key": "file:secrets/groq.local",
 "sets": [{"name": "Orpheus", "model": "canopylabs/orpheus-v1-english", "voice": "autumn",
           "voices": ["autumn", "diana", "hannah", "austin", "daniel", "troy"], "request_limit": 200}]}
```

- The primary voice speaks first. If it has no key or fails, the free Microsoft voice speaks, then the other
  providers in the order they appear in `settings.json`. The setup window lists them alphabetically and only changes
  which one is primary. A new install tries `OpenRouter > HeyGen`, then `Free (for Windows) > Microsoft Edge`, then
  `Groq > Orpheus`, then `Gemini > Flash`.
- `set` is the voice set in use. One source can hold several sets with different models, so one OpenRouter key can
  speak HeyGen and another model, and the tray switches between them.
- `request_limit` belongs to a voice set. It is the most characters that model takes in one request. Longer text is
  split and fetched in parallel.
- `format` is optional and also belongs to a voice set: `wav` (the default) or `pcm`. HeyGen Voice speaks only `pcm`,
  and its shipped set says so. If a provider refuses the format, Talkback asks once more in the other format.
- `key` points to the key: `file:secrets/openrouter.local` (what the setup window writes) or
  `env:OPENROUTER_API_KEY`. A relative path is read from the Talkback folder.
- `engine` is `openai` for any OpenAI-compatible `/audio/speech` endpoint (OpenRouter, Groq or your own), `cartesia`
  for Cartesia's own `/tts/bytes` endpoint, `gemini` for Google's own `/interactions` endpoint (`base_url` is
  `https://generativelanguage.googleapis.com/v1beta`; the models are `gemini-3.8-flash-tts` and
  `gemini-3.8-flash-lite-tts`), or `microsoft` for edge-tts. For `cartesia`, `base_url` is
  `https://api.cartesia.ai` and a voice is an id or a name, which Talkback looks up once. **+ Add provider** creates
  `openai` providers, so add Cartesia by editing `settings.json`.
- A source without a key is skipped. The setup window shows its key as `Not set` and the tray says `(no key)`.
- Talkback reads at most 6 sources and 8 voice sets per source. Raise `MAX_SOURCES` and `MAX_SETS` at the top of
  `talkback.py` to use more. Anything past the limit is ignored with one line in the log. The
  shipped sources take 4 of the 6.
- `settings.json` is at version 4. It also holds `enabled`, `port`, `primary` (the id of the source that speaks
  first), `talkers` (your agent folders: name, the last two parts of the path, chosen voice, `"speaks": false` for one
  you switched off, first and last time heard)
  and `pythonw` (the Python that `send.py` starts Talkback with). Files from older versions are upgraded on start and
  keep their voices and key files. A file saved before Gemini shipped gets the Gemini source once, if it has fewer than
  6 sources and no Gemini of its own. If you remove it, it stays removed.

## HTTP interface

Talkback listens on `http://127.0.0.1:47800`.

| Request | What it does |
|---|---|
| `POST /say` with `{"text": "...", "source": "..."}` | queues a reply (`202`). `"only": "<source id>"` speaks it with that one source, which is how **Test** works |
| `GET /status` | the settings without keys, `talkers` or `pythonw`, and how many replies are waiting |
| `POST /reload` | reads `settings.json` again |
| `POST /enabled` with `{"enabled": false}` | switches speaking off or on and updates the tray |

A reply can name its agent folder, so it gets that folder's voice:
`"talker": {"id": "<a UUID>", "name": "...", "folder": "..."}`.

## Files

| File | What it is |
|---|---|
| `talkback.py` | the program (run it with `pythonw`) |
| `console.py` | the setup window |
| `send.py` | the sender your agent calls |
| `settings.json` | your voices (created on first start, not in git) |
| `secrets\` | your keys, one file per provider, not in git |
| `.talkback.json` | written by `send.py` in each agent folder: its id and name |
| `talkback.log` | one line per reply: who sent it, which part was spoken, which voice. Never the text |
| `social/preview.html` | the source of the GitHub preview image |

The program file is still called `talkback.py`, so hooks set up for earlier versions keep working.

## Security

The server listens on `127.0.0.1` only. It refuses a foreign `Host` or `Origin`, accepts only `application/json`, caps
a request at 100 KB and the queue at 24 replies, and never returns a key or its path. `send.py` writes
`.talkback.json` in agent folders. See [SECURITY.md](SECURITY.md) for the trust model and how to report a problem.

## Credits

Made by [Max Tiong](https://github.com/mkraeborn) and [Alts Agency](https://alts.agency). The chevron is the Alts
Agency mark. The setup window, icons and preview image were made for this release and are under the MIT licence.

## Licence

MIT. See [LICENSE](LICENSE).
