# Changelog
What a user of Talkback would notice. Format follows Keep a Changelog; versions follow semver.

## [0.8.0] - 2026-12-28

### Added
- **Tailscale devices** in the setup window, on the tab **General**: agents on your other computers speak on this PC. It
  works only with Tailscale, on both computers, and is off until you switch it on or click **+ Add a computer**. That
  button shows four steps, and each gets its tick by itself. One of them gives you a text for the agent on the other
  computer, which needs Python 3 and one small script. The last one says that the other computer is connected.
  `docs/agents.md` has the steps by hand. The tab lists each computer that spoke and when it was last heard, with
  **Remove** to shut it out and **Allow** to let it in again.
- **Hold replies**: replies are kept while you are busy or away. A click on the tray icon now holds, and the next click
  plays. **Hold replies** in the tray menu and on the tab **Playback** of the setup window does the same. A click no
  longer turns Talkback off: for that, right-click the icon and untick **Agent Talkback**, or use **Talkback Voice** on
  that tab. While it holds, the icon is two mint bars, and pointing at it shows how many replies wait. When it ends you
  hear what waited, one reply after another: first what needs you, then the others in the order they arrived. All of it
  is kept in memory only, so a restart loses it. `docs/settings.md` has the rules.
- **Skip summaries** on the tab **Playback** of the setup window, under **Hold replies**: you hear only what an agent
  needs from you, or that it is done. It is off until you switch it on, and is `skip_summaries` in `settings.json`.

### Changed
- The setup window has four tabs: **Voices**, **Playback**, **Agents** and **General**. Every setting is still there and
  does the same. All tabs have one window size, and the window now fits on a small screen. Ctrl+Tab goes to the next tab.
  **Agents** holds the list of your agents, which had a window of its own (**Voices by Agent**), and an agent that speaks
  for the first time appears in it at once. **General** holds what is about this PC and your other computers.
- What needs you is spoken first: an agent that waits for you, then a reply that asks you something (its `From you:` part),
  then everything else. The reply that is playing still finishes.
- Each agent waits with only its latest reply or notice: a newer one replaces the one you have not heard yet. Agents
  that work in the same folder count as one agent. `docs/settings.md` has the rules under **What is spoken first**.

### Fixed
- A long reply on one line, such as minified JSON, is heard once, and its agent goes on at once. It could be heard several
  times.
- **Hold replies** also keeps the reply that is still being made: no more of it is sent to your voice provider, and you
  hear it when you let go. It was spoken in full while Talkback held.
- No more silence of many seconds between two replies: the next one is made ready while the one before it is spoken.
- Updating with the install line no longer says it downloads the voice (about 72 MB) when the voice is already on your PC.
- On another computer, a `settings.json` that `send.py` cannot read no longer holds your agent up or starts anything, and
  one written by PowerShell's `>` (UTF-16) is read.
- Talkback starts when `settings.json` holds something other than settings, such as `[]`: it keeps that file as
  `settings.bad.json` and uses the built-in settings, as it does for any broken file.
- An agent that asked for permission and then finished with only "Done." or code is no longer announced as waiting for
  you.
- Turning Talkback off or on, or holding replies, works also at the moment another program reads `settings.json`. The change
  could stay out of the file, and the tray icon kept showing the old state.
- A broken `settings.json` is kept also when an older `settings.bad.json` cannot be written over. It then gets a name of
  its own, which the log says.
- Switching speaking off now throws away the replies that were waiting. Off and quickly on again could still speak them.
- Many agents that reply at the same moment on a busy PC all get through. Talkback could refuse some of them.
- The setup window no longer says at times that Talkback is not running while it is: an answer of Talkback could get lost.
- An agent's name is said once, also when its reply begins with it, as in "Talkback - The audit is done."
- A reply that needs you is known as one also when `In short:` and `From you:` stand on one line or are not bold. It
  waited behind finished replies.
- `talkback.log` no longer loses a line when two things happen at the same moment.

## [0.7.0] - 2026-12-22

### Added
- **Phonon (on your PC)**: a voice that runs on your computer, with no key, 30 English voices to choose from, and sound
  that starts while the rest of the reply is still being made. A new install has it first in the voice order. Its
  files (about 72 MB, all 30 voices) are downloaded once into `voice/` in the Talkback folder, by the installer, and
  then it needs no network. This adds the packages `ptts` and `sounddevice`.
- `talkback.log` says how long after a reply arrived the first sound came.
- A provider that turns a key down (401, 402 or 403: a wrong key, or no credit) is left alone for an hour. Saving a new
  key in the setup window makes Talkback try it at once.
- Text in backticks is read out (a long path as its last part), and names like `snake_case_name` keep their
  underscores.
- Hear when an agent waits for you: a short chime, then `<folder name> is waiting for you.` `docs/agents.md` has
  the hook for Claude Code, Codex, Grok Build and Hermes Agent (Cursor has none). `"waiting_sound": false` in `settings.json` turns it off.
- Install or update on Windows by pasting one line into PowerShell. It gets Python if you have none, starts Talkback and speaks a first reply that says what to do next.
- **Volume** in the setup window and the tray: how loud Talkback speaks, apart from the Windows volume.
- Other apps go quieter while Talkback speaks and come back after (**Other sounds while speaking**, 30% by default,
  100% leaves them alone). If Talkback stops in the middle of a reply, it puts their volume back at its next start.
  This adds the package `pycaw`.
- `talkback.log` shows how long a reply waited in the queue and how many requests it took.
- Talkback says the agent's name, the one shown in bold in **Voices by Agent**, before each of its replies. Switch
  **Reads Agent Names before talkback** off in **Voices by Agent** if you prefer the reply alone.
- A provider can hold more than one key (**Edit**, **+ Add key**). Talkback takes them in turn, and a key that gets
  "too many requests" rests while the others carry on. Please note your provider's terms of use on multiple keys.
- Voices are picked from a list wherever there is one: OpenRouter and Cartesia lists are read from the provider each
  time, so new voices appear by themselves. A model without a list takes one voice id. **Retry** shows when a list
  cannot be read, and **Test** says when a voice did not speak.

### Changed
- Codex is connected with its `Stop` hook. The old `notify` line still works; remove it when you add the hook, or replies
  are spoken twice.
- After an update, starting Talkback or opening the setup window closes the older Talkback that is still running and
  puts the new one in its place.
- **Test** in the setup window speaks from the window itself, so it also works for a model you have not saved yet.
- The setup window's provider table is now the voice order. A reply tries the providers from the top, and the arrows
  under **Priority** move a row. The primary voice, the backup voice and **Set as primary** are gone. After the update
  your old primary is at the top and the others keep their order.
- Phonon's row moves like the others and has a switch that turns it on or off.
- Saving a provider's first key moves it to the top of the voice order. A later key leaves the order alone.
- Talkback reads up to 7 providers. It used to read 6, so a full list still has room for Phonon.
- A provider without a key shows **(no key)** after its name, and **Add key** instead of **Edit**.
- A provider's model in use is listed first, in **Edit** and in **Change**.
- The tray's **Primary Voice** menu is now **Voice** and lists Phonon too. Picking a voice moves its provider to
  the top.
- The tray's **Interrupt current** is now **Skip current**: the reply being spoken stops and the next one in line plays. F9 does the same.
- Each agent folder keeps a voice of its own for every voice set, given out so that as few folders as possible share
  one. Every provider uses it, so your folders still sound different when the top one fails. Your folders get a new
  voice once after the update.
- At the providers after its choice, a Custom folder speaks in its own given voice, not their default.
- Requests to one provider go one at a time, at least 1.5 s apart. A long reply split into pieces no longer sends
  them all at once.
- A provider that answers "too many requests" rests for the time it asks for (Gemini's daily limit: until the
  daily reset) and is skipped without a request until then.
- When one voice set of a provider is resting or fails, its other sets are tried before the next provider (Gemini
  Flash-Lite has its own daily count).
- `talkback.log` says why a provider rests after "too many requests" (its wait or Google's quota name).
- **Voices by Agent** shows a folder's own name in bold with its parent folder under it, both cut in the middle to
  fit; point at a row to see the whole folder.

### Fixed
- Talkback needs Python 3.11 or newer, because its icon package does. The installer now gets a newer Python when it finds
  only 3.10.
- A change saved in the setup window no longer undoes what Talkback wrote a moment before (a folder's new voice or a
  new folder).

### Removed
- The free Microsoft Edge voice, **Free (for Windows)**, and the package `edge-tts`. After the update Phonon stands in
  its place in your voice order, on or off as it was. A folder that had a Microsoft voice gets a Phonon one.

## [0.5.0] - 2026-11-29

### Added
- Switch an agent folder off: in **Voices by Agent**, each folder has an **Active** switch. While it is off, the
  folder's replies are logged as not spoken and no voice provider is called. Its voice choice stays.
- One way to keep a helper quiet, for any agent: start it with `TALKBACK_QUIET=1`, or create an empty file named after
  its session id in `%USERPROFILE%\.talkback\quiet`.
- The README has **Set up your agents** (tell your agent to set up Talkback, and it asks which agents should speak) and
  **Choose which agents speak**.

### Changed
- An agent setting Talkback up now asks you which agents should speak, keeps their helpers quiet, puts the
  `**In short:**` reply format in their instructions and tests the result.
- The switch for a folder's own voice in **Voices by Agent** is now labelled **Custom**.
- `talkback.log` names a folder in one case: the line for a reply dropped because that folder is switched off.

### Removed
- Talkback no longer finds Claude Code helpers by itself, and no longer reads Claude Code's job files or the
  `%USERPROFILE%\.cchelper` markers. If you relied on this, your background sessions (`claude --bg`) and helpers are
  spoken until you keep them quiet in one of the two new ways.

## [0.4.4] - 2026-11-29

### Added
- Any agent can hand over its reply: plain text on stdin, the usual JSON field names in any spelling
  (`lastAssistantMessage` and `last_assistant_message` are one name), Cursor's `text`, or any field named with
  `--field`. The README has hooks for Cursor and Grok Build, and steps for an agent that sets itself up.

## [0.4.3] - 2026-11-29

### Added
- Gemini is a provider, with the Flash and Flash-Lite speech models and 30 voices each. Paste a key from Google AI
  Studio in the setup window, then click **Set as primary** to hear it first. On Google's free tier, Google may use the
  text to improve its products. Your `settings.json` gets Gemini once, if it has fewer than 6 providers and no Gemini
  of its own.

### Changed
- Talkback reads up to 6 providers. It used to read 5.

## [0.4.2] - 2026-11-29

### Changed
- The speaking switch stays as you left it after a restart. It used to come back on.

## [0.4.1] - 2026-11-28

### Changed
- When a voice fails, `talkback.log` now gives the kind of error and any HTTP status (`HTTPError 401`), not the
  error's message. Talkback's own messages are still logged in full, such as a Cartesia voice name it cannot find.
- Talkback no longer follows a redirect from a speech provider. If a provider or an endpoint you added answers with
  one, the log shows its status and the next voice is tried. Enter the address it redirects to.
- A key must be one line of plain ASCII text. Any other key counts as not set, and the setup window refuses to save it.
- A long `source` or voice name is shortened in the log.

### Fixed
- Security: a key that could not be sent, such as one in a file with a second line, could be written to `talkback.log`.
  If you ever had a key like that, delete `talkback.log` and `talkback.log.old` and replace the key with your provider.
- A key file that starts with a byte order mark now works.
- Security: a provider's redirect could send your key to another address.
- Security: parts of a reply, or a whole reply with its characters escaped, could reach the log inside an error.
- Security: a request with a negative length got past the 100 KB limit.
- Security: a curly quote in a folder's name could make part of that path run as a PowerShell command when Talkback
  was started or a shortcut was written or removed.
- Security: a program on your machine could write extra lines into the log.

## [0.4.0] - 2026-11-27

### Added
- Each agent folder can have its own voice. The first time `send.py` sends from a folder, it writes
  `.talkback.json` there (a random id and the folder's name). **Voices by Agent** in the setup window lists the
  folders you have heard. With a folder's switch off, it gets an automatic voice picked from your primary provider's
  voices. Switch it on to choose the provider, model and voice yourself. Plain HTTP replies can send a `talker` to do
  the same. If you keep your projects in git, you can commit the file or add it to `.gitignore`.
- A provider can hold several voice models. **Edit** on a provider now lists its **Models**, with **+ Add model**, and
  **Edit** and **Remove** on each one, all on the same endpoint and key. For example, you can have Fish Audio beside
  HeyGen on OpenRouter. The provider table shows `+1` for each extra model, and **Change** has a tab for each.
- A `cartesia` engine for Cartesia's own speech endpoint. You add it in `settings.json`.

### Changed
- **Change** shows voices as tiles, three to a line, each with its own **Test** strip. Click a tile to use that voice;
  the one in use is tinted and ticked.
- `send.py` starts Talkback with the Python that Talkback last ran on, so after the first start your hook can use any
  Python.
- Claude Code background sessions (`claude --bg`) are never spoken. Neither are helper sessions in a terminal that are
  marked with a file in `%USERPROFILE%\.cchelper`.
- The setup window, its dialogs and messages are reworded in plainer English. The test line now says "Testing
  Talkback in Guy's voice."
- `settings.json` now keeps `talkers` (your agent folders) and `pythonw`. `GET /status` leaves both out.

### Fixed
- The free Microsoft voice sometimes returned no audio, so a reply went unspoken or moved on to the next provider.
  Talkback now tries it a second time.

## [0.3.0] - 2026-11-13

### Added
- **Desktop shortcut** is a third switch in the console: it puts **Agent Talkback** on the desktop, and
  switching it off deletes the shortcut again.

## [0.2.0] - 2026-11-12
The first public release.

### Added
- `send.py` reads Codex's `notify` call, which passes the reply as a JSON argument (`last-assistant-message`),
  and Hermes Agent's `post_llm_call` shell hook (`extra.assistant_response`). README has copy-paste setups for
  Claude Code, Codex and Hermes Agent.
- The app mark is the chevron from the Alts Agency mark: its own path, with the lockup's
  `\` stroke left out so the chevron reads as a play sign, drawn white on black at 4x and scaled down. The tray, the
  window, the taskbar and every generated asset use it.
- The console keeps Windows' own black and white. Alts Agency's green (`#2E6B60` in light, `#8FCFC2` in dark) is only
  an accent: the website link, the primary voice's name, a saved key's `Set`, a focused input, a switch that is on, and
  the tint behind the voice in use.
- The voice list scrolls with a slim rounded thumb that appears only when there is something to scroll, instead of the
  Windows scrollbar with its arrows and trough.
- A voice row is now a long box plus **Test** on its right: clicking the box chooses the voice, **Test** only speaks
  that voice for that one line (the program copies the set for it) and never changes what speaks next. The chosen row
  says `(Primary)` or `(Backup)` in the accent colour.
- The tray menu is rebuilt to match the system: `Agent Talkback` with a tick while it speaks (a click switches it on
  or off) and `Running` / `Not running` under it, then `Primary Voice`, `Open console`, then `Interrupt current`,
  `Reload settings`, then `Quit`. The provider and the voice in use are ticked at every level, so the active voice is
  visible from the top, and the menu itself is dark on a dark Windows.
- Microsoft's voice is out of the tray menu: the backup voice is chosen in the console, because a reply falling back
  to it is not a choice.
- The console's two switches are stacked in one card under the providers, with the alts.agency link at the top right,
  and the taskbar shows the project's icon instead of Python's.
- Starting Agent Talkback while it is already running now says so — the second copy points at the tray icon instead of
  disappearing without a word. A copy started by `send.py` stays quiet (`--quiet`), so an agent's reply never waits on
  a message box.
- Two copies can no longer share the port. On Windows a second copy bound the same port anyway (`HTTPServer` sets
  `SO_REUSEADDR`, and Windows allows the duplicate), which is how two tray icons could run and split the replies
  between them. The program now asks `/status` before binding and refuses to share the port at all.
- **Talkback Voice** is a switch at the top right, where the "Running · voice on" pill used to sit, with the
  alts.agency link under it: it turns speaking on and off like the tray icon does, and the tray repaints itself to
  match (`POST /enabled`). The pill is gone.
- The window has a fixed size now: it cannot be resized.
- In the provider table only the buttons are clickable — **Set as primary** and **Edit** both use the same bordered
  button as **Change** above — and a row no longer lights up under the pointer.
- New words: "Your agent will use this model first, if available." under Primary voice, and the longer Microsoft
  Edge note under Backup voice (takes over when the primary fails, needs Microsoft's servers, no key required).
- The program is **Agent Talkback**: window, title bar, tray tooltip and tray menu say so, the window's subtitle says
  what it is, and **alts.agency ↗** at the very bottom opens https://alts.agency.
- Providers are listed alphabetically and exactly one is primary: it says **(Primary)** next to its name, and every
  other row has **Set as primary**. Dragging rows is gone — the order the window showed was never the order that
  decided who spoke.
- **Start with Windows** is a switch in a card of its own instead of a checkbox from 1995.
- The tray menu is segmented into the name, the voice controls, the actions and Quit. **Stop current reply** is now
  **Interrupt current**, and **Open Talkback** is **Open Agent Talkback**.
- Gone from the bottom of the window: "All packages installed", "Settings saved · keys in secrets/ · port 47800".
  That line now speaks only when something is wrong or a package is missing.
- Every table is one grid for its head and its rows, so `Provider`, `Model` and `Key` sit exactly above the words
  under them.
- `console.py`: the setup window, now a real application window: light or dark following Windows, two voice lines
  (**Primary voice** and **Backup voice**: Microsoft Edge's engine, free and keyless, which takes over when the primary
  one fails) and a `Provider | Model | Key` table. The free Windows voice used to have its own table below the
  providers as well; it says everything the backup line says, so it is gone.
  A provider is edited in one dialog (name, endpoint, model, voice, key, request limit) and **+ Add provider**
  creates one, so nothing needs to be typed into `settings.json`. `Open Agent Talkback` in the tray opens the same window,
  and a change reaches the running program at once.
- Picking a voice opens the full list with **Test** beside every row; for the secondary voice that is all 322 of
  Microsoft's voices, filterable by name or language. A test speaks that voice alone (`only` on `POST /say`), and
  says so plainly when speaking is switched off or Talkback is not running.
- `secrets/`: every key now lives here, one file per source named after its id (`openrouter.local`, `groq.local`).
  The folder is gitignored except its README, so a clone has no keys and a key never reaches `settings.json`,
  `talkback.log` or the status page.
- `requirements.txt`: the three packages, pinned, installed by the console's `Install packages` or by pip.
- `POST /reload`: makes a running program read `settings.json` again, which is how the console and the tray agree.
- `STYLE.md`: the project's voice, code rules, data formats and mark.
- `SECURITY.md`: trust model, release guarantees and how to report a problem.
- `assets/`: the 7×7 dot-matrix mark as SVG, 16/32/256 px PNG, a multi-size `.ico` and a GitHub social preview,
  generated by `tools/build_assets.py` from the tray's own geometry.
- `tests/`: the spoken-words contract as golden fixtures plus pure-function tests, run with
  `python -m unittest discover -s tests -v`.

### Changed
- A source's shipped `key` is `file:secrets/<id>.local`; an absolute path or `env:NAME` still works, and
  `adopt_key()` copies a key kept elsewhere into `secrets/` in one step.
- Voices have three layers in `settings.json` (version 3) and in the tray: a source (endpoint and key), its voice sets
  (one model each) and the voices in a set. The tray reads `Voice > Free (for Windows) > Microsoft Edge > Guy`
  and gained `Reload settings`; sources are tried in list order.
- The tray menu now reads `Voice On/Off > On | Off`, `Voice`, `Open Talkback`, `Stop current reply`,
  `Reload settings`, `Quit`, and voices are named as they are spoken (`Guy`, not `en-US-GuyNeural`).
- The secondary voice is always the fallback right after the primary one: if the primary fails, the free Windows
  voice speaks before any other keyed provider.
- Any OpenAI-compatible `/audio/speech` endpoint works, so another provider is a settings row rather than code, and one
  key can speak several models by holding several voice sets.
- Groq's 200-character limit is a `request_limit` on its voice set, so a limit is only ever applied to the model that
  has it; longer text is split and fetched in parallel.
- A source with no key is skipped instead of failing the reply, and the tray marks it `(no key)`.
- A shipped build carries at most 5 sources; `MAX_SOURCES` raises it.
- A version 1 or 2 `settings.json` is upgraded on start, keeping the chosen voices and key files.
- Microsoft's shipped source is labelled `Free (for Windows)`, its voice set `Microsoft Edge`; an older
  `Default (Free)` is renamed on load.

### Fixed
- The provider table no longer flashes white every couple of seconds: it is redrawn only when something in it changed.
- The two switches move as soon as they are clicked; the slow part (writing the login shortcut, telling the running
  program) happens on a thread and reports back, instead of holding the window for about a second.
- Testing a Microsoft voice now makes a sound: edge-tts answers in MP3 and the file was named `.wav`, so Windows opened
  it as a wave file and played nothing. The suffix now follows the bytes.
- The backup list shows only Microsoft's English (`en-`) voices, sorted by name, and the voice in use is marked where it
  sits instead of being lifted to the top of either list.
- Every input box is built by one `entry_box()` with one height, so a dialog's fields line up.
- The local server now refuses a foreign `Host` or `Origin`, reads `application/json` only, caps a request at 100 KB
  and answers `429` once 24 replies are waiting, so a web page cannot make the machine speak.
- `GET /status` names each key `file`, `env` or `missing` instead of its path. `settings.json` is written through a
  staging file, and an unreadable one is kept as `settings.bad.json` instead of being overwritten.
- Speech audio goes into this process's own temporary folder under a fresh name, not a predictable file in `%TEMP%`.
- `send.py` starts the program with PowerShell's `-EncodedCommand`, so no path is ever pasted into a command string.
- Buttons no longer flash when they are clicked: no outline and no pressed colour, just the hand pointer.
- Minimising the console works again (it used to jump straight back out of the taskbar).
- **Talkback Voice** at the top kept showing the state from when the window opened; it now follows the tray every
  two seconds.
- OpenRouter's HeyGen Voice refused every request (`400`, it speaks only `pcm`, not `wav`), so every reply fell back
  to Microsoft. A voice set can now name its `format` (`pcm`/`wav`, default `wav`), the shipped HeyGen set says `pcm`,
  and a provider that refuses the format is asked again the other way once.
- Prices are spoken after the number: "5 euros", not "euros 5".

### Security
- `Pillow` is pinned to 13.0.0. 12.3.0 had 40 known advisories (`pip-audit`).

## [0.1.0] - 2026-11-05 (not published)
### Added
- Speaks an agent reply from the `**In short:**` and `**From you:**` paragraphs; without that header, a short reply
  whole, otherwise its first sentence or two.
- Tray icon: 7×7 dot-matrix Play/Pause. Left-click toggles speaking, right-click opens voices and Stop.
- Voices: HeyGen Voice Turbo through OpenRouter, Groq Orpheus, Microsoft neural as the free backup.
- `send.py` for agent hooks; starts Talkback through WMI when it is not running.
- Starts at login from the Startup folder.

---
Made by Max Tiong ([github.com/mkraeborn](https://github.com/mkraeborn)) and Alts Agency
([alts.agency](https://alts.agency)).
