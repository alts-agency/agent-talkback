# Talkback console window (`console.py`): internals
For developers who change the window or the tray. How to use them: `../README.md`.

`console.py` is the setup window (tkinter, no new dependency, standard-library widgets painted with the palette in
`LIGHT`/`DARK`; `windows_is_dark()` reads `AppsUseLightTheme`, `dark_title_bar()` asks DWM for a matching title bar).
The window is Windows' own black and white: `LIGHT`/`DARK` are neutral greys, and Alts Agency's green is only ever an
accent: the website link, a saved key's `Set`, a focused input, a switch that is on, and
`accent_soft` behind the voice in use (`#2E6B60` on light, `#8FCFC2` on dark). Contrast is checked against the card, the
background and that tint, so a palette change is a contrast check first and a colour second. Every input is built by
`entry_box()` with `ENTRY_PAD`, which is what keeps the fields in one dialog the same height.
It shows the same layers the tray does, as content rather than menus: the **Voice order** table, one row per source in
`settings["sources"]` order (`provider_rows()`), Phonon among them. Nothing is edited inline: **Edit** (keyed
sources, `talkback.KEYED`) opens `ProviderDialog` (name, endpoint, API keys (masked) and the models), and **Change**
opens `VoiceDialog`: the source's voices as tiles, `TILES_ACROSS`
(3) to a line, each tile one outlined box in two parts, the voice above and a **Test** strip below a dividing line.
Clicking a tile calls `set_voice()`, which leaves the order alone; the tile in use sits on `accent_soft` with an accent
outline and a tick. The list scrolls on `Scroll`'s own thumb (a rounded pill on a small canvas, with no arrows or
trough).

**`VoicePanel`** is that grid, and the only place a voice is chosen: `VoiceDialog`, `ModelDialog` and Add provider hold
one. `voice_kind()` says where a model's voices come from: `fixed` (`shipped_voices()`:
Gemini, Groq's Orpheus, Phonon), `openrouter` (the address's host is `openrouter.ai`) or `cartesia` (`fetch_voices()`, each
time, nothing cached), else `typed`: one **Voice id** box, as for an OpenRouter model without `supported_voices`. A
fetch runs on a thread and comes back through the panel's queue (`wait_for()`, `drain()`), so Tk is only touched from
the main thread; a failed one shows the saved voices and **Retry**. `kept_voices()` decides what is written to the set's
`voices`, which the agent folders are given voices from: the list just read, or past `MAX_LISTED` (150) only the saved
ones still listed; a typed model holds exactly its one id, `given_voice()` then hands out nothing and a **Custom** voice
on it follows a new id. The filter box shows from `FILTER_FROM` voices. **Test** picks nothing and does not go through
the running program: `try_voice()` asks the provider from the window's own process, so a model not saved yet can be
tried and a refusal can be said. `refusal_words()` turns it into one of two fixed lines (`REFERENCE_MISSING` for a 400
holding "Reference not found", else `DID_NOT_SPEAK`); the provider's words are never shown or logged.

With two or more voice sets a keyed provider's voice dialog has tabs over the tiles (`model_tabs()`: `Model 1`,
`Model 2`, the shown one bold and underlined, the set in use first, the shown model's id on a muted line under them) and
`saved_voices()` gives a set's voices in settings' order, each once; it opens on the set in use. With one set there are
no tabs. Phonon's **Test** speaks on this PC through the same `speech()` call the program uses, with no key; it fetches
`voice/` first when files are missing. It edits the same `settings.json` the tray
reads and asks the running program to reload. The window sizes itself to its content (`fit()`), so another provider is
not cut off.

**API keys** in Edit provider (`_keys()`, `add_key()`): one masked field per key from `key_slots()`. A saved key's field
holds stand-in dots (`SAVED_KEY`), never the key; focusing clears them, leaving the field empty brings them back, and
`typed_keys()` reads them as nothing typed. **Remove** shows while there are two or more rows, and so does
`TERMS_NOTE`. Files are written and deleted on **Save** (`talkback.save_keys()`). The Key column says `2 keys` for
more than one. Add provider keeps its single key field.

**Voice order** (`_provider_table()`, `_provider_row()`): rows are frames `place`d at `ORDER_ROW` steps, and the head
and every row put their cells at the same `ORDER_COLUMNS` pixel positions, so columns line up by construction; a long
model id is cut in the middle (`middle_cut()`). The arrows under **Priority** call `move_provider()`:
`Settings.move_source()` writes the order, `_slide()` moves each row from where it is to its place in `SLIDE_SECONDS`
(`slid()`, eased out; a click during a slide starts from there) and the program is told on a thread. It does not call
`save_and_reload()`, which can block for a second and redraws. Every row has arrows; Phonon's has a `Switch` where the
others have a button, written by `switch_source()`. `arrow_states()` greys the top row's up and the bottom row's down. A source without a
key shows `name_words()` (muted, "(no key)"), an empty Key cell and `edit_words()` "Add key". `_provider_table()` keeps
a signature of what the rows show: the same rows in another order (a tray pick) slide, any other change draws the table
again. `with_new()` puts an added provider on top when it can speak, and saving a provider's first key moves it there too
(a later key does not). The Model column is `model_words()`: the model in
use (Phonon's set name), then ` +1`, ` +2`. A provider's models live in its Edit dialog: under name, endpoint and
keys, a **Models** head with **+ Add model** and a table (the shared `table()`), one row per set: `Model 1`, the model
id, its voice, **Edit**, and **Remove** unless it is the last; the set in use is the first row. The dialog edits a
working copy (`work`), so nothing reaches `settings.json` before **Save**. `ModelDialog` (model, its `VoicePanel`,
limit; as tall as what it holds) adds through `with_model()` (set named by `set_name_for()`: `s2.1-pro-free`, then ` 2`;
`voices` = the panel's list, else [voice]; the format of the set in use copied; refuses an empty model or voice, a model
the provider already has, and `MAX_SETS`) and edits through `edited_model()`, which renames the set after a changed
model and moves `set` with it; `without_model()` removes one and hands `set` to the first that is left. Add provider
keeps one form, its `VoicePanel` under the model. Only the buttons in a table act: rows do not open, do not light up
under the pointer and do not drag. `Switch` is the painted canvas, stacked in one card under the providers
(`_switch_row()`): **Talkback Voice** (`toggle_speaking()` writes `settings["enabled"]`, then `set_speaking()` posts
`/enabled` so the program and its tray agree), **Start with Windows** (`set_startup()`) and **Desktop shortcut**
(`set_desktop()`), both snapping back when the shortcut could not be written. The desktop is the one Windows reports
(`desktop_link()` reads the shell's own folder), so a desktop moved to OneDrive is still found; the shortcut points at
`console.py`. The window is `resizable(False, False)`: fixed size, and minimising is left alone.
`SetCurrentProcessExplicitAppUserModelID`, `iconbitmap(default=…)` and `iconphoto(True, …)` make the taskbar show the
project's icon instead of Python's. `button()` draws no outline and does not change background when pressed
(`takefocus=0`), so nothing flashes; the hand pointer is the whole affordance. The `WEBSITE` link sits at the top right
of the header, and the line at the bottom appears only when a problem or a missing package needs saying. All three
switches move the moment they are clicked and do the slow part on a thread (`set_startup()` runs PowerShell,
`set_speaking()` is an HTTP call), reporting through `results`, which `drain()` empties on the main thread.
`_provider_table()` keeps a signature of what it drew and skips the redraw when nothing changed, because redrawing the
table was the white flash every couple of seconds.

**Voices by Agent** is the first row of the bottom card, above **Talkback Voice** (`_card_row()`, with a **Change**
button); it opens `TalkersDialog`: one row per talker from `talker_rows()`, the last heard first. The folder hint (the
name only when there is none) is split at the last `/`: the folder's own name in bold (`talkback.shown_name()`, what a
reply is announced with), its parent in small grey text under it when there is a parent; each line is cut in the middle
with `middle_cut()` to 190px, and pointing at the row shows the full hint in a tooltip when either line was cut. Each
row also has a `Menubutton` and two switches, each named under it (`_captioned_switch()`): **Custom** and, at the right
edge, **Active**. Active off writes `speaks: false`, greys the own name and the button (the parent line stays muted),
and leaves the custom voice as it is; what Talkback then does is under "What is spoken" in `ARCHITECTURE.md`. With
Custom off, the button is disabled and names the automatic voice. On starts from that voice (`automatic_choice()`). The
menu is built from `talkback.voice_menu()`, the data behind the tray's menu, as provider, model, voice, with a tick on
the voice in use (the voice level only). It takes the palette's colours: `follow_system_theme()` does nothing for a Tk
menu. Windows draws its frame and the submenu arrows, which stay light and faint in dark mode. A chosen voice that is
gone shows a warning line. Changes go through `Settings.set_talker()` and `save_and_reload()`; only that row is redrawn.
At the top of the dialog, above the scrolling rows, one `_switch_row()` writes `say_names` through `_save_and_reload()`;
its switch sits over the rows' **Active** column. An open dialog does not show a folder heard after it opened.

## Tray (`talkback.py`)
The tray icon runs on the main thread (pystray). Left-clicking it switches speaking on or off (`default=True`).
Right-clicking opens `Agent Talkback` (ticked while it speaks; a click switches it) with `Running` or `Not running`
under it, then `Voice >` a provider > a voice set > its voices, then `Open console`, then
`Skip current` and `Reload settings`, then `Quit`, with `pystray.Menu.SEPARATOR` between the segments.
`tray_menu()` hands pystray a generator, so the words and the ticks are made when the menu opens, not once at
startup. That keeps the status line current. Providers and sets carry `checked=` too, so the tick shows the voice in
use from the top down. The ticked provider is `first_source()`: the highest in the order with what it needs.
`voice_menu()` lists every source in order, Phonon among them; Voices by Agent's Custom menu is built from it too.
`follow_system_theme()` calls `uxtheme` ordinals 135 and 104 so the native menu turns dark on a dark Windows.

The icon is `icon_image()`: the Alts Agency chevron (`BRAND_PATH`, parsed by `chevron_points()`), white on black, with
the lockup's `\` stroke left out because the chevron alone reads as a play sign. It turns grey while Talkback Voice is
off, and `tools/build_assets.py` draws `assets/` from the same path and colours.

Picking a voice writes that source's `set` and that set's `voice` and moves the source to the top (`pick_voice`).
`enabled` starts as `True`. Voices are labelled with `voice_name()` (`en-US-GuyNeural` is `Guy`). `Open console` starts
`console.py` as a separate process, so the tray keeps running while it is open. `main()` hands `make_handler` a repaint
built from the `wake` list that `tray()` fills, which is how `POST /enabled` from the console moves the icon and menu.
