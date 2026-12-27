# Settings

Most of this is in the setup window: right-click the tray icon and choose **Open console**.

## A voice for each agent folder

The first time `send.py` sends from a folder, it writes `.talkback.json` there:

```json
{"id": "<a new random UUID>", "name": "<the folder's name>"}
```

Open the tab **Agents** of the setup window to see your folders. A folder appears after its first spoken reply or
[waiting notice](agents.md#when-an-agent-waits-for-you), shown by the last two parts of its path, with the most recent
first. While the tab is open, a new folder comes on top within about 2 seconds and the others keep their order.

**Reads Agent Names before talkback**, at the top of that tab, is on from the start. Talkback says the agent's name
as a short sentence of its own, then the reply. The name is the one shown in bold in the list: the folder's own name. A
reply sent without a folder, and a **Test** line on the tab **Voices**, are read without a name. No name is added either
when the reply already begins with it: the bold name or the `name` in `.talkback.json`, followed by a dash with spaces
round it, a colon or a full stop, as in `Talkback - The audit is done.` Capitals, spaces, dots, hyphens and underscores
in the name do not matter.


- With its **Active** switch off, a folder is silent ([Choose which agents speak](agents.md#choose-which-agents-speak)). Its
  voice choice stays. Switch **Active** on to hear it again.
- With its **Custom** switch off, a folder gets an automatic voice from the `voices` list of the voice set in use.
  Talkback gives it once and keeps it. Each voice set has its own, so when another provider or model comes to the
  top, a folder gets a voice there and still has the old one when you change back. The providers further down work the
  same way, so your folders still sound different when the top one fails.
- Talkback gives out the voice that the fewest folders have, counting custom voices, and picks by chance between equals.
  A folder gets the set's own voice (the one you chose with **Change** on the tab **Voices**) only when every other voice has more folders.
  Once there are more folders than voices, folders share. If you remove a folder's voice from the list, the folder gets
  another one by the same rule. On the tab **Agents**, a folder with no voice in the top set yet shows the one it
  would get if it spoke next.
- With **Custom** on, you choose any provider, model and voice from the menu. The menu
  plays no sample. The choice stays when you change the voice order. Replies go to that provider first. If it fails,
  the usual order follows, and each of those providers speaks in the folder's automatic voice there. If you remove the
  provider, model or voice, the folder goes back to the automatic voice and the window says so. Switching off forgets
  the choice.

`send.py` never rewrites the file, so the id survives a folder rename. Commit the file to git if you want the same
project to keep one voice on two computers. Leave it out (add it to `.gitignore`) and each clone or worktree counts as
a new agent. If the folder cannot be written, or the file cannot be read, the reply uses the usual voice and the
file is left as it is. When you send by hand, a subfolder counts as its own agent.

Talkback keeps the list in `settings.json` as `talkers`. Past 200 folders, it drops the one unheard for longest, never
one you changed.

## What is spoken first

Replies are spoken one at a time, and the one that is playing always finishes. Of what waits, Talkback takes next:

1. A [notice that an agent waits for you](agents.md#when-an-agent-waits-for-you).
2. A reply that asks you something: it has a `**From you:**` paragraph. An empty one does not ask, and neither does one that
   begins with "nothing", "none" or "no action", unless there is a question mark in it.
3. Every other reply.

Within each of these, what arrived first is spoken first. A test line sent with `only` goes before all of them.

Each agent has one place. What it sends later replaces what still waits from it, a reply or a notice, and goes to the end
of its kind. `talkback.log` has a line for each one that was replaced. A send without a `talker` replaces nothing.
Neither does a notice while `waiting_sound` is `false`, or anything from a folder whose **Active** switch is off. A reply
with nothing to say (only code, or a word such as "Done.") takes out the waiting notice of its agent, because that agent
no longer waits for you, and nothing else: a finished reply of that agent that still waits is spoken. While
[`skip_summaries`](#voices-in-settingsjson) is `true`, `**In short:** Done.` has something to say: it is spoken as
`<name> is done.`

An agent is a folder: the id in its `.talkback.json`. Agents that work in the same folder count as one agent and share one
place, so only the latest of what they sent is heard, and a waiting notice of one is dropped when the other sends something
before it was spoken. Clones and worktrees that have the same `.talkback.json` from git share a place too. Agents in
folders of their own, each with its own id, do not affect each other.

While one is spoken, the speech of the next is made ready, so that it follows without a long silence. No more than one is
made ahead, and none while Talkback [holds](#hold-replies). It is thrown away when something else comes to be next, or
when you change the voice or another setting that decides what you hear. So a provider can be asked for a reply that you
never hear. Phonon starts within a moment, so nothing is made ahead for it. Other sounds stay lowered between
two replies that follow each other at once.

At most 24 replies and notices wait. Past that, a new one is dropped with a line in the log, unless it replaces one.

## Hold replies

Click the tray icon while you are busy: it turns into two mint bars, and Talkback holds. **Hold replies** in its
right-click menu and on the tab [**Playback**](#playback) of the setup window does the same. The reply that is playing finishes, and
then nothing is spoken. What waits and what arrives is kept as text, and no voice provider is asked for it: speech that
was already made for the next reply is thrown away. A reply that is still being made, so that you hear nothing of it
yet, is kept too: no more of it is sent. Click the icon again to let go. You then hear everything that was held, one
after another, in [the order above](#what-is-spoken-first): what needs you first, then the other replies as they
arrived. When nothing was held, nothing is said. **Skip current** and **F9** go on to the next one. If you hold again,
what you have not heard yet is held again.

These rules hold for what is kept:

- Each agent has one place here too: you hear its latest reply. A folder whose **Active** switch is off is not kept,
  and what was held from a folder you switch off meanwhile is thrown away.
- A waiting notice is not kept while `waiting_sound` is `false`: the reply that was held from its agent stays.
- A test line sent with `only` is spoken while Talkback holds.
- Held replies are in memory only, never in a file. **Quit** or a restart loses them. Hold itself stays on after a
  restart.
- Switching speaking off throws away everything that waits, is held or is still being made, and ends Hold. While
  speaking is off, Hold cannot be switched on.
- At most 200 are held. Past that, a reply of another agent is dropped with a line in the log. Held replies do not count
  towards the 24 above once you let them go.
- `talkback.log` has a line with `held` for each one, with its source and how many are held. Never the words.

## The tray icon

| Icon | State | A click |
|---|---|---|
| the Alts Agency chevron in white | speaking | [holds replies](#hold-replies) |
| two upright bars in mint | holding | plays what was held, one after another |
| the chevron in grey | off | turns speaking on |

- A click never turns Talkback off, so it loses no reply. The state stays as you left it after a restart.
- Hover over the icon to see the voice in use and whether it is on. While Talkback holds, you see how many replies wait
  instead, such as `Agent Talkback · holding, 3 replies wait`: one for each agent.
- Right-click opens the menu. **Agent Talkback** is ticked while Talkback is on; click it to turn everything off or on.
  Off throws away the replies that wait or are held, and while it is off, replies are dropped, not saved for later.
  Below it are **Hold replies** (ticked while Talkback [holds](#hold-replies), grey while speaking is off), `Running`
  or `Not running`, **Voice** (provider, voice set, voice), **Open console**, **Skip current**, **Reload settings** and
  **Quit**. The provider and voice in use are ticked. A voice you pick here moves its provider to the top of the voice
  order.
- **F9** does the same as **Skip current**: the reply being spoken stops and [the next one](#what-is-spoken-first) plays.
- If you start Talkback while it is already running, the second copy says so and points to the tray icon. A copy
  started by `send.py` stays silent (`--quiet`), so your agent never waits on a message box.
- After an update, starting Talkback or opening the setup window closes an older Talkback that is still running and
  puts the new one in its place. If it cannot be closed, you are asked to quit it, and your settings stay as they are.

## The setup window

`console.py` follows Windows' light or dark mode. It has four tabs, **Voices**, **Playback**, **Agents** and **General**,
and opens on **Voices**. Click a tab, or press **Ctrl+Tab** for the next one and **Ctrl+Shift+Tab** for the one before.
While a tab has the focus, the left and right arrow keys go to the tab beside it.

- **alts.agency** at the top right opens our website.
- A line at the bottom, on every tab, names a problem with your settings or a missing package.

The window has one size for all tabs. On a screen too small for it, the open tab scrolls; on
**Agents**, the list gets shorter. Accent colours were checked for
contrast in light and dark mode.

### Voices

- **Voice order** lists your providers. A reply tries them from the top. If one fails, the next speaks. The arrows under
  **Priority** move a row up or down. One without its key shows **(no key)** and **Add key**, and is skipped. When you add
  its first key, it moves to the top.
- **Phonon (on your PC)** needs no key, and no connection once its files are downloaded. Its switch turns it on or off.
- A provider resting after "too many requests" is skipped until its wait ends; its other voice sets are tried first,
  then the log names the rest and the next voice speaks.
- **Change** on a row shows that provider's voices as tiles, three to a line. Click a tile to use that voice; it is
  tinted and ticked. The **Test** strip at the foot of a tile speaks a line in that voice without choosing it. Where the voices
  come from is under [Picking a voice](#picking-a-voice). An agent folder speaks in
  [its own voice](#a-voice-for-each-agent-folder) from the `voices` list of the set in `settings.json`, so your pick
  here isn't used for it. A folder whose **Custom** voice is on that provider keeps that voice.
- **Edit** opens a provider's name, endpoint, [keys](#keys) and **Models**. **+ Add provider** adds any
  OpenAI-compatible speech endpoint. A new provider with a key goes to the top.
- **+ Add model**, in the Edit dialog, adds another voice model on the same endpoint and key, such as
  `fish-audio/s2.1-pro-free:free` on OpenRouter. Each model has **Edit** and **Remove** (the last one cannot be removed).
  Nothing is saved until you press **Save**. The table then shows `+1` after the model, and **Change** has a tab for each
  model. The model in use is listed first: click a voice on another model's tab to use that model.

### Playback

- **Talkback Voice** switches speaking on and off, the same as **Agent Talkback** in the tray menu.
- **Hold replies** holds what your agents send, and lets go when you switch it off: see [Hold replies](#hold-replies). It
  is the same switch as a click on the tray icon, and shows a change made there within about 2 seconds. While **Talkback
  Voice** is off nothing is kept, so this switch is off and grey, and a click on it does nothing.
- **Skip summaries** lets you hear only what an agent needs from you, or that it is done. It is off until you switch it
  on, and counts from then on, also for replies that already wait or are held. It is
  [`skip_summaries`](#voices-in-settingsjson) in `settings.json`, where the rules are.
- **Volume** sets how loud Talkback speaks (0–100%), separate from Windows volume; the tray menu offers 25%, 50%, 75%
  and 100%.
- **Other sounds while speaking** sets how loud other apps stay while Talkback speaks (30% by default; 100% leaves them
  alone).

### Agents

- **Reads Agent Names before talkback** says the agent's name before each of its replies.
- The list under it has a row for each folder your agents spoke from, with its voice and the switches **Custom** and
  **Active**: see [A voice for each agent folder](#a-voice-for-each-agent-folder). It scrolls inside the tab.

### General

- **Start with Windows** starts Talkback when you log in.
- **Desktop shortcut** puts a shortcut to this window on your desktop, and switching it off deletes the shortcut again.
- **Tailscale devices** lets agents on your other computers speak here. It works only with Tailscale, on both computers,
  and is off until you switch it on or click **+ Add a computer** while Tailscale runs. While Tailscale is not running on
  this PC, it cannot be switched on and **Get Tailscale** opens the download page. If your other computers cannot reach
  this PC yet, a line says so and `talkback.log` says why.
- **+ Add a computer**, beside the heading **Your other computers**, shows the four steps that let an agent on another
  computer speak here, and ticks each one when it is done. The first step shows this PC's name on Tailscale. See
  [An agent on another computer](agents.md#an-agent-on-another-computer).
- Each computer that has sent something gets a row under the switch while that is on and Tailscale runs, the last heard
  first: its name, and under it `Last heard today` (or `yesterday`, or the date). The order goes by day: a computer that
  speaks again on the same day keeps its place. **Remove** shuts that computer out at once. Its row then says `Removed`,
  and **Allow** lets it in again.

### Picking a voice

Where Talkback can get a model's voice list, you pick from the tiles and type nothing. On the tab **Voices** the same
part is in **Change**, **+ Add model**, a model's **Edit** and **+ Add provider**.

- OpenRouter: the list is read from OpenRouter each time it opens, so new voices show up without an update. No key is
  sent for it.
- Cartesia: the list is read from Cartesia with your key. It holds the English voices.
- Phonon, Gemini and Groq's Orpheus: the lists that come with Talkback.
- Any other model, and an OpenRouter model that lists no voices: type one voice id under **Voice id**. It is that
  model's only voice, and every agent folder on that model speaks in it.

If a list cannot be read, the window keeps the voices you have and offers **Retry**. Agent folders get their voices from
the model's list; for a list longer than 150 voices, only from the ones you have picked.

## Keys

Keys live in `secrets\`, one file per key, named after the provider (`openrouter.local`, then `openrouter.2.local` for a
second one). The folder is in `.gitignore`, so no key is in this repository. Keys never go into `settings.json`, the log
or the status page. Talkback reads the key files at every reply, so a new key works without a restart. To keep a key in
an environment variable instead, set the provider's `key` to `env:NAME`.

A provider can hold more than one key: on the tab **Voices**, open **Edit**, click **+ Add key**, then **Save**.
Talkback takes them in turn, one for each request. A key that gets "too many requests" rests, and the others carry on.
Please note your provider's terms of use on multiple keys.

## Voices in settings.json

`settings.json` is created on first start. Its `sources` list holds the providers. A source is one endpoint and one
key. Its `sets` are voice sets: one model each, with the voice in use and the voices the tray offers.

```json
{"id": "groq", "label": "Groq", "engine": "openai", "set": "Orpheus",
 "base_url": "https://api.groq.com/openai/v1", "key": "file:secrets/groq.local",
 "sets": [{"name": "Orpheus", "model": "canopylabs/orpheus-v1-english", "voice": "autumn",
           "voices": ["autumn", "diana", "hannah", "austin", "daniel", "troy"], "request_limit": 200}]}
```

- The order of `sources` is the order a reply tries them. The arrows on the setup window's tab **Voices** and the tray's **Voice** menu
  change it. A new install starts with `Phonon`; the others are skipped until they have a key.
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
  `gemini-3.8-flash-lite-tts`), or `local` for Phonon on your PC. For `cartesia`, `base_url` is
  `https://api.cartesia.ai` and a voice is an id or a name, which Talkback looks up once. **+ Add provider**, on the tab **Voices**, creates
  `openai` providers, so add Cartesia by editing `settings.json`.
- A source without a key is skipped. The setup window, on its tab **Voices**, and the tray show `(no key)` after its name.
- Talkback reads at most 7 sources and 8 voice sets per source. Raise `MAX_SOURCES` and `MAX_SETS` at the top of
  `talkback.py` to use more. Anything past the limit is ignored with one line in the log. The
  shipped sources take 4 of the 7.
- `settings.json` is at version 7. It also holds `enabled`, `hold` (`false`; `true` while
  [replies are held](#hold-replies), never while `enabled` is `false`), `port`, `say_names` (whether the agent's name is
  said),
  `talkers` (your agent folders: name, the last two parts of the path, chosen voice, `"speaks": false` for one
  you switched off, the automatic voices given as `given`, by provider id and voice set name, first and last time heard),
  `waiting_sound` (`true`; `false` silences [waiting notices](agents.md#when-an-agent-waits-for-you))
  and `pythonw` (the Python that `send.py` starts Talkback with). Files from older versions are upgraded on start and
  keep their voices and key files. A file saved before Gemini shipped gets the Gemini source once, if it has fewer than
  6 sources and no Gemini of its own. If you remove it, it stays removed. A file from before
  version 6 keeps the voice you had chosen: that provider goes to the top and the others stay in their order. In a file
  from before version 7, Phonon takes the place of the Microsoft voice, and your folders get new voices for it once.
- `skip_summaries` (`false`) is the **Skip summaries** switch on the tab **Playback** of the setup window: while it is `true`, you hear
  only what an agent needs from you, or that it is done. After a change by hand, choose **Reload settings** in the tray
  menu. It counts from then on, also for replies that already wait or are held.
  - A reply that [asks you something](#what-is-spoken-first) is spoken as the text of its `**From you:**` paragraph,
    however short, without the words "From you". The agent's name goes before it when names are said.
  - A reply with an `**In short:**` paragraph that asks nothing is spoken as `<name> is done.`, also when agent names are
    switched off. Without a `talker` it is `An agent is done.`
  - Every other reply is spoken as without the setting. So is one whose `**From you:**` label is not written as in
    [the format](agents.md#choose-what-is-spoken), such as `From you:` as a heading, or stands below line 40,
    because that agent may need something.
- `address` is for a copy of `send.py` in a folder of its own: with `{"address": "http://<name>:<port>"}` in the
  `settings.json` beside it, `send.py` posts there and never starts Talkback.
- `tailscale_devices` (`false`) is the **Tailscale devices** switch on the tab **General** of the setup window. It works only with
  [Tailscale](https://tailscale.com/download), running on both computers and signed in to the same account. While it is
  `true`, Talkback opens [a second server](#for-your-other-computers) and adds one entry to `tailscale serve` that
  carries its port. If Tailscale is not running yet, Talkback tries again about every 30 seconds. Set it to `false` and
  Talkback takes that entry away. It never changes an entry you made for something else.
- `tailscale_port` (`47810`) is the port of that second server, on this PC and on Tailscale: 1024 to 65535, and not the
  same as `port`. If something else has the port, Talkback leaves that alone, says so in the log and tries again; while
  another program has it on this PC, Talkback's entry is taken away, so Tailscale does not lead to that program; choose
  another port here, then give your other computers the new setup from **+ Add a computer** on the tab **General**.
  After a change to either setting in this file, choose **Reload settings** in the tray menu.

## HTTP interface

Talkback listens on `http://127.0.0.1:47800`.

| Request | What it does |
|---|---|
| `POST /say` with `{"text": "...", "source": "..."}` | queues or [holds](#hold-replies) a reply (`202`; `429` when [24 others wait](#what-is-spoken-first) or 200 are held). `"only": "<source id>"` speaks it with that one source. `"waiting": true` queues a [waiting notice](agents.md#when-an-agent-waits-for-you) instead; `text` must still be there and is ignored |
| `GET /status` | the settings without keys, `talkers` or `pythonw`, and how many replies wait to be spoken (`waiting`) and are held (`held`) |
| `POST /reload` | reads `settings.json` again, but keeps `enabled` and `hold` as they are |
| `POST /enabled` with `{"enabled": false}` | switches speaking off or on and updates the tray. Off throws away what waits or is held |
| `POST /hold` with `{"hold": true}` | [holds replies](#hold-replies), or lets go with `false` (what was held is spoken, one after another), and updates the tray (`204`; `409` when speaking is off) |

A reply can name its agent folder, so it gets that folder's voice:
`"talker": {"id": "<a UUID>", "name": "...", "folder": "..."}`.

### For your other computers

While `tailscale_devices` is `true`, a second server listens on `http://127.0.0.1:47810` (`tailscale_port`). Tailscale
carries it to your other devices as `http://<this PC's name on Tailscale>:47810`. It answers two requests, and only from
a device signed in to the same Tailscale account as this PC. This PC itself gets `403` there.

| Request | What it does |
|---|---|
| `POST /say` with `{"text": "...", "source": "..."}` | queues a reply or a waiting notice, with its `talker`, as above. `only`, `set` and `voice` are ignored |
| `GET /send.py` | the sender, for the other computer |

## Files

| File | What it is |
|---|---|
| `talkback.py` | the program (run it with `pythonw`) |
| `console.py` | the setup window |
| `send.py` | the sender your agent calls |
| `tailnet.py` | asks Tailscale for this PC's name, account and devices, and adds or takes away Talkback's own entry |
| `settings.json` | your voices (created on first start, not in git) |
| `door.json` | the port of the entry Talkback put into Tailscale, and why the port is not open. Talkback writes it, only when `tailscale_devices` is or was on; leave it as it is. Not in git |
| `devices.json` | the devices that have sent something, and which of them you removed. Talkback writes it once a device has spoken; use **Remove** and **Allow** on the tab **General** of the setup window to change it. Not in git |
| `devices.bad.json` | a `devices.json` that could not be read. Talkback then switched **Tailscale devices** off: switch it on again on the tab **General**, and remove your removed devices again once they have spoken. Not in git |
| `secrets\` | your keys, one file per key, not in git |
| `.talkback.json` | written by `send.py` in each agent folder: its id and name |
| `talkback.log` | one line per reply: who sent it, which part was spoken, which voice. Never the text |
| `social/preview.html` | the source of the GitHub preview image |

The program file is still called `talkback.py`, so hooks set up for earlier versions keep working.

## Install by hand

You need [Git](https://git-scm.com/download/win) and
[Python 3.11 or newer](https://www.python.org/downloads/windows/) from python.org (its `tkinter` draws the setup
window). In PowerShell or Command Prompt:

```bat
git clone https://github.com/alts-agency/agent-talkback.git C:\tools\talkback
cd C:\tools\talkback
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python console.py
```

The last command opens the setup window. To start Talkback without the window, run
`.venv\Scripts\pythonw talkback.py`.

To update an install made by hand, run `git pull` in the Talkback folder, then quit Talkback from the tray, run
`.venv\Scripts\python -m pip install -r requirements.txt` and start it again. Your settings and keys stay as they are.

## Uninstall

1. On the tab **General** of the setup window, switch off **Start with Windows** and **Desktop shortcut**.
2. If **Tailscale devices** is on, on the same tab, switch it off while Talkback and Tailscale are running.
   `door.json` then says `"entry": 0`: Tailscale no longer carries Talkback's port. After **Quit** the entry would
   stay behind. If this PC got another name in Tailscale, `tailscale serve status --json` can still list a line under
   the old name; its port is closed.
3. Right-click the tray icon and choose **Quit**.
4. Remove Talkback's hook from each agent's config file.
5. Delete the Talkback folder (Phonon's files are inside it) and `%USERPROFILE%\.talkback`. The `.talkback.json` files in your project folders can go too.
