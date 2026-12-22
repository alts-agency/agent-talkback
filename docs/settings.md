# Settings

Most of this is in the setup window: right-click the tray icon and choose **Open console**.

## A voice for each agent folder

The first time `send.py` sends from a folder, it writes `.talkback.json` there:

```json
{"id": "<a new random UUID>", "name": "<the folder's name>"}
```

Open **Voices by Agent** in the setup window and click **Change** to see your folders. A folder appears after its first
spoken reply or [waiting notice](agents.md#when-an-agent-waits-for-you), shown by the last two parts of its path, with the most recent first.

**Reads Agent Names before talkback**, at the top of that window, is on from the start. Talkback says the agent's name
as a short sentence of its own, then the reply. The name is the one shown in bold in the list: the folder's own name. A
reply sent without a folder, and a **Test** line in the setup window, are read without a name.


- With its **Active** switch off, a folder is silent ([Choose which agents speak](agents.md#choose-which-agents-speak)). Its
  voice choice stays. Switch **Active** on to hear it again.
- With its **Custom** switch off, a folder gets an automatic voice from the `voices` list of the voice set in use.
  Talkback gives it once and keeps it. Each voice set has its own, so when another provider or model comes to the
  top, a folder gets a voice there and still has the old one when you change back. The providers further down work the
  same way, so your folders still sound different when the top one fails.
- Talkback gives out the voice that the fewest folders have, counting custom voices, and picks by chance between equals.
  A folder gets the set's own voice (the one you chose in **Change**) only when every other voice has more folders.
  Once there are more folders than voices, folders share. If you remove a folder's voice from the list, the folder gets
  another one by the same rule. In **Voices by Agent**, a folder with no voice in the top set yet shows the one it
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

## The tray icon

The icon is the Alts Agency chevron: white when Talkback speaks, grey when it is off.

- Left-click switches speaking on or off at once. While it is off, replies are dropped, not saved for later. It stays
  as you left it after a restart. Hover over the icon to see the voice in use and whether it is on.
- Right-click opens the menu. **Agent Talkback** is ticked while it speaks; click it to switch. Below it are
  `Running` or `Not running`, **Voice** (provider, voice set, voice), **Open console**,
  **Skip current**, **Reload settings** and **Quit**. The provider and voice in use are ticked. A voice you pick here
  moves its provider to the top of the voice order.
- **F9** does the same as **Skip current**: the reply being spoken stops and the next one in line plays.
- If you start Talkback while it is already running, the second copy says so and points to the tray icon. A copy
  started by `send.py` stays silent (`--quiet`), so your agent never waits on a message box.
- After an update, starting Talkback or opening the setup window closes an older Talkback that is still running and
  puts the new one in its place. If it cannot be closed, you are asked to quit it, and your settings stay as they are.

## The setup window

`console.py` follows Windows' light or dark mode.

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
- **Voices by Agent** is for people who run several agents: see [A voice for each agent folder](#a-voice-for-each-agent-folder).
- **Volume** sets how loud Talkback speaks (0–100%), separate from Windows volume; the tray menu offers 25%, 50%, 75%
  and 100%. **Other sounds while speaking** sets how loud other apps stay while
  Talkback speaks (30% by default; 100% leaves them alone).
- **Talkback Voice** switches speaking on and off, the same as the tray icon. **Start with Windows** starts Talkback
  when you log in. **Desktop shortcut** puts a shortcut to this window on your desktop, and switching it off
  deletes the shortcut again.
- **alts.agency** at the top right opens our website.

The window has a fixed size. Accent colours were checked for contrast in light and dark mode.

### Picking a voice

Where Talkback can get a model's voice list, you pick from the tiles and type nothing. The same part is in **Change**,
**+ Add model**, a model's **Edit** and **+ Add provider**.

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

A provider can hold more than one key: in **Edit**, click **+ Add key**, then **Save**. Talkback takes them in turn, one
for each request. A key that gets "too many requests" rests, and the others carry on.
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

- The order of `sources` is the order a reply tries them. The setup window's arrows and the tray's **Voice** menu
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
  `https://api.cartesia.ai` and a voice is an id or a name, which Talkback looks up once. **+ Add provider** creates
  `openai` providers, so add Cartesia by editing `settings.json`.
- A source without a key is skipped. The setup window and the tray show `(no key)` after its name.
- Talkback reads at most 6 sources and 8 voice sets per source. Raise `MAX_SOURCES` and `MAX_SETS` at the top of
  `talkback.py` to use more. Anything past the limit is ignored with one line in the log. The
  shipped sources take 4 of the 6.
- `settings.json` is at version 7. It also holds `enabled`, `port`, `say_names` (whether the agent's name is said),
  `talkers` (your agent folders: name, the last two parts of the path, chosen voice, `"speaks": false` for one
  you switched off, the automatic voices given as `given`, by provider id and voice set name, first and last time heard),
  `waiting_sound` (`true`; `false` silences [waiting notices](agents.md#when-an-agent-waits-for-you))
  and `pythonw` (the Python that `send.py` starts Talkback with). Files from older versions are upgraded on start and
  keep their voices and key files. A file saved before Gemini shipped gets the Gemini source once, if it has fewer than
  6 sources and no Gemini of its own. If you remove it, it stays removed. A file from before
  version 6 keeps the voice you had chosen: that provider goes to the top and the others stay in their order. In a file
  from before version 7, Phonon takes the place of the Microsoft voice, and your folders get new voices for it once.

## HTTP interface

Talkback listens on `http://127.0.0.1:47800`.

| Request | What it does |
|---|---|
| `POST /say` with `{"text": "...", "source": "..."}` | queues a reply (`202`). `"only": "<source id>"` speaks it with that one source. `"waiting": true` queues a [waiting notice](agents.md#when-an-agent-waits-for-you) instead; `text` must still be there and is ignored |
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

1. In the setup window, switch off **Start with Windows** and **Desktop shortcut**.
2. Right-click the tray icon and choose **Quit**.
3. Remove Talkback's hook from each agent's config file.
4. Delete the Talkback folder (Phonon's files are inside it) and `%USERPROFILE%\.talkback`. The `.talkback.json` files in your project folders can go too.
