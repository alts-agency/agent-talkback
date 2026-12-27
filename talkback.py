"""Talkback: one Windows program that speaks your agents' replies.

Agents POST their reply to http://127.0.0.1:<port>/say; this program decides what part is spoken (the
In short / From you header, else the old speak.py rules), which voice speaks it, and whether to speak at all.
An agent that waits for you posts there too, and is announced by a chime and its name.
Voices are a list of sources in settings.json: an endpoint, a key and a voice each, tried in order. Keys live
in secrets/, beside this program, and console.py is where a person puts them. The tray icon holds the switches.
See README.md.
"""
import atexit
import base64
import collections
import concurrent.futures
import contextlib
import copy
import ctypes
import datetime
import email.header
import hashlib
import ipaddress
import itertools
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
SETTINGS = HERE / "settings.json"
SECRETS = HERE / "secrets"      # one file per source, named after its id; never in git
LOG = HERE / "talkback.log"
CHIME = HERE / "assets" / "waiting-chime.wav"    # made by tools/build_assets.py

SETTINGS_VERSION = 7
MAX_SOURCES = 7          # SOURCES ships 4; raise this number to use more (docs/settings.md: Voices in settings.json)
MAX_SETS = 8             # voice sets (models) one source may hold; raise this number to use more
MAX_CHARS = 800          # a longer reply is spoken from its first sentence or two only
MIN_CHARS = 10           # words shorter than this are nothing to say
MAX_BODY = 100_000       # the most bytes this program reads from one request: a reply, not a payload
MAX_QUEUE = 24           # replies waiting at most; past this the queue answers 429 and logs it
MAX_HELD = 200           # agents parked at most while replies are held; past this a new one gets the same 429
REQUEST_GAP = 1.5        # seconds between two requests to the same source
REST_AFTER_429 = 60      # seconds a source rests when a 429 names no wait
REFUSED = (401, 402, 403)  # the key itself is turned away: asking again soon gets the same answer
REST_AFTER_REFUSAL = 3600
REST_MAX = 86400         # the longest rest Talkback will honour from a provider: Gemini's daily reset is under a day away
GEMINI_DAILY_RESET_UTC_HOUR = 8   # ~midnight US Pacific in winter; fixed UTC because Windows Python has no zone data
_SAVE_LOCK = threading.RLock()  # one writer of settings.json, whichever thread asks, and one change of a switch
SAVE_PATIENCE = 0.5      # seconds settings.json is tried again while another program has it open; the window waits 1
_AUDIO_LOCK = threading.Lock()  # one creator of the private audio folder
AUDIO = None             # this process's own temp folder for speech, made on the first reply

# The ways a source can be spoken. `openai` covers OpenRouter, Groq and anything else that speaks the
# OpenAI /audio/speech shape; `local` runs on this PC and needs no key.
ENGINES = {"openai": "an OpenAI-compatible /audio/speech endpoint, with a key",
           "cartesia": "Cartesia's own /tts/bytes endpoint, with a key",
           "gemini": "Google's own /interactions endpoint for Gemini speech, with a key",
           "local": "Phonon, a model that runs on this PC (ptts), no key needed"}
KEYED = ("openai", "cartesia", "gemini")  # the engines that take base_url, key and a model
# Phonon's files are kept in voice/ beside this program.
# Pinned, so an update by the makers cannot change what users run.
PHONON_MODEL = "https://huggingface.co/gradium/phonon-31m-en/resolve/0a1604157a6c659480e779361a61f809451d0d49/"
PHONON_CATALOG = "https://huggingface.co/gradium/phonon-voices/resolve/48cc4f312168a83651a71485b58640f09ad4bc36/"
PHONON_SHA256 = {"model.q8.gguf": "a7d9aad2cd6dc66473f24a08bc6d2939030ef4d751ef82349361fbef3272dbae"}
_TTS = None                             # the loaded Phonon model
_TTS_LOCK = threading.Lock()
_NOTE_LOCK = threading.Lock()   # one line at a time: Windows can write two at the same place, and one is lost
_SPEAKERS = None                        # the output PortAudio was last started for
CARTESIA_VERSION = "2026-08-14"         # the Cartesia-Version header; the only version in Cartesia's spec on 20 Nov 2026
CARTESIA_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CARTESIA_VOICES = {}                   # voice name -> id, looked up once per process

# Three layers, in the tray and in this file: a source (endpoint + key), its voice sets (one model each), and the
# voices inside a set. The sources are tried in list order, which the setup window's arrows and the tray's Voice
# menu change. Per source: `set` is the set in use, listed first. Per set: `model`, `voice` (the one in use), `voices`
# (what the tray offers) and `request_limit` (the most characters that model takes per request).
# The plain English voices of PHONON_CATALOG, name and file id, in its order; its character voices are left out.
PHONON_VOICES = {
    "Zoey": "NbpkqMVS3CJeq2j8", "Juniper": "NIWIOv5vTi5eRMj8", "Everly": "vjFyp2BcCyTlUmYb",
    "Harper": "4SZHfMpw-p46Ywgs", "Hadley": "bXwrkHhURL1VFJdG", "Delia": "nGzMHMPAWGaJFHOo",
    "Easton": "LMDIYE0Oa377Qh6Z", "Micah": "40QrMVgAxFiUnP9f", "Trevor": "0zLApsZfVLLNaEGl",
    "Russell": "_6Aslh2DxfmnRLmP", "Preston": "qIxlZ7Ei8KvWlyQH", "Miles": "d9XCyhjo4JhkHF1d",
    "Sterling": "6MFfc37kq0sBjBjy", "Marlowe": "Bla6SbVMczYnOhfK", "Brooklyn": "D6COLz20Hw7uh3UK",
    "Maeve": "6PWnV0Nq4wu7RVBT", "Freya": "GgfEkEJtxZR7gnpy", "Pippa": "uem82D50GRv2Dwma",
    "Elodie-Rose": "y9bQqIDnyxwqK01t", "Imogen": "gDT1nz7Ie36ZhL-C", "Lottie": "m9MxpY6IUGXtWp76",
    "Alfie": "X6NceqF285Gr04gb", "Hugh": "YyKcxPG7iIgS3jsK", "Edwin": "zUCxzrOrugTSis03",
    "Spencer": "JOW0vchyswkQUMDS", "Toby": "dME3IWyZBvmh1n1q", "Teddy": "Zn7g6NxLqXlJb7Qi",
    "Bryony": "gfP44RlHwr2kEwk7", "Reuben": "CF0NgaMwHMMrHZn0", "Tilly": "4rdlkbxRv4m3UQTW"}
# Gemini's prebuilt voices, in the order of Google's speech-generation page (read 29 Nov 2026).
GEMINI_VOICES = ["Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
                 "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
                 "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
                 "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"]
SOURCES = [
    {"id": "phonon", "label": "Phonon (on your PC)", "engine": "local", "enabled": True, "set": "Phonon 31M",
     "sets": [{"name": "Phonon 31M", "voice": "Zoey", "voices": list(PHONON_VOICES)}]},
    {"id": "openrouter", "label": "OpenRouter", "engine": "openai",
     "base_url": "https://openrouter.ai/api/v1", "key": "file:secrets/openrouter.local", "set": "HeyGen",
     "sets": [{"name": "HeyGen", "model": "heygen/heygen-voice-1-turbo:free", "voice": "bram",
                "voices": ["bram", "nadine", "tabitha", "gareth", "noelle", "meredith", "sabrina", "lucian",
                           "weston", "vincent"], "format": "pcm"}]},
    {"id": "groq", "label": "Groq", "engine": "openai",
     "base_url": "https://api.groq.com/openai/v1", "key": "file:secrets/groq.local", "set": "Orpheus",
     "sets": [{"name": "Orpheus", "model": "canopylabs/orpheus-v1-english", "voice": "autumn",
                "voices": ["autumn", "diana", "hannah", "austin", "daniel", "troy"],
                "request_limit": 200}]},
    {"id": "gemini", "label": "Gemini", "engine": "gemini",
     "base_url": "https://generativelanguage.googleapis.com/v1beta", "key": "file:secrets/gemini.local",
     "set": "Flash",
     "sets": [{"name": "Flash", "model": "gemini-3.8-flash-tts", "voice": "Kore", "voices": GEMINI_VOICES},
              {"name": "Flash-Lite", "model": "gemini-3.8-flash-lite-tts", "voice": "Kore",
               "voices": GEMINI_VOICES}]},
]
DEFAULTS = {"version": SETTINGS_VERSION, "enabled": True, "hold": False, "port": 47800, "volume": 100,
            "lower_others": 30, "sources": SOURCES, "talkers": {}, "pythonw": "", "say_names": True,
            "waiting_sound": True, "skip_summaries": False, "tailscale_devices": False,
            "tailscale_port": 47810}
VOLUME_LEVELS = (25, 50, 75, 100)


# ── What is spoken: the In short / From you header, else a short reply whole, else its first sentences ──

def _is_mostly_code(text):
    code_chars = sum(len(m.group(0)) for m in re.finditer(r"```.*?```", text, re.DOTALL))
    return len(text) > 0 and (code_chars / len(text)) > 0.40


def _is_multi_bullet(text):
    return len(re.findall(r"^\s*[-*+]\s+|^\s*\d+\.\s+", text, re.MULTILINE)) >= 3


def _looks_like_tool_output(text):
    lines = text.strip().splitlines()
    if not lines:
        return False
    noisy = sum(1 for l in lines if l.startswith(("/", "C:\\", "|", "+", "-", "{", "[", "  modified:", "  new file:")))
    return len(lines) > 3 and (noisy / len(lines)) > 0.50


# A rooted path, which may hold spaces, or one word with a slash in it.
_A_PATH = re.compile(r"(?:[A-Za-z]:|~|\.{0,2})[\\/].*|\S*[\\/]\S*")


def _spoken_code(match):
    """What stood in backticks; a long path as its last part."""
    code = match.group(1)
    if len(code) > 40 and _A_PATH.fullmatch(code):
        return re.split(r"[\\/]", code.rstrip("\\/"))[-1]
    return code


_SAID_AS = {r"\bWACC\b": "wack", r"\bJSON\b": "jason", r"\bf2f\b": "face to face", r"\bLLM\b": "L L M",
            r"\bMCP\b": "M C P", r"\bAPI\b": "A P I", r"\bTTS\b": "T T S", r"\bDCF\b": "D C F",
            r"\bROIC\b": "R O I C", r"\bCAGR\b": "C A G R", r"\bHTML\b": "H T M L", r"\bURL\b": "U R L",
            r"\bPR\b": "P R"}


def _respelled(text, flags=0):
    for pattern, said in _SAID_AS.items():
        text = re.sub(pattern, said, text, flags=flags)
    return text


def _marked_strip(text):
    """The words as they are said, with \\0 for the comma that a dash with spaces round it becomes: names_itself() tells
    "Shop - done" from "Shop, done" by it."""
    text = text.replace("\0", "")
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`([^`]+)`", _spoken_code, text)
    text = re.sub(r"#{1,6}\s+", "", text)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    # not inside a word, and only up to the last mark of a line that can end one: past it every "_" that begins one
    # would be looked up to the end of the line, and a long line of JSON would take seconds
    text = re.sub(r"^.*(?<=[^\s_])_{1,2}(?!\w)", lambda line: re.sub(
        r"(?<!\w)_{1,2}(?=[^\s_])(.+?)(?<=[^\s_])_{1,2}(?!\w)", r"\1", line[0]), text, flags=re.MULTILINE)
    text = re.sub(r"~~([^~]+)~~", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\|.*\|$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[-*_]{3,}$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"(?<=\s)[\u2012-\u2014\u2212](?=\s)", "\0 ", text)
    for dash in ("\u2014", "\u2013", "\u2012", "\u2212"):
        text = text.replace(dash, ", ")
    text = re.sub(r"\s+-\s+", "\0 ", text)
    text = re.sub(r"\s+(?=[,\0])", "", text)
    for symbol, word in {"\u20ac": "euros", "\u00a3": "pounds", "$": "dollars"}.items():
        text = re.sub(re.escape(symbol) + r"\s*(\d[\d,\0]*(?:\.\d+)?)", lambda m: f"{m.group(1)} {word}", text)
        text = text.replace(symbol, " " + word + " ")
    text = text.replace("%", " percent ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = _respelled(text)
    return text.strip()


_HEADER_LABEL = re.compile(r"^\s*(?:>\s*)?\*\*(In short|From you):\*\*\s*(.*)$", re.IGNORECASE)
_LOOSE_LABEL = re.compile(r"^\s*(?:>\s*)?(?P<bold>\*\*)?(In short|From you)(?(bold)\*\*):\s*(.*)$", re.IGNORECASE)
# 'From you' further on in the 'In short:' paragraph: bold, or with its capital F after the end of a sentence. What
# stands in backticks is passed over: it is a word about the label.
_LABEL_INSIDE = re.compile(r"`[^`]*`|(?P<bold>\*\*(?i:From you)(?::\*\*|\*\*:))"
                           r"|[.!?\u2026\u3002\uff01\uff1f][\"')\]\u2019\u201d\u00bb*_]*\s*(?P<plain>From you:)")


def _bold_parts(text):
    """(summary, ask) of the '**In short:**' and '**From you:**' labels at the start of a line alone."""
    return _parts(text, bold_only=True)


def _header_parts(text):
    """(summary, ask): the 'In short:' and 'From you:' paragraphs as they are said; each runs to the next blank line."""
    return _parts(text)


def _parts(text, bold_only=False):
    parts, label, bold, in_fence, together = {}, None, set(), False, False
    for line in text.splitlines()[:40]:
        if line.lstrip(" \t>").startswith("```"):
            in_fence = not in_fence
        loose = not (bold_only or in_fence)
        m = _HEADER_LABEL.match(line)
        if m:
            bold.add(m.group(1).lower())
        elif loose:
            m = _LOOSE_LABEL.match(line)
            # never in the place of a bold one, nor does 'In short:' cut off the end of an ask
            if m and (m.group(2).lower() in bold or (label, m.group(2).lower()) == ("from you", "in short")):
                m = None
        if m:
            name, rest = m.groups()[-2:]
            together = (label, name.lower()) == ("in short", "from you")      # in one paragraph
            label = name.lower()
            parts[label] = [rest.strip()]
        elif label and line.strip():
            parts[label].append(re.sub(r"^\s*>\s*", "", line).strip())
        else:
            label = None
        if loose and label == "in short" and "from you" not in bold:
            said = parts[label][-1]
            inside = next((m for m in _LABEL_INSIDE.finditer(said) if m.lastgroup), None)
            if inside:
                label, together = "from you", True
                parts["in short"][-1] = said[:inside.start(inside.lastgroup)].strip()
                parts[label] = [said[inside.end():].strip()]
    if len(bold) == 2 and not bold_only:              # both as the format has them: nothing else is a label
        return _bold_parts(text)
    summary, ask = (" ".join(parts.get(label, [])) for label in ("in short", "from you"))
    if together and not bold_only:                    # bold can begin in one part and end in the other
        ask = re.sub(r"^(?:[-*+]|\d+\.)\s+", "", ask.strip())
        both = _marked_strip(" \1 ".join(part.replace("\1", "") for part in (summary, ask)))
        if "\1" in both:
            return tuple(part.strip() for part in both.split("\1"))
    return _marked_strip(summary), _marked_strip(ask)


def _spoken_header(text, read=_header_parts):
    """From 'In short:' to the end of the 'From you:' paragraph."""
    summary, ask = read(text)
    if not summary:
        return ""
    return summary + (" From you: " + ask if ask else "")


_ASKS_NOTHING = re.compile(r"\W*(?:$|(?:nothing|none|no actions?)\b)", re.IGNORECASE)


def asks(text, read=_header_parts):
    """Whether a reply needs an answer: its 'From you:' part says more than that there is nothing to do."""
    ask = read(text)[1]
    return "?" in ask or not _ASKS_NOTHING.match(ask)


# 'From you' as a label in any shape an agent gives it: a colon after it, or a line of its own. No character may fit two
# of the choices in a repeat: the time would double with each one.
_FROM_YOU = re.compile(r"(?<![^\W_])From\s+you(?:[^\w\n]|_|</[^\W_]+>)*?[:\uff1a][*_]*"
                       r"|^(?:[^\w\n]|[\d_])*From\s+you(?:[^\w\n]|[\d_])*$", re.IGNORECASE | re.MULTILINE)


def _asks_unread(text, read):
    """Whether a 'From you' label anywhere in the reply has words after it that `read` did not give as the ask:
    the agent may need something, so nobody may say that it is done."""
    def words(part):
        return re.findall(r"[^\W_]+", part)

    ask, text = words(read(text)[1]), "\n".join(text.splitlines())
    labels = list(_FROM_YOU.finditer(text))
    for label, after in itertools.zip_longest(labels, labels[1:]):
        own = words(read("**From you:** " + text[label.end():after.start() if after else None])[1])
        if own != ask if own else words(text[label.end():]):
            return True
    return False


def _first_sentences(text, limit=220):
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip() or re.match(r"^\s*(#{1,6}\s|\||[-*+]\s|\d+\.\s|>)", line):
            continue
        para = _marked_strip(line)
        if len(para) < 10:
            continue
        if len(para) <= limit:
            return para
        cut = max(para.rfind(". ", 0, limit), para.rfind("? ", 0, limit), para.rfind("! ", 0, limit))
        return para[: cut + 1] if cut > 30 else para[:limit].rsplit(" ", 1)[0]
    return ""


def what_to_say(message, done=""):
    """(text, how): the header if there is one; a short plain reply whole; else its first sentence or two. With `done`,
    the line for an agent that needs nothing, summaries are skipped: what the reply asks, or that line in place of its
    header."""
    text, how = _marked_words(message, done)
    return text.replace("\0", ","), how


def _marked_words(message, done=""):
    """what_to_say() with its spaced dashes marked, as _marked_strip() does. The bold labels alone decide where they
    leave nothing to say, so that no such reply goes to a provider, and where no 'From you:' part is found: a loose
    'In short:' alone can be any closing phrase, with a question before it."""
    by_bold = _words_by(_bold_parts, message, done)
    if nothing_to_say(*by_bold) or not _header_parts(message)[1]:
        return by_bold
    words = _words_by(_header_parts, message, done)
    return by_bold if nothing_to_say(*words) else words


def _words_by(read, message, done):
    """The words and the route, with the parts of the header as `read` finds them."""
    if done and asks(message, read):
        return read(message)[1], "question"
    said = _spoken_header(message, read)
    if done and said and not _asks_unread(message, read):
        return done, "done"
    if said:
        return said, "header"
    if len(message) > MAX_CHARS or _is_mostly_code(message) or _looks_like_tool_output(message) or _is_multi_bullet(message):
        return _first_sentences(message), "first sentences"
    return _marked_strip(message), "whole"


def nothing_to_say(text, how):
    """Whether these words of what_to_say() are too short to speak. A question alone never is, nor that an agent is
    done."""
    return len(text) < MIN_CHARS and how not in ("question", "done")


# ── Talkers: each agent folder send.py names has its own voice ──────────────────────────────────

MAX_TALKERS = 200                 # past this the longest unheard goes, never one that was set in the console
MAX_NAME = 60


def clean_talker(raw):
    """The talker of a request, {"id", "name", "folder"}, or None when it is not one."""
    try:
        talker_id = str(uuid.UUID(raw["id"]))
        name = str(raw.get("name") or "").strip()[:MAX_NAME] or talker_id[:8]
        return {"id": talker_id, "name": name, "folder": str(raw.get("folder") or "")[:120]}
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def shown_name(named):
    """The name the tab Agents shows in bold for a talker, and the one that is said: its folder's own name, else the
    name it sent."""
    hint = named.get("folder") or named.get("name") or ""
    return hint.rsplit("/", 1)[-1] or hint


def _agent_name(row, talker):
    """The name of an agent as the tab Agents shows it, at the start of a line about it."""
    named = row or talker
    return shown_name(named) if named else "An agent"


def waiting_line(row, talker):
    """What is said for an agent that waits."""
    return f"{_agent_name(row, talker)} is waiting for you."


def done_line(row, talker):
    """What is said for an agent that needs nothing, while summaries are skipped."""
    return f"{_agent_name(row, talker)} is done."


def clean_choice(raw):
    """A custom voice, {"source", "set", "voice"}, or None when it is not whole."""
    parts = {key: str(raw.get(key) or "") for key in ("source", "set", "voice")} if isinstance(raw, dict) else {}
    return parts if parts and all(parts.values()) else None


def _old_choice(row, primary):
    """A row from before a choice named its source and set: `primary: true` or a voice name, both of the set in use at
    `primary`, as the top source was then called."""
    voice = row.get("voice")
    if primary is None or not (row.get("primary") is True or isinstance(voice, str) and voice):
        return voice
    chosen = active_set(primary)
    return {"source": primary["id"], "set": chosen["name"],
            "voice": chosen["voice"] if row.get("primary") is True else voice}


def clean_talkers(raw, top=None):
    """(talkers, problems): {id: row} as settings.json keeps it, without the rows that cannot be used.
    `top` is the top source, which an older row's voice belonged to."""
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        return {}, ["talkers is not a table; it is not used"]
    talkers = {}
    for talker_id, row in raw.items():
        talker = clean_talker(dict(row, id=talker_id)) if isinstance(row, dict) else None
        if talker:
            given = clean_given(row.get("given"))
            talkers[talker["id"]] = {
                "name": talker["name"], "folder": talker["folder"], "voice": clean_choice(_old_choice(row, top)),
                "first": str(row.get("first") or ""), "last": str(row.get("last") or ""),
                **({"given": given} if given else {}),
                **({"edited": True} if row.get("edited") else {}),
                **({"speaks": False} if row.get("speaks") is False else {})}   # absent is on
    dropped = len(raw) - len(talkers)
    return talkers, [f"talkers: {dropped} unusable rows dropped"] if dropped else []


def clean_given(raw):
    """The voices a talker was given, {source id: {set name: voice}}, without the parts that cannot be read."""
    given = {}
    for source_id, sets in raw.items() if isinstance(raw, dict) else ():
        kept = {name: voice for name, voice in sets.items() if voice and isinstance(voice, str)} \
            if isinstance(sets, dict) else {}
        if kept:
            given[source_id] = kept
    return given


def given_voice(talkers, talker_id, source_id, voice_set):
    """The voice this talker speaks in with this source's set: the one it was given while the set still lists it, else
    the one it gets now. That is the voice the fewest other talkers have, given or custom; the set's main voice only
    when every other one has more. Chance decides between equals, seeded so the console's answer is the speaker's."""
    name, main, voices = voice_set["name"], voice_set["voice"], voice_set.get("voices") or []
    if len(set(voices)) < 2:              # a model with one voice: there is nothing to hand out
        return voices[0] if voices else main
    kept = talkers.get(talker_id, {}).get("given", {}).get(source_id, {}).get(name)
    if kept in voices:
        return kept
    taken = collections.Counter()
    for other, row in talkers.items():
        if other != talker_id:
            custom = row["voice"] or {}
            taken.update({row.get("given", {}).get(source_id, {}).get(name),      # a set: one talker counts once
                          custom.get("voice") if (custom.get("source"), custom.get("set")) == (source_id, name)
                          else None})
    fewest = min(taken[voice] for voice in voices)
    equals = [voice for voice in voices if taken[voice] == fewest]
    equals = [voice for voice in equals if voice != main] or equals
    return random.Random(f"{talker_id}/{source_id}/{name}").choice(equals)


def after_name(name, text):
    """The reply with the agent's name before it, as a sentence of its own."""
    return f"{name}{'' if name.endswith(('.', '!', '?')) else '.'} {text}"


_NAME_GAP = r"[\s._\-\0]*"         # what does not count in a name
_NAME_END = r"(?:\0|\s--?(?=\s|$)|[.:](?=\s|$))"


def names_itself(message, *named, done=""):
    """Whether what is said of this reply begins with a name of its agent, then a spaced dash, a colon or a full stop.
    `named` are the agent's row and the talker it sent, or None; `done` is as in what_to_say()."""
    def spellings(text):                 # as it is, and as it is said whatever its capitals: json is JSON is jason
        text = unicodedata.normalize("NFC", text)
        return text, _respelled(text.replace("_", " "), re.IGNORECASE)

    texts = spellings(_marked_words(message, done)[0])
    names = {name for item in named if item for name in (shown_name(item), item["name"])}
    for name in {said for name in names for said in (*spellings(name), *spellings(_marked_strip(name)))}:
        letters = [re.escape(letter) for letter in re.sub(_NAME_GAP, "", name)]
        begins = re.compile(_NAME_GAP.join(["", *letters, _NAME_END]), re.IGNORECASE)
        if letters and any(begins.match(text) for text in texts):
            return True
    return False


def custom_voice(settings, row):
    """(source, its voice set with the chosen voice) for a talker row's custom voice, or None when it has none or
    the source, set or voice is no longer there to speak."""
    choice = row and row["voice"]
    if not choice:
        return None
    for entry in settings["sources"]:
        if entry["id"] == choice["source"] and entry.get("enabled", True):
            for item in entry["sets"]:
                held = {*item.get("voices", []), item["voice"]}
                if item["name"] == choice["set"] and (choice["voice"] in held or len(held) == 1):
                    return entry, dict(item, voice=choice["voice"] if choice["voice"] in held else item["voice"])
    return None


# ── Sources: one endpoint, one key, one voice each ───────────────────────────────────────────────

SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
KEY_SPEC = re.compile(r"^(?:env:[A-Za-z_][A-Za-z0-9_]*|file:.+)$")
# What an OpenAI-compatible endpoint may answer with. Both are read into one WAV, so the player never changes; a
# provider usually takes only one of them (HeyGen Voice: pcm only), and FALLBACK_FORMAT is tried when it says so.
FORMATS = ("wav", "pcm")


def clean_set(spec, index, engine):
    """(set, problem): one voice set of a source made safe to use, or the reason it cannot be used."""
    if not isinstance(spec, dict):
        return None, f"voice set {index + 1}: not an object"
    name = str(spec.get("name") or "").strip()
    if not name:
        return None, f"voice set {index + 1}: no name"
    voice = str(spec.get("voice") or "").strip()
    if not voice:
        return None, f"{name}: no voice"
    voices = spec.get("voices")
    entry = {"name": name, "voice": voice,
             "voices": list(dict.fromkeys(str(v).strip() for v in voices if str(v).strip()))
                       if isinstance(voices, list) else []}
    if engine in KEYED:
        model = str(spec.get("model") or "").strip()
        if not model:
            return None, f"{name}: no model"
        entry["model"] = model
        if isinstance(spec.get("request_limit"), int) and spec["request_limit"] >= 40:
            entry["request_limit"] = spec["request_limit"]
        if spec.get("format"):
            fmt = str(spec["format"]).strip().lower()
            if fmt not in FORMATS:
                return None, f"{name}: format must be one of {', '.join(FORMATS)}"
            entry["format"] = fmt
    return entry, ""


def clean_sets(raw, engine):
    """(sets, problems): the usable voice sets in list order, at most MAX_SETS."""
    sets, problems, seen = [], [], set()
    for index, spec in enumerate(raw if isinstance(raw, list) else []):
        entry, problem = clean_set(spec, index, engine)
        if entry is None:
            problems.append(problem)
        elif entry["name"] in seen:
            problems.append(f"voice set {entry['name']!r}: duplicate name; only the first one is used")
        elif len(sets) == MAX_SETS:
            problems.append(f"only the first {MAX_SETS} voice sets of a source are used; raise MAX_SETS")
            break
        else:
            seen.add(entry["name"])
            sets.append(entry)
    return sets, problems


def clean_source(spec, index=0):
    """(entry, problems): one source made safe to use, or the reasons it cannot be used."""
    spec = _one_set(spec) if isinstance(spec, dict) else spec  # a row written before sets existed
    if not isinstance(spec, dict):
        return None, [f"source {index + 1}: not an object"]
    sid = str(spec.get("id") or "").strip()
    if not SOURCE_ID.match(sid):
        return None, [f"source {index + 1}: id {sid!r} must be lower-case letters, digits and dashes"]
    engine = str(spec.get("engine") or "").strip()
    if engine not in ENGINES:
        return None, [f"{sid}: engine {engine!r} is not one of {', '.join(ENGINES)}"]
    label = str(spec.get("label") or sid)
    entry = {"id": sid, "label": label, "engine": engine,
             "enabled": bool(spec.get("enabled", True))}
    if engine in KEYED:
        base = str(spec.get("base_url") or "").strip().rstrip("/")
        if not base.startswith(("https://", "http://")):
            return None, [f"{sid}: base_url must be an http(s) address"]
        key = str(spec.get("key") or "").strip()
        if not KEY_SPEC.match(key):
            return None, [f"{sid}: key must be 'env:NAME' or 'file:path'"]
        entry.update(base_url=base, key=key)
    sets, problems = clean_sets(spec.get("sets"), engine)
    if not sets:
        return None, [f"{sid}: {problems[0] if problems else 'no voice sets'}"]
    entry["sets"] = sets
    wanted = str(spec.get("set") or "").strip()
    entry["set"] = next((item["name"] for item in sets if item["name"] == wanted), sets[0]["name"])
    _in_use_first(entry)
    return entry, problems


def _in_use_first(entry):
    """The model in use is the first listed, so a list needs no mark; the others keep their order."""
    entry["sets"].sort(key=lambda item: item["name"] != entry["set"])


def clean_sources(raw):
    """(sources, problems): the usable sources in order, at most MAX_SOURCES, never empty."""
    if not isinstance(raw, list) or not raw:
        return copy.deepcopy(SOURCES), ["no sources in settings.json; the built-in ones are in use"]
    sources, problems, seen = [], [], set()
    for index, spec in enumerate(raw):
        entry, why = clean_source(spec, index)
        if entry is None:
            problems += why
        elif entry["id"] in seen:
            problems.append(f"{entry['id']}: duplicate id; only the first one is used")
        else:
            seen.add(entry["id"])
            sources.append(entry)
            problems += why
    if not sources:
        return copy.deepcopy(SOURCES), problems + ["no usable source; the built-in ones are in use"]
    if len(sources) > MAX_SOURCES:
        problems.append(f"only the first {MAX_SOURCES} sources are used; raise MAX_SOURCES in talkback.py")
    return sources[:MAX_SOURCES], problems


def from_v1(saved):
    """The flat settings of 0.1.0 as the current shape, keeping the voice and key file already chosen."""
    sources = [entry for entry in copy.deepcopy(SOURCES) if entry["engine"] != "local"]    # version 7 adds it
    by_id = {entry["id"]: entry for entry in sources}
    if saved.get("heygen_voice"):
        by_id["openrouter"]["sets"][0]["voice"] = saved["heygen_voice"]
    if saved.get("openrouter_key_file"):
        by_id["openrouter"]["key"] = "file:" + str(saved["openrouter_key_file"])
    if saved.get("groq_voice"):
        by_id["groq"]["sets"][0]["voice"] = saved["groq_voice"]
    if saved.get("groq_key_file"):
        by_id["groq"]["key"] = "file:" + str(saved["groq_key_file"])
    primary = "groq" if saved.get("groq_voice") and not saved.get("heygen_voice") else "openrouter"
    return {"version": SETTINGS_VERSION, "enabled": saved.get("enabled") is not False, "port": saved.get("port", 47800),
            "primary": primary, "sources": sources}


def _set_name_for(source):
    """The name of the one voice set a version 2 file held: 'OpenRouter · HeyGen' becomes 'HeyGen'."""
    tail = str(source.get("label") or "").split("\u00b7")[-1].strip()
    if tail and len(tail) < 30:
        return tail
    model = str(source.get("model") or "")
    return model.rsplit("/", 1)[-1].split(":")[0].replace("-", " ").title() or "Voice"


def _one_set(source):
    """A version 2 source, whose voice, model and limit sat on the source, as a source with one voice set."""
    if not isinstance(source, dict) or "sets" in source:
        return source
    source = dict(source)
    source["set"] = _set_name_for(source)
    voice_set = {"name": source["set"]}
    for key in ("model", "voice", "voices", "request_limit"):
        if key in source:
            voice_set[key] = source[key]
    source["sets"] = [voice_set]
    return source


def _was_edge(row):
    """A row of the voice that version 7 took out."""
    return isinstance(row, dict) and row.get("engine") == "microsoft"


def _with_gemini(saved):
    """A list saved before Gemini shipped gets it, at the end but ahead of the free voice of that time, if it has room
    (six sources then) and none of its own."""
    sources = saved.get("sources")
    if not isinstance(sources, list) or not 0 < len(sources) < 6:
        return saved
    rows = [row for row in sources if isinstance(row, dict)]
    if any("gemini" in (row.get("id"), row.get("engine")) for row in rows):
        return saved
    place = next((index for index, row in enumerate(sources) if _was_edge(row)), len(sources))
    gemini = copy.deepcopy(next(row for row in SOURCES if row["id"] == "gemini"))
    return dict(saved, sources=[*sources[:place], gemini, *sources[place:]])


def _list_order(saved):
    """A list saved with a `primary` takes its order from it: the primary first, the others as they stood, the free
    voice of that time last. A primary that could not speak was already replaced by the first source that could."""
    saved = dict(saved)
    primary = saved.pop("primary", None)
    sources = saved.get("sources")
    if not isinstance(sources, list):
        return saved
    usable = [row.get("id") for row in sources if isinstance(row, dict) and row.get("enabled", True)]
    if primary not in usable:
        primary = usable[0] if usable else None

    def place(row):
        if not isinstance(row, dict):
            return 1
        if _was_edge(row):               # last even as primary, as version 6 kept it
            return 2
        return 0 if row.get("id") == primary else 1
    return dict(saved, sources=sorted(sources, key=place))


def _phonon_for_edge(saved):
    """Version 7: the voice on the PC takes the place of the Microsoft Edge one, on or off as it was; a list without
    that one gets it last. What folders had of the old voice is dropped, so they are given a voice again."""
    sources = saved.get("sources")
    if not isinstance(sources, list) or not sources:
        return saved                                   # the built-in list is used
    gone = [row["id"] for row in sources if _was_edge(row) and isinstance(row.get("id"), str)]
    top = next((row for row in sources if isinstance(row, dict) and row.get("enabled", True)), None)
    phonon = copy.deepcopy(next(row for row in SOURCES if row["engine"] == "local"))
    placed = any(isinstance(row, dict) and row.get("engine") == "local" for row in sources)
    rows = []
    for row in sources:
        if not _was_edge(row):
            rows.append(row)
        elif not placed:
            rows.append(dict(phonon, enabled=bool(row.get("enabled", True))))
            placed = True
    if not placed:
        rows.append(phonon)
    talkers = saved.get("talkers")
    for row in talkers.values() if isinstance(talkers, dict) else []:
        if not isinstance(row, dict):
            continue
        if isinstance(row.get("given"), dict):
            for source_id in gone:
                row["given"].pop(source_id, None)
        voice = row.get("voice")
        if isinstance(voice, dict):
            if voice.get("source") in gone:
                row["voice"] = None
        elif _was_edge(top):               # before version 6 a row's voice was one of the top source's
            row.pop("voice", None)
            row.pop("primary", None)
    return dict(saved, sources=rows)


def upgrade(saved, version):
    """An older settings.json as the current version, keeping every voice and key file already chosen."""
    if version < 2:
        saved = from_v1(saved)
    elif version < 3:
        saved = dict(saved, sources=[_one_set(spec) for spec in saved.get("sources") or []])
    if version < 4:                # added once: a user who then removes it keeps it removed
        saved = _with_gemini(saved)
    if version < 6:
        saved = _list_order(saved)
    if version < 7:
        saved = _phonon_for_edge(saved)
    saved["version"] = SETTINGS_VERSION
    return saved


def _fits_a_header(key):
    """Whether a key can go into an HTTP header. For one that cannot, the error quotes the whole key."""
    return key.isascii() and key.isprintable()


def _spec_key(entry):
    """The key a source's `key` names, or ''. `file:` is read every time, so a new key needs no restart."""
    kind, _, where = str(entry.get("key") or "").partition(":")
    key = ""
    if kind == "env":
        key = os.environ.get(where, "").strip()
    elif kind == "file":
        try:                                       # utf-8-sig: some editors start a file with a byte order mark
            key = _key_path(entry).read_text(encoding="utf-8-sig").strip()
        except (OSError, AttributeError, UnicodeError):
            pass
    return key if _fits_a_header(key) else ""


def _numbered_keys(source_id):
    """[(number, path)] of a source's further key files, secrets/<id>.<number>.local from 2 up. An id holds no dot,
    so no other source's file can look like one."""
    if not SOURCE_ID.match(str(source_id or "")):
        return []
    found = ((re.fullmatch(r"\.([2-9]|[1-9]\d+)\.local", path.name[len(source_id):]), path)
             for path in SECRETS.glob(f"{source_id}.*.local"))
    return sorted((int(match.group(1)), path) for match, path in found if match)


def ids_with_keys():
    """The source ids that have further key files, which a new provider must not take over."""
    names = (path.name.split(".")[0] for path in SECRETS.glob("*.*.local"))
    return {name for name in names if _numbered_keys(name)}


def keys_of(entry):
    """[(number, key)] a source can send: 1 is the one its `key` names, 2 and up the numbered files in secrets/."""
    if entry.get("engine") == "local":
        return []
    first = _spec_key(entry)
    more = [(number, _spec_key({"key": f"file:{path}"})) for number, path in _numbered_keys(entry.get("id"))
            if path != _key_path(entry)]
    return [(number, key) for number, key in [(1, first), *more] if key]


def key_for(entry):
    """The first key a source has, or ''."""
    keys = keys_of(entry)
    return keys[0][1] if keys else ""


def can_speak(entry):
    return entry["engine"] == "local" or bool(key_for(entry))


def _key_path(entry):
    """The file a `file:` key is read from, absolute, or None for any other kind."""
    spec = str(entry.get("key") or "")
    if not spec.startswith("file:"):
        return None
    path = Path(spec[len("file:"):])
    return path if path.is_absolute() else HERE / path


# The keys are the user's own, and they belong in one place: secrets/ beside this program, one file per key, named
# after its source's id. console.py writes them; git never has them. `env:NAME` still works for anyone who prefers it.

def secret_path(source_id, number=1):
    """The file a source's key belongs in: secrets/<id>.local, and secrets/<id>.<number>.local for a further one."""
    if not SOURCE_ID.match(str(source_id)):
        raise ValueError(f"{source_id!r} is not a source id")
    return SECRETS / (f"{source_id}.local" if number == 1 else f"{source_id}.{number}.local")


def _checked_key(key):
    value = str(key or "").strip()
    if not value:
        raise ValueError("that is an empty key")
    if not _fits_a_header(value):
        raise ValueError("a key is one line of plain letters, digits and symbols")
    return value


def save_secret(source_id, key, number=1):
    """Write a key into secrets/ and return its path. The value is never logged, returned or echoed."""
    value = _checked_key(key)
    path = secret_path(source_id, number)
    SECRETS.mkdir(exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    return path


def save_keys(entry, rows):
    """Write a source's keys as Edit provider left them. `rows` is [(number, typed)], the number None on a row just
    added. A blank field keeps a saved key; a saved key without a row loses its file; `entry["key"]` follows key 1.
    A key that cannot be sent raises ValueError before anything is written or removed."""
    rows = [(number, _checked_key(typed) if str(typed).strip() else "") for number, typed in rows]
    kept = {number for number, _ in rows if number}
    default = f"file:secrets/{entry['id']}.local"
    held = keys_of(entry)
    if held and not any(number or typed for number, typed in rows):
        raise ValueError("the last key cannot be removed: type a new one before you save")
    for number, _ in held:
        if number not in kept:
            secret_path(entry["id"], number).unlink(missing_ok=True)    # only ever this source's own file
            if number == 1:
                entry["key"] = default                  # a key kept elsewhere is let go of, not deleted
    for number, typed in rows:
        if not typed:
            continue
        if number is None:
            number = next(free for free in range(1, len(kept) + 2) if free not in kept)
            kept.add(number)
        save_secret(entry["id"], typed, number)
        if number == 1:
            entry["key"] = default


def secret_state(entry):
    """'ready', 'missing' or 'outside': whether a key is there, and whether the first sits outside secrets/."""
    if entry.get("engine") == "local":
        return "ready"
    keys = keys_of(entry)
    if not keys:
        return "missing"
    path = _key_path(entry)
    if keys[0][0] == 1 and path is not None and SECRETS not in path.parents:
        return "outside"
    return "ready"


def active_set(entry):
    """The voice set this source speaks with now."""
    return next((item for item in entry["sets"] if item["name"] == entry.get("set")), entry["sets"][0])


def sets_to_try(entry, voice="", set_name="", custom=None):
    """The voice sets to try for one source: active (or custom) first, then the rest in list order.

    A test line with `voice` tries only the named set.
    """
    if voice:
        chosen = next((item for item in entry["sets"] if item["name"] == set_name), None)
        return [chosen] if chosen is not None else []
    if custom and entry["id"] == custom[0]["id"]:
        first = custom[1]
    else:
        first = active_set(entry)
    return [first] + [item for item in entry["sets"] if item["name"] != first["name"]]


def request_entry(entry, voice_set):
    """One speech request: the source's endpoint and key, the set's model, limit and voice."""
    request = {key: entry[key] for key in ("engine", "base_url", "key") if key in entry}
    request.update(voice=voice_set["voice"], model=voice_set.get("model"))
    if voice_set.get("request_limit"):
        request["request_limit"] = voice_set["request_limit"]
    if voice_set.get("format"):
        request["format"] = voice_set["format"]
    return request


def speech_order(settings):
    """The sources a reply is tried with: the list, top first, without the ones switched off."""
    return [entry for entry in settings["sources"] if entry.get("enabled", True)]


def first_source(settings):
    """The source that speaks now: the highest in the list with what it needs; the top one when none has."""
    order = speech_order(settings) or settings["sources"]
    return next((entry for entry in order if can_speak(entry)), order[0] if order else None)


def voice_menu(settings):
    """The voice menu as data: each source in list order, its voice sets, each set's voices, and whether it can speak.
    """
    rows = []
    for entry in settings["sources"]:
        label = entry["label"] if can_speak(entry) else entry["label"] + " (no key)"
        rows.append({"id": entry["id"], "label": label, "enabled": entry.get("enabled", True),
                     "sets": [{"name": item["name"], "voice": item["voice"],
                               "voices": list(dict.fromkeys([*item.get("voices", []), item["voice"]])),
                               "active": entry["set"] == item["name"]}
                              for item in entry["sets"]]})
    return rows


# ── Settings and log ────────────────────────────────────────────────────────────────────────────────

class Settings:
    """settings.json, upgraded and validated on load. A broken file is never fatal."""

    def __init__(self, kept=None):
        """`kept` are values that count above the file's, see reload()."""
        saved, self.problems = {}, []
        if SETTINGS.exists():
            text = None
            try:
                text = _once_free(SETTINGS.read_bytes, SAVE_PATIENCE)
                saved = json.loads(text.decode("utf-8"))
                if not isinstance(saved, dict):
                    saved = {}
                    raise ValueError("not a JSON object")
            except (OSError, ValueError) as e:
                self.problems.append(f"settings.json unreadable ({e}); the built-in settings are in use, and what was "
                                     f"there is kept as {self._keep_broken(text)}")
        try:
            version = int(saved.get("version", 1) or 1)
        except (TypeError, ValueError):
            version = 1
        if saved and version < SETTINGS_VERSION:
            saved = upgrade(saved, version)
            self.problems.append(f"settings.json upgraded from version {version} to {SETTINGS_VERSION}")
        sources, problems = clean_sources(saved.get("sources"))
        self.problems += problems
        port = saved.get("port", DEFAULTS["port"])
        if not isinstance(port, int) or not 1024 <= port <= 65535:
            self.problems.append(f"port {port!r} is not usable; using {DEFAULTS['port']}")
            port = DEFAULTS["port"]
        usual = DEFAULTS["tailscale_port"] + (port == DEFAULTS["tailscale_port"])    # never the first server's own port
        tailscale_port = saved.get("tailscale_port", usual)
        if not isinstance(tailscale_port, int) or not 1024 <= tailscale_port <= 65535 or tailscale_port == port:
            self.problems.append(f"tailscale_port {tailscale_port!r} is not usable; using {usual}")
            tailscale_port = usual
        talkers, problems = clean_talkers(saved.get("talkers"),          # an older row's voice was the top one's
                                          next((entry for entry in sources if entry.get("enabled", True)), None))
        self.problems += problems
        volume, lower_others = (self._percent(saved, name) for name in ("volume", "lower_others"))
        enabled = saved.get("enabled") is not False
        self.data = {"version": SETTINGS_VERSION, "enabled": enabled,
                     "hold": enabled and saved.get("hold") is True, "port": port,
                     "volume": volume, "lower_others": lower_others,
                     "sources": sources, "talkers": talkers,
                     "pythonw": str(saved.get("pythonw") or ""),
                     "say_names": saved.get("say_names") is not False,
                     "waiting_sound": saved.get("waiting_sound") is not False,
                     "skip_summaries": saved.get("skip_summaries") is True,
                     "tailscale_devices": saved.get("tailscale_devices") is True,
                     "tailscale_port": tailscale_port,
                     **(kept or {})}               # at once: another thread reads self.data at any moment
        self.save()
        for problem in self.problems:
            note("settings: " + problem)

    def _keep_broken(self, text):
        """Keep a broken settings.json for inspection, before a save goes over it; the name it has now. An older copy
        that cannot be written over never stops the start: this one then gets a name of its own."""
        for name in ("settings.bad.json", f"settings.bad.{os.getpid()}.json"):
            try:
                if text is None:           # nobody may read it: the file itself, and never over an older copy
                    os.rename(SETTINGS, SETTINGS.with_name(name))
                else:                      # what was read: another Talkback may have put its built-in settings there
                    SETTINGS.with_name(name).write_bytes(text)
                return name
            except OSError as e:
                refused = e
        raise refused                      # shut by another program, so it may be whole, or nothing can be written here

    def _percent(self, saved, name):
        """A 0-100 setting: a wrong type is the default, a number out of range is clamped."""
        value = saved.get(name, DEFAULTS[name])
        if not isinstance(value, int) or isinstance(value, bool):
            self.problems.append(f"{name} {value!r} is not a whole number; using {DEFAULTS[name]}")
            return DEFAULTS[name]
        if not 0 <= value <= 100:
            self.problems.append(f"{name} {value} is out of range; clamped to 0-100")
        return max(0, min(100, value))

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        with _SAVE_LOCK:                   # a reload meanwhile would put the old value back
            self.data[key] = value
            if not self.data["enabled"]:   # nothing is kept while speaking is off
                self.data["hold"] = False
            self.save()

    def source(self, source_id=None):
        """The source with this id, or the one that speaks now."""
        if source_id is None:
            return first_source(self)
        for entry in self["sources"]:
            if entry["id"] == source_id:
                return entry
        return self["sources"][0] if self["sources"] else None

    def set_voice(self, source_id, set_name, voice, voices=None):
        """Give this source this voice from now on, without making it the one that speaks first. `voices`, when
        given, is what the model offers from now on."""
        self.reload()                      # the file again, so a save keeps what the other process wrote
        entry = self.source(source_id)
        entry["set"] = next((item["name"] for item in entry["sets"] if item["name"] == set_name),
                            entry["set"])
        active_set(entry)["voice"] = voice
        if voices:
            active_set(entry)["voices"] = list(voices)
        _in_use_first(entry)
        self.save()

    def pick_voice(self, source_id, set_name, voice):
        """Speak with this source, this voice set and this voice from now on: it is switched on and moves to the top
        of the list."""
        self.set_voice(source_id, set_name, voice)
        entry = self.source(source_id)
        entry["enabled"] = True
        self["sources"].remove(entry)
        self["sources"].insert(0, entry)
        self.save()

    def move_source(self, source_id, step):
        """Move a source one place up (-1) or down (1); False when it is gone or at that end."""
        self.reload()
        sources = self["sources"]
        at = next((index for index, entry in enumerate(sources) if entry["id"] == source_id), None)
        if at is None or not 0 <= at + step < len(sources):
            return False
        sources[at], sources[at + step] = sources[at + step], sources[at]
        self.save()
        return True

    def note_talker(self, talker, now=None, given=None):
        """Register a talker on its first spoken reply; after that only `last` moves, and the voices this reply gave it
        (`given`, as `clean_given()` shapes it) are added. The custom voice is the console's, and the file is read
        again first so a reply never writes over what the console saved since."""
        now = now or datetime.datetime.now().isoformat(sep=" ", timespec="seconds")
        self.reload()
        talkers = self.data["talkers"]
        if talker["id"] in talkers:
            talkers[talker["id"]]["last"] = now
        else:
            talkers[talker["id"]] = {"name": talker["name"], "folder": talker["folder"], "voice": None,
                                     "first": now, "last": now}
            untouched = sorted((key for key, row in talkers.items() if not row.get("edited")),
                               key=lambda key: talkers[key]["last"])
            for key in untouched[:max(len(talkers) - MAX_TALKERS, 0)]:
                del talkers[key]
        for source_id, sets in (given or {}).items():
            talkers[talker["id"]].setdefault("given", {}).setdefault(source_id, {}).update(sets)
        self.save()

    def set_talker(self, talker_id, **changes):
        """The console's change to one talker (its `voice` or `speaks`); False when it is no longer listed."""
        self.reload()
        row = self.data["talkers"].get(talker_id)
        if row is None:
            return False
        row.update(changes, edited=True)
        self.save()
        return True

    def reload(self):
        """Re-read settings.json, keeping whether speaking is on and whether replies are held. No thread sees the
        file's value of either, and the file holds the kept ones afterwards."""
        with _SAVE_LOCK:
            self.__init__({name: self.data[name] for name in ("enabled", "hold")})

    def save(self):
        """Write through a staging file and a replace, so no reader ever sees half a file, one writer at a time.
        Windows refuses the replace while anyone reads the file, so it is tried again for a moment; then OSError."""
        with _SAVE_LOCK:
            text = json.dumps(self.data, indent=2) + "\n"     # in the lock: the last writer writes what is true now
            staging = SETTINGS.with_name(f"settings.json.{os.getpid()}.tmp")     # the setup window saves too
            try:
                staging.write_text(text, encoding="utf-8")
                _once_free(lambda: os.replace(staging, SETTINGS), SAVE_PATIENCE)
            except OSError:
                with contextlib.suppress(OSError):
                    staging.unlink()
                raise


def log(line):
    """One line per item or error; never the reply text."""
    line = "".join(c if c.isprintable() else " " for c in line)   # a caller's line break would forge a second line
    if LOG.exists() and LOG.stat().st_size > 200_000:
        os.replace(LOG, LOG.with_name(LOG.name + ".old"))
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def note(line):
    """log(), for every caller that has more to do: a line that cannot be written, such as while another program holds
    a log that is due to be put aside, is lost and ends nothing."""
    with _NOTE_LOCK, contextlib.suppress(OSError):
        log(line)


class TalkbackError(ValueError):
    """A failure Talkback words itself, so the log may say it. Never put a key or reply text in one."""


def _error_name(error):
    """What the log may say about a failed reply: Talkback's own message, else the error's type and any HTTP status.
    Never anyone else's message, which can quote the reply or the key, whole, in part or escaped."""
    if isinstance(error, TalkbackError):
        return str(error)
    code = f" {error.code}" if isinstance(getattr(error, "code", None), int) else ""
    return type(error).__name__ + code


# ── Pacing ─────────────────────────────────────────────────────────────────────────────────────────

_PACE_LOCK = threading.Lock()
_LAST_REQUEST = {}         # source id -> monotonic time of its last provider request
_REST_UNTIL = {}           # source id/set (and key number past the first) -> monotonic time it may be asked again
_LAST_KEY = {}             # source id -> the number of the key its last request used


class _Requests(threading.local):
    """What this thread does at each provider request: `before` may raise to stop it, `sent` counts it."""
    before = sent = staticmethod(lambda: None)


_SPEAK_REQUESTS = _Requests()      # set by speak() and by Ahead, each on its own thread


def wait_turn(source_id):
    """Sleep until REQUEST_GAP has passed since this source's last request, then stamp now. The lock is free meanwhile:
    a reply that is made ready must not hold up the one that is spoken."""
    while True:
        _SPEAK_REQUESTS.before()
        with _PACE_LOCK:
            now = time.monotonic()
            last = _LAST_REQUEST.get(source_id)
            if last is None or now >= last + REQUEST_GAP:
                _LAST_REQUEST[source_id] = now
                return
        time.sleep(last + REQUEST_GAP - now)


def _note_provider_request():
    _SPEAK_REQUESTS.sent()


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def _seconds_until_utc_hour(hour):
    """Wall-clock seconds from now until the next `hour`:00 UTC (for daily quota resets).

    Gemini's daily cap resets near midnight US Pacific (~08:00 UTC in winter). Talkback uses a fixed UTC hour
    because a stock Windows Python install ships without time-zone data (no zoneinfo files).
    """
    now = _utc_now()
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if now >= target:
        target += datetime.timedelta(days=1)
    return (target - now).total_seconds()


def _rest_seconds(error):
    """How long to rest after this answer, and why: an hour for a refused key; after a 429, Retry-After, Gemini daily
    quota, retryDelay, else REST_AFTER_429."""
    import urllib.error
    if isinstance(error, urllib.error.HTTPError) and error.code in REFUSED:
        return REST_AFTER_REFUSAL, ""
    if not isinstance(error, urllib.error.HTTPError) or error.code != 429:
        return None, ""
    header = error.headers.get("Retry-After", "").strip()
    if header.isdigit():
        return min(REST_MAX, int(header)), f"Retry-After {header}"
    body = error.read().decode("utf-8", "replace")
    quota_ids = re.findall(r'"quotaId"\s*:\s*"([\w.-]{1,80})"', body)
    quotas = f"quotaId {','.join(quota_ids)}" if quota_ids else "no quotaId"
    if any("PerDay" in quota_id for quota_id in quota_ids):
        return int(_seconds_until_utc_hour(GEMINI_DAILY_RESET_UTC_HOUR)), f"{quotas}, until the daily reset"
    match = re.search(r'"retryDelay"\s*:\s*"(\d+)s"', body)
    if match:
        return min(REST_MAX, int(match.group(1))), f"{quotas}, retryDelay {match.group(1)} s"
    return REST_AFTER_429, f"{quotas}, no wait named"


def _rest_key(source_id, set_name="", number=1):
    return f"{source_id}/{set_name}" + ("" if number == 1 else f"#{number}")


def rest_source(source_id, error, set_name="", number=1):
    """After a 429 or a refused key, remember when this source's set may be asked again with this key."""
    seconds, why = _rest_seconds(error)
    if seconds is None:
        return
    which = "" if number == 1 else f" key {number}"
    note(f"{source_id}/{set_name}{which} rests {seconds} s after a {error.code}" + (f" ({why})" if why else ""))
    with _PACE_LOCK:
        _REST_UNTIL[_rest_key(source_id, set_name, number)] = time.monotonic() + seconds


def resting_seconds(source_id, set_name="", number=1):
    """Seconds left before this set may be asked with this key; 0 when it is not resting."""
    with _PACE_LOCK:
        until = _REST_UNTIL.get(_rest_key(source_id, set_name, number), 0.0)
    left = until - time.monotonic()
    return max(0, int(left + 0.999))


def _set_rest(source_id, set_name, keys):
    """Seconds before this set can be asked: the shortest rest among its keys, so 0 while any one of them is awake."""
    return min(resting_seconds(source_id, set_name, number) for number, _ in keys or [(1, "")])


def forget_rests():
    """On a reload: a key changed in the setup window is asked at once."""
    with _PACE_LOCK:
        _REST_UNTIL.clear()


def _next_key(source_id, keys):
    """The (number, key) whose turn it is: the keys take one request each, in the order of their numbers."""
    with _PACE_LOCK:
        last = _LAST_KEY.get(source_id, 0)
        pair = next((pair for pair in keys if pair[0] > last), keys[0])
        _LAST_KEY[source_id] = pair[0]
    return pair


# ── Voices and playback ────────────────────────────────────────────────────────────────────────────

def _audio_file(suffix):
    """A fresh file in this process's own folder, never a predictable name another program could claim first."""
    global AUDIO
    with _AUDIO_LOCK:
        if AUDIO is None:
            AUDIO = tempfile.mkdtemp(prefix="talkback-audio-")
            atexit.register(shutil.rmtree, AUDIO, ignore_errors=True)      # Quit can come while a reply is ready
    handle, path = tempfile.mkstemp(suffix=suffix, prefix="speech-", dir=AUDIO)
    os.close(handle)
    return path


def _pieces(text, limit=200):
    """Split text an endpoint cannot take in one request: at sentence ends, else commas, else spaces."""
    out, rest = [], text.strip()
    while len(rest) > limit:
        cut = max(rest.rfind(". ", 0, limit), rest.rfind("? ", 0, limit), rest.rfind("! ", 0, limit), rest.rfind(": ", 0, limit))
        if cut < limit // 3:
            cut = rest.rfind(", ", 0, limit)
        if cut < limit // 3:
            cut = rest.rfind(" ", 0, limit)
        out.append(rest[: cut + 1].strip())
        rest = rest[cut + 1:].strip()
    return out + ([rest] if rest else [])


def _requests_needed(text, request):
    """How many requests openai_to_file() makes for this text when none is refused."""
    limit = request.get("request_limit", 0)
    pieces = len(_pieces(text, limit)) if limit and len(text) > limit else 1
    voice = request["voice"].strip()
    looked_up = request["engine"] == "cartesia" and not CARTESIA_ID.match(voice) \
        and voice.casefold() not in _CARTESIA_VOICES
    return pieces + looked_up


def _speech_request(entry, piece, fmt=None):
    """(url, payload) for any OpenAI-compatible /audio/speech endpoint."""
    return (entry["base_url"] + "/audio/speech",
            {"model": entry["model"], "voice": entry["voice"], "input": piece,
             "response_format": fmt or entry.get("format") or "wav"})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None                                 # the 3xx is then raised as an HTTPError


def _open_provider(request):
    """Send a request that carries a key. No redirect is followed: urllib would take the key to the new address."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=20)


def _cartesia_headers(key):
    return {"Authorization": f"Bearer {key}", "Cartesia-Version": CARTESIA_VERSION,
            "Content-Type": "application/json", "User-Agent": "talkback"}


def _cartesia_origin(entry):
    """https://api.cartesia.ai from whatever address the source holds (a console entry may carry /tts/sse)."""
    from urllib.parse import urlsplit
    parts = urlsplit(entry["base_url"])
    return f"{parts.scheme}://{parts.netloc}"


def cartesia_voice_id(entry, key, source_id=""):
    """The id Cartesia knows a voice by: an id passes through, a name (`Daniel`) is looked up once."""
    import urllib.parse
    import urllib.request
    voice = entry["voice"].strip()
    if CARTESIA_ID.match(voice):
        return voice
    cached = _CARTESIA_VOICES.get(voice.casefold())
    if cached:
        return cached
    url = f"{_cartesia_origin(entry)}/voices?" + urllib.parse.urlencode({"q": voice, "limit": 100})
    wait_turn(source_id or "cartesia")
    _note_provider_request()
    with _open_provider(urllib.request.Request(url, headers=_cartesia_headers(key))) as resp:
        found = json.loads(resp.read().decode("utf-8")).get("data", [])
    match = next((item["id"] for item in found if str(item.get("name", "")).strip().casefold() == voice.casefold()), "")
    if not match:
        raise TalkbackError(f"Cartesia has no voice named {voice[:80]!r}; use a voice id")
    _CARTESIA_VOICES[voice.casefold()] = match
    return match


def _cartesia_request(entry, piece, key, source_id=""):
    """(url, payload) for Cartesia's text-to-speech: one WAV (16-bit PCM, 44.1 kHz) back."""
    return (_cartesia_origin(entry) + "/tts/bytes",
            {"model_id": entry["model"], "transcript": piece, "voice": {"id": cartesia_voice_id(entry, key, source_id)},
             "language": "en", "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 44100}})


def _gemini_request(entry, piece):
    """(url, payload) for Gemini's text-to-speech: a JSON answer with the audio inside it, in base64."""
    return (entry["base_url"] + "/interactions",
            {"model": entry["model"],
             "input": [{"type": "user_input", "content": [{"type": "text", "text": piece}]}],
             "response_format": {"type": "audio"},
             "generation_config": {"speech_config": [{"voice": entry["voice"]}]}})


def _gemini_audio(body):
    """(audio bytes, MIME type) of the last audio item in the model's output."""
    found = [item for step in json.loads(body).get("steps") or [] if step.get("type") == "model_output"
             for item in step.get("content") or [] if item.get("type") == "audio" and item.get("data")]
    if not found:
        raise TalkbackError("Gemini answered with no audio")
    return base64.b64decode(found[-1]["data"]), str(found[-1].get("mime_type") or "")


def openai_to_file(text, entry, key, path, source_id="", set_name="", keys=None):
    """Speak through a keyed endpoint (any of KEYED) and save the audio as one WAV file.

    The reply may come back as a WAV file or as raw PCM with `rate=` in its Content-Type; both are joined
    into `path`. `request_limit` splits longer text into one request per piece (Groq takes 200 characters).
    With several `keys`, as keys_of() gives them, each request takes the next one that is not resting, and a request
    answered 429, 401, 402 or 403 is made again with another.
    """
    import io
    import urllib.error
    import urllib.request
    import wave

    limit = entry.get("request_limit", 0)
    pieces = _pieces(text, limit) if limit and len(text) > limit else [text]

    ring = keys or [(1, key)]

    def send_with(key, piece, fmt):
        if entry.get("engine") == "cartesia":
            url, payload = _cartesia_request(entry, piece, key, source_id)
            headers = _cartesia_headers(key)
        elif entry.get("engine") == "gemini":
            url, payload = _gemini_request(entry, piece)
            headers = {"x-goog-api-key": key, "Content-Type": "application/json", "User-Agent": "talkback"}
        else:
            url, payload = _speech_request(entry, piece, fmt)
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "talkback"}
        wait_turn(source_id or "provider")
        _note_provider_request()
        req = urllib.request.Request(url, method="POST", data=json.dumps(payload).encode("utf-8"), headers=headers)
        with _open_provider(req) as resp:
            return resp.read(), resp.headers.get("Content-Type", "")

    def ask(piece, fmt=None):
        tried = set()

        def awake():
            return [pair for pair in ring if pair[0] not in tried and not resting_seconds(source_id, set_name, pair[0])]

        while True:       # a test line asks even when every key rests; after a rest only a key that is awake follows
            number, key = _next_key(source_id, awake() or ring)
            tried.add(number)
            try:
                return send_with(key, piece, fmt)
            except urllib.error.HTTPError as error:
                if error.code != 429 and error.code not in REFUSED:
                    raise
                rest_source(source_id, error, set_name, number)
                if not awake():
                    raise

    def fetch(piece):
        """One piece of text; when the endpoint refuses the format, the other one it may speak in."""
        fmt = entry.get("format") or "wav"
        if entry.get("engine") == "cartesia":
            return ask(piece)
        if entry.get("engine") == "gemini":
            return _gemini_audio(ask(piece)[0])
        try:
            return ask(piece, fmt)
        except urllib.error.HTTPError as error:
            said = error.read().decode("utf-8", "replace") if error.code == 400 else ""
            if "response_format" not in said:
                error.said = said        # it can be read once; Test looks in it for one fixed phrase
                raise
            return ask(piece, "pcm" if fmt == "wav" else "wav")

    clips = [fetch(piece) for piece in pieces]
    with wave.open(path, "wb") as out:
        for index, (body, content_type) in enumerate(clips):
            if body[:4] == b"RIFF":
                with wave.open(io.BytesIO(body)) as clip:  # its length field can be a streaming placeholder
                    if index == 0:
                        out.setnchannels(clip.getnchannels())
                        out.setsampwidth(clip.getsampwidth())
                        out.setframerate(clip.getframerate())
                    out.writeframes(clip.readframes(clip.getnframes()))
            else:
                if index == 0:
                    rate = int(m.group(1)) if (m := re.search(r"rate=(\d+)", content_type)) else 44100
                    channels = int(m.group(1)) if (m := re.search(r"channels=(\d+)", content_type)) else 1
                    out.setnchannels(channels)
                    out.setsampwidth(2)
                    out.setframerate(rate)
                out.writeframes(body)


_F9_SPENT = threading.Event()      # the press that is down belongs to a reply that has ended


def _f9_down():
    return bool(ctypes.WinDLL("user32").GetAsyncKeyState(0x78) & 0x8000)


def skip_asked(stop):
    """Skip current in the tray, or F9."""
    return stop.is_set() or _f9_down() and not _F9_SPENT.is_set()


def spend_f9():
    """As a reply ends: a press that is still down was meant for it, not for the next, which can start at once."""
    if _F9_SPENT.is_set() or not _f9_down():
        return

    def until_released():
        while _f9_down():
            time.sleep(0.02)
        _F9_SPENT.clear()

    _F9_SPENT.set()
    threading.Thread(target=until_released, daemon=True).start()


def play(path, stop, volume=100):
    """Play through Windows MCI until done, F9, or Skip current in the tray."""
    winmm = ctypes.WinDLL("winmm")
    winmm.mciSendStringW(f'open "{path}" type mpegvideo alias talkback', None, 0, None)
    winmm.mciSendStringW(f"setaudio talkback volume to {volume * 10}", None, 0, None)
    winmm.mciSendStringW("play talkback", None, 0, None)
    buf = ctypes.create_unicode_buffer(128)
    why = "ended"
    while True:
        winmm.mciSendStringW("status talkback mode", buf, 127, None)
        if buf.value != "playing":
            break
        if skip_asked(stop):
            why = "stopped"
            break
        time.sleep(0.05)
    winmm.mciSendStringW("close talkback", None, 0, None)
    return why


def play_chime(stop, volume=100):
    """The two notes before a waiting notice; how they ended, as play() says it."""
    if not CHIME.is_file():          # play() would say nothing about it
        note("waiting chime: the file is missing")
        return "ended"
    return play(str(CHIME), stop, volume)


def _local_files():
    """[(where it is kept, where it comes from)] of every file Phonon loads."""
    folder = HERE / "voice"
    return [*((folder / name, PHONON_MODEL + name) for name in ("config.json", "tokenizer.json", "model.q8.gguf")),
            *((folder / "voices" / f"{name}.safetensors", f"{PHONON_CATALOG}voices/{voice_id}.safetensors")
              for name, voice_id in PHONON_VOICES.items())]


def _download(path, url):
    """One file, under a name of its own until it is whole, so a broken download is never loaded. The setup window
    may be fetching the same one: whichever finishes first, the file is good."""
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "talkback"})
        digest, size = hashlib.sha256(), 0
        with urllib.request.urlopen(request, timeout=30) as answer, open(staging, "wb") as out:
            while block := answer.read(1 << 16):
                out.write(block)
                digest.update(block)
                size += len(block)
            expected = answer.headers.get("Content-Length")
        sha256 = PHONON_SHA256.get(path.name)
        # a connection that closes early ends the read without an error
        if (expected and size != int(expected)) or (sha256 and digest.hexdigest() != sha256):
            raise TalkbackError(f"{path.name} did not arrive whole")
        try:
            os.replace(staging, path)
        except OSError:
            if not path.is_file():          # else another process put it there and has it open
                raise
    finally:
        staging.unlink(missing_ok=True)


def fetch_local_voice():
    """Download the files of Phonon that are not there yet, about 72 MB the first time."""
    missing = [(path, url) for path, url in _local_files() if not path.is_file()]
    if not missing:
        return
    (HERE / "voice" / "voices").mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(_download, path, url) for path, url in missing]
        try:
            for job in concurrent.futures.as_completed(jobs):
                job.result()
        except Exception:                   # without a network, one failure is enough
            pool.shutdown(cancel_futures=True)
            raise


def local_tts():
    """The Phonon model, loaded once from voice/, which asks nothing of the network; what is missing is fetched."""
    global _TTS
    with _TTS_LOCK:
        if _TTS is None:
            import ptts                      # before the download: without it the files are of no use
            fetch_local_voice()
            ptts.set_num_threads(4)          # before the model: the thread pool is built once
            _TTS = ptts.TTS(str(HERE / "voice"), lang="en", quant="q8")
    return _TTS


def preload_local(settings):
    """Load the model beside the start when a reply would use it; the thread, or None. While speaking is off nothing
    is loaded."""
    if not (settings["enabled"] and any(entry["engine"] == "local" for entry in speech_order(settings))):
        return None

    def load():
        try:
            local_tts()
        except Exception as e:
            note(f"phonon: not loaded ({_error_name(e)})")

    thread = threading.Thread(target=load, daemon=True)
    thread.start()
    return thread


def default_speakers():
    """The id of the output Windows plays on now; '' when it cannot be told."""
    try:
        _com_init()
        from pycaw.pycaw import AudioUtilities
        return AudioUtilities.GetSpeakers().id
    except Exception:
        return ""


def follow_speakers(sounddevice):
    """PortAudio lists the outputs once, so it starts again when the default one changed. That takes 0.7 s: not at
    every reply."""
    global _SPEAKERS
    now = default_speakers()
    if not now or now != _SPEAKERS:
        sounddevice._terminate()
        sounddevice._initialize()
        _SPEAKERS = now


def play_stream(chunks, rate, stop, volume=100, heard=lambda: None):
    """Play sound while it is made, until done, F9 or Skip current; how it ended, as play() says it. `heard` is called
    at the first sound. An error before it is raised; after it the reply is half heard, so it is told, not raised."""
    global _SPEAKERS
    import sounddevice
    began, step = False, rate // 20                   # 50 ms at a time: how soon a skip is noticed
    try:
        follow_speakers(sounddevice)
        with sounddevice.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
            for chunk in chunks:
                chunk = chunk * (volume / 100)
                for at in range(0, len(chunk), step):
                    if skip_asked(stop):
                        out.abort()
                        return "stopped"
                    out.write(chunk[at:at + step])
                    if not began:
                        began = True
                        heard()
    except Exception as e:
        _SPEAKERS = None              # the output may be gone: look again at the next reply
        if not began:
            raise
        return f"broke off ({_error_name(e)})"
    return "ended"


@contextlib.contextmanager
def speech(text, entry, request, set_name, keys):
    """The text in this source's voice, ready to be heard: yields say(stop, volume, heard), which plays it and returns
    how it ended. What fails before that is raised, so the next source can be tried."""
    if entry["engine"] == "local":
        if request["voice"] not in PHONON_VOICES:     # ptts would look for any other name on Hugging Face
            raise TalkbackError("Phonon has no voice of that name")
        tts = local_tts()
        with tts.stream(text, voice=request["voice"]) as audio:
            chunks = iter(audio)
            first = next(chunks, None)
            if first is None:
                raise TalkbackError("Phonon made no sound")
            yield lambda stop, volume, heard=lambda: None: play_stream(
                itertools.chain([first], chunks), tts.sample_rate, stop, volume, heard)
        return
    path = _audio_file(".wav")

    def say(stop, volume, heard=lambda: None):
        heard()
        return play(path, stop, volume)

    try:
        openai_to_file(text, request, keys[0][1], path, source_id=entry["id"], set_name=set_name, keys=keys)
        yield say
    finally:
        if os.path.exists(path):
            os.unlink(path)


# ── Other sounds ────────────────────────────────────────────────────────────────────────────────────

# Windows ducks communication streams only, so a reply lowers other apps itself and then puts them back.
LOWERED = Path.home() / ".talkback" / "lowered.json"  # the levels from before, in case the process dies mid-reply
_FADE_SECONDS = 0.3
_FADE_STEPS = 6
_com_state = threading.local()


def _com_init():
    """CoInitialize once on this thread. pycaw and comtypes require it before any session call."""
    if getattr(_com_state, "ready", False):
        return
    import comtypes
    comtypes.CoInitialize()
    _com_state.ready = True


class _Heard:
    """One playback session: process, Windows session id, the volume it had (0 to 1), and how to set a new one."""

    def __init__(self, pid, session, level, set_level):
        self.pid, self.session, self.level, self.set_level = pid, session, level, set_level


def audio_sessions():
    """Every current session on the default speakers. Windows only; a test patches this and never imports pycaw."""
    _com_init()
    from pycaw.pycaw import AudioUtilities
    found, skipped, failed = [], 0, None
    for session in AudioUtilities.GetAllSessions():  # shortcut: default speakers only, when a second output matters
        try:
            volume = session.SimpleAudioVolume
            level = float(volume.GetMasterVolume())
            pid = int(session.ProcessId)
            ident = str(session.Identifier or "")
        except Exception as e:  # an expired session has no volume; the others still drop
            skipped, failed = skipped + 1, e
            continue

        def set_level(new, volume=volume):
            volume.SetMasterVolume(float(new), None)

        found.append(_Heard(pid, ident, level, set_level))
    if skipped:
        note(f"other sounds: {skipped} sessions skipped ({_error_name(failed)})")
    return found


def _write_lowered(sessions):
    LOWERED.parent.mkdir(parents=True, exist_ok=True)
    payload = [{"pid": session.pid, "session": session.session, "level": session.level} for session in sessions]
    staging = LOWERED.with_name(LOWERED.name + ".tmp")
    staging.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(staging, LOWERED)


def _delete_lowered():
    try:
        LOWERED.unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        note(f"other sounds: crash file left in place ({_error_name(e)})")


def _fade(sessions, target_of):
    """Move each session from the volume it had toward target_of(session). Returns the ones that moved."""
    pending, changed = list(sessions), []
    for step in range(1, _FADE_STEPS + 1):
        mix, still = step / _FADE_STEPS, []
        for session in pending:
            aim = session.level + (target_of(session) - session.level) * mix
            try:
                session.set_level(aim)
            except Exception as e:
                note(f"other sounds: session {session.pid} not changed ({_error_name(e)})")
                continue
            still.append(session)
            if session not in changed:
                changed.append(session)
        pending = still
        if pending and step < _FADE_STEPS:
            time.sleep(_FADE_SECONDS / (_FADE_STEPS - 1))
    return changed


@contextlib.contextmanager
def other_sounds_lowered(level, lowered=None, keep=lambda: False):
    """Fade other apps to `level` percent of their own volume, then back. At 100 or above, do nothing. `lowered` are
    the sessions the reply before this one left down; when keep() says that the next one follows at once, they are
    left down again, or the fades up and down would part the two."""
    lowered = [] if lowered is None else lowered
    try:
        if isinstance(level, (int, float)) and level < 100:
            down = {(session.pid, session.session) for session in lowered}
            remembered = [session for session in audio_sessions()
                          if session.pid != os.getpid() and (session.pid, session.session) not in down]
            if remembered:
                _write_lowered(lowered + remembered)  # before the fade, so a crash still has the old levels
                lowered += _fade(remembered, lambda session: session.level * level / 100.0)
                if not lowered:
                    _delete_lowered()
    except Exception as e:
        note(f"other sounds: not lowered ({_error_name(e)})")
    try:
        yield
    finally:
        if not keep():  # no return here: a return in finally would swallow a failure from play()
            bring_back(lowered)


def bring_back(lowered):
    """Fade these sessions to the volume they had, and empty the list."""
    if not lowered:
        return
    try:
        brought_back = _fade(lowered, lambda session: session.level)
    except Exception as e:
        note(f"other sounds: not restored ({_error_name(e)})")
    else:
        if len(brought_back) == len(lowered):
            _delete_lowered()
    lowered.clear()


def restore_lowered_sounds():
    """A crash mid-reply leaves lowered.json. Put those sessions back and delete the file."""
    if not LOWERED.is_file():
        return
    try:
        saved = json.loads(LOWERED.read_text(encoding="utf-8"))
        wanted = {(int(item["pid"]), str(item["session"])): float(item["level"]) for item in saved}
    except (OSError, ValueError, KeyError, TypeError) as e:
        note(f"other sounds: crash file not read ({_error_name(e)})")
        _delete_lowered()
        return
    try:
        found = audio_sessions()
    except Exception as e:
        note(f"other sounds: crash file not restored ({_error_name(e)})")
        return  # keep the file: the next start can try again
    ok = True
    for session in found:
        original = wanted.get((session.pid, session.session))
        if original is None:
            continue
        try:
            session.set_level(original)
        except Exception as e:
            ok = False
            note(f"other sounds: session {session.pid} not restored ({_error_name(e)})")
    if ok:
        _delete_lowered()


# ── The queue: what needs the user first, and one place for each agent ──────────────────────────────

def _kind(item):
    """Where an item goes in the order: a test line, a waiting notice, a reply that asks, everything else."""
    return 0 if item.get("only") else 1 if item.get("waiting") else 2 if item.get("asks") else 3


class ReplyQueue(queue.Queue):
    """Hands out the first kind that waits, and within one kind what arrived first. While the settings say hold, it
    hands out test lines only: all else in it is parked. What arrives goes to its end, and stays in that order."""

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.ahead = None                      # the Ahead of the item that is next, if any
        self.turn = None                       # the item whose turn it is, until its first sound
        self.taken_back = ""                   # why that one is not spoken after all, see take_back()

    def _qsize(self):
        """How many may be spoken now; get() sleeps while there are none."""
        return sum(bool(item.get("only")) for item in self.queue) if self.settings["hold"] else len(self.queue)

    def _get(self):
        first = min(range(len(self.queue)), key=lambda at: _kind(self.queue[at]))
        item = self.queue[first]
        del self.queue[first]
        if self.ahead and self.ahead.item is item:      # in the same moment, or it would count as no longer next
            item["ahead"], self.ahead = self.ahead, None
        self.turn, self.taken_back = item, ""
        return item

    def take_back(self, why):
        """Under the lock: the item whose turn it is, if it has not sounded yet, else None. No further request is sent
        for it, and it is not played."""
        item, self.turn = self.turn, None
        if item:
            self.taken_back = why
            if ahead := item.pop("ahead", None):
                ahead.over.set()
        return item

    def _park_turn(self):
        """Hold goes on, under the lock: whether one that has not sounded yet was taken back. It is parked as the first
        of its kind, unless its agent sent a newer one meanwhile. A test line is spoken also while Talkback holds."""
        if not self.turn or self.turn.get("only"):
            return False
        newer = _same_agent(self.queue, self.turn.get("talker"))
        item = self.take_back("a newer one of the same agent took its place" if newer
                              else "held before its first sound")
        if not newer:
            self.queue.appendleft(item)
        return True

    def in_order(self):
        """What waits, in the order get() would hand it out from now on, under the lock."""
        return sorted(self.queue, key=_kind)

    def _held(self):
        return len(self.queue) - self._qsize()

    def counts(self):
        """(how many wait to be spoken, how many are parked)."""
        with self.mutex:
            return self._qsize(), self._held()

    def _full(self, item):
        """Whether there is no place for one more. What came out of Hold has its own bound, not that of MAX_QUEUE, and
        the sum is bounded too: holding again and again parks what is left each time."""
        if not self.settings["hold"]:
            fresh = sum(not other.get("released") for other in self.queue)
            return fresh >= MAX_QUEUE or len(self.queue) >= MAX_QUEUE + MAX_HELD
        return self._qsize() >= MAX_QUEUE if item["only"] else self._held() >= MAX_HELD

    def _release(self):
        """Hold goes off, under the lock: what the log says of it. All that was parked is spoken from now on."""
        held = [item for item in self.queue if not item.get("only")]
        parked = [item for item in held if not why_silent(self.settings, item.get("talker"), False)]
        said = f"{len(held)} held"
        if len(parked) < len(held):
            said += f", {len(held) - len(parked)} of them thrown away: the folder is off"
        for item in parked:
            item["released"] = True
        kept = [item for item in self.queue if item.get("only")] + parked
        self.queue.clear()
        self.queue.extend(kept)
        self.not_empty.notify()                         # the speaker sleeps; it looks once this lock is free
        return said


def _same_agent(others, talker):
    """Those of them that this agent sent; a send with no talker and a test line are nobody's."""
    return [other for other in others
            if talker and other.get("talker") and other["talker"]["id"] == talker["id"] and not other.get("only")]


def put_in_place(items, item):
    """Queue a reply or notice in place of what still waits from the same agent: (what will not be spoken because of
    it, how many are parked if this one is, else 0). A send with no talker and a test line replace nothing. Raises
    queue.Full when there is no place for one more. All of it under the queue's lock: two servers put here."""
    talker = None if item["only"] else item["talker"]
    with items.mutex:
        replaced = _same_agent(items.queue, talker)
        if not replaced and items._full(item):
            raise queue.Full
        if any(other.get("released") for other in replaced):
            item["released"] = True
        for other in replaced:
            items.queue.remove(other)
        items.queue.append(item)
        items.not_empty.notify()
        held = items._held() if not item["only"] else 0
    return replaced, held


def take_notice_out(items, talker):
    """The agent finished with nothing to say, so it waits for nobody: (its notices that will not be spoken, whether
    they were parked). Its finished reply stays, as nothing newer can be said in its place."""
    with items.mutex:
        notices = [other for other in _same_agent(items.queue, talker) if other.get("waiting")]
        for notice in notices:
            items.queue.remove(notice)
        return notices, bool(notices) and items.settings["hold"]


# ── The speaker: one item at a time ─────────────────────────────────────────────────────────────────

def _described(message, waiting):
    """What the log calls an item; never its words."""
    return "waiting notice" if waiting else f"{len(message)}-char reply"


def why_silent(settings, talker, waiting):
    """Why the switches keep this reply or notice silent, for the log; "" when it may be spoken."""
    row = settings["talkers"].get(talker["id"]) if talker else None
    if row and row.get("speaks") is False:
        return f"{row['name']} is off"
    return "the waiting sound is off" if waiting and not settings["waiting_sound"] else ""


def _sound(text, call):
    """All that decides how a call of Speaker._calls() sounds, to compare two of them."""
    entry, voice_set, request, keys = call
    return text, entry["id"], voice_set["name"], request, keys


class Ahead:
    """The speech of the item that is next, made while the one before it is spoken. A thread of its own makes it and
    keeps it until `over` is set: it was heard, or it is thrown away. `rests` are the rests it was planned with: what
    is ready asks nobody, so a rest that began or ended since changes nothing about it."""

    def __init__(self, item, text, call, rests, speaker):
        self.item, self.text, self.call, self.rests, self.speaker = item, text, call, rests, speaker
        self.done, self.over = threading.Event(), threading.Event()
        self.requests, self.say, self.error = 0, None, None        # `say` as speech() yields it; None when it failed
        self.retry = False                         # it failed before its turn, so its turn is another try
        self.thread = threading.Thread(target=self._make, daemon=True)
        self.thread.start()

    def _still_next(self):
        self.speaker.let_ask(self)
        if self.over.is_set():
            raise TalkbackError("no longer next")

    def _sent(self):
        self.requests += 1

    def _make(self):
        _SPEAK_REQUESTS.before, _SPEAK_REQUESTS.sent = self._still_next, self._sent
        entry, voice_set, request, keys = self.call
        try:
            with speech(self.text, entry, request, voice_set["name"], keys) as say:
                self.say = say
                self.done.set()
                self.over.wait()
        except Exception as e:
            self.error = e
            with self.speaker.items.mutex:
                self.retry = self.speaker.items.ahead is self
            if self.retry:
                note(f"{self.item.get('source', 'unknown')}: {entry['id']}/{voice_set['name']} did not make it ready "
                     f"({_error_name(e)}); it is tried again at its turn")
        finally:
            self.done.set()

    @contextlib.contextmanager
    def speech(self):
        """As speech() does, for what was made ready; its file is gone afterwards."""
        try:
            if self.error:
                raise self.error
            yield self.say
        finally:
            self.over.set()
            self.thread.join(5)


class Speaker(threading.Thread):
    def __init__(self, settings):
        super().__init__(daemon=True)
        self.settings, self.items, self.stop = settings, ReplyQueue(settings), threading.Event()
        self.sounding = threading.Event()      # something is spoken: see look_ahead()
        self.all_asked = threading.Event()     # clear while the one whose turn it is has requests left to send
        self.all_asked.set()
        self.lowered, self.level = [], None    # other apps' sounds that are down between two replies, and how far
        self.giving = None, {}                 # the talker that is spoken and the voices it was given
        self.ending = threading.Event()        # Quit: nothing more is begun, see end()
        self.fading = threading.Event()        # from before other apps' sounds go down until this reply is done with them
        self.on_held = lambda: None            # called when an arrival changes what is parked; tray() has its title here

    def _switch(self, name, on):
        """Set one switch. It counts from now on also when the file stays refused: the words for the log then say so,
        and the next save writes it."""
        try:
            self.settings[name] = on
        except OSError as e:
            return f"; not saved ({_error_name(e)})"
        return ""

    def set_enabled(self, enabled, by):
        """Switch speaking on or off. Off stops what is playing or still being made and throws away everything that
        waits or is parked; so does on after off, for what arrived in between."""
        with self.items.mutex:                 # nothing is queued or taken halfway
            dropped = 0
            if not (enabled and self.settings["enabled"]):
                dropped = len(self.items.queue) + bool(self.items.take_back("speaking is off"))
                self.items.queue.clear()
            if not enabled:
                self.stop.set()
            unsaved = self._switch("enabled", enabled)     # off ends Hold too, in the same save
        note(f"settings: speaking {'on' if enabled else 'off'}, set by {by}"
             + (f"; {dropped} waiting or held thrown away" if dropped or not enabled else "") + unsaved)

    def set_hold(self, hold):
        """Park what waits, what is still being made and what arrives, or speak all that was parked. True when that
        changed something, False when it was so already, None when it is refused: nothing is kept while speaking is
        off."""
        with self.items.mutex:
            if hold and not self.settings["enabled"]:
                return None
            if hold == self.settings["hold"]:
                return False
            if hold and self.items._park_turn():
                self.stop.set()                # Phonon looks at it before its first sound
            parks = f"{sum(not item.get('only') for item in self.items.queue)} held"
            said = parks if hold else self.items._release()
            unsaved = self._switch("hold", hold)
        note(f"settings: hold {'on' if hold else 'off'}, {said}{unsaved}")
        return True

    def end(self, seconds=2):
        """Quit: stop what is spoken, begin nothing more, and wait a moment until other apps' sounds are back. The
        process ends after this, and this thread with it. A voice that is still being made is not waited for."""
        self.ending.set()                      # first: speak() clears `stop` and then looks at this
        self.stop.set()
        until = time.monotonic() + seconds
        while (self.fading.is_set() or self.lowered) and time.monotonic() < until:
            time.sleep(0.01)

    def run(self):
        try:
            _com_init()  # the speaker thread is not the one that imported comtypes
        except Exception as e:
            note(f"other sounds: COM not started ({_error_name(e)})")
        threading.Thread(target=self._keep_ahead, daemon=True).start()
        while True:
            try:
                item = self.items.get(timeout=0.5 if self.lowered else None)
            except queue.Empty:                # the one that was ready is thrown away, and nothing came instead
                bring_back(self.lowered)
                continue
            ahead = item.get("ahead")
            source = item.get("source", "unknown")
            try:
                self.speak(item.get("text", ""), source, item.get("only", ""),
                           item.get("set", ""), item.get("voice", ""), item.get("talker"),
                           item.get("queued"), item.get("waiting", False), **({"ahead": ahead} if ahead else {}))
            except Exception as e:
                note(f"{source}: FAILED {_error_name(e)}")
            finally:
                self.sounding.clear()
                self.all_asked.set()
                if ahead:
                    ahead.over.set()
                with self.items.mutex:
                    self.items.turn = None
                if self.items.taken_back:
                    note(f"{source}: not spoken ({self.items.taken_back}), "
                         f"{_described(item.get('text', ''), item.get('waiting'))}")
                if self.ending.is_set():
                    bring_back(self.lowered)

    def _keep_ahead(self):
        """While something is spoken, and as long as something is ready: look again what is next. Looking is simpler
        than being told: replies, switches and voices change in many places."""
        while True:
            if not self.items.ahead:
                self.sounding.wait()
            began = time.thread_time()         # its own work: on a busy PC the clock would count that of others too
            self.look_ahead()
            time.sleep(max(0.1, 5 * (time.thread_time() - began)))    # a reply of 100 KB takes a while to read

    def let_ask(self, ahead):
        """Return when this one may send its next request, or is thrown away. While it is ahead, all requests of the one
        that is spoken go first: they share the pause between two requests."""
        while not ahead.over.is_set():
            self.look_ahead()
            if self.items.ahead is not ahead or self.all_asked.wait(0.1):      # its turn has come, or it may ask
                return

    def _follows_at_once(self):
        ahead = self.items.ahead
        return bool(ahead and ahead.say and self.settings["enabled"] and not self.settings["hold"]
                    and not self.ending.is_set())

    @contextlib.contextmanager
    def _others_lowered(self, level):
        """other_sounds_lowered() for this reply; end() waits for it. After Quit no sound goes down any more, nor for a
        reply that was taken back."""
        self.fading.set()
        try:
            unheard = self.ending.is_set() or self.items.taken_back
            with other_sounds_lowered(100 if unheard else level, self.lowered, self._follows_at_once):
                yield
        finally:
            self.fading.clear()

    def look_ahead(self):
        """Throw away what was made ready if it is not what would be heard next, and make that ready while something
        is spoken. One that failed stays until then, so it is not asked for again before its turn."""
        with self.items.mutex:
            try:
                planned = self._planned()
            except Exception:                  # speak() says at its turn what is wrong with it
                planned = None
            ahead = self.items.ahead
            if ahead and not (planned and planned[0] is ahead.item
                              and _sound(*planned[1:3]) == _sound(ahead.text, ahead.call)):
                ahead.over.set()
                ahead = self.items.ahead = None
            if planned and not ahead and self.sounding.is_set():
                self.items.ahead = Ahead(*planned, self)

    def _planned(self):
        """(item, words, the call that would speak it, the rests that was picked with) of the next item with something
        to say, under the lock. None when there is none, while Hold is on, and for Phonon: it sounds within a moment
        at its turn, and two at a time would share the processor."""
        if self.settings["hold"] or not self.settings["enabled"] or self.ending.is_set():
            return None
        talkers, (spoken, given) = self.settings["talkers"], self.giving
        if spoken and given:                   # as note_talker() will have it when this one has its turn
            row = talkers.get(spoken["id"]) or {"voice": None}
            talkers = {**talkers, spoken["id"]: dict(row, given={
                **row.get("given", {}), **{key: {**row.get("given", {}).get(key, {}), **sets}
                                           for key, sets in given.items()}})}
        for item in self.items.in_order():
            only, voice, talker, waiting = (item.get(key) for key in ("only", "voice", "talker", "waiting"))
            if why_silent(self.settings, talker, waiting):
                continue
            text = self._words(item.get("text", ""), only, voice, talker, waiting)[0]
            if not text:
                continue
            ahead = self.items.ahead
            rests = ahead.rests if ahead and ahead.item is item else {}
            call = next(self._calls(only, item.get("set", ""), voice, talker, [], {}, rests, talkers), None)
            return (item, text, call, rests) if call and call[0]["engine"] != "local" else None
        return None

    def _words(self, message, only, voice, talker, waiting):
        """(what is said, how it was picked, the length of the reply alone, that of the message it came from). What is
        said is "" when there is nothing to say."""
        row = self.settings["talkers"].get(talker["id"]) if talker else None
        done = done_line(row, talker) if self.settings["skip_summaries"] and not (only or voice) else ""
        if waiting:
            message = text = waiting_line(row, talker)    # said as it is: a name is not markdown
            how = "waiting"
        else:
            text, how = what_to_say(message, done)
            if nothing_to_say(text, how) and asks(message):    # accepted while summaries were skipped: still heard
                done = done_line(row, talker)
                text, how = what_to_say(message, done)
        if how != "header" and nothing_to_say(text, how):    # a short summary too was accepted while they were skipped
            return "", how, 0, len(message)
        chars = len(text)                          # the reply alone: what the log counts
        if talker and not (waiting or only or voice or how == "done") and self.settings["say_names"]:    # nor on tests
            if not names_itself(message, row, talker, done=done):
                text = after_name(shown_name(row or talker), text)
        return text, how, chars, len(message)

    def _calls(self, only, set_name, voice, talker, skipped, given, rests, talkers=None):
        """What this item is tried with, in turn: (source, voice set, request, keys). What is passed over goes into
        `skipped`, the voices the talker gets into `given` and the rests that were looked up into `rests`; one that is
        in there already counts as it is. `talkers` stand in for those of the settings."""
        row = self.settings["talkers"].get(talker["id"]) if talker else None
        custom = None if voice else custom_voice(self.settings, row)
        order = speech_order(self.settings)
        if custom:                         # its own source first, then the usual order
            order.sort(key=lambda entry: entry["id"] != custom[0]["id"])
        if only:                           # a test line reaches its source even when that one is switched off
            order = [entry for entry in self.settings["sources"] if entry["id"] == only]
        for entry in order:
            keys = keys_of(entry)
            if not (keys or entry["engine"] == "local"):
                skipped.append(entry["id"] + " (no key)")
                continue
            for item in sets_to_try(entry, voice, set_name, custom):
                force = (only and only == entry["id"]) or (voice and item["name"] == set_name)
                rest_left = rests.setdefault((entry["id"], item["name"]), _set_rest(entry["id"], item["name"], keys))
                if rest_left and not force:
                    skipped.append(f"{entry['id']}/{item['name']} (resting {rest_left} s)")
                    continue
                if voice:
                    voice_set = dict(item, voice=voice)
                elif custom and entry["id"] == custom[0]["id"] and item["name"] == custom[1]["name"]:
                    voice_set = custom[1]
                elif talker:
                    chosen = given_voice(talkers or self.settings["talkers"], talker["id"], entry["id"], item)
                    if len(item.get("voices", [])) > 1 and chosen in item["voices"]:
                        given.setdefault(entry["id"], {})[item["name"]] = chosen
                    voice_set = dict(item, voice=chosen)
                else:
                    voice_set = item
                yield entry, voice_set, request_entry(entry, voice_set), keys

    def speak(self, message, source, only="", set_name="", voice="", talker=None, queued=None, waiting=False,
              ahead=None):
        """Speak this reply. `only` is the one source a test line may use; `set_name`/`voice` the one voice in it.

        A test passes a voice without choosing it, so testing a voice changes nothing about what speaks next.
        With `waiting` there is no reply: a chime plays, then the line that says which agent waits. `ahead` is what
        was made ready of it; when the settings of now ask for something else, or it failed before its turn, it is made
        as usual.
        """
        what = _described(message, waiting)
        if not self.settings["enabled"]:
            note(f"{source}: not spoken (speaking is off), {what}")
            return
        silent = why_silent(self.settings, talker, waiting)    # again: a switch can change while an item waits
        if silent:                                 # before any words are picked or any provider is asked
            note(f"{source}: not spoken ({silent})")
            return
        text, how, chars, length = self._words(message, only, voice, talker, waiting)
        if not text:
            note(f"{source}: nothing to say ({what})")
            return
        self.stop.clear()
        if self.ending.is_set() or self.items.taken_back:
            return
        asked = time.monotonic() if queued is None else queued
        waited_for = time.monotonic() - queued if queued is not None else 0     # in the queue, before any request
        waited = f", waited {int(waited_for)} s" if waited_for >= 1 else ""
        skipped, given = [], {}
        self.giving = talker, given
        spent, rests, ready = 0, {}, None
        if ahead:
            first = next(self._calls(only, set_name, voice, talker, [], {}, ahead.rests), None)
            if first and _sound(text, first) == _sound(ahead.text, ahead.call):
                ahead.done.wait()                  # it may still be on its way: never ask twice
                if ahead.say or not ahead.retry:   # failed while it was waited for: that was its try with this source
                    ready, rests = ahead, ahead.rests
            if not ready:
                ahead.over.set()
            spent = ahead.requests
        requests, left = [spent], [0]

        def before():
            if self.items.taken_back:
                raise TalkbackError(self.items.taken_back)
            self.all_asked.clear()

        def sent():
            requests[0] += 1
            left[0] -= 1
            if left[0] <= 0:
                self.all_asked.set()

        _SPEAK_REQUESTS.before, _SPEAK_REQUESTS.sent = before, sent
        for entry, voice_set, request, keys in self._calls(only, set_name, voice, talker, skipped, given, rests):
            sounded = []                       # seconds from the request to this source's first sound

            def heard():
                with self.items.mutex:             # from here on Hold lets it finish
                    if self.items.taken_back:
                        raise TalkbackError(self.items.taken_back)
                    self.items.turn = None
                if not sounded:
                    sounded.append(time.monotonic() - asked)
                    self.sounding.set()

            try:
                level = self.settings["lower_others"]
                if not (ready and ready.say) or level != self.level:       # no other sound stays down in a silence
                    bring_back(self.lowered)
                self.level, left[0] = level, _requests_needed(text, request)
                making, ready = ready.speech() if ready else speech(text, entry, request, voice_set["name"], keys), None
                with making as say, self._others_lowered(level):
                    self.all_asked.set()
                    if self.ending.is_set() or self.items.taken_back:      # Quit or Hold came while it was made
                        return
                    try:
                        why = "ended"
                        if waiting:
                            heard()
                            why = play_chime(self.stop, self.settings["volume"])
                        if why == "ended":          # skipped during the chime: the line goes too
                            why = say(self.stop, self.settings["volume"], heard)
                    finally:
                        spend_f9()
            except Exception as e:
                self.all_asked.set()
                if self.items.taken_back:          # that is no failure of this source: no other one is tried
                    return
                note(f"{source}: {entry['id']}/{voice_set['name']} did not speak ({_error_name(e)}), "
                     f"{chars} chars; the next source is tried")
                skipped.append(f"{entry['id']}/{voice_set['name']} (failed)")
                continue
            if self.items.taken_back:              # Phonon stopped before its first sound
                return
            first_sound = f", first sound {sounded[0]:.1f} s" if sounded else ""
            skipped_text = f"; skipped {', '.join(skipped)}" if skipped else ""
            note(f"{source}: spoke {how}, {chars} of {length} chars, "
                 f"{entry['id']}/{voice_set['name']} {request['voice'][:80]}, {why}{first_sound}{skipped_text}"
                 f"{waited}, {requests[0]} requests")
            if talker and not voice:
                self.settings.note_talker(talker, given=given)
            return
        note(f"{source}: nothing spoke, {what}; tried {', '.join(skipped) or 'no source'}")


# ── HTTP: POST /say, GET /status (127.0.0.1 only) ──────────────────────────────────────────────────

def status_view(settings):
    """The settings with every key path and key value taken out: the status page never describes the machine."""
    view = {key: value for key, value in settings.data.items()
            if key not in ("sources", "talkers", "pythonw")}          # folders and paths are the machine's own
    view["sources"] = [
        dict(entry, key="missing" if not key_for(entry)
             else "file" if str(entry.get("key") or "").startswith("file:") else "env")
        for entry in settings["sources"]]
    return view


REQUEST_SECONDS = 10     # the longest a sender that stops halfway is waited for


class ReplyHandler(BaseHTTPRequestHandler):
    """What the server for this PC and the one for other devices do alike: read a body, queue a reply and answer."""

    body_taken = False                         # one request per connection, so one body per handler

    def body_length(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY:          # read(-1) would take everything the client sends
            raise ValueError(f"body over {MAX_BODY} bytes, or no real length")
        return length

    def posted(self):
        """The JSON body; a page cannot send this shape without a preflight, which this program never grants."""
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise ValueError("application/json only")
        length = self.body_length()
        self.body_taken = True
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def throw_body_away(self):
        """Read the body nobody asked for: Windows can end a connection that is closed with unread bytes before the
        answer is read. The limit is for the whole body, so a sender that trickles is let go as well."""
        if self.body_taken or not hasattr(self, "headers"):    # no headers: the request line itself was refused
            return
        self.body_taken = True
        deadline = time.monotonic() + REQUEST_SECONDS
        with contextlib.suppress(OSError, ValueError):         # it stopped, or the length is not one: answer anyway
            left = self.body_length()
            while left and (seconds := deadline - time.monotonic()) > 0:
                self.connection.settimeout(seconds)
                got = len(self.rfile.read1(left))
                if not got:
                    break
                left -= got
        self.connection.settimeout(self.timeout)

    def send_response(self, *args):
        """Every answer passes here, send_error's too."""
        self.throw_body_away()
        super().send_response(*args)

    def queue_reply(self, settings, speaker, device=""):
        """Queue the reply or notice in the body. From another `device` the choices of a test line are not taken, and
        its name follows the source, so every log line of that reply says where it came from. True when it is accepted:
        queued, or left out because it would be silent, so that it takes no place from one that is heard. A reply
        with nothing to say still ends the waiting notice of its agent."""
        try:
            body = self.posted()
            text = body["text"]
            only, set_name, voice = (                  # a test line: this one source, and maybe one voice
                "" if device else str(body.get(name) or "") for name in ("only", "set", "voice"))
            talker = clean_talker(body.get("talker"))
            waiting = body.get("waiting") is True      # an agent waits: no reply, see Speaker.speak
            needs_answer = not waiting and asks(text)
            done = done_line(None, talker) if settings["skip_summaries"] and not (only or voice) else ""
            source = str(body.get("source", "unknown"))[:60]    # only the log reads it
            if device:
                source += f" on {device}"
        except Exception:
            return self.send_error(400, "send JSON {\"text\": ..., \"source\": ...}")
        silent = why_silent(settings, talker, waiting)
        if silent:
            note(f"{source}: not spoken ({silent})")
        elif not waiting and nothing_to_say(*what_to_say(text, done)):
            note(f"{source}: nothing to say ({_described(text, waiting)})")
            notices, parked = take_notice_out(speaker.items, None if only else talker)
            if parked:
                speaker.on_held()
            for old in notices:
                note(f"{old['source']}: not spoken (a newer reply of the same agent took its place), waiting notice")
        else:
            try:
                replaced, held = put_in_place(speaker.items, {
                    "text": text, "source": source, "only": only, "set": set_name, "voice": voice, "talker": talker,
                    "queued": time.monotonic(), **({"waiting": True} if waiting else {}),
                    **({"asks": True} if needs_answer else {})})
            except queue.Full:
                waits, held = speaker.items.counts()
                full = f"{held} replies were held" if held else f"{waits} replies were waiting"
                note(f"{source}: dropped, {full}")
                return self.send_error(429)
            if held:
                note(f"{source}: held, {held} in all")
                speaker.on_held()
            for old in replaced:
                what = _described(old["text"], old.get("waiting"))
                note(f"{old['source']}: not spoken (a newer one of the same agent took its place), {what}")
        self.send_response(202)
        self.end_headers()
        return True

    def log_message(self, *args):
        pass


def make_handler(settings, speaker, on_change=None):
    class Handler(ReplyHandler):
        def allowed(self):
            """A local client, never a page: the Host is loopback, and any Origin must be this program's own."""
            port = self.server.server_address[1]
            mine = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if (self.headers.get("Host") or "").strip().lower() not in mine:
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            return not origin or origin in {f"http://{name}" for name in mine}

        def do_POST(self):
            if not self.allowed():
                return self.send_error(403)
            if self.path == "/reload":  # console.py has just written settings.json
                settings.reload()
                forget_rests()
                note("settings: reloaded on request")
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/enabled":  # the console's Talkback Voice switch
                try:
                    enabled = bool(self.posted()["enabled"])
                except Exception:
                    return self.send_error(400, 'send JSON {"enabled": true}')
                speaker.set_enabled(enabled, "the console")
                if on_change is not None:
                    on_change()                 # the tray repaints its icon, title and menu
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/hold":
                try:
                    hold = self.posted()["hold"]
                    if not isinstance(hold, bool):
                        raise ValueError("true or false only")
                except Exception:
                    return self.send_error(400, 'send JSON {"hold": true}')
                changed = speaker.set_hold(hold)
                if changed is None:
                    return self.send_error(409, "speaking is off")
                if changed and on_change is not None:
                    on_change()
                self.send_response(204)
                self.end_headers()
                return
            if self.path != "/say":
                return self.send_error(404)
            self.queue_reply(settings, speaker)

        def do_GET(self):
            if not self.allowed():
                return self.send_error(403)
            if self.path != "/status":
                return self.send_error(404)
            waits, held = speaker.items.counts()
            out = json.dumps({**status_view(settings), "waiting": waits, "held": held}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)
    return Handler


# ── Other devices: POST /say and GET /send.py, for this PC's own Tailscale account ──────────────────

STATUS_KEPT = 60         # seconds one answer of Tailscale serves
STATUS_GAP = 5           # seconds before Tailscale is asked again for an address it did not name
LEFT_BEHIND = 10         # seconds after which devices.json.tmp is what a program that ended left there


def _once_free(work, seconds=1):
    """What work() returns, tried again for this long while another program holds the file."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return work()
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def read_devices():
    """devices.json: each device that has sent something, by its Tailscale ID, with its `name`, when it was `last` heard
    and whether the user `removed` it. {} without a file; OSError when it cannot be opened, ValueError when it is not
    what this program writes."""
    path = SETTINGS.with_name("devices.json")
    words = _once_free(lambda: path.read_bytes() if path.exists() else b"{}", 0.3)
    try:
        devices = json.loads(words)
        for row in devices.values():
            datetime.datetime.fromisoformat(row["last"])
            if not isinstance(row["name"], str) or not isinstance(row["removed"], bool):
                raise ValueError("not what this program writes")
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as e:
        raise ValueError("devices.json is broken") from e
    return devices


def change_devices(change):
    """Let `change(devices)` alter what devices.json holds now. The program and the setup window both write it, so they
    take turns: the staging file is made only while there is none, and is gone when the change is in place."""
    path = SETTINGS.with_name("devices.json")
    staging = path.with_name("devices.json.tmp")

    def claim():
        try:
            staging.touch(exist_ok=False)
        except FileExistsError:
            if abs(time.time() - staging.stat().st_mtime) > LEFT_BEHIND:
                staging.unlink()
            raise

    _once_free(claim)
    try:
        devices = read_devices()
        change(devices)
        staging.write_text(json.dumps(devices, indent=2) + "\n", encoding="utf-8")
        _once_free(lambda: os.replace(staging, path))
    except BaseException:
        with contextlib.suppress(OSError):
            staging.unlink()
        raise


def note_device(device_id, name):
    """Remember that this device was heard. The window shows a day, so the file is written only for a new device, a new
    name or a new day."""
    now = datetime.datetime.now().isoformat(sep=" ", timespec="seconds")

    def heard(devices):
        row = devices.get(device_id)
        if row is None or not row["removed"]:          # Remove can be clicked while its last reply comes in
            devices[device_id] = {"name": name, "last": now, "removed": False}

    row = read_devices().get(device_id)
    if row is None or (row["name"], row["last"][:10]) != (name, now[:10]):
        change_devices(heard)


def set_device_removed(device_id, removed):
    """The setup window's Remove and Allow: this one device, and nothing else in the file."""
    def click(devices):
        if device_id in devices:
            devices[device_id]["removed"] = removed

    change_devices(click)


class KnownDevices:
    """Who may enter, as Tailscale last said it. Asked only when a request needs it."""

    def __init__(self):
        self.lock, self.tailnet, self.asked = threading.Lock(), None, None

    def look_up(self, address):
        """(the tailnet, the name of the device at this address); (None, "") when Tailscale does not know it."""
        import tailnet                         # here, so that nothing of it loads while the switch is off
        with self.lock:                        # one question at a time, whatever number of requests wait for it
            known = self.tailnet is not None and address in self.tailnet.peers
            if self.asked is None or time.monotonic() - self.asked >= (STATUS_KEPT if known else STATUS_GAP):
                self.tailnet = tailnet.status()
                self.asked = time.monotonic()
            if self.tailnet is None or address not in self.tailnet.peers:
                return None, ""
            return self.tailnet, self.tailnet.peers[address][1]


def make_devices_handler(speaker):
    """The handler of the second server. `tailscale serve` passes a request on with the account it came from, in a
    header it replaces when the sender wrote one, and with the sender's address."""
    devices = KnownDevices()
    shutting = threading.Lock()
    unreadable = threading.Event()             # set for good: the next switch-on makes a new handler

    def shut_the_door():
        """devices.json no longer says who was removed: nobody enters until the user switches it on again."""
        settings = speaker.settings

        def switch_off():
            settings.reload()                  # the file again, so a save keeps what the window wrote
            settings["tailscale_devices"] = False

        with shutting:
            unreadable.set()
            if not settings["tailscale_devices"]:
                return
            path = SETTINGS.with_name("devices.json")
            try:
                _once_free(switch_off)
                _once_free(lambda: os.replace(path, path.with_name("devices.bad.json")))     # only once it is off
            except OSError:                    # a broken file that stays shuts the door again
                settings.data["tailscale_devices"] = False
            note("tailscale devices: the list of devices could not be read, so Tailscale devices was switched off; "
                 "after you switch it on again, remove your removed devices again")

    class Handler(ReplyHandler):
        timeout = REQUEST_SECONDS              # a sender that stops halfway does not keep a thread

        def sender(self):
            """The device this request came from, or "" when it may not enter."""
            headers = [self.headers.get_all(name) or []
                       for name in ("Tailscale-User-Login", "X-Forwarded-For", "Host")]
            if any(len(values) != 1 for values in headers) or "Origin" in self.headers:    # a page sends an Origin
                return ""
            login, address, host = (values[0].strip() for values in headers)
            try:
                address = str(ipaddress.ip_address(address))
                login = str(email.header.make_header(email.header.decode_header(login)))    # =?utf-8?q?...?= past ASCII
            except Exception:                  # neither is what Tailscale writes
                return ""
            tailnet, device = devices.look_up(address)
            if tailnet is None or login != tailnet.login:
                return ""
            self.device_id = tailnet.peers[address][0]
            return device if host.split(":")[0].lower() in (tailnet.name, tailnet.short) else ""

        def removed(self):
            """Whether the user removed this device, by its ID: it can get another name or address. True as well when
            devices.json does not say."""
            try:
                removed = read_devices().get(self.device_id, {}).get("removed", False)
            except OSError:                    # held by another program: this request only
                return True
            except ValueError:
                unreadable.set()
            if unreadable.is_set():            # looked at last: the broken file can have been put aside meanwhile
                shut_the_door()
                return True
            return removed

        def parse_request(self):
            """Every request passes here before its method and path are looked at."""
            if not super().parse_request():
                return False
            self.device = self.sender()
            enters = bool(self.device) and not self.removed()
            if not enters:
                self.send_error(403)
            return enters

        def do_POST(self):
            if self.path != "/say":
                return self.send_error(404)
            if self.queue_reply(speaker.settings, speaker, self.device):
                try:
                    note_device(self.device_id, self.device)
                except OSError as e:
                    note(f"tailscale devices: {self.device} is not in devices.json yet ({_error_name(e)})")
                except ValueError:
                    shut_the_door()

        def do_GET(self):
            if self.path != "/send.py":
                return self.send_error(404)
            try:
                out = (HERE / "send.py").read_bytes()
            except OSError:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/x-python; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
    return Handler


RETRY_SECONDS = 30       # between two tries to bring the entry in Tailscale in line with the settings
NO_DOOR = {"entry": 0, "problem": ""}


class DevicesServer(threading.Thread):
    """Keeps the second server, and the entry with which Tailscale carries its port, as the settings say. It looks at
    them itself, about once a second: they change by /reload, by the tray and by a reply that reads the file again, and
    all of those are followed this way. Everything asked of Tailscale is asked on this thread, so nobody waits for it.

    door.json remembers the port of the entry this program put into Tailscale, which outlives the program, the switch
    and a broken settings.json. Its `problem` tells the setup window why the door is shut: `port` (taken on this PC),
    `used` (something else has it on Tailscale), `failed` (Tailscale runs, its serve command failed) or nothing."""

    def __init__(self, settings, speaker):
        super().__init__(daemon=True)
        self.settings, self.speaker = settings, speaker
        self.server, self.port = None, None    # what is running
        self.taken = None                      # the port that did not open, so the log says it once
        self.door = self.written = None        # what door.json should hold, and what it holds
        self.arranged_for = None               # what the entry was last brought in line with
        self.due = 0                           # when to try again; None once it is as the settings say
        self.said = set()                      # what the log says once per run

    def run(self):
        while True:
            self.follow()
            time.sleep(1)

    def follow(self):
        """Bring the server, then its entry in Tailscale, in line with the settings."""
        saved = self.settings.data             # once: a reload puts another one in its place
        port = saved["tailscale_port"] if saved["tailscale_devices"] else None
        self.follow_port(port)
        if self.door is None:
            self.read_door(saved["tailscale_port"])
        if self.arranged_for != (port, self.port):
            self.arranged_for, self.due = (port, self.port), 0
        if self.due is not None and time.monotonic() >= self.due:
            problem, line = self.arrange_entry(port)
            self.door["problem"] = problem if port else ""
            if line and line not in self.said:
                self.said.add(line)
                note("tailscale devices: " + line)
            self.due = time.monotonic() + RETRY_SECONDS if line else None
        self.write_door()                      # again each second while another program holds the file

    def follow_port(self, port):
        """Open, move or close the server when the settings ask for something else than what is running."""
        if port != self.taken:
            self.taken = None
        if port == self.port:
            return
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            note(f"tailscale devices: port {self.port} closed")
            self.server = self.port = None
        if port is None:
            return
        try:
            self.server = LocalServer(("127.0.0.1", port), make_devices_handler(self.speaker))
        except OSError as e:
            if self.taken is None:
                note(f"tailscale devices: port {port} did not open ({_error_name(e)}); it is tried again until it does")
            self.taken = port
            return
        self.port, self.taken = port, None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        note(f"tailscale devices: listening on port {port}")

    def arrange_entry(self, port):
        """Take away the entry this program put on a port where its server does not listen, and add the one for this port
        when it does. (the problem, what the log says of it); the second is empty when nothing is left to do."""
        opens = port is not None and port == self.port
        old = 0 if opens and self.door["entry"] == port else self.door["entry"]    # another program may have that port
        problem = "port" if port and not opens else ""
        if not old and not opens:              # so with the switch off and nothing remembered Tailscale is never run
            return problem, ""
        import tailnet                         # here, so that nothing of it loads while the switch is off
        known = tailnet.status()
        if known is None:
            return problem, "waiting for Tailscale, which is not running on this PC"
        if old:
            found = tailnet.entry_on(old, known.name)
            if found == "renamed" and old != port:      # not reached by its old name: put it under this one first
                tailnet.add_entry(old)
            mine = found in ("ours", "renamed")
            if found is None or mine and not tailnet.remove_entry(old):
                return problem or "failed", f"Tailscale did not take away the entry on port {old}; it is tried again"
            if mine:
                note(f"tailscale devices: the entry on port {old} is taken away from Tailscale")
            self.door["entry"] = 0
        if not opens:
            return problem, ""
        found = tailnet.entry_on(port, known.name)
        if found == "other":
            return "used", f"port {port} is used by something else on Tailscale, which is left alone; it is tried again"
        if found is not None:
            self.door["entry"] = port
            if not self.write_door():          # before the entry is there: one nobody remembers would stay for good
                return "", "door.json cannot be written; it is tried again"
        if found is None or found != "ours" and not tailnet.add_entry(port):
            return "failed", f"Tailscale did not carry port {port}; it is tried again"
        if found != "ours":
            note(f"tailscale devices: Tailscale carries port {port}")
        return "", ""

    def read_door(self, usual):
        """What door.json remembers. One that cannot be read may have remembered an entry: the `usual` port, then."""
        try:
            saved = json.loads(SETTINGS.with_name("door.json").read_text(encoding="utf-8"))
            entry, problem = saved["entry"], saved["problem"]
            if type(entry) is not int or not 0 <= entry <= 65535 or not isinstance(problem, str):
                raise ValueError("not what this program writes")
            self.written = {"entry": entry, "problem": problem}
        except FileNotFoundError:
            self.written = NO_DOOR             # so it is not made as long as there is nothing to remember
        except (OSError, ValueError, KeyError, TypeError):
            self.written = None
        self.door = dict(self.written or {"entry": usual, "problem": ""})

    def write_door(self):
        """Write door.json, whole, when it should hold something else than it does; whether it holds that now."""
        if self.door != self.written:
            path = SETTINGS.with_name("door.json")
            staging = path.with_name("door.json.tmp")
            try:
                staging.write_text(json.dumps(self.door) + "\n", encoding="utf-8")
                os.replace(staging, path)
            except OSError:                    # another program holds it
                return False
            self.written = dict(self.door)
        return True


# ── Tray (the brand's chevron, two bars while holding; left-click holds and plays; right-click menu) ─

# The mark is the chevron of alts-agency's brand/logo/svg/mark-white.svg — its own path, not a redrawing of it:
# white on black, with the `\` stroke of that lockup left out, because on its own the chevron is the play sign.
ICON_BLACK = "#000000"
ICON_WHITE = "#FFFFFF"
ICON_OFF = "#75797F"            # the same chevron while Talkback Voice is off
ICON_HOLD = "#8FCFC2"           # the two bars while replies are held
BRAND_PATH = ("M81 60V162L380 305Q400 314 418 320Q436 326 445 328"
              "Q435 330 416.5 336.5Q398 343 380 352L81 495V599L519 386V273Z")
BRAND_SCALE, BRAND_SHIFT = 0.18553, (-15.028, 111.132)   # the transform the brandkit puts on that path


def chevron_points():
    """The brand's chevron as points in the artwork's own coordinates: M, L, V and the Q curves sampled smoothly.

    Kept as a parser rather than a list of numbers so `BRAND_PATH` above stays the path the brandkit ships.
    """
    points, at = [], (0.0, 0.0)
    for command, arguments in re.findall(r"([MLVQZ])([^MLVQZ]*)", BRAND_PATH):
        numbers = [float(number) for number in re.findall(r"-?\d+\.?\d*", arguments)]
        if command in "ML":
            at = (numbers[0], numbers[1])
            points.append(at)
        elif command == "V":
            at = (at[0], numbers[0])
            points.append(at)
        elif command == "Q":              # control, then end: the rounded point of the chevron
            control, end, start = (numbers[0], numbers[1]), (numbers[2], numbers[3]), at
            for step in range(1, 13):
                t = step / 12
                points.append(((1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t * t * end[0],
                               (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t * t * end[1]))
            at = end
    return [(BRAND_SHIFT[0] + BRAND_SCALE * x, BRAND_SHIFT[1] - BRAND_SCALE * y) for x, y in points]


def icon_image(size=256, playing=True, supersample=4, share=0.60, holding=False):
    """The app mark: the brand's chevron white on black, one geometry for the tray and for assets/. While `holding`,
    two upright bars as tall as the chevron's longer side take its place; only the tray shows those.

    Drawn at 4x and scaled down, which is what keeps the 16 px version from going soft.
    """
    from PIL import Image, ImageDraw
    big = size * supersample
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=big * 0.22, fill=ICON_BLACK)
    if holding:
        tall = big * share
        wide = tall * 14 / 48              # a bar, and the gap between the two
        for left in (big / 2 - 1.5 * wide, big / 2 + 0.5 * wide):
            draw.rounded_rectangle([left, (big - tall) / 2, left + wide - 1, (big + tall) / 2 - 1],
                                   radius=tall / 16, fill=ICON_HOLD)
        return img.resize((size, size), Image.LANCZOS)
    points = chevron_points()
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    top, bottom = min(y for _, y in points), max(y for _, y in points)
    scale = big * share / max(right - left, bottom - top)
    middle = ((left + right) / 2, (top + bottom) / 2)
    draw.polygon([(big / 2 + (x - middle[0]) * scale, big / 2 + (y - middle[1]) * scale) for x, y in points],
                 fill=ICON_WHITE if playing else ICON_OFF)
    return img.resize((size, size), Image.LANCZOS)


def tray_menu(settings, actions):
    """The tray menu, in segments: what the program is doing, the voice, the actions, then quit.

    `pystray.Menu` takes the generator and makes the items anew each time it is asked, and make_menu_at_click() asks at
    each right click, so "Running" and every tick say what is true as the menu opens. Built from data with the handlers
    passed in, so the menu can be checked without a screen.
    """
    import pystray

    def speaks_now(source_id):
        entry = settings.source()
        return bool(entry) and entry["id"] == source_id

    def checked_voice(source_id, set_name, voice):
        def check(item):
            entry = settings.source(source_id)
            return (speaks_now(source_id) and entry["set"] == set_name
                    and active_set(entry)["voice"] == voice)
        return check

    def checked_source(source_id):
        return lambda item: speaks_now(source_id)

    def nearest_volume():
        saved = settings["volume"]
        return min(VOLUME_LEVELS, key=lambda level: abs(level - saved))

    def checked_volume(level):
        return lambda item: level == nearest_volume()

    def groups():
        """One submenu per provider, ticked at its own level as well, so the voice in use is visible from the top."""
        rows = []
        for row in voice_menu(settings):
            sets = []
            for voice_set in row["sets"]:
                voices = [pystray.MenuItem(voice,
                                           actions["pick"](row["id"], voice_set["name"], voice),
                                           checked=checked_voice(row["id"], voice_set["name"], voice), radio=True)
                          for voice in voice_set["voices"]]
                sets.append(pystray.MenuItem(voice_set["name"], pystray.Menu(*voices),
                                             checked=checked_source(row["id"])))
            rows.append(pystray.MenuItem(row["label"], pystray.Menu(*sets), checked=checked_source(row["id"])))
        return rows

    def items():
        """The whole menu, built as it is shown."""
        yield pystray.MenuItem("Toggle", actions["click"], default=True, visible=False)     # the left click
        yield pystray.MenuItem("Agent Talkback", actions["toggle"], checked=lambda item: settings["enabled"])
        yield pystray.MenuItem("Hold replies", actions["hold"], checked=lambda item: settings["hold"],
                               enabled=settings["enabled"])
        yield pystray.MenuItem("Running" if settings["enabled"] else "Not running", actions["nothing"],
                               enabled=False)
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("Voice", pystray.Menu(*groups()))
        volume_items = [pystray.MenuItem(f"{level}%", actions["volume"](level),
                                         checked=checked_volume(level), radio=True)
                        for level in VOLUME_LEVELS]
        yield pystray.MenuItem("Volume", pystray.Menu(*volume_items))
        yield pystray.MenuItem("Open console", actions["open"])
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("Skip current", actions["stop"])
        yield pystray.MenuItem("Reload settings", actions["reload"])
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("Quit", actions["quit"])

    return pystray.Menu(items)


def make_menu_at_click(icon):
    """Make the tray menu as a right click opens it, on the tray's own thread.

    pystray 0.19.5 on Windows makes it in `update_menu()`, on whichever thread calls that, and shows the finished one at
    a click: its words would be old, and a call while it is open would destroy the menu on the screen. Here
    `update_menu()` does nothing, and each click has a menu of its own, destroyed once it has closed.
    """
    from pystray._util import win32
    make, show = icon._update_menu, icon._on_notify

    def clicked(wparam, lparam):
        if lparam != win32.WM_RBUTTONUP:
            return show(wparam, lparam)
        icon._menu_handle = None                 # one that is still open is left to the click that opened it
        make()
        shown = icon._menu_handle
        try:
            return show(wparam, lparam)
        finally:
            icon._menu_handle = None
            if shown:
                win32.DestroyMenu(shown[0])

    icon._menu_handle = None
    icon._update_menu = lambda: None
    icon._message_handlers.update({win32.WM_NOTIFY: clicked})


def follow_system_theme():
    """Ask Windows to draw this program's menus in the system's light or dark mode.

    A native Win32 menu stays light without this. `uxtheme` ordinals 135 (`SetPreferredAppMode`) and 104
    (`FlushMenuThemes`) are undocumented; where they are missing or refused, the menu keeps whatever Windows gives it.
    """
    try:
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            dark = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return
    try:
        uxtheme = ctypes.WinDLL("uxtheme")
        uxtheme[135](2 if dark else 1)      # 2 forces dark menus, 1 forces light ones
        uxtheme[104]()                      # and redraw any menu already made
    except (AttributeError, OSError, IndexError):
        pass


def tray(settings, speaker, server, wake=None):
    import pystray
    follow_system_theme()                    # the menu is a native one: this is what makes it dark

    def image():
        return icon_image(64, settings["enabled"], holding=settings["hold"])

    def title():
        if settings["hold"]:
            held = speaker.items.counts()[1]
            waits = "nothing waits" if not held else "1 reply waits" if held == 1 else f"{held} replies wait"
            return f"Agent Talkback \u00b7 holding, {waits}"
        entry, state = settings.source(), "ON" if settings["enabled"] else "OFF"
        if not entry:
            return f"Agent Talkback \u00b7 {state}"
        parts = [entry["label"]] + ([entry["set"]] if len(entry["sets"]) > 1 else []) + [state]
        return "Agent Talkback \u00b7 " + " \u00b7 ".join(parts)

    painting = threading.Lock()              # the servers paint too: the last one shows what is true then

    def retitle():
        """Only the words: a new icon at each arrival would be work for nothing."""
        with painting:
            icon.title = title()

    def repaint():
        """Move the tray to what is true now. /enabled and /hold reach here through the wake list."""
        with painting:
            icon.icon = image()
            icon.title = title()

    def set_enabled(value):
        def choose(icon, item):
            speaker.set_enabled(value, "the tray")
            repaint()
        return choose

    def toggle(icon, item):
        set_enabled(not settings["enabled"])(icon, item)

    def hold_(icon, item):
        speaker.set_hold(not settings["hold"])
        repaint()

    def click_(icon, item):
        """The left click: it holds, and the next one plays. It never turns Talkback off, only on."""
        (hold_ if settings["enabled"] else set_enabled(True))(icon, item)

    def pick(source_id, set_name, voice):
        def choose(icon, item):
            settings.pick_voice(source_id, set_name, voice)
            retitle()
        return choose

    def set_volume(level):
        def choose(icon, item):
            settings["volume"] = level
        return choose

    def reload_(icon, item):
        settings.reload()
        forget_rests()
        repaint()

    def stop_(icon, item):
        speaker.stop.set()

    def open_(icon, item):
        """Open the setup console beside this process, so the tray keeps running."""
        try:
            subprocess.Popen([sys.executable, str(HERE / "console.py")], creationflags=0x08000000)
        except OSError as e:
            note(f"console did not open: {e!r}")

    def quit_(icon, item):
        speaker.end()
        server.shutdown()
        icon.stop()

    def nothing_(icon, item):
        """The menu's first item: it names the program, and doing nothing when clicked is the whole point."""

    actions = {"nothing": nothing_, "on": set_enabled(True), "off": set_enabled(False), "toggle": toggle,
               "click": click_, "hold": hold_, "pick": pick, "volume": set_volume, "open": open_, "reload": reload_,
               "stop": stop_, "quit": quit_}
    icon = pystray.Icon("talkback", image(), title(), tray_menu(settings, actions))
    make_menu_at_click(icon)

    speaker.on_held = retitle
    if wake is not None:
        wake.append(repaint)
    repaint()                                # the server was there first: what came since the icon was made
    icon.run()


class LocalServer(ThreadingHTTPServer):
    """The server every copy binds.

    No SO_REUSEADDR: Windows lets two sockets bind the same port when it is set (which HTTPServer does by default),
    so a second copy would start a second tray icon and take half the replies. Turned off, the second bind fails.
    """

    allow_reuse_address = False
    request_queue_size = 128     # agents that connect at one moment on a busy PC; Windows refuses the sixth by default


def already_answering(port):
    """Whether a copy is already serving on 127.0.0.1:port.

    Asking is the reliable test: a bind is not, because Windows will hand a second socket the same port.
    """
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=0.5) as response:
            return response.status == 200
    except OSError:
        return False


def saved_port():
    """The port settings.json names, read as it is: `Settings()` upgrades and saves the file."""
    try:
        port = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))["port"]
    except (OSError, ValueError, KeyError, TypeError):
        port = None
    return port if isinstance(port, int) and 0 < port < 65536 else DEFAULTS["port"]


def running_version(port):
    """The settings version of the Talkback answering on this port, or None when nothing answers as one."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=0.5) as response:
            status = json.loads(response.read().decode("utf-8"))
        version = status["version"] if isinstance(status["sources"], list) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return version if isinstance(version, int) else None


def older_running(port):
    """The settings version of a Talkback serving on this port from before this build, or None. It would write a newer
    settings.json back in its old shape, so this build closes it before it loads the file."""
    version = running_version(port)
    return version if version is not None and version < SETTINGS_VERSION else None


def listening(port):
    """The other processes listening on 127.0.0.1:port."""
    import psutil
    found = {item.pid for item in psutil.net_connections(kind="tcp")
             if item.status == psutil.CONN_LISTEN and item.laddr[:2] == ("127.0.0.1", port)}
    processes = []
    for pid in found - {None, 0, os.getpid()}:
        with contextlib.suppress(psutil.NoSuchProcess):       # it ended between the two looks
            processes.append(psutil.Process(pid))
    return processes


def close_older(port):
    """End the older Talkback on this port and wait until the port is free; its version, or None when there was none.
    Only the one process listening where a lower version answers, looked at again after the listeners are found, is
    touched. A copy of this version or newer that takes the port meanwhile is left running (None). A listener that
    gives no answer is not taken for gone: OlderRunning when the port is neither free nor such a copy's in time, and
    the caller then leaves settings.json alone."""
    version = older_running(port)
    if version is None:
        return None
    try:
        import psutil
        ended = False
        deadline = time.monotonic() + CLOSE_WAIT
        while True:
            found = listening(port)                 # takes a while: another start may replace the copy meanwhile
            now = running_version(port)
            if now is not None and now >= SETTINGS_VERSION:
                return None
            if now is None and not listening(port):
                break
            if now is not None and len(found) == 1 and not ended:   # with two, which of them answered is not known
                with contextlib.suppress(psutil.NoSuchProcess):     # another start ended it first
                    found[0].terminate()
                    try:
                        found[0].wait(CLOSE_WAIT)
                    except psutil.TimeoutExpired:
                        found[0].kill()
                ended = True
                deadline = time.monotonic() + CLOSE_WAIT            # again, for the port to come free
            elif time.monotonic() > deadline:
                raise OlderRunning()
            else:
                time.sleep(0.1)
    except OlderRunning:
        raise
    except Exception as e:                          # psutil missing, or Windows refuses
        log(f"closing the older copy: {_error_name(e)}")
        raise OlderRunning() from None
    log(f"an older copy (version {version}) was closed")
    return version


OLDER_RUNNING = ("An older Agent Talkback is still running and could not be closed, so your settings were left as "
                 "they are.\n\nQuit it from its tray icon (right-click, Quit), then start Agent Talkback again.")
CLOSE_WAIT = 3                 # s for the older copy to end, and again for the port to come free


class OlderRunning(TalkbackError):
    def __init__(self):
        super().__init__(OLDER_RUNNING)


def already_running(port):
    """The words the second copy shows. Not an error, so it says where the running copy is instead."""
    return (f"Agent Talkback is already running on port {port}, so this copy stopped.\n\n"
            "A click on the tray icon holds replies, and the next click plays them. If Talkback is off, a click turns "
            "it on.\n\nRight-click the icon for the menu: Agent Talkback there turns everything off and on, and "
            "Open console changes the voices.")


def notice(words):
    """A plain Windows message box: under pythonw there is no console to print to."""
    try:
        ctypes.windll.user32.MessageBoxW(None, words, "Agent Talkback", 0x40)  # 0x40: the information icon
    except (AttributeError, OSError):
        pass                                   # a machine without a window station still exits cleanly


def second_copy(port):
    """The copy that finds one running: it says so in the log, and in a message box unless a sender started it."""
    note(f"a second copy stopped: port {port} is taken by the copy that is already running")
    if "--quiet" not in sys.argv:              # send.py passes it: a reply must never wait on a dialog
        notice(already_running(port))


def keep_pythonw(settings):
    """Store the pythonw this copy runs on, so a send from any Python can start Talkback again."""
    try:
        import PIL  # noqa: F401
        import pystray  # noqa: F401
    except ImportError:               # this Python cannot show the tray: not one to start Talkback with
        return
    settings["pythonw"] = str(Path(sys.executable).with_name("pythonw.exe"))


def main():
    try:
        close_older(saved_port())                   # before Settings(), which would upgrade the file under it
    except OlderRunning as older:
        note("stopped: an older copy is running and could not be closed; settings.json was not touched")
        if "--quiet" not in sys.argv:
            notice(str(older))
        return
    settings = Settings()
    port = settings["port"]
    if already_answering(port):
        return second_copy(port)
    try:
        server = LocalServer(("127.0.0.1", port), None)
    except OSError:
        return second_copy(port)
    keep_pythonw(settings)
    restore_lowered_sounds()  # a previous copy may have died while other apps were still lowered
    speaker = Speaker(settings)
    wake = []                      # tray() puts its repaint here, so the console's switch can move the icon
    server.RequestHandlerClass = make_handler(settings, speaker, lambda: [repaint() for repaint in wake])
    speaker.start()
    preload_local(settings)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    DevicesServer(settings, speaker).start()
    note("started")
    tray(settings, speaker, server, wake)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        note(f"stopped: {e!r}")
        raise
