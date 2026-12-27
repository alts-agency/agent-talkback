"""Agent Talkback's setup console: the one window a person needs.

    python console.py          (or  Open console  in the tray menu)

It has four tabs. Voices lists the providers in the order a reply tries them, the voice on this PC among them, with an
up and a down arrow on each row. It changes any row's voice, showing every voice as a tile with its own Test, and edits
a provider and its key. Playback says what is spoken and how loud, Agents gives each agent its voice, and General starts
Agent Talkback at login and lets agents on other computers speak here through Tailscale. The window links to the
project's website and uses Windows' light or dark mode, whichever Windows is in.

Every change is written to settings.json and the running program is asked to reload, so nothing restarts and the
tray never disagrees with this window.
"""
import base64
import copy
import ctypes
import datetime
import http.client
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
import webbrowser
from ctypes import wintypes
from importlib import util
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import send      # noqa: E402  its quoting rule for PowerShell
import tailnet   # noqa: E402
import talkback  # noqa: E402

WEBSITE = "https://alts.agency"      # the link at the top right of the window
TAILSCALE_DOWNLOAD = "https://tailscale.com/download"
AGENT_GUIDE = "https://github.com/alts-agency/agent-talkback/blob/main/docs/agents.md"
TAILNET_EVERY = 30000     # ms between two questions to Tailscale while the window is open
STEPS_EVERY = 3000        # ms between two looks of Add a computer while it is open
PACKAGES = {"ptts": "ptts", "sounddevice": "sounddevice", "pystray": "pystray", "PIL": "Pillow"}
KEY_WORDS = {"ready": "Set", "missing": "", "outside": "Outside secrets"}     # without one, the name says so
MAX_LISTED = 150          # voices drawn at once in the voice list; the filter finds the rest
FILTER_FROM = 31          # a list this long gets the filter box
OPENROUTER_VOICES = "https://openrouter.ai/api/v1/models?output_modalities=speech"     # public, no key
CARTESIA_PAGES = 20       # of 100 voices each: past this the rest are not listed
REFERENCE_MISSING = "The voice reference could not be found."
DID_NOT_SPEAK = "This voice did not speak."
LIST_FAILED = "Could not get the voice list. Showing the voices saved here."
NO_LIST = "Could not get the voice list."
TYPING_PAUSE = 700        # ms after the last key before a new model's voices are read
ONE_TEST = threading.Lock()                                                             # one test line plays at a time
TABS = ("Voices", "Playback", "Agents", "General")      # the window opens on the first
CONNECT_PATIENCE = 0.25   # s for the program to be there: it is at once on this PC, and Windows takes 2 s to say no
AGENTS_HEIGHT = 402       # px of the list of agents; on a small screen it gets what the window leaves it
AGENTS_LEAST = 80         # and no less than this, about one row
HOLD_WORDS = {            # under Hold replies, by whether it holds; None while Talkback Voice is off
    False: "",
    True: "Replies wait here. Switch this off to hear them one after another.",
    None: "Talkback Voice is off, so nothing is kept."}
DEVICE_NAME_WIDTH = 780   # px the name of another computer gets beside its button; a longer one is cut in the middle
TILES_ACROSS = 3          # voices on one line of that list
TILE_NAME_WIDTH = 130     # px a voice's name gets in its tile; a longer one is cut in the middle
SAVED_KEY = "x" * 12      # what a saved key's masked field holds: the key itself is never put on the screen
TERMS_NOTE = "Please note your provider's terms of use on multiple keys."
# The voice order table: one width per column, in pixels, shared by its head and every row. The window is a fixed size.
ORDER_COLUMNS = (("Priority", 84), ("Provider", 172), ("Model", 282), ("Key", 80), ("Voice", 128), ("", 76), ("", 76))
ORDER_ROW = 46            # one row's height
SLIDE_SECONDS = 0.17      # how long rows take to slide to their new places


def font(size, weight="normal"):
    return ("Segoe UI", size, weight)


FOLDER_HINT_WIDTH = 190


def wrap_width(text, room, measure):
    """The wraplength for a text of one or two lines: room, or less where the last word would stand alone on its line."""
    head = text.rpartition(" ")[0]
    return min(room, measure(head) - 1) if head and measure(text) > room else room


def middle_cut(text, width, measure):
    """The longest head…tail that fits in width; head gets the extra character when they are uneven."""
    if measure(text) <= width:
        return text
    for keep in range(len(text) - 1, 0, -1):
        cut = text[:(keep + 1) // 2] + "\u2026" + text[len(text) - keep // 2:]
        if measure(cut) <= width:
            return cut
    return "\u2026"


# ── Colours: Windows' light or dark mode, whichever it is in ─────────────────────────────────────────

# Windows' own black and white, with Alts Agency's green only where it accents: the link, the
# "Set" of a saved key, a focused input and a switch that is on. The window itself stays neutral.
LIGHT = {"bg": "#F5F6F8", "card": "#FFFFFF", "line": "#E4E6EB", "text": "#1B1D22", "muted": "#6C7280",
         "accent": "#2E6B60", "on_accent": "#FFFFFF", "accent_hover": "#24544B", "accent_soft": "#EDF3F1",
         "hover": "#EFF1F5", "good": "#1B7A4B", "warn": "#9A5B00", "bad": "#B4372D"}
DARK = {"bg": "#17181C", "card": "#1F2126", "line": "#2E3138", "text": "#EDEEF1", "muted": "#9BA1AC",
        "accent": "#8FCFC2", "on_accent": "#0D1A20", "accent_hover": "#A6DCD0", "accent_soft": "#232B2B",
        "hover": "#262932", "good": "#5AC98C", "warn": "#E0A94E", "bad": "#F07A70"}


def windows_is_dark():
    """Whether Windows is set to dark mode for apps (HKCU\\...\\Themes\\Personalize\\AppsUseLightTheme == 0)."""
    try:
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def dark_title_bar(window, dark):
    """Ask Windows to draw the title bar in the same mode; silently does nothing where it cannot."""
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # 20 is current, 19 is the Windows 10 name for the same switch
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                                          ctypes.sizeof(value)) == 0:
                return
    except (AttributeError, OSError):
        pass


def place(window, geometry):
    """Give a window its place now. Tk would wait until it is idle, and forgets the place when Windows changes the order
    or the frame of the window before that, as it does when another window opens."""
    window.geometry(geometry)
    window.update_idletasks()


def work_area(window):
    """(left, top, right, bottom) of the screen without the taskbar, on the monitor this window stands on: one to the
    left of the main one has negative numbers. None where Windows does not say."""
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT),
                    ("flags", wintypes.DWORD)]
    try:
        user32 = ctypes.windll.user32
        monitor = user32.MonitorFromWindow(user32.GetParent(window.winfo_id()), 2)      # 2: the nearest one
        found = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if user32.GetMonitorInfoW(monitor, ctypes.byref(found)):
            return found.work.left, found.work.top, found.work.right, found.work.bottom
    except (AttributeError, OSError):
        pass
    return None


# ── What the window needs from Windows ─────────────────────────────────────────────────────────────

def missing_packages():
    """The packages this program needs that this Python does not have."""
    return [name for module, name in PACKAGES.items() if util.find_spec(module) is None]


def startup_link():
    """The shortcut Windows runs at login."""
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
    return folder / "Talkback.lnk"


def startup_enabled():
    return startup_link().is_file()


_quoted = send.quoted               # one quoting rule for both PowerShell calls


def _encoded(script):
    """-EncodedCommand: the script is passed as base64, so no command-line quoting or shell touches it. A path inside
    the script still goes through _quoted()."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def desktop_link():
    """The shortcut the console can put on the desktop. Windows knows where the desktop is, OneDrive or not."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                                                      r"\User Shell Folders") as key:
            folder = os.path.expandvars(str(winreg.QueryValueEx(key, "Desktop")[0]))
    except (ImportError, OSError):
        folder = ""
    return (Path(folder) if folder else Path(os.environ.get("USERPROFILE", "")) / "Desktop") / "Agent Talkback.lnk"


def desktop_enabled():
    return desktop_link().is_file()


def _shortcut_script(link, entry):
    """The PowerShell that writes one shortcut: this Python's pythonw, one script here, with the app's icon."""
    return ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _quoted(link) + ");"
            "$s.TargetPath = " + _quoted(Path(sys.executable).with_name("pythonw.exe")) + ";"
            "$s.Arguments = " + _quoted('"' + str(HERE / entry) + '"') + ";"
            "$s.WorkingDirectory = " + _quoted(HERE) + ";"
            "$s.IconLocation = " + _quoted(HERE / "assets" / "talkback.ico") + ";"
            "$s.Save()")


def _write_shortcut(link, entry, enabled):
    """Write or delete one shortcut; False when the file on disk still disagrees with what was asked."""
    if enabled:
        script = _shortcut_script(link, entry)
    else:
        script = "Remove-Item -LiteralPath " + _quoted(link) + " -ErrorAction SilentlyContinue"
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", _encoded(script)],
                   capture_output=True, creationflags=0x08000000)
    return Path(link).is_file() == enabled


def set_startup(enabled):
    """Create or remove the login shortcut (pythonw talkback.py, with the app's icon); True when it worked."""
    return _write_shortcut(startup_link(), "talkback.py", enabled)


def set_desktop(enabled):
    """Create or remove the desktop shortcut (pythonw console.py, so this window is one double-click away)."""
    return _write_shortcut(desktop_link(), "console.py", enabled)


def _told_running(port, path, body):
    """Whether the running program took this request; it refuses one that does not say it is JSON."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST",
                                     data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=1).read()
        return True
    except OSError:
        return False


def reload_running(port):
    """Ask the running program to re-read settings.json. False when it is not running."""
    return _told_running(port, "/reload", {})


def set_speaking(port, enabled):
    """Switch the running program's voice on or off; False when it is not running."""
    return _told_running(port, "/enabled", {"enabled": bool(enabled)})


def set_hold(port, hold):
    """Have the running program hold replies or let go; False when it refuses, does not know Hold or is not running."""
    return _told_running(port, "/hold", {"hold": bool(hold)})


def program_state(port):
    """What the running program does now: {"enabled", "hold"}, or None when it is not running. One from before Hold
    does not hold. A tab waits for this before it opens, so a program that is not there is given up on soon."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=CONNECT_PATIENCE)
    try:
        connection.connect()
        connection.sock.settimeout(1)          # it is there, and can be busy
        connection.request("GET", "/status")
        response = connection.getresponse()
        if response.status != 200:
            return None
        status = json.loads(response.read())
        return {"enabled": bool(status.get("enabled", True)), "hold": status.get("hold") is True}
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def speaking(port):
    """Whether the running program would speak now: True, False, or None when it is not running."""
    state = program_state(port)
    return state and state["enabled"]


def door_is_shut():
    """Whether the program says in door.json that it could not open the way in for other computers."""
    try:
        door = json.loads(talkback.SETTINGS.with_name("door.json").read_text(encoding="utf-8"))
        return door["problem"] in ("port", "used", "failed")
    except (OSError, ValueError, KeyError, TypeError):
        return False


def device_lines(today):
    """The row for each device that has sent something, the last heard first: (its id, its name, the line under it,
    whether it is removed). Nothing for a file that cannot be read: the program deals with that at the next request."""
    try:
        devices = talkback.read_devices()
    except (OSError, ValueError):
        return ()
    lines = []
    for device_id, row in sorted(devices.items(), key=lambda item: item[1]["last"], reverse=True):
        state = "Removed" if row["removed"] else f"Last heard {day_words(row['last'], today)}"
        lines.append((device_id, row["name"], state, row["removed"]))
    return tuple(lines)


# ── The words this window shows ────────────────────────────────────────────────────────────────────

def day_words(moment, today):
    """The day of this moment, as said on the day `today`: today, yesterday or its date, with another year named."""
    day = datetime.datetime.fromisoformat(moment).date()
    if day == today:
        return "today"
    if day == today - datetime.timedelta(days=1):
        return "yesterday"
    return f"{day.day} {day:%B}" + (f" {day.year}" if day.year != today.year else "")


def key_words(entry):
    """The Key column: where this source's key stands, or how many it has."""
    if entry.get("engine") == "local":
        return "Free"
    count = len(talkback.keys_of(entry))
    return f"{count} keys" if count > 1 else KEY_WORDS[talkback.secret_state(entry)]


def key_slots(entry):
    """Edit provider's key rows: the number of each saved key, or one empty row (None) when there is none."""
    return [number for number, _ in talkback.keys_of(entry)] or [None]


def key_colour(entry, colours):
    state = talkback.secret_state(entry)
    return {"ready": colours["accent"], "missing": colours["muted"], "outside": colours["warn"]}[state]


def voice_line(entry, voice_set=None):
    """The one line per voice: 'nadine (HeyGen | OpenRouter)', 'Zoey (on your PC)'."""
    voice_set = voice_set or talkback.active_set(entry)
    where = "on your PC" if entry["engine"] == "local" else f"{voice_set['name']} | {entry['label']}"
    return f"{voice_set['voice']} ({where})"


def provider_rows(settings):
    """Every source in the list's own order, which is the order a reply tries them in."""
    return list(settings["sources"])


def arrow_states(count, index):
    """(up works, down works) for the row at `index` of `count`."""
    return index > 0, index < count - 1


def name_words(entry):
    """The Provider column: the name, with '(no key)' while it cannot speak."""
    return entry["label"] if talkback.can_speak(entry) else entry["label"] + " (no key)"


def edit_words(entry):
    """The button that opens Edit provider."""
    return "Edit" if talkback.can_speak(entry) else "Add key"


def with_new(sources, entry, can_speak):
    """The list with a provider in it that was not there, or had no key: on top when it can speak, so it is heard;
    else at the end."""
    return [entry, *sources] if can_speak else [*sources, entry]


def slid(start, end, part):
    """Where a sliding row is after `part` (0 to 1, or past it) of its time: fast first, settling at the end."""
    left = 1 - min(max(part, 0.0), 1.0)
    return round(end + (start - end) * left ** 3)


def blend(front, back, share):
    """`share` of one #rrggbb colour over another: how a control that cannot be used is greyed."""
    pairs = ((int(front[at:at + 2], 16), int(back[at:at + 2], 16)) for at in (1, 3, 5))
    return "#" + "".join(f"{round(a * share + b * (1 - share)):02x}" for a, b in pairs)


def new_id(label, taken):
    """A source id from a provider name: 'My Provider' is my-provider, and never one already in use."""
    stem = re.sub(r"[^a-z0-9]+", "-", str(label).lower()).strip("-")[:32] or "source"
    source_id, number = stem, 2
    while source_id in taken:
        source_id, number = f"{stem}-{number}", number + 1
    return source_id


def model_words(entry):
    """The Model column: the model in use (the set's name where a set has no model id, as Phonon's), and ' +1',
    ' +2' when the provider holds more."""
    others = len(entry["sets"]) - 1
    model = talkback.active_set(entry).get("model") or talkback.active_set(entry)["name"]
    return f"{model} +{others}" if others else model


def set_name_for(model, taken=()):
    """A voice set named after its model: 'fish-audio/s2.1-pro-free:free' is 's2.1-pro-free', then ' 2', ' 3'."""
    stem = model.rsplit("/", 1)[-1].split(":", 1)[0] or model
    name, number = stem, 2
    while name in taken:
        name, number = f"{stem} {number}", number + 1
    return name


def _model_problem(entry, model, voice, other_than=None):
    """Why this model and voice cannot go into `entry` (besides the set named `other_than`), or ''."""
    if not model:
        return "Enter the model id."
    if not voice:
        return "Enter a voice id."
    if model in {voice_set.get("model") for voice_set in entry["sets"] if voice_set["name"] != other_than}:
        return f"{entry['label']} already has {model}."
    return ""


def _cleaned(spec, count):
    """(source, problem) once `clean_source()` has passed the spec with all `count` of its sets kept."""
    clean, problems = talkback.clean_source(spec)
    if clean is None or len(clean["sets"]) != count:
        return None, problems[0] if problems else "That model cannot be used."
    return clean, ""


def with_model(entry, model, voice, limit=None, voices=None):
    """(source, problem): a copy of `entry` holding one more model, or why not. The set in use stays the same.

    The new set copies the format of the set in use: same endpoint, likely the same answer, and the program asks
    again in the other format when a model refuses it.
    """
    model, voice = model.strip(), voice.strip()
    problem = _model_problem(entry, model, voice)
    if problem:
        return None, problem
    if len(entry["sets"]) >= talkback.MAX_SETS:
        return None, (f"{entry['label']} already has {talkback.MAX_SETS} models, the most a provider holds. "
                      "Raise MAX_SETS in talkback.py to add more.")
    voice_set = {"name": set_name_for(model, {item["name"] for item in entry["sets"]}), "model": model,
                 "voice": voice, "voices": list(voices) if voices else [voice]}
    if limit:
        voice_set["request_limit"] = int(limit)
    if talkback.active_set(entry).get("format"):
        voice_set["format"] = talkback.active_set(entry)["format"]
    spec = copy.deepcopy(entry)
    spec["sets"].append(voice_set)
    return _cleaned(spec, len(spec["sets"]))


def edited_model(entry, name, model, voice, limit=None, voices=None):
    """(source, problem): a copy of `entry` whose model `name` has this model, voice and limit, or why not.

    The set keeps its format and its place, and its name while the model id stays; a changed model renames it after
    the new model, so the voice line never names a model that is gone. A new voice goes first in its voices.
    """
    model, voice = model.strip(), voice.strip()
    problem = _model_problem(entry, model, voice, other_than=name)
    if problem:
        return None, problem
    spec = copy.deepcopy(entry)
    voice_set = next(item for item in spec["sets"] if item["name"] == name)
    if model != voice_set.get("model"):
        renamed = set_name_for(model, {item["name"] for item in spec["sets"] if item is not voice_set})
        if spec.get("set") == name:
            spec["set"] = renamed
        voice_set["name"] = renamed
    voice_set.update(model=model, voice=voice)
    if voices:
        voice_set["voices"] = list(voices)
    elif voice not in voice_set.get("voices", []):
        voice_set["voices"] = [voice, *voice_set.get("voices", [])]
    if limit:
        voice_set["request_limit"] = int(limit)
    else:
        voice_set.pop("request_limit", None)
    return _cleaned(spec, len(spec["sets"]))


def without_model(entry, name):
    """A copy of `entry` without the model `name`; the last model stays. When the one in use goes, the first is."""
    spec = copy.deepcopy(entry)
    if len(spec["sets"]) < 2:
        return spec
    in_use = talkback.active_set(spec)["name"]
    spec["sets"] = [item for item in spec["sets"] if item["name"] != name]
    spec["set"] = spec["sets"][0]["name"] if in_use == name else in_use
    return spec


def model_tabs(entry):
    """The tabs over a voice list: 'Model 1', 'Model 2' ... in settings' order, which has the one in use first."""
    return [{"set": voice_set["name"], "label": f"Model {number}", "model": voice_set.get("model") or voice_set["name"]}
            for number, voice_set in enumerate(entry["sets"], start=1)]


def saved_voices(voice_set):
    """The voices a model holds in settings' order, its voice among them, each once."""
    return list(dict.fromkeys(voice for voice in [*voice_set.get("voices", []), voice_set.get("voice")] if voice))


def automatic_choice(settings, talker_id):
    """The automatic voice as a choice, given or still to come: where a folder's custom voice starts when switched
    on."""
    entry = settings.source()
    voice_set = talkback.active_set(entry)
    return {"source": entry["id"], "set": voice_set["name"],
            "voice": talkback.given_voice(settings["talkers"], talker_id, entry["id"], voice_set)}


def talker_rows(settings):
    """Every talker heard, the last heard first: its folder, whether it speaks, whether its custom voice is on, the
    voice it has now as a choice and as words, and `lacking`, a chosen voice that is no longer there."""
    rows = []
    for talker_id, row in sorted(settings["talkers"].items(), key=lambda item: item[1]["last"], reverse=True):
        custom = talkback.custom_voice(settings, row)
        if custom:
            entry, voice_set = custom
            choice = dict(row["voice"])
        else:
            choice = automatic_choice(settings, talker_id)
            entry = settings.source()
            voice_set = dict(talkback.active_set(entry), voice=choice["voice"])
        rows.append({"id": talker_id, "folder": row["folder"] or row["name"], "on": row["voice"] is not None,
                     "speaks": row.get("speaks", True),
                     "choice": choice, "label": voice_line(entry, voice_set),
                     "lacking": row["voice"]["voice"] if row["voice"] and not custom else ""})
    return rows


def test_words(voice):
    """What Test says, in the voice it is testing."""
    return f"Testing Talkback in {voice}'s voice."


# ── Where a model's voices come from, and what Test says ───────────────────────────────────────────

def setup_text(name, port):
    """What Copy setup puts on the clipboard: the steps for the agent on another computer. `name` is this PC's full
    name on Tailscale, because Tailscale answers a bare address with 404."""
    address, short = f"http://{name}:{port}", name.partition(".")[0]
    return f"""\
Set up Talkback on this computer, so that the agents here speak aloud on my other PC, {short}. Talkback runs on \
that PC. This computer needs only Python 3 and one small script, and reaches that PC through Tailscale. Do these steps in order.

1. Check that this computer has Python 3 and find the full path of that Python. If there is none, ask me to install it \
and wait.

2. Make a folder .talkback in my home folder. If it is there already, keep everything in it. Download
{address}/send.py
into that folder as send.py. If the download fails, stop here. Tell me to check that Tailscale runs on both computers \
with the same account, that Talkback runs on {short} with "Tailscale devices" switched on in the tab General of its \
setup window, and to look at the end of talkback.log in the Talkback folder on {short}.

3. Write a file settings.json beside send.py that holds exactly this:
{json.dumps({"address": address})}

4. Ask me which agents on this computer should speak. Set the hook of each one as this page says, under "An agent on \
another computer" and in the part for that agent:
{AGENT_GUIDE}
Where the page shows Windows paths, use the Python 3 of this computer and the send.py from step 2, both as full paths. \
Copy a config file before you change it, and keep every entry that is there.

5. From a project folder, send one test reply with that Python and that send.py, both as full paths:
<python> <send.py> --source <agent> --text "Talkback is connected to this computer."
send.py prints nothing, also when it fails, so ask me whether I heard it on {short}.
"""


def voice_kind(entry, model):
    """Where this model's voices come from: 'fixed' (a list that ships), 'openrouter'
    or 'cartesia' (the provider is asked), or 'typed' (no list: one voice id)."""
    engine = entry.get("engine")
    if engine == "cartesia":
        return "cartesia"
    if shipped_voices(entry, model) is not None:
        return "fixed"
    return "openrouter" if _host(entry) == "openrouter.ai" else "typed"


def _host(entry):
    return urllib.parse.urlsplit(str(entry.get("base_url") or "")).hostname or ""


def shipped_voices(entry, model):
    """The voice list that ships with Talkback for this model (Gemini, Groq's Orpheus, Phonon), or None."""
    if entry.get("engine") == "local":
        return list(talkback.PHONON_VOICES)
    if entry.get("engine") == "gemini":
        return list(talkback.GEMINI_VOICES)
    if _host(entry) != "api.groq.com":
        return None
    groq = next(source for source in talkback.SOURCES if source["id"] == "groq")
    return next((list(item["voices"]) for item in groq["sets"] if item["model"] == model), None)


def _read_json(request):
    with talkback._open_provider(request) as answer:
        return json.loads(answer.read().decode("utf-8"))


def fetch_voices(entry, model, key):
    """Ask the provider, now, for this model's voices; None when it lists none. Raises when it cannot be asked.
    OpenRouter's list of speech models is public and no key is sent. Cartesia's list needs the key."""
    if voice_kind(entry, model) == "openrouter":
        models = _read_json(urllib.request.Request(OPENROUTER_VOICES, headers={"User-Agent": "talkback"}))["data"]
        found = next((item for item in models if item.get("id") == model), None)
        voices = (found or {}).get("supported_voices")
        return list(dict.fromkeys(str(voice) for voice in voices if voice)) if voices else None
    if not key:
        raise talkback.TalkbackError("Add a key for this provider first.")
    names, after = [], ""
    for _ in range(CARTESIA_PAGES):
        query = {"limit": 100, "language": "en", **({"starting_after": after} if after else {})}
        page = _read_json(urllib.request.Request(
            f"{talkback._cartesia_origin(entry)}/voices?{urllib.parse.urlencode(query)}",
            headers=talkback._cartesia_headers(key)))
        names += [str(item["name"]) for item in page["data"] if item.get("name") and item.get("status") != "archived"]
        after = page.get("next_page")
        if not (page.get("has_more") and after):
            break
    return list(dict.fromkeys(names)) or None


def kept_voices(kind, saved, listed, picked):
    """What a model offers once `picked` is chosen, which is what agent folders are given voices from. A list just
    read replaces the saved one; without one, or past MAX_LISTED voices, the saved ones that are still listed stay."""
    saved = list(saved)
    if listed is None or kind == "fixed" and len(saved) > 1:
        kept = saved
    elif len(listed) <= MAX_LISTED:
        kept = list(listed)
    else:
        kept = [voice for voice in saved if voice in set(listed)]
    return kept if picked in kept else [picked, *kept]


def refusal_words(error):
    """What Test says when a voice did not speak. A provider's own words are never shown."""
    if getattr(error, "code", None) == 400:
        said = getattr(error, "said", None)
        if said is None:
            try:
                said = error.read().decode("utf-8", "replace")
            except Exception:
                said = ""
        if "reference not found" in said.lower():
            return REFERENCE_MISSING
    return DID_NOT_SPEAK


def try_voice(entry, voice_set, voice, keys, volume, stop):
    """Speak the test line in `voice` from this window, so a model not saved yet can be tried. '' when it spoke."""
    request = talkback.request_entry(entry, dict(voice_set, voice=voice))
    try:
        if entry["engine"] == "local":                 # no file and no key: it plays as it is made
            with talkback.speech(test_words(voice), entry, request, voice_set["name"], keys) as say, ONE_TEST:
                if not stop.is_set():
                    say(stop, volume)
            return ""
        with tempfile.TemporaryDirectory(prefix="talkback-test-") as folder:
            path = os.path.join(folder, "test.wav")
            talkback.openai_to_file(test_words(voice), request, keys[0][1], path, source_id=entry["id"],
                                    set_name=voice_set["name"], keys=keys)
            with ONE_TEST:                 # Windows has one player here: the test before has let go of it first
                if not stop.is_set():
                    talkback.play(path, stop, volume)
        return ""
    except Exception as error:
        talkback.note(f"console: test {entry['id']}/{voice_set['name']} did not speak ({talkback._error_name(error)})")
        return refusal_words(error)


# ── Small widgets: a card, a button, a scrolling list ───────────────────────────────────────────────

ENTRY_PAD = 4            # the one number every input box is built with, so they are all the same height


def entry_box(parent, colours, **options):
    """A one-line input in the window's palette: one height, one focus ring, wherever it appears."""
    return tk.Entry(parent, bg=colours["card"], fg=colours["text"], insertbackground=colours["text"],
                    relief="flat", highlightthickness=1, highlightbackground=colours["line"],
                    highlightcolor=colours["accent"], font=font(10), **options)


def button(parent, text, command, colours, kind="ghost", background=None, **options):
    """A flat button: no outline and no flash when it is clicked, so the hand pointer is the one sign it is a button.

    `ghost` is a row-level button (Change, Edit, an arrow), `accent` the one action in a dialog, `quiet` the
    same words in muted text.
    """
    foreground = {"ghost": colours["text"], "accent": colours["accent"], "quiet": colours["muted"]}[kind]
    background = background or colours["card"]
    return tk.Button(parent, text=text, command=command, bg=background, fg=foreground,
                     activebackground=background, activeforeground=foreground, relief="flat", bd=0,
                     highlightthickness=0, takefocus=0, padx=12, pady=5, cursor="hand2",
                     font=font(9, "bold" if kind == "accent" else "normal"), **options)


def card(parent, colours, pad=0):
    """A panel with a one-pixel edge, the shape everything sits in."""
    return tk.Frame(parent, bg=colours["card"], highlightthickness=1,
                    highlightbackground=colours["line"], padx=pad, pady=pad)


def divider(parent, colours, pady=0):
    line = tk.Frame(parent, bg=colours["line"], height=1)
    line.pack(fill="x", pady=pady)
    return line


class Scroll(tk.Frame):
    """A panel that scrolls when its content is taller than it is: a slim rounded thumb, no arrows, no trough.

    The thumb only exists while there is something to scroll, and it can be dragged, which is what makes it read as
    the scrollbars in modern chat windows rather than as the Windows scrollbar it replaced.
    """

    THUMB = 6                     # px wide; the pointer gets a little more room than the ink does

    def __init__(self, parent, colours, height=300, bg="card"):
        surface = colours[bg]
        super().__init__(parent, bg=surface)
        self.colours, self.first, self.last, self.grab = colours, 0.0, 1.0, None
        self.settling = False
        self.canvas = tk.Canvas(self, bg=surface, height=height, highlightthickness=0, bd=0)
        self.track = tk.Canvas(self, width=self.THUMB + 10, height=1, bg=surface, highlightthickness=0, bd=0,
                               cursor="hand2")      # height: it fills what the list gets, and never sets it
        self.body = tk.Frame(self.canvas, bg=surface)
        self.window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.moved)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.track.pack(side="right", fill="y")
        self.body.bind("<Configure>", lambda event: self.measure())
        self.canvas.bind("<Configure>", self.resized)
        self.canvas.bind("<Map>", self.back_in_sight)
        self.canvas.bind("<MouseWheel>", self.scroll)
        self.body.bind("<MouseWheel>", self.scroll)
        self.track.bind("<Configure>", lambda event: self.draw())
        self.track.bind("<Button-1>", self.press)
        self.track.bind("<B1-Motion>", self.drag)

    def measure(self):
        """The canvas scrolls as far as its content is high now."""
        if not self.settling:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def settle(self):
        """Lay out what was drawn, and only then measure it: a new row has no height for a moment, and a canvas whose
        content gets lower than the view goes up and does not come back."""
        self.settling = True
        self.update_idletasks()
        self.settling = False
        self.measure()

    def scroll(self, event):
        if self.canvas.yview() != (0.0, 1.0):      # Tk also moves content that is shorter than its canvas
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def clear(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)

    def resized(self, event):
        """The body is always as wide as the canvas, so a row fills the width it is given."""
        self.canvas.itemconfigure(self.window, width=event.width)
        self.draw()

    def back_in_sight(self, event):
        """A canvas that is out of sight, as in a minimised window, scrolls without moving its body, and does not make
        up for it by itself. Setting any option of it does."""
        self.canvas.configure(bg=self.canvas.cget("bg"))

    def moved(self, first, last):
        self.first, self.last = float(first), float(last)
        self.draw()

    def draw(self):
        """The thumb: a pill as tall as the visible part, and nothing at all when everything fits."""
        self.track.delete("all")
        height = self.track.winfo_height()
        if height < 2 or self.last - self.first >= 0.999:
            return
        top = height * self.first
        bottom = max(height * self.last, top + 28)
        left, right = 5, 5 + self.THUMB
        radius = self.THUMB / 2
        colour = self.colours["muted"]
        self.track.create_oval(left, top, right, top + self.THUMB, fill=colour, outline="")
        self.track.create_oval(left, bottom - self.THUMB, right, bottom, fill=colour, outline="")
        self.track.create_rectangle(left, top + radius, right, bottom - radius, fill=colour, outline="")

    def press(self, event):
        self.grab = (event.y, self.first, self.last)

    def drag(self, event):
        if not self.grab:
            return
        start, first, last = self.grab
        span = max(last - first, 0.05)
        self.canvas.yview_moveto(first + (event.y - start) / max(self.track.winfo_height(), 1) * (1 - span))


def table(parent, columns, colours):
    """A table's head and every one of its rows share one grid, so a column is one width across all of them."""
    frame = tk.Frame(parent, bg=colours["card"], padx=18)
    frame.pack(fill="x")
    for index, (name, weight) in enumerate(columns):
        frame.grid_columnconfigure(index, weight=weight)
        tk.Label(frame, text=name.upper(), bg=colours["card"], fg=colours["muted"], font=font(8, "bold"),
                 anchor="w").grid(row=0, column=index, sticky="w", pady=(13, 9))
    frame.grid_columnconfigure(len(columns), weight=0)
    return frame


class Slider(tk.Frame):
    """A horizontal volume control: accent fill to the knob, the value as a percent beside it."""

    WIDTH = 180

    def __init__(self, parent, colours, value, vmin, vmax, step, on_release):
        super().__init__(parent, bg=colours["card"])
        self.colours, self.vmin, self.vmax, self.step = colours, vmin, vmax, step
        self.on_release = on_release
        self.value = self.snap(value)
        self.label = tk.Label(self, text=f"{self.value}%", bg=colours["card"], fg=colours["text"], font=font(11),
                              width=5, anchor="e")
        self.label.pack(side="right", padx=(10, 0))
        height = 24
        self.canvas = tk.Canvas(self, width=self.WIDTH, height=height, bg=colours["card"], highlightthickness=0, bd=0,
                                cursor="hand2")
        self.canvas.pack(side="right")
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self._saved = self.value
        self.draw()

    def snap(self, raw):
        raw = max(self.vmin, min(self.vmax, int(round(raw))))
        steps = round((raw - self.vmin) / self.step)
        return max(self.vmin, min(self.vmax, self.vmin + steps * self.step))

    def draw(self):
        self.canvas.delete("all")
        c, y = self.colours, 12
        left, right = 8, self.WIDTH - 8
        span = right - left
        self.canvas.create_line(left, y, right, y, fill=c["line"], width=4, capstyle=tk.ROUND)
        frac = (self.value - self.vmin) / (self.vmax - self.vmin) if self.vmax > self.vmin else 0
        knob = left + frac * span
        if knob > left:
            self.canvas.create_line(left, y, knob, y, fill=c["accent"], width=4, capstyle=tk.ROUND)
        self.canvas.create_oval(knob - 8, y - 8, knob + 8, y + 8, fill=c["card"], outline=c["accent"], width=2)

    def set(self, value):
        value = self.snap(value)
        if value == self.value:
            return
        self.value = value
        self.label.configure(text=f"{self.value}%")
        self.draw()

    def at(self, x):
        left, right = 8, self.WIDTH - 8
        frac = max(0.0, min(1.0, (x - left) / max(right - left, 1)))
        return self.snap(self.vmin + frac * (self.vmax - self.vmin))

    def press(self, event):
        self.set(self.at(event.x))

    def drag(self, event):
        self.set(self.at(event.x))

    def release(self, event):
        self.set(self.at(event.x))
        if self.value != self._saved:
            self._saved = self.value
            self.on_release(self.value)


class Switch(tk.Canvas):
    """An on/off switch that reads at a glance: a track that turns accent when it is on, and a knob that slides."""

    def __init__(self, parent, colours, on, command):
        super().__init__(parent, width=46, height=24, bg=colours["card"], highlightthickness=0, bd=0, cursor="hand2")
        self.colours, self.on, self.command, self.faded = colours, bool(on), command, False
        self.bind("<Button-1>", lambda event: self.command(not self.on))
        self.draw()

    def set(self, on):
        """Only redraw when the state really changed: a redraw every two seconds is a flicker."""
        on = bool(on)
        if on == self.on:
            return
        self.on = on
        self.draw()

    def fade(self, faded):
        """Pale, with a plain pointer, while it cannot be switched on. A click still reaches its command."""
        if faded == self.faded:
            return
        self.faded = faded
        self.configure(cursor="arrow" if faded else "hand2")
        self.draw()

    def draw(self):
        self.delete("all")
        track = self.colours["accent"] if self.on else self.colours["line"]
        if self.faded:
            track = blend(track, self.colours["card"], 0.7)
        self.create_oval(2, 3, 20, 21, fill=track, outline=track)
        self.create_oval(26, 3, 44, 21, fill=track, outline=track)
        self.create_rectangle(11, 3, 35, 21, fill=track, outline=track)
        knob = 35 if self.on else 11
        self.create_oval(knob - 8, 4, knob + 8, 20, fill=self.colours["card"], outline="")


class WindowSettings(talkback.Settings):
    """settings.json as this window edits it. The program keeps `enabled` and `hold` over a reload, because it is what
    speaks; here the file has them right: the tray can have changed them since this window looked."""

    def reload(self):
        self.__init__()


# ── The console window ────────────────────────────────────────────────────────────────────────────

class Console(tk.Tk):
    """The setup window. It edits the same settings.json the tray reads, and asks the tray to reload."""

    def __init__(self):
        closed = talkback.close_older(talkback.saved_port())   # before Settings(), which would upgrade the file
        super().__init__()
        self.dark = windows_is_dark()
        self.c = DARK if self.dark else LIGHT
        self.title("Agent Talkback")
        self.geometry("1000x760")
        self.resizable(False, False)     # the window is the size of what it shows, and is not for dragging bigger
        self.configure(bg=self.c["bg"])
        try:                               # one name for this window, so the taskbar uses our icon and not Python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AltsAgency.AgentTalkback")
        except (AttributeError, OSError):
            pass
        try:
            self.iconbitmap(default=str(HERE / "assets" / "talkback.ico"))
            self.iconphoto(True, tk.PhotoImage(file=str(HERE / "assets" / "icon-256.png")))
        except tk.TclError:
            pass
        self.settings = WindowSettings()
        if closed is not None:           # this folder's Talkback takes the older one's place; WMI takes a moment
            threading.Thread(target=send.start_talkback).start()
        self.stamp = self._stamp()
        self.results = queue.Queue()     # what the worker threads (the two switches) hand back
        self.telling = None              # the last thread that told the program of a switch: the next one waits for it
        self.untold = 0                  # clicks on those switches that the program has not answered yet
        self.provider_signature = None   # the last table drawn, so an unchanged one is not drawn again
        self.provider_lines, self.provider_order, self.sliding = {}, [], None
        self.tailnet = None              # what Tailscale said last; None when it is not running
        self.asked, self.answered = 0, 0      # questions to Tailscale are numbered: the last one, the newest answered
        self.devices_click = None        # the question a click on the switch waits for
        self.devices_shown = None        # what stands under that switch
        self.adding = None               # Add a computer while it is open
        self.tab = TABS[0]               # the open tab; opening the first one can already show new settings
        self.poll_tailnet()
        self._build()
        self.refresh()
        self.open_inside()
        self.after(10, lambda: dark_title_bar(self, self.dark))
        self.after(120, self.drain)
        self.after(2000, self.watch)

    # ── Building the window ──

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.top = tk.Frame(self, bg=self.c["bg"])           # above the scrolling part, so the tabs are always in reach
        self.top.grid(row=0, column=0, sticky="ew", padx=(24, 24 + Scroll.THUMB + 10))      # as wide as the cards
        self.scroller = Scroll(self, self.c, bg="bg")
        self.scroller.grid(row=1, column=0, sticky="nsew")
        self.body = self.scroller.body

        header = tk.Frame(self.top, bg=self.c["bg"])
        header.pack(fill="x", pady=(20, 12))
        tk.Label(header, text="Agent Talkback", bg=self.c["bg"], fg=self.c["text"],
                 font=font(22, "bold")).pack(side="left")
        self.link = tk.Label(header, text="alts.agency \u2197", bg=self.c["bg"], fg=self.c["accent"],
                             font=font(10, "bold"), cursor="hand2")
        self.link.pack(side="right", padx=(18, 0), pady=(8, 0))
        self.link.bind("<Button-1>", lambda event: webbrowser.open(WEBSITE))
        self.link.bind("<Enter>", lambda event: self.link.configure(font=font(10, "bold underline")))
        self.link.bind("<Leave>", lambda event: self.link.configure(font=font(10, "bold")))

        self._tab_bar()
        self.pages = {name: tk.Frame(self.body, bg=self.c["bg"]) for name in TABS}
        self._voices_page(self.pages["Voices"])
        self._playback_page(self.pages["Playback"])
        self._agents_page(self.pages["Agents"])
        self._general_page(self.pages["General"])

        self.bottom = tk.Frame(self, bg=self.c["bg"], padx=24, pady=12)
        self.bottom.grid(row=2, column=0, sticky="ew")
        self.bottom.grid_remove()        # shown only when there is something to say: a problem, or a missing package
        self.status = tk.Label(self.bottom, anchor="w", justify="left", bg=self.c["bg"], fg=self.c["bad"],
                               font=font(9), wraplength=760)
        self.status.pack(side="left")
        self.install = button(self.bottom, "Install packages", self.install_packages, self.c, "ghost")
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<Control-Tab>", lambda event: self.next_tab(1))
        self.bind("<Control-Shift-Tab>", lambda event: self.next_tab(-1))
        self.open_tab(TABS[0])           # last: it can show the whole window again

    def _tab_bar(self):
        """The four names over a thin line, each with a thicker line of its own that is seen while its page is open.
        Each keeps the room of its bold name, open or not, so that opening one moves none."""
        bar = tk.Frame(self.top, bg=self.c["bg"])
        bar.pack(fill="x")
        tk.Frame(self.top, bg=self.c["line"], height=1).pack(fill="x", pady=(0, 18))
        self.tabs = {}
        for name in TABS:
            holder = tk.Frame(bar, bg=self.c["bg"])
            holder.pack(side="left", padx=(0, 28))
            ring = tk.Frame(holder, highlightthickness=1, highlightbackground=self.c["bg"],      # Windows draws none
                            highlightcolor=self.c["accent"])                                     # round a Label
            ring.pack(fill="x", pady=(0, 6))
            tab = self.tabs[name] = tk.Label(ring, text=name, font=font(12, "bold"), bg=self.c["bg"], anchor="w",
                                             padx=0, bd=1, cursor="hand2")
            tab.pack(fill="x")
            tab.bind("<FocusIn>", lambda event, ring=ring: ring.configure(highlightbackground=self.c["accent"]))
            tab.bind("<FocusOut>", lambda event, ring=ring: ring.configure(highlightbackground=self.c["bg"]))
            tab.mark = tk.Frame(holder, height=3, width=tab.winfo_reqwidth() + 2)     # and the ring's two sides
            tab.mark.pack(fill="x")
            tab.bind("<Button-1>", lambda event, name=name: (self.tabs[name].focus_set(), self.open_tab(name)))
            tab.bind("<Left>", lambda event: self.tab_beside(-1))
            tab.bind("<Right>", lambda event: self.tab_beside(1))

    def open_tab(self, name):
        """Show one page, from its top, as the program and the files have it now: they can have changed since the last
        round of watch(). The others keep their widgets, which follow every change unseen; only the list of agents
        waits until it is opened. The Tab key reaches only the open tab; when a tab has the focus, the focus goes
        along."""
        if not self.read_again():        # which shows all there is
            if name == "Playback":
                self.show_playback()
            elif name == "General":
                self.show_devices()
        self.tab = name
        if name == "Agents":
            self.agents.opened()
        for other, tab in self.tabs.items():
            shown = other == name
            tab.configure(font=font(12, "bold" if shown else "normal"), fg=self.c["text" if shown else "muted"],
                          takefocus=int(shown))
            tab.mark.configure(bg=self.c["accent" if shown else "bg"])
            if shown:
                self.pages[other].pack(fill="x")
            else:
                self.pages[other].pack_forget()
        if self.focus_lastfor() in self.tabs.values():
            self.tabs[name].focus_set()
        self.scroller.canvas.yview_moveto(0)

    def wheel(self, event):
        """The wheel moves the open tab, and on Agents the list, also with the pointer over what stands in a row."""
        (self.agents if self.tab == "Agents" else self.scroller).scroll(event)

    def next_tab(self, step):
        """Ctrl+Tab, round the ends. "break" keeps Tk's own Tab from moving the focus as well."""
        self.open_tab(TABS[(TABS.index(self.tab) + step) % len(TABS)])
        return "break"

    def tab_beside(self, step):
        """An arrow key on a tab; it stops at the first and the last one."""
        self.open_tab(TABS[max(0, min(TABS.index(self.tab) + step, len(TABS) - 1))])

    def _page_card(self, page):
        box = card(page, self.c)
        box.pack(fill="x", padx=24, pady=(0, 20))
        return box

    def _voices_page(self, page):
        self._section(page, "Voice order", "", ("+  Add provider", self.add_provider))
        self.provider_card = self._page_card(page)

    def _playback_page(self, page):
        spoken = self._page_card(page)
        self.voice_switch = self._switch_row(
            spoken, "Talkback Voice", "Replies go to your voice providers only while this is on.",
            self.settings["enabled"], self.toggle_speaking)
        divider(spoken, self.c)
        self.hold_switch = self._switch_row(spoken, "Hold replies", HOLD_WORDS[False], False, self.toggle_hold)
        divider(spoken, self.c)
        self.skip_switch = self._switch_row(
            spoken, "Skip summaries", "Hear only what an agent needs from you, or that it is done.",
            self.settings["skip_summaries"], self.toggle_skip)
        loudness = self._page_card(page)
        self.volume_slider = self._slider_row(loudness, "Volume", "", self.settings["volume"], 0, 100, 5,
                                              self.set_volume)
        divider(loudness, self.c)
        self.lower_slider = self._slider_row(loudness, "Other sounds while speaking", "",
                                             self.settings["lower_others"], 0, 100, 10, self.set_lower_others)

    def _agents_page(self, page):
        self.names_switch = self._switch_row(
            self._page_card(page), "Reads Agent Names before talkback",
            "Your agent's names are as registered in the list below.", self.settings["say_names"], self.toggle_names)
        self.agents = AgentList(self._page_card(page), self)
        self.agents.pack(fill="x")
        page.bind("<Unmap>", lambda event: self.agents.hide_tip())

    def _general_page(self, page):
        self._section(page, "This PC", "", None)
        this_pc = self._page_card(page)
        self.startup_on = tk.BooleanVar(value=startup_enabled())
        self.switch = self._switch_row(this_pc, "Start with Windows", "", self.startup_on.get(), self.toggle_startup)
        divider(this_pc, self.c)
        self.desktop_on = tk.BooleanVar(value=desktop_enabled())
        self.desktop_switch = self._switch_row(this_pc, "Desktop shortcut", "", self.desktop_on.get(),
                                               self.toggle_desktop)
        self._section(page, "Your other computers", "", ("+  Add a computer", self.add_computer))
        others = self._page_card(page)
        self.devices_switch = self._switch_row(
            others, "Tailscale devices", "Agents on your other computers speak here.",
            self.settings["tailscale_devices"], self.toggle_devices)
        self.devices_panel = tk.Frame(others, bg=self.c["card"])      # packed only while it has something to show

    def _card_row(self, parent, title, note):
        """One setting in a card: the words on the left, room for its control on the right."""
        row = tk.Frame(parent, bg=self.c["card"], padx=18, pady=14)
        row.pack(fill="x")
        words = tk.Frame(row, bg=self.c["card"])
        words.pack(side="left")
        tk.Label(words, text=title, bg=self.c["card"], fg=self.c["text"], font=font(11, "bold")).pack(anchor="w")
        row.note = tk.Label(words, bg=self.c["card"], fg=self.c["muted"], font=font(9), justify="left", wraplength=560)
        self._say_under(row, note)
        return row

    def _say_under(self, row, words):
        """The line under a row's name; without words there is none, and no gap where it would be."""
        row.note.configure(text=words)
        if words:
            row.note.pack(anchor="w", pady=(2, 0))
        else:
            row.note.pack_forget()

    def _switch_row(self, parent, title, note, on, command):
        """One switch in a card: the words on the left, the switch on the right."""
        row = self._card_row(parent, title, note)
        switch = Switch(row, self.c, on, command)
        switch.pack(side="right", pady=(2, 0))
        return switch

    def _slider_row(self, parent, title, note, value, vmin, vmax, step, on_release):
        """One slider in a card: the words on the left, the control on the right."""
        row = self._card_row(parent, title, note)
        slider = Slider(row, self.c, value, vmin, vmax, step, on_release)
        slider.pack(side="right", pady=(2, 0))
        return slider

    def _section(self, parent, title, note, action):
        head = tk.Frame(parent, bg=self.c["bg"], padx=24)
        head.pack(fill="x", pady=(4, 8))
        words = tk.Frame(head, bg=self.c["bg"])
        words.pack(side="left")
        tk.Label(words, text=title, bg=self.c["bg"], fg=self.c["text"], font=font(12, "bold")).pack(anchor="w")
        if note:
            tk.Label(words, text=note, bg=self.c["bg"], fg=self.c["muted"], font=font(9)).pack(anchor="w", pady=(1, 0))
        if action:
            button(head, action[0], action[1], self.c, "ghost", background=self.c["bg"]).pack(side="right", pady=(4, 0))

    # ── Showing the current state ──

    def _stamp(self):
        try:
            return talkback.SETTINGS.stat().st_mtime
        except OSError:
            return None

    def watch(self):
        """Follow a change made in the tray (or by hand) while this window is open."""
        if not self.read_again():
            self.show_speaking()      # the tray can be clicked while this window is open: follow it
            self.skip_switch.set(self.settings["skip_summaries"])    # a save here can have read a change made by hand
            self.show_agents()        # and an agent it heard first, or an order of voices changed on another tab
            self.show_devices()       # and door.json and devices.json, which the program writes, and the day
        self.after(2000, self.watch)

    def read_again(self):
        """Read and show settings.json when it changed since this window read it; whether it had."""
        stamp = self._stamp()
        if not stamp or stamp == self.stamp:
            return False
        self.settings = WindowSettings()
        self.stamp = self._stamp()        # loading writes the file: without this the window rewrites it every 2 s
        self.refresh()
        return True

    def show_playback(self):
        """All of Playback: what the program does now, and what the settings say."""
        self.show_speaking()
        self.skip_switch.set(self.settings["skip_summaries"])
        self.volume_slider.set(self.settings["volume"])
        self.volume_slider._saved = self.settings["volume"]
        self.lower_slider.set(self.settings["lower_others"])
        self.lower_slider._saved = self.settings["lower_others"]

    def show_speaking(self):
        """Talkback Voice and Hold replies follow the running program, and settings.json when there is no program to
        ask. What the program said, or None. While a click is on its way the program still says what was before it."""
        if self.untold:
            return None
        state = program_state(self.settings["port"])
        now = state or self.settings
        self.voice_switch.set(now["enabled"])
        self.show_hold(now["enabled"], now["hold"])
        return state

    def show_hold(self, enabled, hold):
        """The switch of Hold replies and the words under its name, which can be longer or shorter than the last."""
        self.hold_switch.set(enabled and hold)
        self.hold_switch.fade(not enabled)
        row, words = self.hold_switch.master, HOLD_WORDS[hold if enabled else None]
        if row.note.cget("text") != words:
            self._say_under(row, words)
            self.fit()

    def toggle_speaking(self, wanted):
        """Move at once, write the file, then tell the running program beside the window.

        The write is a few milliseconds; the request to the program is not, so it happens on a thread and the result
        comes back through `results`. That is what used to make the switch feel stuck for a second.
        """
        self.voice_switch.set(wanted)
        self.settings.reload()           # every save here starts from the file: the program writes talkers to it
        self.settings["enabled"] = wanted
        self.settings.save()
        self.stamp = self._stamp()
        self.show_hold(wanted, self.settings["hold"])          # off ended Hold too
        self._tell("voice", wanted, set_speaking)

    def toggle_hold(self, wanted):
        """The same for Hold replies. While Talkback Voice is off there is nothing to hold, and a click does nothing."""
        if self.hold_switch.faded:
            return
        self.show_hold(True, wanted)
        self.settings.reload()
        self.settings["hold"] = wanted
        self.settings.save()
        self.stamp = self._stamp()
        self._tell("hold", wanted, set_hold)

    def toggle_skip(self, wanted):
        """Move at once, then write it and tell the running program, which follows it from the next reply it speaks."""
        self.skip_switch.set(wanted)
        self._save_and_reload("skip_summaries", wanted)

    def toggle_names(self, wanted):
        """The same for Reads Agent Names before talkback."""
        self.names_switch.set(wanted)
        self._save_and_reload("say_names", wanted)

    def show_agents(self):
        """The switch over the list, and the list while it is open: a closed one is drawn when it opens."""
        self.names_switch.set(self.settings["say_names"])
        if self.tab == "Agents":
            self.agents.follow()

    def _tell(self, kind, wanted, ask):
        """Tell the program on a thread, after what it was told before: two quick clicks arrive in their order."""
        before, port, results = self.telling, self.settings["port"], self.results

        def work():
            if before:
                before.join()
            results.put((kind, wanted, ask(port, wanted)))
        self.untold += 1
        self.telling = threading.Thread(target=work, daemon=True)
        self.telling.start()

    def hold_not_taken(self):
        """The program did not do what the click on Hold replies asked. The row and the file go back to what it does;
        when none runs, the file decides, and the next start follows it. A later click settles it by itself."""
        if self.untold:
            return
        state = self.show_speaking()
        if state is None:
            return talkback.note("console: hold switched, program not running")
        self.settings.reload()
        self.settings["hold"] = state["hold"]
        self.settings.save()
        self.stamp = self._stamp()
        talkback.note("console: hold not switched, the program did not take it")

    def _save_and_reload(self, key, value):
        """Write one setting and ask the running program to read settings.json again."""
        self.settings.reload()
        self.settings[key] = value
        self.settings.save()
        self.stamp = self._stamp()
        threading.Thread(target=lambda: self.results.put(
            (key, value, reload_running(self.settings["port"]))), daemon=True).start()

    def poll_tailnet(self):
        self.ask_tailnet()
        self.after(TAILNET_EVERY, self.poll_tailnet)

    def ask_tailnet(self):
        """Ask Tailscale on a thread, which can take seconds; the answer comes back through `results`. The thread holds
        the queue and not the window, which may be closed by then."""
        self.asked += 1
        number, results = self.asked, self.results
        threading.Thread(target=lambda: results.put(("tailnet", number, tailnet.status())), daemon=True).start()

    def tailnet_answered(self, number, found):
        """Show what Tailscale said, and switch on if a click waited for it. An older question can be answered last."""
        if number > self.answered:
            self.answered, self.tailnet = number, found
        if self.devices_click and number >= self.devices_click:
            self.devices_click = None
            if self.tailnet:
                self._save_and_reload("tailscale_devices", True)
        self.show_devices()
        if self.adding:
            self.adding.follow()

    def toggle_devices(self, wanted):
        """Off at once. On only after Tailscale says it runs, asked again at each click: it may have started since."""
        if not wanted:
            self.devices_click = None
            self._save_and_reload("tailscale_devices", False)
            self.show_devices()
        elif not self.devices_click:
            self.ask_tailnet()
            self.devices_click = self.asked

    def show_devices(self):
        """The switch and what stands under it, drawn again only when they should show something else."""
        on = self.settings["tailscale_devices"]
        missing = self.answered > 0 and self.tailnet is None
        self.devices_switch.set(on)
        self.devices_switch.fade(missing and not on)
        works = bool(self.tailnet) and on
        shown = (missing, works and door_is_shut(), device_lines(datetime.date.today()) if works else ())
        if shown == self.devices_shown:
            return
        self.devices_shown = shown
        for child in self.devices_panel.winfo_children():
            child.destroy()
        if missing:
            line = self._panel_line("Tailscale is not running on this PC. Install it and sign in, then switch this on.",
                                    self.c["text"])
            button(line, "Get Tailscale", lambda: webbrowser.open(TAILSCALE_DOWNLOAD), self.c, "accent",
                   background=self.c["accent_soft"]).pack(side="right")
        elif shown[1]:
            self._panel_line("Your other computers cannot reach this PC yet. talkback.log says why.", self.c["warn"])
        for device in shown[2]:
            self._device_row(*device)
        if any(shown):
            self.devices_panel.pack(fill="x")
        else:
            self.devices_panel.pack_forget()
        self.fit()

    def _panel_line(self, words, colour):
        """What is wrong with Tailscale devices, on a tint under its row."""
        line = tk.Frame(self.devices_panel, bg=self.c["accent_soft"], padx=20, pady=8)
        line.pack(fill="x")
        tk.Label(line, text=words, bg=self.c["accent_soft"], fg=colour, padx=0, bd=0, font=font(9)).pack(side="left")
        return line

    def _device_row(self, device_id, name, state, removed):
        """Another computer: its name, when it was last heard, and Remove, or Allow once it is removed."""
        divider(self.devices_panel, self.c)
        name = middle_cut(name, DEVICE_NAME_WIDTH, tkfont.Font(font=font(11, "bold")).measure)
        button(self._card_row(self.devices_panel, name, state), "Allow" if removed else "Remove",
               lambda: self.remove_device(device_id, not removed), self.c).pack(side="right")

    def remove_device(self, device_id, removed):
        """Remove or Allow. The program reads the file at each request, so there is nothing to reload."""
        try:
            talkback.set_device_removed(device_id, removed)
        except (OSError, ValueError) as e:       # the row stays as the file has it
            talkback.note(f"console: devices.json was not changed ({type(e).__name__})")
        self.show_devices()

    def add_computer(self):
        self.read_again()            # the program can have switched Tailscale devices off since the last look
        ComputerDialog(self).show()

    def copy_setup(self):
        self.copy(setup_text(self.tailnet.name, self.settings["tailscale_port"]))

    def copy(self, words):
        self.clipboard_clear()
        self.clipboard_append(words)

    def set_volume(self, value):
        self._save_and_reload("volume", value)

    def set_lower_others(self, value):
        self._save_and_reload("lower_others", value)

    def refresh(self):
        """Everything on screen comes from one read of settings: the toggle and the voice order table."""
        self.show_playback()
        self.show_agents()
        self.show_devices()
        self._provider_table()

        self.startup_on.set(startup_enabled())
        self.switch.set(self.startup_on.get())
        self.desktop_on.set(desktop_enabled())
        self.desktop_switch.set(self.desktop_on.get())
        missing = missing_packages()
        problems = [line for line in self.settings.problems if line]
        if problems or missing:            # the only lines worth a word: something is wrong, or something is missing
            self.status.configure(text=problems[0] if problems else "Missing: " + ", ".join(missing),
                                  fg=self.c["bad"] if problems else self.c["warn"])
        if missing and (HERE / "requirements.txt").is_file():
            self.install.pack(side="left", padx=(12, 0))
        else:
            self.install.pack_forget()
        if problems or missing:
            self.bottom.grid()
        else:
            self.bottom.grid_remove()
        self.fit()

    def fit(self):
        """Size the window to its tallest page, so nothing is cut off and opening a tab changes nothing about it. Where
        the screen is too small for that, the list of agents gets shorter before its page has to scroll."""
        self.scroller.settle()
        extra = self.bottom.winfo_reqheight() if self.bottom.winfo_manager() else 0  # grid_remove() keeps a size
        extra += self.top.winfo_reqheight()
        pages = {name: page.winfo_reqheight() for name, page in self.pages.items()}
        listed = self.agents.winfo_reqheight()
        pages["Agents"] += AGENTS_HEIGHT - listed
        note = self.hold_switch.master.note
        if not note.winfo_manager():       # its room is kept, so the window stays as it is when the line comes
            pages["Playback"] += note.winfo_reqheight() + 2
        needed = max(pages.values()) + extra + 2
        width = self.winfo_width() if self.winfo_width() > 1 else 1000
        height = min(max(560, needed), self.winfo_screenheight() - 120)
        moved = self._moved_up(height)
        self.minsize(width, height)      # else Tk brings a window of fixed size back from the taskbar without its size
        self.scroller.canvas.configure(height=height - extra)
        room = AGENTS_HEIGHT - max(0, pages["Agents"] - (height - extra))
        if listed != max(room, AGENTS_LEAST):
            self.agents.canvas.configure(height=max(room, AGENTS_LEAST))
        place(self, f"{width}x{height}{moved}")

    def _frame(self):
        """(x, y, the width and the height that Windows' frame and title bar add to what this window shows)."""
        x, y = self.winfo_x(), self.winfo_y()
        edge = self.winfo_rootx() - x                     # as wide on the right and below as on the left
        return x, y, 2 * edge, self.winfo_rooty() - y + edge

    def _moved_up(self, height):
        """The position to add to the new size: "" leaves the window where the user put it. Only one that gets higher,
        and by that ends below the work area, goes up: by what is missing, and by no more than it gained."""
        gained = height - self.winfo_height()
        area = work_area(self) if gained > 0 and self.state() != "iconic" else None
        if not area:
            return ""
        x, y, _, more = self._frame()
        up = min(y + height + more - area[3], gained, y - area[1])      # the title bar stays in sight
        return f"+{x}+{y - up}" if up > 0 else ""

    def open_inside(self):
        """Once, at opening: into the work area, when Windows placed the window partly outside it."""
        self.update_idletasks()
        area = work_area(self) if self.state() != "iconic" else None
        if not area:
            return
        left, top, right, bottom = area
        x, y, wider, higher = self._frame()
        inside = (max(left, min(x, right - self.winfo_width() - wider)),
                  max(top, min(y, bottom - self.winfo_height() - higher)))
        if inside != (x, y):
            place(self, f"+{inside[0]}+{inside[1]}")

    def _provider_table(self):
        """The voice order. Rows are placed at fixed positions, so a change of order alone slides them there; anything
        else about a row draws the table again."""
        rows = provider_rows(self.settings)
        signature = sorted((entry["id"], entry["label"], model_words(entry), key_words(entry),
                            talkback.active_set(entry)["voice"], entry["engine"]) for entry in rows)
        order = [entry["id"] for entry in rows]
        if signature == self.provider_signature:   # nothing is drawn again (a redraw is a white flash)
            for entry in rows:
                line = self.provider_lines.get(entry["id"], {})
                if "switch" in line:
                    line["switch"].set(entry.get("enabled", True))
            if order != self.provider_order:
                self.provider_order = order
                self._arrows()
                self._slide()
            return
        self.provider_signature, self.provider_order = signature, order
        self._stop_slide()
        for child in self.provider_card.winfo_children():
            child.destroy()
        self.provider_lines = {}
        if not rows:
            self._empty_row(self.provider_card, "No providers yet. Add one and give it a key.")
            return
        inner = tk.Frame(self.provider_card, bg=self.c["card"], padx=18)
        inner.pack(fill="x")
        head = tk.Frame(inner, bg=self.c["card"], height=36)
        head.pack(fill="x")
        for name, x, width in self._columns():
            tk.Label(head, text=name.upper(), bg=self.c["card"], fg=self.c["muted"], font=font(8, "bold"),
                     anchor="w", padx=0, bd=0).place(x=x, rely=0.6, anchor="w", width=width)
        self.provider_body = tk.Frame(inner, bg=self.c["card"], height=ORDER_ROW * len(rows))
        self.provider_body.pack(fill="x", pady=(0, 6))
        for index, entry in enumerate(rows):
            self._provider_row(entry, index)
        self._arrows()

    def _columns(self):
        """(name, left edge, width) of each column of the voice order table."""
        x = 0
        for name, width in ORDER_COLUMNS:
            yield name, x, width
            x += width

    def _provider_row(self, entry, index):
        """One source: its arrows, name, model, key, voice, Change, then Edit (Add key without one). The voice on this
        PC takes no key and has a switch where the others have Edit.

        Only the buttons and the switch do anything. The row does not open and does not light up under the pointer, so a
        mis-click on a table is a mis-click on nothing.
        """
        row = tk.Frame(self.provider_body, bg=self.c["card"], height=ORDER_ROW)
        row.place(x=0, y=ORDER_ROW * index, relwidth=1)
        tk.Frame(row, bg=self.c["line"], height=1).place(x=0, y=0, relwidth=1)    # the line above it, which moves too
        columns = [(x, width) for _, x, width in self._columns()]

        def put(widget, column, width=None):
            widget.place(x=columns[column][0], rely=0.5, anchor="w", **({"width": width} if width else {}))

        def words(column, text, colour, weight="normal"):
            face = tkfont.Font(font=font(10, weight))
            room = columns[column][1] - 12
            put(tk.Label(row, text=middle_cut(text, room, face.measure), bg=self.c["card"], fg=colour,
                         font=font(10, weight), anchor="w", padx=0, bd=0), column, room)

        line = {"row": row, "y": ORDER_ROW * index}
        holder = tk.Frame(row, bg=self.c["card"])
        for name, text, step in (("up", "↑", -1), ("down", "↓", 1)):
            arrow = button(holder, text, lambda step=step, sid=entry["id"]: self.move_provider(sid, step), self.c,
                           "ghost", disabledforeground=blend(self.c["text"], self.c["card"], 0.28))
            arrow.configure(font=font(11), padx=8, pady=2, width=1)
            arrow.pack(side="left")
            line[name] = arrow
        holder.place(x=columns[0][0] - 8, rely=0.5, anchor="w")    # the arrow, not its padding, starts the column
        speaks = talkback.can_speak(entry)
        words(1, name_words(entry), self.c["text"] if speaks else self.c["muted"], "bold" if speaks else "normal")
        words(2, model_words(entry), self.c["muted"])
        words(3, key_words(entry), key_colour(entry, self.c), "bold")
        words(4, talkback.active_set(entry)["voice"], self.c["text"])
        put(button(row, "Change", lambda sid=entry["id"]: self.change_voice(self.settings.source(sid)), self.c,
                   "ghost"), 5)
        if entry["engine"] in talkback.KEYED:
            put(button(row, edit_words(entry), lambda sid=entry["id"]: self.edit_provider(self.settings.source(sid)),
                       self.c, "ghost"), 6)
        else:
            line["switch"] = Switch(row, self.c, entry.get("enabled", True),
                                    lambda on, sid=entry["id"]: self.switch_source(sid, on))
            line["switch"].place(x=columns[6][0] + 12, rely=0.5, anchor="w")     # under the others' button words
        self.provider_lines[entry["id"]] = line

    def _arrows(self):
        """Grey the arrow that leads nowhere: up on the top row, down on the last one."""
        for index, source_id in enumerate(self.provider_order):
            line = self.provider_lines[source_id]
            for name, works in zip(("up", "down"), arrow_states(len(self.provider_order), index)):
                line[name].configure(state="normal" if works else "disabled", cursor="hand2" if works else "arrow")

    def _stop_slide(self):
        if self.sliding:
            self.after_cancel(self.sliding)
            self.sliding = None

    def _slide(self):
        """Move every row from where it is now to its place in the order; a click during a slide starts from there."""
        self._stop_slide()
        moves = [(self.provider_lines[source_id], self.provider_lines[source_id]["y"], ORDER_ROW * index)
                 for index, source_id in enumerate(self.provider_order)]
        began = time.monotonic()

        def step():
            part = (time.monotonic() - began) / SLIDE_SECONDS
            for line, start, end in moves:
                line["y"] = slid(start, end, part)
                line["row"].place_configure(y=line["y"])
            self.sliding = self.after(10, step) if part < 1 else None

        step()

    def move_provider(self, source_id, step):
        """An arrow: write the new order, slide the rows, and tell the running program from beside the window."""
        if not self.settings.move_source(source_id, step):
            return
        self.stamp = self._stamp()
        if source_id in self.provider_lines:
            self.provider_lines[source_id]["row"].lift()     # the row that was clicked passes over the other
        port = self.settings["port"]
        threading.Thread(target=lambda: self.results.put(("order", step, reload_running(port))), daemon=True).start()
        self._provider_table()

    def switch_source(self, source_id, on):
        """The switch of the voice on this PC: write it, show it, and tell the running program from beside."""
        self.settings.reload()
        self.settings.source(source_id)["enabled"] = on
        self.settings.save()
        self.stamp = self._stamp()
        port = self.settings["port"]
        threading.Thread(target=lambda: self.results.put(("order", on, reload_running(port))), daemon=True).start()
        self._provider_table()

    def _empty_row(self, parent, words):
        tk.Label(parent, text=words, bg=self.c["card"], fg=self.c["muted"], font=font(9), padx=18,
                 pady=14).pack(anchor="w")

    # ── Changing things ──

    def save_and_reload(self):
        """Write settings.json, then have the running program read it, so the tray matches this window."""
        self.settings.save()
        self.stamp = self._stamp()
        running = reload_running(self.settings["port"])
        talkback.note(f"console: settings saved, program {'reloaded' if running else 'not running'}")
        self.refresh()

    def edit_provider(self, entry):
        ProviderDialog(self, entry).show()

    def add_provider(self):
        ProviderDialog(self, None).show()

    def change_voice(self, entry):
        VoiceDialog(self, entry).show()

    def toggle_startup(self, wanted):
        """The switch moves at once; the shortcut is written on a thread, and snaps back if it could not be written."""
        self.startup_on.set(wanted)
        self.switch.set(wanted)
        threading.Thread(target=lambda: self.results.put(("startup", wanted, set_startup(wanted))),
                         daemon=True).start()

    def toggle_desktop(self, wanted):
        """The same for the desktop link: move at once, write or delete it on a thread, snap back if it failed."""
        self.desktop_on.set(wanted)
        self.desktop_switch.set(wanted)
        threading.Thread(target=lambda: self.results.put(("desktop", wanted, set_desktop(wanted))),
                         daemon=True).start()

    def drain(self):
        """What the switch threads finished, applied where Tk is safe: the one place they report back."""
        while True:
            try:
                kind, wanted, ok = self.results.get_nowait()
            except queue.Empty:
                break
            if kind in ("voice", "hold"):
                self.untold -= 1
            if kind == "voice" and not ok:
                talkback.note("console: voice switched, program not running")
            elif kind == "hold" and not ok:
                self.hold_not_taken()
            elif kind == "startup" and not (ok and startup_enabled() == wanted):
                self.startup_on.set(not wanted)
                self.switch.set(not wanted)
                messagebox.showerror("The shortcut was not changed",
                                     "Agent Talkback could not write its login shortcut in the Startup folder.",
                                     parent=self)
            elif kind == "desktop" and not (ok and desktop_enabled() == wanted):
                self.desktop_on.set(not wanted)
                self.desktop_switch.set(not wanted)
                messagebox.showerror("The shortcut was not changed",
                                     "Agent Talkback could not write its shortcut on the desktop.", parent=self)
            elif kind == "tailnet":
                self.tailnet_answered(wanted, ok)
        self.after(120, self.drain)

    def install_packages(self):
        requirements = HERE / "requirements.txt"
        if not requirements.is_file():
            return messagebox.showinfo("Install the packages", "Run: pip install ptts sounddevice pystray Pillow",
                                       parent=self)
        subprocess.Popen([str(Path(sys.executable).with_name("python.exe")), "-m", "pip", "install",
                          "-r", str(requirements)], creationflags=0x00000010)


# ── The list of agents ────────────────────────────────────────────────────────────────────────────

class AgentList(Scroll):
    """One row for each folder heard: a switch for whether it speaks, one for a custom voice, and the tray's voice menu
    to choose it.

    A row is kept as long as its folder is listed, and only one that shows something else is touched. Rows are placed at
    heights of their own making, so rows that come or go and the view move in one step, and none in view jumps.
    """

    def __init__(self, parent, app):
        super().__init__(parent, app.c, height=AGENTS_HEIGHT)
        self.app, self.c = app, app.c
        self.lines, self.order = {}, []              # talker id: its widgets; the ids from top to bottom
        self.tip = self.tip_timer = None
        self.empty = tk.Label(self.body, text="No agent folders yet. Your agents' folders are listed after their first "
                                              "spoken replies.",
                              bg=self.c["card"], fg=self.c["muted"], font=font(9), padx=18, pady=16)

    def opened(self):
        """The tab opens: from the top, the last heard first."""
        self.order = []
        self.canvas.yview_moveto(0)
        self.follow(moved=True)

    def follow(self, moved=False):
        """Show the settings. Known rows keep their order and a new one goes on top. The view stays at the top when it
        is there; else it goes along with the rows in it."""
        rows = {row["id"]: row for row in talker_rows(self.app.settings)}
        order = [key for key in rows if key not in self.order] + [key for key in self.order if key in rows]
        top = self.canvas.canvasy(0)
        seen = [(key, self.lines[key]["y"]) for key in self.order if key in rows and self.lines[key]["y"] >= top]
        held, before = seen[0] if top > 0 and seen else (None, 0)
        for key in [key for key, line in self.lines.items()
                    if key not in rows or line["row"]["folder"] != rows[key]["folder"]]:
            self.hide_tip()
            self.lines.pop(key)["holder"].destroy()
            moved = True
        for key, row in rows.items():
            if key not in self.lines:
                self.lines[key] = self._line(row)
            if self.lines[key]["row"] != row:
                self._show(row)
                moved = True
        if moved or order != self.order:
            self.order = order
            self._arrange(held, before, top)

    def _arrange(self, held, before, top):
        """Put each row under the one before it, and the view where the row `held` stays as far below its edge."""
        self.update_idletasks()                      # each row's height is known after this, and none has moved yet
        height = 0
        for number, key in enumerate(self.order):
            line = self.lines[key]
            line["divider"].configure(bg=self.c["line" if number else "card"])
            if line["y"] != height:
                line["y"] = height
                line["holder"].place(x=0, y=height, relwidth=1)
            height += line["holder"].winfo_reqheight()
        if self.order:
            self.empty.place_forget()
        else:
            self.empty.place(x=0, y=0)
            height = self.empty.winfo_reqheight()
        if held:
            top += self.lines[held]["y"] - before
        self.body.configure(height=height)
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), height))
        self.canvas.yview_moveto(max(0, min(top, height - self.canvas.winfo_height())) / height)
        self.update_idletasks()

    def _line(self, row):
        talker_id = row["id"]
        holder = tk.Frame(self.body, bg=self.c["card"])
        edge = divider(holder, self.c)
        line = tk.Frame(holder, bg=self.c["card"], padx=18, pady=12)
        line.pack(fill="x")
        words = tk.Frame(line, bg=self.c["card"])
        speaks = self._captioned_switch(line, "Active", row["speaks"],
                                        lambda on: self.change(talker_id, speaks=on))
        switch = self._captioned_switch(line, "Custom", row["on"], lambda on: self.toggle(talker_id, on))
        selector = tk.Menubutton(line, bg=self.c["card"], fg=self.c["text"], activebackground=self.c["hover"],
                                 activeforeground=self.c["text"], disabledforeground=self.c["muted"],
                                 font=font(10), relief="flat", bd=0, highlightthickness=1,
                                 highlightbackground=self.c["line"], width=34, anchor="w", padx=10, pady=5)
        selector.pack(side="right", padx=(0, 10))
        words.pack(side="left")
        hint = row["folder"]
        own_name = talkback.shown_name(row)                    # the same name a reply is announced with
        parent_name = hint[:-len(own_name)].rstrip("/")
        bold_font = tkfont.Font(font=font(11, "bold"))
        small_font = tkfont.Font(font=font(9))
        own_text = middle_cut(own_name, FOLDER_HINT_WIDTH, bold_font.measure)
        folder = tk.Label(words, text=own_text, bg=self.c["card"], fg=self.c["text"], font=font(11, "bold"),
                          justify="left")
        folder.pack(anchor="w")
        cut = own_text != own_name
        if parent_name:
            parent_text = middle_cut(parent_name, FOLDER_HINT_WIDTH, small_font.measure)
            parent = tk.Label(words, text=parent_text, bg=self.c["card"], fg=self.c["muted"], font=font(9),
                              justify="left")
            parent.pack(anchor="w")
            cut = cut or parent_text != parent_name
        warning = tk.Label(words, text="", bg=self.c["card"], fg=self.c["warn"], font=font(9), justify="left",
                           wraplength=190)
        chosen = tk.StringVar()
        selector.configure(menu=self._voice_menu(selector, talker_id, chosen))
        self._bind_folder_tip(line, hint, cut)
        return {"row": None, "y": None, "holder": holder, "divider": edge, "folder": folder, "speaks": speaks,
                "switch": switch, "selector": selector, "chosen": chosen, "warning": warning}

    def _bind_folder_tip(self, line, full, cut):
        """A small tooltip with the full folder path when either line was cut in the middle."""
        if not cut:
            return

        def show():
            self.tip = tk.Toplevel(line)
            self.tip.overrideredirect(True)
            tk.Label(self.tip, text=full, bg=self.c["card"], fg=self.c["text"], font=font(9), padx=6, pady=3).pack()
            self.tip.geometry(f"+{line.winfo_rootx()}+{line.winfo_rooty() + line.winfo_height()}")

        def enter(_):
            self.hide_tip()
            self.tip_timer = self.after(500, show)

        line.bind("<Enter>", enter)
        line.bind("<Leave>", lambda event: self.hide_tip())

    def hide_tip(self):
        if self.tip_timer:
            self.after_cancel(self.tip_timer)
        if self.tip:
            self.tip.destroy()
        self.tip = self.tip_timer = None

    def _captioned_switch(self, line, words, on, command):
        """A switch with its name under it: a row has two, so neither can go unnamed."""
        box = tk.Frame(line, bg=self.c["card"], width=96, height=44)
        box.pack_propagate(False)                    # one width for both, so the switches line up down the rows
        box.pack(side="right")
        switch = Switch(box, self.c, on, command)
        switch.pack()
        tk.Label(box, text=words, bg=self.c["card"], fg=self.c["muted"], font=font(8)).pack()
        return switch

    def _voice_menu(self, selector, talker_id, chosen):
        """Provider > model > voice, from the same `voice_menu()` the tray's menu is built from. It is filled each time
        it opens: the providers and voices can have changed since."""
        look = {"tearoff": 0, "font": font(10), "bg": self.c["card"], "fg": self.c["text"],
                "activebackground": self.c["hover"], "activeforeground": self.c["text"], "selectcolor": self.c["text"]}

        def fill():
            menu.delete(0, "end")
            for child in menu.winfo_children():
                child.destroy()
            for provider in talkback.voice_menu(self.app.settings):
                models = tk.Menu(menu, **look)
                for voice_set in provider["sets"]:
                    voices = tk.Menu(models, **look)
                    for voice in voice_set["voices"]:
                        choice = {"source": provider["id"], "set": voice_set["name"], "voice": voice}
                        voices.add_radiobutton(label=voice, variable=chosen,
                                               value=json.dumps(choice, sort_keys=True),
                                               command=lambda choice=choice: self.change(talker_id, voice=choice))
                    models.add_cascade(label=voice_set["name"], menu=voices)
                menu.add_cascade(label=provider["label"], menu=models)
        menu = tk.Menu(selector, postcommand=fill, **look)
        return menu

    def _show(self, row):
        """Bring one row up to date. The selector is greyed while the folder is off or its voice is automatic; a
        folder that is off has its name greyed too."""
        line = self.lines[row["id"]]
        line["row"] = row
        line["speaks"].set(row["speaks"])
        line["folder"].configure(fg=self.c["text" if row["speaks"] else "muted"])
        line["switch"].set(row["on"])
        usable = row["on"] and row["speaks"]
        line["chosen"].set(json.dumps(row["choice"], sort_keys=True))
        line["selector"].configure(text=row["label"] + "  \u25be", state="normal" if usable else "disabled",
                                   cursor="hand2" if usable else "arrow")
        if row["lacking"]:
            line["warning"].configure(text=f"{row['lacking']} is no longer available. Using the automatic voice.")
            line["warning"].pack(anchor="w", pady=(2, 0))
        else:
            line["warning"].pack_forget()

    def toggle(self, talker_id, on):
        """On starts from the voice the folder has been speaking in; off hands it back to the automatic one."""
        self.change(talker_id, voice=automatic_choice(self.app.settings, talker_id) if on else None)

    def change(self, talker_id, **changes):
        """Write it, and all of the window follows. A folder that is no longer listed loses its row instead."""
        if self.app.settings.set_talker(talker_id, **changes):
            self.app.save_and_reload()
        else:
            self.follow()


# ── The dialogs ───────────────────────────────────────────────────────────────────────────────────

class Dialog(tk.Toplevel):
    """A centered window over the console (or over the dialog it was opened from), in the same palette."""

    def __init__(self, app, title, width, height, over=None):
        super().__init__(over or app)
        self.app, self.c, self.width, self.height = app, app.c, width, height
        self.over = over or app
        self.title(title)
        self.configure(bg=self.c["bg"])
        self.transient(self.over)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda event: self.destroy())
        self.grab_set()

    def show(self):
        self.update_idletasks()
        self.fits = not self.height                              # None: as tall as what it holds, so nothing is cut
        self.height = self.height or self.winfo_reqheight()
        over = self.over
        x = over.winfo_rootx() + (over.winfo_width() - self.width) // 2
        y = over.winfo_rooty() + (over.winfo_height() - self.height) // 3
        place(self, f"{self.width}x{self.height}+{max(x, 0)}+{max(y, 0)}")
        dark_title_bar(self, self.c is DARK)
        self.wait_window(self)

    def refit(self):
        """After the content changed: as tall as it now is, where it already stands."""
        if getattr(self, "fits", False):
            self.update_idletasks()
            self.height = self.winfo_reqheight()
            self.geometry(f"{self.width}x{self.height}")

    def head(self, title, note=""):
        box = tk.Frame(self, bg=self.c["bg"], padx=22)
        box.pack(fill="x", pady=(20, 12))
        tk.Label(box, text=title, bg=self.c["bg"], fg=self.c["text"], font=font(16, "bold")).pack(anchor="w")
        if note:
            tk.Label(box, text=note, bg=self.c["bg"], fg=self.c["muted"], font=font(9), justify="left",
                     wraplength=self.width - 44).pack(anchor="w", pady=(4, 0))

    def message(self, words, bad=False):
        """One line under the content: what just happened, or why not."""
        self.note.configure(text=words, fg=self.c["bad"] if bad else self.c["good"])

    def footer(self, buttons, note_label=False, parent=None):
        bar = tk.Frame(parent or self, bg=self.c["bg"], padx=22, pady=16)
        bar.pack(fill="x", side="bottom")
        for text, command, kind in reversed(buttons):  # the last one listed is the rightmost
            button(bar, text, command, self.c, kind, background=self.c["bg"]).pack(side="right", padx=(8, 0))
        if note_label:
            self.note = tk.Label(bar, text="", bg=self.c["bg"], fg=self.c["muted"], font=font(9), anchor="w")
            self.note.pack(side="left")
        return bar

    def message_line(self):
        """The line above the buttons where a form says why it cannot save."""
        self.note = tk.Label(self, text="", bg=self.c["bg"], fg=self.c["muted"], font=font(9), anchor="w",
                             justify="left", wraplength=self.width - 44, padx=22)
        self.note.pack(side="bottom", fill="x")

    def _field(self, parent, key, label, value, hint, masked=False):
        tk.Label(parent, text=label, bg=self.c["bg"], fg=self.c["text"], font=font(9, "bold")).pack(anchor="w",
                                                                                                   pady=(0, 3))
        entry = entry_box(parent, self.c, show="•" if masked else "")
        entry.insert(0, value)
        entry.pack(fill="x", ipady=ENTRY_PAD, pady=(0, 2))
        tk.Label(parent, text=hint, bg=self.c["bg"], fg=self.c["muted"], font=font(8), justify="left",
                 wraplength=self.width - 60).pack(anchor="w", pady=(0, 8))
        self.entries[key] = entry

    def text(self, key):
        return self.entries[key].get().strip()


class ProviderDialog(Dialog):
    """Add or edit a provider. Edit is the one place for a provider: its name, endpoint and key, then its models.

    The models are changed in a working copy (`work`) and written with everything else on Save; Cancel drops them.
    Add provider keeps one form with the first model, because a provider needs one to exist.
    """

    VISIBLE_MODELS = 4            # from the fifth model on, the Models table scrolls

    def __init__(self, app, entry):
        super().__init__(app, "Edit provider" if entry else "Add provider", 640, None)
        self.entry, self.entries = entry, {}
        self.work = copy.deepcopy(entry) if entry else None
        self.head("Edit provider" if entry else "Add provider",
                  "Agent Talkback uses these to call the provider's speech endpoint. Keys are saved in "
                  "secrets/, never in settings.json or git.")
        self.message_line()
        self.footer([("Cancel", self.destroy, "ghost"),
                     ("Save" if entry else "Add provider", self.save, "accent")])
        form = tk.Frame(self, bg=self.c["bg"], padx=22)
        form.pack(fill="both", expand=True, pady=(0, 6))
        self._field(form, "name", "Provider name", entry["label"] if entry else "",
                    "The name shown in the tray and this window, such as OpenRouter.")
        self._field(form, "endpoint", "Endpoint", entry.get("base_url", "") if entry else "",
                    "The OpenAI-compatible base URL, such as https://openrouter.ai/api/v1")
        if entry:
            self._keys(form)
            self._models(form)
        else:
            self._field(form, "model", "Model", "",
                        "The speech model id at that endpoint, such as heygen/heygen-voice-1-turbo:free")
            self.panel = VoicePanel(form, self, 174)
            self.panel.pack(fill="x", pady=(0, 8))
            self._field(form, "key", "API key", "", "Paste it once. It is saved in secrets/ and never shown again.",
                        masked=True)
            self._field(form, "limit", "Max characters per request", "",
                        "Optional. For a model that refuses long text. Groq's limit is 200.")
            self.loaded, self.later = None, None
            for field in ("endpoint", "model"):
                for event in ("<KeyRelease>", "<FocusOut>"):
                    self.entries[field].bind(event, self.model_typed)
            self.load_voices()
        self.bind("<Return>", lambda event: self.save())
        self.entries["name"].focus_set()

    def model_typed(self, event=None):
        """Add provider: read the model's voices once the typing pauses."""
        if self.later:
            self.after_cancel(self.later)
        self.later = self.after(TYPING_PAUSE, self.load_voices)

    def load_voices(self):
        self.later = None
        endpoint, model = self.text("endpoint"), self.text("model")
        if (endpoint, model) == self.loaded:
            return
        self.loaded = (endpoint, model)
        if not (model and endpoint.startswith(("https://", "http://"))):
            return self.panel.clear("Enter the endpoint and the model to see its voices.")
        entry = {"id": "new-provider", "engine": "openai", "base_url": endpoint.rstrip("/"), "key": ""}
        self.panel.load(entry, {"name": "Default", "model": model, "voice": "", "voices": []}, self.new_key)

    def new_key(self):
        """The key as typed in Add provider, for Test."""
        key = self.text("key")
        return [(1, key)] if key and talkback._fits_a_header(key) else []

    def chosen_voice(self):
        """Add provider's (voice, voices); ValueError says what is missing."""
        if (self.text("endpoint"), self.text("model")) != self.loaded:
            self.load_voices()
        return self.panel.choice()

    def _keys(self, parent):
        """The API keys: one masked field each, Add key, and the note on terms once there is more than one."""
        tk.Label(parent, text="API keys", bg=self.c["bg"], fg=self.c["text"], font=font(9, "bold")).pack(anchor="w",
                                                                                                       pady=(0, 3))
        self.key_list = tk.Frame(parent, bg=self.c["bg"])      # shortcut: no scroll, fine for a handful of keys
        self.key_list.pack(fill="x")
        under = tk.Frame(parent, bg=self.c["bg"])
        under.pack(fill="x")
        tk.Label(under, text="A saved key shows as dots. Type over it to replace it.", bg=self.c["bg"],
                 fg=self.c["muted"], font=font(8)).pack(side="left")
        button(under, "+  Add key", lambda: self.add_key(None), self.c, "ghost",
               background=self.c["bg"]).pack(side="right")
        holder = tk.Frame(parent, bg=self.c["bg"])
        holder.pack(fill="x", pady=(0, 6))
        tk.Frame(holder, bg=self.c["bg"], height=1).pack()      # keeps the holder's height right once the note goes
        self.terms = tk.Label(holder, text=TERMS_NOTE, bg=self.c["bg"], fg=self.c["warn"], font=font(9))
        self.key_rows = []
        for number in key_slots(self.entry):
            self.add_key(number)

    def add_key(self, number):
        """One key row; `number` is the saved key's, or None for a new one."""
        row = tk.Frame(self.key_list, bg=self.c["bg"])
        row.pack(fill="x", pady=(0, 6))
        name = tk.Label(row, bg=self.c["bg"], fg=self.c["muted"], font=font(9), width=6, anchor="w")
        name.pack(side="left")
        box = entry_box(row, self.c, show="•")
        line = {"number": number, "row": row, "name": name, "box": box, "dots": False}
        line["remove"] = button(row, "Remove", lambda: self.remove_key(line), self.c, "ghost",
                                background=self.c["bg"])

        def dots(event=None):            # a saved key's field holds stand-in dots until someone types in it
            if line["number"] is not None and not box.get():
                box.insert(0, SAVED_KEY)
                line["dots"] = True

        def clear(event=None):
            if line["dots"]:
                box.delete(0, "end")
                line["dots"] = False

        box.bind("<FocusIn>", clear)
        box.bind("<FocusOut>", dots)
        dots()
        box.pack(side="left", fill="x", expand=True, ipady=ENTRY_PAD)
        self.key_rows.append(line)
        self.label_keys()
        if number is None and len(self.key_rows) > 1:
            box.focus_set()

    def remove_key(self, line):
        """Drop a row; its key goes when Save is pressed."""
        line["row"].destroy()
        self.key_rows.remove(line)
        self.label_keys()

    def label_keys(self):
        """Number the rows, offer Remove while more than one is left, and show the note on terms."""
        several = len(self.key_rows) > 1
        for place, line in enumerate(self.key_rows, start=1):
            line["name"].configure(text=f"Key {place}")
            if several:
                line["remove"].pack(side="right", padx=(6, 0), before=line["box"])
            else:
                line["remove"].pack_forget()
        if several:
            self.terms.pack(anchor="w")
        else:
            self.terms.pack_forget()
        self.refit()

    def typed_keys(self):
        """The key rows as save_keys() takes them: a field still showing dots was not typed in."""
        return [(line["number"], "" if line["dots"] else line["box"].get().strip()) for line in self.key_rows]

    def _models(self, parent):
        """The Models part: a head with + Add model on its right, the table, and the line that says when it saves."""
        head = tk.Frame(parent, bg=self.c["bg"])
        head.pack(fill="x", pady=(8, 8))
        tk.Label(head, text="Models", bg=self.c["bg"], fg=self.c["text"], font=font(12, "bold")).pack(side="left")
        button(head, "+  Add model", lambda: self.open_model(None), self.c, "ghost",
               background=self.c["bg"]).pack(side="right")
        self.models_card = card(parent, self.c)
        self.models_card.pack(fill="x")
        tk.Label(parent, text="Press Save to keep changes to models.", bg=self.c["bg"], fg=self.c["muted"],
                 font=font(8)).pack(anchor="w", pady=(4, 0))
        self.draw_models()

    def draw_models(self):
        """One row per model of the working copy, in its order, the one in use first: number, model, voice, Edit,
        Remove."""
        for child in self.models_card.winfo_children():
            child.destroy()
        sets = self.work["sets"]
        holder = self.models_card
        if len(sets) > self.VISIBLE_MODELS:
            scroll = Scroll(self.models_card, self.c, height=44 * self.VISIBLE_MODELS + 40)
            scroll.pack(fill="x")
            holder = scroll.body
        grid = table(holder, (("", 0), ("Model", 4), ("Voice", 2), ("", 0)), self.c)
        for row, voice_set in enumerate(sets, start=1):
            tk.Label(grid, text=f"Model {row}", bg=self.c["card"], fg=self.c["muted"], font=font(9),
                     anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 14), pady=9)
            tk.Label(grid, text=voice_set.get("model") or "—", bg=self.c["card"], fg=self.c["text"],
                     font=font(10), anchor="w").grid(row=row, column=1, sticky="w", padx=(0, 14))
            tk.Label(grid, text=voice_set["voice"], bg=self.c["card"], fg=self.c["text"],
                     font=font(10), anchor="w").grid(row=row, column=2, sticky="w", padx=(0, 14))
            actions = tk.Frame(grid, bg=self.c["card"])
            actions.grid(row=row, column=3, sticky="e", pady=3)
            button(actions, "Edit", lambda name=voice_set["name"]: self.open_model(name), self.c,
                   "ghost").pack(side="left")
            if len(sets) > 1:
                button(actions, "Remove", lambda name=voice_set["name"]: self.remove_model(name), self.c,
                       "ghost").pack(side="left")
        self.refit()

    def open_model(self, name):
        """Add model (name None) or Edit model, over this dialog; this dialog takes the grab back afterwards."""
        ModelDialog(self, name).show()
        try:
            self.grab_set()
        except tk.TclError:          # this dialog was closed meanwhile
            pass

    def remove_model(self, name):
        self.work = without_model(self.work, name)
        self.draw_models()

    def save(self):
        name, endpoint = self.text("name"), self.text("endpoint")
        key = "" if self.entry else self.text("key")      # Edit provider has key rows: typed_keys()
        if not name:
            return self.message("Enter a name for the provider.", bad=True)
        if not endpoint.startswith(("https://", "http://")):
            return self.message("The endpoint must start with https:// or http://.", bad=True)
        if not self.entry and len(self.app.settings["sources"]) >= talkback.MAX_SOURCES:
            return self.message(f"Talkback holds {talkback.MAX_SOURCES} providers at most. Raise MAX_SOURCES in "
                                "talkback.py to add more.", bad=True)
        if self.entry:
            spec = copy.deepcopy(self.work)
        else:
            spec = self._new_spec(name)
            if spec is None:
                return
        spec.update(label=name, base_url=endpoint, key=spec.get("key") or f"file:secrets/{spec['id']}.local")
        clean, problems = talkback.clean_source(spec)
        if clean is None:
            return self.message(problems[0] if problems else "That provider cannot be used.", bad=True)
        had_key = bool(self.entry) and bool(talkback.keys_of(self.entry))
        try:
            if self.entry:
                talkback.save_keys(clean, self.typed_keys())
            elif key:
                talkback.save_secret(clean["id"], key)
                clean["key"] = f"file:secrets/{clean['id']}.local"
        except (OSError, ValueError) as error:
            return self.message(str(error), bad=True)
        self.app.settings.reload()      # as late as can be: only this provider is the dialog's to write
        sources = self.app.settings["sources"]
        first_key = not had_key and bool(talkback.keys_of(clean))
        if self.entry and not first_key:
            sources[[entry["id"] for entry in sources].index(clean["id"])] = clean
        else:                       # new, or heard for the first time: whoever adds a key wants that voice
            others = [entry for entry in sources if entry["id"] != clean["id"]]
            sources[:] = with_new(others, clean, talkback.can_speak(clean))
        self.app.save_and_reload()
        self.destroy()

    def _new_spec(self, name):
        """Add provider: the new source with its first model, or None after saying what is missing."""
        model, limit = self.text("model"), self.text("limit")
        if not model:
            return self.message("Enter a model id this provider accepts.", bad=True)
        try:
            voice, voices = self.chosen_voice()
        except ValueError as missing:
            return self.message(str(missing), bad=True)
        if limit and not (limit.isdigit() and int(limit) >= 40):
            return self.message("Max characters is a whole number, 40 or more, or blank.", bad=True)
        voice_set = {"name": "Default", "model": model, "voice": voice, "voices": voices or [voice]}
        if limit:
            voice_set["request_limit"] = int(limit)
        source_id = new_id(name, {entry["id"] for entry in self.app.settings["sources"]} | talkback.ids_with_keys())
        return {"id": source_id, "engine": "openai", "set": "Default", "sets": [voice_set]}


class ModelDialog(Dialog):
    """Add model or Edit model, opened from Edit provider. It changes that dialog's working copy, not settings."""

    def __init__(self, owner, name=None):
        voice_set = next((item for item in owner.work["sets"] if item["name"] == name), None)
        title = "Edit model" if voice_set else "Add model"
        super().__init__(owner.app, title, 640, None, over=owner)
        self.owner, self.name, self.entries = owner, name, {}
        self.voice_set = voice_set or {}
        label = owner.work["label"]
        self.head(title, f"A voice model for {label}, on the same endpoint and key." if voice_set else
                  f"Another voice model for {label}, on the same endpoint and key.")
        self.message_line()
        self.footer([("Cancel", self.destroy, "ghost"), ("Save" if voice_set else "Add model", self.save, "accent")])
        form = tk.Frame(self, bg=self.c["bg"], padx=22)
        form.pack(fill="both", expand=True, pady=(0, 6))
        self._field(form, "model", "Model", self.voice_set.get("model", ""),
                    f"The speech model id at {label}, such as fish-audio/s2.1-pro-free:free")
        self.panel = VoicePanel(form, self, 220)
        self.panel.pack(fill="x", pady=(0, 8))
        self._field(form, "limit", "Max characters per request", str(self.voice_set.get("request_limit") or ""),
                    "Optional. For a model that refuses long text. Groq's limit is 200.")
        self.loaded, self.later = None, None
        for event in ("<KeyRelease>", "<FocusOut>"):
            self.entries["model"].bind(event, self.model_typed)
        self.bind("<Return>", lambda event: self.save())
        self.entries["model"].focus_set()
        self.load_voices()

    def model_typed(self, event=None):
        """Read the new model's voices once the typing pauses."""
        if self.later:
            self.after_cancel(self.later)
        self.later = self.after(TYPING_PAUSE, self.load_voices)

    def load_voices(self):
        self.later = None
        model = self.text("model")
        if model == self.loaded:
            return
        self.loaded = model
        if not model:
            return self.panel.clear("Enter the model id to see its voices.")
        spec = self.voice_set if model == self.voice_set.get("model") else {
            "name": set_name_for(model), "model": model, "voice": "", "voices": [],
            "format": talkback.active_set(self.owner.work).get("format")}
        self.panel.load(self.owner.work, spec, lambda: talkback.keys_of(self.owner.work))

    def save(self):
        limit = self.text("limit")
        if limit and not (limit.isdigit() and int(limit) >= 40):
            return self.message("Max characters is a whole number, 40 or more, or blank.", bad=True)
        if not self.text("model"):
            return self.message("Enter a model id this provider accepts.", bad=True)
        if self.text("model") != self.loaded:             # Enter before the pause: that model's voices come first
            return self.load_voices()
        try:
            voice, voices = self.panel.choice()
        except ValueError as missing:
            return self.message(str(missing), bad=True)
        if self.name:
            clean, problem = edited_model(self.owner.work, self.name, self.text("model"), voice, limit, voices)
        else:
            clean, problem = with_model(self.owner.work, self.text("model"), voice, limit, voices)
        if clean is None:
            return self.message(problem, bad=True)
        self.owner.work = clean
        self.owner.draw_models()
        self.destroy()


class VoicePanel(tk.Frame):
    """A model's voices, the one place a voice is chosen. Where Talkback can get a list, it is a grid of tiles and
    nothing is typed; where it cannot, one voice id is typed and it is the model's only voice. Test is on both.

    A dialog calls `load()` for a model and `choice()` when it saves; `on_pick` is told of a choice as it is made.
    """

    def __init__(self, parent, dialog, height, on_pick=None):
        super().__init__(parent, bg=dialog.c["bg"])
        self.dialog, self.c, self.on_pick = dialog, dialog.c, on_pick
        self.state, self.kind, self.entry, self.voice_set = "empty", "", None, {}
        self.rows, self.saved, self.listed, self.picked = [], [], None, ""
        self.keys = lambda: []
        self.token, self.pending, self.timer = 0, None, None
        self.news = queue.Queue()                      # what the fetch and Test threads hand back
        self.waiting_for = 0
        self.stop = threading.Event()                  # ends the test line that is playing
        self.line = tk.Frame(self, bg=self.c["bg"])
        self.line.pack(fill="x")
        self.status = tk.Label(self.line, text="", bg=self.c["bg"], fg=self.c["muted"], font=font(9), anchor="w")
        self.status.pack(side="left", pady=4)
        self.retry = button(self.line, "Retry", self.again, self.c, "ghost", background=self.c["bg"])
        self.search = tk.Frame(self, bg=self.c["bg"])
        self.query = tk.StringVar()
        self.filter_box = entry_box(self.search, self.c, textvariable=self.query)
        self.filter_box.pack(fill="x", ipady=ENTRY_PAD)
        self.filter_box.bind("<KeyRelease>", self.filter_later)
        self.filter_hint = tk.Label(self.search, text="", bg=self.c["bg"], fg=self.c["muted"], font=font(8))
        self.filter_hint.pack(anchor="w", pady=(4, 8))
        self.grid_list = Scroll(self, self.c, height=height)
        self.typed = tk.Frame(self, bg=self.c["bg"])
        tk.Label(self.typed, text="Voice id", bg=self.c["bg"], fg=self.c["text"], font=font(9, "bold")).pack(
            anchor="w", pady=(0, 3))
        row = tk.Frame(self.typed, bg=self.c["bg"])
        row.pack(fill="x")
        if on_pick:
            button(row, "Save", self.save_typed, self.c, "accent", background=self.c["bg"]).pack(side="right")
        button(row, "▶  Test", lambda: self.test(self.box.get().strip()), self.c, "ghost",
               background=self.c["bg"]).pack(side="right", padx=(8, 0))
        self.box = entry_box(row, self.c)
        self.box.pack(side="left", fill="x", expand=True, ipady=ENTRY_PAD)
        if on_pick:
            self.box.bind("<Return>", lambda event: self.save_typed())
        tk.Label(self.typed, text="This model lists no voices. Enter one voice id: it is the model's only voice.",
                 bg=self.c["bg"], fg=self.c["muted"], font=font(8)).pack(anchor="w", pady=(2, 8))
        self.bind("<Destroy>", self.closed)

    def load(self, entry, voice_set, keys, ticked=None):
        """Show the voices of this model. `voice_set` is {name, model, voice, voices} as saved, or with no voice for a
        model not chosen from yet; `keys` gives the provider's keys when asked; `ticked` is the voice to mark."""
        self.token += 1
        self.entry, self.voice_set, self.keys = entry, voice_set, keys
        self.kind = voice_kind(entry, voice_set.get("model") or "")
        voice = voice_set.get("voice") or ""
        self.saved = saved_voices(voice_set)
        self.picked = voice if ticked is None else ticked
        self.listed = None
        self.query.set("")
        self.box.delete(0, "end")
        self.box.insert(0, voice)
        if self.kind == "typed":
            return self.show("typed", [], "")
        if self.kind == "fixed":
            self.listed = shipped_voices(entry, voice_set.get("model") or "")
            return self.show("list", list(dict.fromkeys([*self.listed, *self.saved])), "")
        self.show("loading", [], "Getting the voice list...")
        saved, token = self.saved, self.token
        key = next((value for _, value in keys()), "")
        model = voice_set.get("model") or ""

        def work():
            try:
                found = fetch_voices(entry, model, key)
                self.news.put(("list", token, found, saved, ""))
            except Exception as error:
                talkback.note(f"console: no voice list from {entry['id']} ({talkback._error_name(error)})")
                why = str(error) if isinstance(error, talkback.TalkbackError) else \
                    LIST_FAILED if saved else NO_LIST
                self.news.put(("list", token, None, saved, why))
        self.wait_for(work)

    def clear(self, words):
        """No model to list yet."""
        self.token += 1
        self.show("empty", [], words)

    def again(self):
        self.load(self.entry, self.voice_set, self.keys, self.picked)

    def arrived(self, found, saved, why):
        """The provider answered (or could not be asked): the grid, the one box, or the saved voices and Retry."""
        if why:
            return self.show("failed", saved, why)
        if found is None:
            return self.show("typed", [], "")
        self.listed = found
        self.show("list", found, "")

    def show(self, state, rows, words):
        self.state, self.rows = state, rows
        self.status.configure(text=words, fg=self.c["bad"] if state == "failed" else self.c["muted"])
        if state == "failed":
            self.retry.pack(side="right")
        else:
            self.retry.pack_forget()
        for part in (self.line, self.search, self.grid_list, self.typed):
            part.pack_forget()
        if state != "typed":                  # the one box has nothing to say above it
            self.line.pack(fill="x")
        if state == "typed":
            self.typed.pack(fill="x")
        elif state != "empty":
            if len(rows) >= FILTER_FROM:
                self.filter_hint.configure(text="Type to filter the voices.")
                self.search.pack(fill="x")
            self.grid_list.pack(fill="both", expand=True)
            self.render()
        self.dialog.refit()

    def filter_later(self, event=None):
        if self.pending:
            self.after_cancel(self.pending)
        self.pending = self.after(220, self.render)

    def render(self):
        self.pending = None
        query = self.query.get().strip().lower()
        rows = [voice for voice in self.rows if query in voice.lower()]
        self.grid_list.clear()
        for column in range(TILES_ACROSS):
            self.grid_list.body.grid_columnconfigure(column, weight=1, uniform="tile")
        if not rows and self.state == "list":
            tk.Label(self.grid_list.body, text="No voice matches that.", bg=self.c["card"], fg=self.c["muted"],
                     font=font(9), padx=14, pady=16).grid(row=0, column=0, sticky="w")
        for place, voice in enumerate(rows[:MAX_LISTED]):
            self._tile(voice, place)
        if len(rows) > MAX_LISTED:
            tk.Label(self.grid_list.body, text=f"{len(rows) - MAX_LISTED} more. Type in the filter to narrow the list.",
                     bg=self.c["card"], fg=self.c["muted"], font=font(8), pady=10).grid(
                         row=MAX_LISTED // TILES_ACROSS + 1, column=0, columnspan=TILES_ACROSS, sticky="w")
        if self.state == "list":
            self.status.configure(text=f"{len(rows)} voice{'' if len(rows) == 1 else 's'}.")

    def _tile(self, voice, place):
        """One voice as a tile, three to a line: one outlined box in two parts, the voice above and Test below.

        The upper part picks the voice; the strip under the dividing line only tests it. Both are inside one outline,
        so a Test plainly belongs to its voice, and each part lights up on its own under the pointer, so it is clear
        which of the two a click will do. The voice in use has the accent outline, the soft tint and a tick.
        """
        chosen = voice == self.picked
        cell = tk.Frame(self.grid_list.body, bg=self.c["card"])
        line, column = divmod(place, TILES_ACROSS)
        cell.grid(row=line, column=column, sticky="nsew", padx=(10 if column == 0 else 0, 10),
                  pady=(10 if line == 0 else 0, 10))
        edge = self.c["accent"] if chosen else self.c["line"]
        resting = self.c["accent_soft"] if chosen else self.c["card"]
        box = tk.Frame(cell, bg=edge, highlightthickness=1, highlightbackground=edge)
        box.pack(fill="x")
        pick = tk.Frame(box, bg=resting, padx=12, pady=9)
        pick.pack(fill="x")
        top = tk.Frame(pick, bg=resting)
        top.pack(fill="x")
        face = tkfont.Font(font=font(10, "bold"))
        name = tk.Label(top, text=middle_cut(voice, TILE_NAME_WIDTH, face.measure), bg=resting,
                        fg=self.c["accent"] if chosen else self.c["text"], font=font(10, "bold"), anchor="w")
        name.pack(side="left")
        parts = [pick, top, name]
        if chosen:
            tick = tk.Label(top, text="✓", bg=resting, fg=self.c["accent"], font=font(10, "bold"))
            tick.pack(side="right")
            parts.append(tick)
        test = tk.Label(box, text="▶  Test", bg=self.c["card"], fg=self.c["muted"], font=font(8), anchor="w",
                        padx=12, pady=5, cursor="hand2")
        test.pack(fill="x", pady=(1, 0))       # the gap shows the box's own colour: the line between the two parts
        test.bind("<Button-1>", lambda event: self.test(voice))
        test.bind("<Enter>", lambda event: test.configure(bg=self.c["hover"], fg=self.c["text"]))
        test.bind("<Leave>", lambda event: test.configure(bg=self.c["card"], fg=self.c["muted"]))

        def tint(on):                 # a tint under the pointer is the only hover: the chosen tile keeps its own colour
            colour = resting if chosen or not on else self.c["hover"]
            for widget in parts:
                widget.configure(bg=colour)

        for widget in parts:
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda event: self.pick(voice))
            widget.bind("<Enter>", lambda event: tint(True))
            widget.bind("<Leave>", lambda event: tint(False))

    def pick(self, voice):
        self.picked = voice
        if self.on_pick:
            self.on_pick(voice)
        else:
            self.render()

    def save_typed(self):
        voice = self.box.get().strip()
        if not voice:
            return self.dialog.message("Enter a voice id.", bad=True)
        self.pick(voice)
        self.dialog.message("Saved.")

    def choice(self):
        """(voice, what the model offers from now on, or None to leave that as saved). ValueError says what is
        missing."""
        if self.state == "empty":
            raise ValueError("Enter the model id.")
        if self.state == "loading":
            raise ValueError("The voice list is still loading.")
        if self.state == "typed":
            voice = self.box.get().strip()
            if not voice:
                raise ValueError("Enter a voice id.")
            return voice, [voice]
        if not self.picked or self.picked not in self.rows:
            raise ValueError("Pick a voice.")
        return self.picked, self.voices_with(self.picked)

    def voices_with(self, voice):
        """What the model offers once `voice` is chosen, or None when nothing was learnt about its list."""
        if self.state == "typed":
            return [voice]
        if self.listed is None:
            return None
        return kept_voices(self.kind, self.saved, self.listed, voice)

    def test(self, voice):
        """Speak the test line in that voice alone, without choosing it, and say so if it did not speak."""
        if not voice:
            return self.dialog.message("Enter a voice id.", bad=True)
        keys = self.keys()
        if self.entry["engine"] in talkback.KEYED and not keys:
            return self.dialog.message("Add a key for this provider first.", bad=True)
        if speaking(self.dialog.app.settings["port"]) is False:
            return self.dialog.message("Speaking is off. Click the tray icon to switch it on.", bad=True)
        self.stop.set()                              # a test still playing gives way to this one
        self.stop = stop = threading.Event()
        entry, voice_set, volume = copy.deepcopy(self.entry), dict(self.voice_set), self.dialog.app.settings["volume"]
        voice_set["name"] = voice_set.get("name") or "test"
        self.dialog.message(f"Testing in {voice}.")
        self.wait_for(lambda: self.news.put(("test", try_voice(entry, voice_set, voice, keys, volume, stop), stop)))

    def wait_for(self, work):
        """Run `work` beside the window, and read what it puts in `news` from here: Tk is only touched on this
        thread."""
        self.waiting_for += 1
        threading.Thread(target=work, daemon=True).start()
        if self.timer is None:
            self.timer = self.after(100, self.drain)

    def drain(self):
        self.timer = None
        while True:
            try:
                news = self.news.get_nowait()
            except queue.Empty:
                break
            self.waiting_for -= 1
            if news[0] == "list" and news[1] == self.token:           # an older model's list is of no use now
                self.arrived(*news[2:])
            elif news[0] == "test" and news[1] and not news[2].is_set():
                self.dialog.message(news[1], bad=True)
        if self.waiting_for > 0 and self.timer is None:
            self.timer = self.after(100, self.drain)

    def closed(self, event):
        if event.widget is self:
            self.stop.set()
            for timer in (self.timer, self.pending):
                if timer:
                    self.after_cancel(timer)
            self.timer = self.pending = None


class VoiceDialog(Dialog):
    """The list behind Change: the voices of one model. Picking one saves it."""

    def __init__(self, app, entry):
        title = f"Voice for {entry['label']}"
        super().__init__(app, title, 700, 620)
        self.entry = entry
        self.head(title, "These voices run on your PC: they need no key, and your words stay on it."
                  if entry["engine"] == "local" else "Choose the voice this provider speaks in.")
        self.tab = talkback.active_set(entry)["name"]      # the list opens on the model in use
        self.tab_bar = None
        if len(entry["sets"]) > 1:
            holder = tk.Frame(self, bg=self.c["bg"], padx=22)
            holder.pack(fill="x", pady=(0, 10))
            self.tab_bar = tk.Frame(holder, bg=self.c["bg"])
            self.tab_bar.pack(anchor="w")
            self.tab_model = tk.Label(holder, text="", bg=self.c["bg"], fg=self.c["muted"], font=font(9))
            self.tab_model.pack(anchor="w", pady=(2, 0))
        self.footer([("Done", self.destroy, "accent")], note_label=True)
        self.panel = VoicePanel(self, self, 620, on_pick=self.pick)      # the dialog's height bounds the grid
        self.panel.pack(fill="both", expand=True, padx=22)
        self.show_tab(self.tab)

    def show_tab(self, set_name):
        self.tab = set_name
        if self.tab_bar:
            self._tabs()
        voice_set = next(item for item in self.entry["sets"] if item["name"] == set_name)
        in_use = set_name == talkback.active_set(self.entry)["name"]
        self.message("")
        self.panel.load(self.entry, voice_set, lambda: talkback.keys_of(self.entry),
                        ticked=voice_set["voice"] if in_use else "")

    def _tabs(self):
        """Model 1, Model 2 ..., the one in use first: the shown one in bold and underlined."""
        for child in self.tab_bar.winfo_children():
            child.destroy()
        for tab in model_tabs(self.entry):
            shown = tab["set"] == self.tab
            pick = (lambda name=tab["set"]: self.show_tab(name))
            label = button(self.tab_bar, tab["label"], pick, self.c, "ghost" if shown else "quiet",
                           background=self.c["bg"])
            label.configure(font=font(10, "bold underline" if shown else "normal"), padx=0, pady=2)
            label.pack(side="left", padx=(0, 22))
            if shown:
                self.tab_model.configure(text=tab["model"])

    def pick(self, voice):
        self.choose({"set": self.tab, "voice": voice, "voices": self.panel.voices_with(voice)})

    def choose(self, row):
        """This provider's voice from now on. Its place in the order stays: the arrows set that."""
        self.app.settings.set_voice(self.entry["id"], row["set"], row["voice"], row.get("voices"))
        self.entry = self.app.settings.source(self.entry["id"])    # the save read the file again: a new dict
        self.app.save_and_reload()
        self.chosen(row)

    def chosen(self, row):
        """Mark what was just saved: its model is now the first tab."""
        voice_set = next(item for item in self.entry["sets"] if item["name"] == row["set"])
        self.panel.entry, self.panel.voice_set = self.entry, voice_set
        self.panel.saved, self.panel.picked = saved_voices(voice_set), row["voice"]
        if self.tab_bar:
            self._tabs()
        if self.panel.state != "typed":
            self.panel.render()


class ComputerDialog(Dialog):
    """Add a computer: four steps, in any order, each with a tick that comes by itself."""

    def __init__(self, app):
        super().__init__(app, "Add a computer", 680, None)
        self.head("Add a computer")
        self.before = None           # the ids of the devices that spoke before this dialog; None until they can be read
        self.found = self.copied = False         # steps 2 and 3
        self.connected = ""                      # step 4: the name of the computer that spoke
        self.switched = False                    # Tailscale devices was seen on: from then on it is left alone
        self.steps = self.drawn = None
        self.bind("<Destroy>", self.closed)
        app.adding = self
        self.look()

    def look(self):
        """Every few seconds: what is new, and one question to Tailscale unless one is still open."""
        self.follow()
        if self.app.asked == self.app.answered:
            self.app.ask_tailnet()
        self.timer = self.after(STEPS_EVERY, self.look)

    def follow(self):
        """Tick what is done by now. The window calls this too, at each answer of Tailscale."""
        self.switch_on()
        try:
            devices = talkback.read_devices()
        except (OSError, ValueError):            # the program deals with that at the next request
            devices = None
        if self.before is None and devices is not None:
            self.before = set(devices)
        if self.before is not None:
            new = [row["name"] for device_id, row in (devices or {}).items() if device_id not in self.before]
            self.connected = self.connected or next(iter(new), "")
            listed = self.app.tailnet.computers if self.app.tailnet else frozenset()
            self.found = self.found or bool(self.connected or listed - self.before)
        self.draw()

    def switch_on(self):
        """Tailscale devices goes on once, by a click on its switch. That click can come to nothing, so it is made again
        until the setting is on. After that the program can switch it off for a reason, and it stays off."""
        if self.app.settings["tailscale_devices"]:
            self.switched = True
        elif not self.switched and self.app.tailnet and self.app.asked == self.app.answered:
            self.app.toggle_devices(True)

    def copy_setup(self):
        self.app.copy_setup()
        self.copied = True
        self.draw()

    def draw(self):
        """The steps and the button under them, drawn again only when they should show something else."""
        name = self.app.tailnet.short if self.app.tailnet else ""
        missing = self.app.answered > 0 and not name
        shown = (name, missing, self.found, self.copied, self.connected)
        if shown == self.drawn:
            return
        self.drawn = shown
        if self.steps:
            self.steps.destroy()
        self.steps = tk.Frame(self, bg=self.c["bg"])
        self.steps.pack(fill="x")
        rows = (("Tailscale is not running on this PC" if missing else "Tailscale runs on this PC", name, bool(name),
                 ("Get Tailscale", lambda: webbrowser.open(TAILSCALE_DOWNLOAD)) if missing else None),
                ("Install Tailscale on the other computer and sign in with the same account", "", self.found,
                 ("Copy link", lambda: self.app.copy(TAILSCALE_DOWNLOAD))),
                ("Copy the setup, then paste it to an AI agent on the other computer", "", self.copied,
                 ("Copied" if self.copied else "Copy setup", self.copy_setup) if name else None),
                ("Ask that agent anything",
                 f"{self.connected} is connected" if self.connected else "You hear its reply here",
                 bool(self.connected), None))
        following = next((number for number, row in enumerate(rows, start=1) if not row[2]), None)
        for number, row in enumerate(rows, start=1):
            self._step(number, *row, stands_out=number == following)
        self.footer([("Close", self.destroy, "ghost") if following else ("Done", self.destroy, "accent")],
                    parent=self.steps)
        self.refit()

    def _step(self, number, words, small, done, action, stands_out):
        """One step: its number in a ring, or its tick, then its words and what can be clicked for it."""
        line = tk.Frame(self.steps, bg=self.c["bg"], padx=26, pady=12)
        line.pack(fill="x")
        dot = tk.Canvas(line, width=34, height=34, bg=self.c["bg"], highlightthickness=0)
        dot.pack(side="left", anchor="n", padx=(0, 16))
        dot.create_oval(2, 2, 31, 31, width=2, fill=self.c["accent" if done else "bg"],
                        outline=self.c["accent" if done or stands_out else "muted"])
        dot.create_text(17, 17, text="\u2713" if done else str(number), font=font(11, "bold"),
                        fill=self.c["bg" if done else "text" if stands_out else "muted"])
        room = self.width - 2 * 26 - (34 + 16) - 4      # what the edges, the ring and a label's border leave
        if action:
            pressed = button(line, *action, self.c, "ghost" if done else "accent", background=self.c["bg"])
            pressed.pack(side="right", anchor="n", padx=(16, 0))
            room -= pressed.winfo_reqwidth() + 16
        text = tk.Frame(line, bg=self.c["bg"])
        text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=words, bg=self.c["bg"], fg=self.c["text"], font=font(11, "bold"), justify="left",
                 wraplength=wrap_width(words, room, tkfont.Font(font=font(11, "bold")).measure),
                 padx=0).pack(anchor="w", pady=(5, 0))
        if small:
            tk.Label(text, text=small, bg=self.c["bg"], fg=self.c["accent" if done else "muted"], font=font(10),
                     justify="left", wraplength=wrap_width(small, room, tkfont.Font(font=font(10)).measure),
                     padx=0).pack(anchor="w", pady=(2, 0))

    def closed(self, event):
        if event.widget is self:
            self.after_cancel(self.timer)
            self.app.adding = None


def main():
    try:
        window = Console()
    except talkback.OlderRunning as older:
        talkback.note("console: an older copy is running and could not be closed; settings.json was not touched")
        talkback.notice(str(older))
        return
    window.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        talkback.note(f"console stopped: {e!r}")
        raise
