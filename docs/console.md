# Talkback console window (`console.py`): internals
For developers who change the window or the tray. How to use them: [the setup window](settings.md#the-setup-window)
and [the tray icon](settings.md#the-tray-icon).

`console.py` is the setup window (tkinter, no new dependency, standard-library widgets painted with the palette in
`LIGHT`/`DARK`; `windows_is_dark()` reads `AppsUseLightTheme`, `dark_title_bar()` asks DWM for a matching title bar).
The window is Windows' own black and white: `LIGHT`/`DARK` are neutral greys, and Alts Agency's green is only ever an
accent: the website link, a saved key's `Set`, a focused input, a switch that is on, and `accent_soft` behind the voice
in use and behind a problem with **Tailscale devices** (`#2E6B60` on light, `#8FCFC2` on dark). Contrast is checked
against the card, the background and that tint, so a palette change is a contrast check first and a colour second. Every
input is built by `entry_box()` with `ENTRY_PAD`, which is what keeps the fields in one dialog the same height.

**Tabs.** `_build()` makes three parts: `top` (the title, the `WEBSITE` link and the bar with `TABS`), `scroller`, and
`bottom`, the line for a problem or a missing package. `top` and `bottom` do not scroll and are there on every tab. The
four pages (`pages`) are built once in the body of `scroller`, and `open_tab()` packs one of them. The others keep their
widgets, and `refresh()`, `watch()` and the `show_…()` methods set those unseen. `open_tab()` looks once more before the
page is seen, because the last round of `watch()` can be 2 s old: at `settings.json` for every tab (`read_again()`), at
the running program for **Playback** (`show_playback()`), and at `door.json` and `devices.json` for **General**
(`show_devices()`). Only the list of agents waits until its tab is open.

| Tab | Built by | What stands there |
|---|---|---|
| **Voices** | `_voices_page()` | **Voice order** with **+ Add provider** |
| **Playback** | `_playback_page()` | **Talkback Voice**, **Hold replies**, **Skip summaries**; **Volume**, **Other sounds while speaking** |
| **Agents** | `_agents_page()` | **Reads Agent Names before talkback**; the list of agents (`AgentList`) |
| **General** | `_general_page()` | **This PC**: **Start with Windows**, **Desktop shortcut**; **Your other computers** with **+ Add a computer**: **Tailscale devices** and a row for each computer |

Each name keeps the room its bold form needs (`_tab_bar()`), so opening a tab moves none of the four.
A click gives a tab the focus, which its ring shows. Left and Right (`tab_beside()`) stop at the ends; Ctrl+Tab and
Ctrl+Shift+Tab (`next_tab()`) go round them, and return `"break"`, because Tk's own Tab would move the focus too. The Tab
key reaches only the open tab. A row without a line under its name has no label packed there (`_say_under()`).

**Voices** shows the same layers the tray does, as content rather than menus: the **Voice order** table, one row per source in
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
reads and asks the running program to reload.

**Size and place.** `fit()` makes the window as high as its tallest page and at least 560 px, but never higher than the
screen less 120 px; then the open tab scrolls, or on **Agents** the list gets shorter. One size serves all tabs, so opening one changes neither the size nor the
place. The line under **Hold replies** comes and goes, so its room is always counted. `Scroll` ignores the wheel while
everything fits: Tk would move content that is shorter than its canvas. It runs after every spoken reply, so it leaves the window where you put
it. `work_area()` asks Windows for the screen without the taskbar, on the monitor the window stands on, so a window on a
second monitor is measured against that one and stays there. The position is set in two cases only:

- Once, at opening (`open_inside()`): a window that Windows placed partly outside the work area is moved inside it.
- When `fit()` made the window higher and it now ends below the work area (`_moved_up()`): it goes up by what is
  missing, by no more than the height it gained and never past the top. It never goes sideways.

`place()` gives a position to Windows at once, for the dialogs too: Tk forgets one that still waits when another window
opens. A window that gets lower, keeps its height or is minimised gets no new position. `fit()` sets `minsize()` too:
without it Tk brings a window that is not `resizable()` back from the taskbar as a title bar alone.

Rows that are drawn again have no height for a moment, and a canvas whose content gets lower than its view goes up. So
`fit()` calls `Scroll.settle()`, which measures the page only once it is laid out: a scrolled tab stays where it was.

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
under the pointer and do not drag. `Switch` is the painted canvas in a row of a card
(`_switch_row()`): **Talkback Voice** (`toggle_speaking()` writes `settings["enabled"]`, then `set_speaking()` posts
`/enabled` so the program and its tray agree), **Start with Windows** (`set_startup()`) and **Desktop shortcut**
(`set_desktop()`), both snapping back when the shortcut could not be written. The desktop is the one Windows reports
(`desktop_link()` reads the shell's own folder), so a desktop moved to OneDrive is still found; the shortcut points at
`console.py`. The window is `resizable(False, False)`: no dragging it bigger, and minimising is left alone.
`SetCurrentProcessExplicitAppUserModelID`, `iconbitmap(default=…)` and `iconphoto(True, …)` make the taskbar show the
project's icon instead of Python's. `button()` draws no outline and does not change background when pressed
(`takefocus=0`), so nothing flashes; the hand pointer is the whole affordance. The `WEBSITE` link sits at the top right
of the header, and the line at the bottom appears only when a problem or a missing package needs saying. Those three
switches move the moment they are clicked and do the slow part on a thread (`set_startup()` runs PowerShell,
`set_speaking()` is an HTTP call), reporting through `results`, which `drain()` empties on the main thread.
`_provider_table()` keeps a signature of what it drew and skips the redraw when nothing changed, because redrawing the
table was the white flash every couple of seconds.

**Hold replies**, on **Playback** under **Talkback Voice**, writes `hold` (`toggle_hold()`) and posts `/hold` (`set_hold()`). Its words are
`HOLD_WORDS`, by state, and none while replies are spoken; `show_hold()` sets them with the switch, and calls `fit()` when they changed. `watch()` asks
`/status` once a round (`program_state()`), and `open_tab()` when **Playback** opens, for this row and **Talkback Voice**
together, and not while a click on one of the two is still on its way (`untold`). When nothing answers within
`CONNECT_PATIENCE`, no program is running. `_tell()` sends those clicks in their order, each on a thread that waits for the
one before. When the program refuses (`409`), does not know `/hold` (an older one that still runs, `404`) or gives no
answer, `hold_not_taken()` puts the row and the file back to what `/status` says; without a program the file decides.
While speaking is off the switch is pale and a click ends in `toggle_hold()`. The window's settings are a
`WindowSettings`: its `reload()` takes `enabled` and `hold` from the file too, where the program's `Settings` keeps its
own, so saving a slider never writes an old state over the tray's.

**Skip summaries**, under **Hold replies**, writes `skip_summaries` (`toggle_skip()`) through `_save_and_reload()`, and
moves at once. It has no request of its own and no other states: it works also while speaking is off or replies are
held. `refresh()` and each round of `watch()` set it to what the settings say.

**Tailscale devices**, on **General**, writes `tailscale_devices` (`toggle_devices()`) and nothing else: the
program opens the port and runs `tailscale serve` (`DevicesServer` in `talkback.py`). The window only asks
`tailnet.status()`, on a thread, when it opens, every `TAILNET_EVERY` ms, at each click that would switch on, and about
every 3 seconds (`STEPS_EVERY`) while **Add a computer** is open (`ask_tailnet()`). The answer comes back through `results`; the questions are
numbered, so an old answer never replaces a newer one. The switch moves only once Tailscale answered that it runs; off
is written at once. While Tailscale is not running and the switch is off, the switch is pale (`Switch.fade()`), but a
click still asks again. `show_devices()` draws what stands under the switch (`devices_panel`) only when it should show
something else, and then calls `fit()`:

| Tailscale | Switch | Under it |
|---|---|---|
| not answered yet | on or off | nothing |
| not running | on or off | what to do, on `accent_soft` (`_panel_line()`), with **Get Tailscale** |
| running | off | nothing |
| running | on | one line in `warn` on `accent_soft` while `door_is_shut()`, and a row for each device (`_device_row()`) |

The devices are in `devices.json`, by Tailscale ID, not in `settings.json`, whose unknown keys `GET /status` would
return. `device_lines()` makes their rows from the file and today's date, so `watch()` follows both; a file it cannot
read gives no rows and is left to the program. A name longer than `DEVICE_NAME_WIDTH` is cut in the middle, so the button
stays whole. **Remove** and **Allow** (`remove_device()`) change that one device through
`talkback.change_devices()`, which reads the file again. The program writes there too (`note_device()`), so both claim
`devices.json.tmp` first and take turns. The program reads the file at each request and needs no reload.

`door_is_shut()` reads `problem` in `door.json`, which the program writes; `watch()` looks at it every 2 s. A test
that builds a `Console` replaces `tailnet.command`, so it never runs the real program.

**+ Add a computer** stands beside the heading (`_section()`), whatever Tailscale says, and opens `ComputerDialog`: four
steps, each a number in a ring that becomes a tick, in any order. The first one without a tick stands out. `look()` runs
every `STEPS_EVERY` ms and asks Tailscale only when no question is open; `tailnet_answered()` calls `follow()` at each
answer, and `draw()` draws again only when something changed.

| Step | Its tick |
|---|---|
| 1 | while Tailscale runs |
| 2 | Tailscale lists a computer of this account (`Tailnet.computers`: no phone, no tag) that is not in `before`, or step 4 has its tick |
| 3 | after a click on its **Copy setup**, which puts `setup_text()` on the clipboard, with this PC's full name: Tailscale answers a bare address with 404 |
| 4 | `devices.json` has a device that is not in `before` |

`before` holds the ids that `devices.json` had when the dialog opened, or in the first list that could be read. While
Tailscale runs, `switch_on()` also switches **Tailscale devices** on, through `toggle_devices()`. It tries again until
the setting is on, and then leaves it alone until the dialog is opened again: the program switches it off when
`devices.json` is broken.

**Agents** has two cards. In the first, one `_switch_row()` writes `say_names` (`toggle_names()`) through
`_save_and_reload()`. In the second is the list, `AgentList`, a `Scroll` with one row per talker from `talker_rows()`,
the last heard first. The folder hint (the name only when there is none) is split at the last `/`: the folder's own
name in bold (`talkback.shown_name()`, what a reply is announced with), its parent in small grey text under it when
there is a parent; each line is cut in the middle with `middle_cut()` to 190px, and pointing at the row shows the full
hint in a tooltip when either line was cut. Each row also has a `Menubutton` and two switches, each named under it
(`_captioned_switch()`): **Custom** and, at the right edge, **Active**. Active off writes `speaks: false`, greys the own
name and the button (the parent line stays muted), and leaves the custom voice as it is; what Talkback then does is under
"What is spoken" in `ARCHITECTURE.md`. With Custom off, the button is disabled and names the automatic voice. On starts from that voice (`automatic_choice()`). The menu is built from
`talkback.voice_menu()`, the data behind the tray's menu, as provider, model, voice, with a tick on the voice in use
(the voice level only). It is filled each time it opens, so a voice added on **Voices** is in it. It takes the palette's
colours: `follow_system_theme()` does nothing for a Tk menu. Windows draws its frame and the submenu arrows, which stay
light and faint in dark mode. A chosen voice that is gone shows a warning line. Changes go through
`Settings.set_talker()` and `save_and_reload()`; a change to a folder that is no longer listed writes nothing, and its
row goes.

The program writes `settings.json` at every spoken reply, so the list is never drawn again as a whole: making its rows is
the slow part. `opened()` makes them when the tab is first opened, and sorts them again and goes to the top each time.
While the tab is open, `show_agents()` calls `follow()` at `refresh()` and at each round of `watch()`: rows are kept by
their id, only one that shows something else is touched, known rows keep their order and a new one goes on top. While it
is closed, nothing is drawn. `_arrange()` places the rows at fixed heights, as the voice order does. When the list is
scrolled down, it moves the view along with the first row that is whole in it, in the same step, so what comes, goes or
gets higher above does not put another row under the pointer. At the top, the view stays there and a new agent is seen.
In a minimised window Tk scrolls a canvas without moving what is in it, so each `Scroll` draws itself again when it
comes back (`back_in_sight()`).

The list is `AGENTS_HEIGHT` high. Where the screen is too low for that, `fit()` gives it what is left. The wheel
(`wheel()`) moves the list on this tab, and the page on the others.

## Tray (`talkback.py`)
The tray icon runs on the main thread (pystray). Left-clicking it (`click_()`, on the invisible `default=True` item)
holds, and lets go when it holds; while speaking is off it switches speaking on, and it never switches it off.
Right-clicking opens `Agent Talkback` (ticked while speaking is on; a click switches it) with `Hold replies` (ticked
while it holds, grey while speaking is off) and `Running` or `Not running` under it, then `Voice >` a provider > a
voice set > its voices, then `Open console`, then `Skip current` and `Reload settings`, then `Quit`, with
`pystray.Menu.SEPARATOR` between the segments. `tray_menu()` hands pystray a generator, and `make_menu_at_click()` has
the menu made from it at each right click, on the tray's own thread, so the words and the ticks are true as it opens.
pystray itself makes the menu in `update_menu()` and shows that one at a click; called from another thread, that would
destroy a menu that is open. So `update_menu()` does nothing here, and a change that comes from elsewhere has nothing
to call for the menu. Providers and sets carry `checked=` too, so the tick shows the voice in use from the top down.
The ticked provider is `first_source()`: the highest in the order with what it needs. `voice_menu()` lists every source
in order, Phonon among them; the voice menus on the tab **Agents** are built from it too. `follow_system_theme()` calls
`uxtheme` ordinals 135 and 104 so the native menu turns dark on a dark Windows.

The icon is `icon_image()`: the Alts Agency chevron (`BRAND_PATH`, parsed by `chevron_points()`), white on black, with
the lockup's `\` stroke left out because the chevron alone reads as a play sign. It turns grey while Talkback Voice is
off and into two mint bars (`holding=True`) while replies are held, and `tools/build_assets.py` draws `assets/` from
the same path and colours.

Picking a voice writes that source's `set` and that set's `voice` and moves the source to the top (`pick_voice`).
`enabled` starts as `True`. Voices are labelled with `voice_name()` (`en-US-GuyNeural` is `Guy`). `Open console` starts
`console.py` as a separate process, so the tray keeps running while it is open. `main()` hands `make_handler` a repaint
built from the `wake` list that `tray()` fills, which is how `POST /enabled` from the console and `POST /hold` move the
icon and its title. A parked arrival, from either server, calls `Speaker.on_held`, where `tray()` puts `retitle()`:
only the title, with the number held, is set then. Speaking is switched in one place, `Speaker.set_enabled()`, and Hold
in `Speaker.set_hold()`, whoever asks.
