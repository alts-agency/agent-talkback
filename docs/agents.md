# Connect your agents

Talkback speaks what your agent hands it. Your agent does that in a hook: a command it runs when it finishes a turn.

The examples use `C:\tools\talkback`. After the one-line install the folder is
`C:\Users\<your name>\AppData\Local\Programs\AgentTalkback`. Write it out in full in config files, and quote each path in a
command line if your user name has a space.

## Set up your agents

After installing, tell your agent: "Set up Talkback for me: https://github.com/alts-agency/agent-talkback". It asks which of your
agents should speak, connects those and tests the result. To connect one by hand, see
[Use with your agent](#use-with-your-agent).

### For an agent setting this up

If you are an AI agent asked to set up Talkback, follow these steps. Where a step needs something only the user can do, ask
them for it in one sentence and wait.

**Find it.** Look for `send.py` in `%LOCALAPPDATA%\Programs\AgentTalkback`. If it is not there, ask the user whether Talkback is
installed somewhere else. If it is not installed, use the [Install](../README.md#install) line. It speaks aloud and opens a
window, so tell the user first. Below, `<python>` is `.venv\Scripts\python.exe` in that folder and `<send>` is its `send.py`, both
written out as full paths.

1. **Ask who speaks.** Look for the agents on this computer: Claude Code, Codex, Cursor, Grok Build, Hermes Agent and any other.
   Ask for a yes or no for each one you find. In the same message, ask whether Talkback should also say when an agent waits
   for them.
2. **Add a hook for each yes,** as its section under [Use with your agent](#use-with-your-agent) shows.
   - Read the config file first and make a copy of it. Add to what is there: a new entry in an existing `hooks` section or `Stop`
     list. Never replace or remove an entry that is not Talkback's.
   - If Talkback is there already, update that entry. Two entries speak every reply twice.
   - If an agent they said no to already runs Talkback, remove only Talkback's entry.
   - For an agent with no section here, find the hook it runs when a turn ends and point it at `<send>` with
     `--source <its name>`. If its JSON holds the reply under a name not listed there, add `--field <path>`. An agent with no
     such hook can run `<python> <send> --text "<its reply>"` at the end of each turn.
3. **Add the waiting hook** if they said yes: [When an agent waits for you](#when-an-agent-waits-for-you). Tell them which of their
   agents have none.
4. **Add the reply format.** Put the line from [Choose what is spoken](#choose-what-is-spoken) in the instructions file each agent reads
   in every project: `%USERPROFILE%\.claude\CLAUDE.md` for Claude Code, `%USERPROFILE%\.codex\AGENTS.md` for Codex. Keep what is in it.
5. **Test the sound.** Tell the user they will hear it. From a project folder, run
   `<python> <send> --source <name> --text "Talkback is connected."`, wait about ten seconds and read the end of `talkback.log`
   in the Talkback folder. `spoke` and `ended` mean it worked. `speaking is off` means the user has to click the tray icon.
   `held` means Hold is on: the user clicks the tray icon to hear it. If other agents replied meanwhile, those that
   need the user and those that came before it play first.
6. **Test the hooks.** You cannot see the end of your own turn from inside it. Ask the user to say whether they hear your next reply, and
   to send one message to each other agent you connected. In Codex they first type `/hooks` and trust Talkback's hooks:
   it skips them until then. For a waiting hook, ask the user to leave the next permission question unanswered for ten seconds.
7. **Tell the user** what you changed and where the copies are, that `send.py` leaves a small `.talkback.json` in each folder an
   agent speaks from, and that sub-agents stay silent. If they start whole sessions as helpers, show them [Helpers](#helpers).

## Choose which agents speak

| To choose by | Do this | What happens to a reply you left out |
|---|---|---|
| Agent family | Add Talkback's hook only to the agents that should speak ([Use with your agent](#use-with-your-agent)) | It never reaches Talkback |
| Folder | In the setup window, open the tab **Agents** and switch **Active** off | Talkback receives it and logs one line with the folder's name. No voice provider is called, so it uses no credits |
| Helper | Use one of the two ways under [Helpers](#helpers) | `send.py` sends nothing |
| Everything | Right-click [the tray icon](settings.md#the-tray-icon) and untick **Agent Talkback** | Talkback drops it. No voice provider is called |

To let a whole agent family speak except in some folders, add its hook, then switch those folders off. A folder is
listed after Talkback first speaks for it, so a new one is heard until you switch it off. The switch goes by folder: two
agents working in the same folder share it. They also count as one agent in
[the queue](settings.md#what-is-spoken-first): only the latest of what they sent is heard, a waiting notice included. A
reply sent over [HTTP](settings.md#http-interface) without a `talker` has no folder to switch off.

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
- hook JSON on stdin, or as the last argument. The reply is read from the first of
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

Add a `Stop` hook to `%USERPROFILE%\.codex\hooks.json`. Codex sends the reply on stdin as `last_assistant_message`. It skips a
new hook until you trust it: type `/hooks` in Codex.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe C:\\tools\\talkback\\send.py --source codex",
            "timeout": 15,
            "async": true
          }
        ]
      }
    ]
  }
}
```

If the file already has a `Stop` list, add the entry to it. If you connected Codex to an earlier Talkback with a `notify` line in
`config.toml`, remove that line, or you hear every reply twice.

Helpers: the hook's JSON has `session_id`, so the [marker file](#helpers) works. A sub-agent raises `SubagentStop`, a separate
event: add Talkback to `Stop` only.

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

### When an agent waits for you

An agent that stops to ask permission or to ask a question can sit there unseen. Talkback can announce it: a short
chime, then `<folder name> is waiting for you.`, in the folder's voice. The name is the one shown in bold on
the tab **Agents** of the setup window.
A send that names no folder is announced as "An agent is waiting for you." The notice is spoken before every reply
that waits; only the reply that is playing finishes first. It is silent when speaking is off or the folder's **Active**
switch is off.

Agents that work in the same folder count as one agent and share one place in the queue. Only the latest of what they
sent is heard: a waiting notice of one is dropped when the other sends something before it was spoken. Agents in folders
of their own do not affect each other. [What is spoken first](settings.md#what-is-spoken-first) has the whole order.

Each agent needs a hook for it, beside the one that sends its replies. The hook runs `send.py` with `--waiting`.
`send.py` reads the hook's JSON for the folder and the session id, and sends none of its words, so the command or
question the agent is asking about stays on your machine. The folder's name goes to your voice provider inside the
spoken line, like the text of a reply.

The hooks below follow each agent's documentation. Helpers set up to [stay quiet](#helpers) stay quiet here too.

#### Claude Code

Add a `Notification` hook to the same `settings.json` as the `Stop` hook, inside its `hooks` section:

```json
{
  "hooks": {
    "Notification": [
      {
        "matcher": "permission_prompt|elicitation_dialog|elicitation_url_dialog",
        "hooks": [
          {
            "type": "command",
            "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe",
            "args": ["C:\\tools\\talkback\\send.py", "--source", "claude", "--waiting"],
            "timeout": 15,
            "async": true
          }
        ]
      }
    ]
  }
}
```

In a terminal, Claude Code runs it when a permission prompt or a form from an MCP server has waited about six seconds
without you typing. To be told when Claude Code has finished and you have typed nothing for about a minute, add
`|idle_prompt` to the matcher. Claude Code sends that notice after its reply. If the reply still waits in
the queue by then, the notice [takes its place](settings.md#what-is-spoken-first): you hear that the agent waits for you, and
not the reply itself. Leave `|idle_prompt` out if you want to hear every reply.

#### Codex

Add a `PermissionRequest` hook to the same `hooks.json`, beside `Stop`. Codex runs it when it is about to ask for
approval. Trust it with `/hooks` too.

```json
{
  "hooks": {
    "PermissionRequest": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe C:\\tools\\talkback\\send.py --source codex --waiting",
            "timeout": 15,
            "async": true
          }
        ]
      }
    ]
  }
}
```

#### Cursor

Cursor has no such hook. Its hooks run before a command whether or not Cursor asks you about it
([Cursor's hooks](https://cursor.com/docs/agent/hooks)).

#### Grok Build

Add a `Notification` hook to `%USERPROFILE%\.grok\hooks\talkback.json`, inside its `hooks` section:

```json
{
  "hooks": {
    "Notification": [
      {
        "matcher": "permission_prompt",
        "hooks": [{ "type": "command", "command": "C:\\tools\\talkback\\.venv\\Scripts\\python.exe C:\\tools\\talkback\\send.py --source grok --waiting", "timeout": 15 }]
      }
    ]
  }
}
```

Add it even if the Claude Code hook above is there. Grok Build also reads your Claude Code settings, but it drops a
hook's `args`, so that hook does not reach `send.py` inside Grok.

#### Hermes Agent

Add `on_human_input_request` under `hooks:` in `%USERPROFILE%\.hermes\config.yaml`. It runs before Hermes waits for
an approval, an answer to its question or a `sudo` password.

```yaml
hooks:
  on_human_input_request:
    - command: 'C:\tools\talkback\.venv\Scripts\python.exe C:\tools\talkback\send.py --source hermes --waiting'
      timeout: 15
```

Hermes asks you to approve this hook too, as it does the `post_llm_call` one. An older Hermes without this event
warns about the name and skips it; update Hermes.

#### Any other agent or script

If it can run a command when it stops to wait, run this from the agent's folder:

```bat
C:\tools\talkback\.venv\Scripts\python.exe C:\tools\talkback\send.py --source myagent --waiting "{}"
```

`"{}"` stands where a hook's JSON would be, so `send.py` does not wait for input.

Over [HTTP](settings.md#http-interface), post `{"text": "", "waiting": true, "source": "ci"}` to `/say`.

#### Turn it off

Set `"waiting_sound": false` in `settings.json`, then click **Reload settings** in the tray menu. Replies are still
spoken. The setup window has no switch for it.

### Choose what is spoken

Talkback asks agents to answer in one format: a short `**In short:**` paragraph first, then a `**From you:**`
paragraph when they need something from you. You hear what happened and what you have to do. Put this line first in
your agent's instructions file (`AGENTS.md`, `CLAUDE.md` or similar):

> Start every reply with a one-paragraph `**In short:**` summary. Add a `**From you:**` paragraph when you need
> something from me.

Start the two parts with `In short:` and `From you:`. Bold is not needed. `From you:` starts a new line, or follows
on the same line right after a full stop:

> In short: The audit is done. From you: Is the page fine?

A summary without `From you:`, such as `In short: The audit is done.`, only counts when the label is bold. Keep both
labels out of code blocks.

Talkback speaks from the `**In short:**` paragraph to the end of the `**From you:**` paragraph after it. A reply
without that header is spoken whole when it is short and plain. Otherwise Talkback speaks its first sentence or two.
Replies are spoken one at a time, and one whose `**From you:**` paragraph asks something goes
[before the others](settings.md#what-is-spoken-first). To hear only what an agent needs from you, without the summary,
switch on [**Skip summaries**](settings.md#playback) on the tab **Playback** of the setup window.

### What each agent sends

| Agent | How the reply arrives | Folder that gets the voice |
|---|---|---|
| Claude Code | hook JSON on stdin, `last_assistant_message` | the project folder (`CLAUDE_PROJECT_DIR`) |
| Codex | hook JSON on stdin, `last_assistant_message` | the `cwd` in the JSON, else the current folder |
| Cursor | hook JSON on stdin, `text` | the `cwd` in the JSON, else the current folder |
| Grok Build | hook JSON on stdin | the `cwd` in the JSON, else the current folder |
| Hermes Agent | hook JSON on stdin, `extra.assistant_response` | the `cwd` in the JSON, else the current folder |
| Your script | `--text` | the current folder |
| Plain HTTP | `text` in `POST /say` | none, unless you add `talker` |

If `CLAUDE_PROJECT_DIR` is set, any hook uses it.

## An agent on another computer

Agents on your other computers can speak on the PC in front of you. This works only with
[Tailscale](https://tailscale.com/download), an app that joins your own computers into one private network.

What you need:

- On the PC that speaks: Windows with Talkback running, and Tailscale.
- On the other computer: Tailscale and Python 3. It needs no Talkback and no packages, only `send.py`.
- Both signed in to the same Tailscale account. A device that belongs to a tag has no account, so it is refused.

The other computer can be a Windows PC, a Mac or a Linux computer. `send.py` uses only what comes with Python.

### With Add a computer

On the PC that speaks, open the tab **General** of the setup window and click **+ Add a computer** beside the heading
**Your other computers**. While Tailscale runs, this also switches **Tailscale devices** on. The window shows four steps.
Each gets its tick by itself, and you can do them in any order:

1. Tailscale runs on this PC. If it does not, **Get Tailscale** opens the download page.
2. Install Tailscale on the other computer and sign in with the same account. **Copy link** copies the address of the
   download page. The tick comes when Tailscale lists a computer that has not spoken here yet.
3. Click **Copy setup** and paste the text to an AI agent on the other computer. That agent fetches `send.py`, asks which
   agents should speak, sets their hooks and sends a test reply.
4. Ask that agent anything. You hear its reply on this PC, and the step says that the other computer is connected.

You can close the window before the last tick. The other computer is listed on the tab **General** once it has spoken.

### By hand

`<address>` is `http://<full name>:47810`: the full Tailscale name of the PC that speaks, such as
`my-pc.tail1234.ts.net`, and the `tailscale_port` from its `settings.json`. Use the name: Tailscale answers its bare
address with `404`.

1. On the other computer, make a folder `.talkback` in your home folder. If it is there already, keep what is in it.
2. Download `<address>/send.py` into that folder. This step shows that the connection works. If it fails, see
   [When send.py cannot be fetched](#when-sendpy-cannot-be-fetched).

   ```sh
   mkdir -p ~/.talkback
   curl -f -o ~/.talkback/send.py http://my-pc.tail1234.ts.net:47810/send.py
   ```

3. Write `settings.json` beside it:

   ```json
   {"address": "http://my-pc.tail1234.ts.net:47810"}
   ```

4. Add the hooks from [Use with your agent](#use-with-your-agent), and from
   [When an agent waits for you](#when-an-agent-waits-for-you) if you want those. In place of the Windows paths there, use
   that computer's Python 3 and its `send.py`, both as full paths: a hook may not know `~` or `python3`. For Claude Code
   on a Mac, in `~/.claude/settings.json`:

   ```json
   {
     "hooks": {
       "Stop": [
         {
           "hooks": [
             {
               "type": "command",
               "command": "/usr/bin/python3",
               "args": ["/Users/<your name>/.talkback/send.py", "--source", "claude"],
               "timeout": 15,
               "async": true
             }
           ]
         }
       ]
     }
   }
   ```

   On Linux the home folder is `/home/<your name>`. `which python3` prints the full path of Python.
5. From a project folder, send a test reply and listen on the PC that speaks. A reply under 10 characters is not spoken.

   ```sh
   /usr/bin/python3 ~/.talkback/send.py --source claude --text "Talkback is connected to this computer."
   ```

`send.py` waits at most 3 seconds and says nothing when it fails, so your agent carries on when the PC that speaks is
off. That reply is not spoken later.

### Remove and Allow

On the PC that speaks, the tab **General** of the setup window has a row under **Tailscale devices** for each computer
that has sent something: its name and when it was last heard. The rows show while **Tailscale devices** is on and
Tailscale runs. **Remove** shuts that computer out at once: its replies are not spoken and it cannot fetch `send.py`.
Its agents carry on and notice nothing. **Allow** lets it speak again.

### When send.py cannot be fetched

- Talkback must be running on the PC that speaks, with **Tailscale devices** switched on, on the tab **General** of its
  setup window.
- Tailscale must be running on both computers, signed in to the same account.
- If the tab **General** says `Removed` under the other computer's name, click **Allow**.
- Look at the end of `talkback.log` in the Talkback folder on the PC that speaks. It says when the port is taken. Then set
  another `tailscale_port` in [`settings.json`](settings.md#voices-in-settingsjson), choose **Reload settings** in the tray
  menu, and give the other computer the new setup from **+ Add a computer** on the tab **General**: the address has changed.
