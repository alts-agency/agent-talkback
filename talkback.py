"""Talkback: one Windows program that speaks your agents' replies.

Agents POST their reply to http://127.0.0.1:<port>/say; this program decides what part is spoken (the
In short / From you header, else the old speak.py rules), which voice speaks it, and whether to speak at all.
An agent that waits for you posts there too, and is announced by a chime and its name.
Voices are a list of sources in settings.json: an endpoint, a key and a voice each, tried in order. Keys live
in secrets/, beside this program, and console.py is where a person puts them. The tray icon holds the switches.
See README.md.
"""
import base64
import collections
import concurrent.futures
import contextlib
import copy
import ctypes
import datetime
import hashlib
import itertools
import json
import os
import queue
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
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
MAX_SOURCES = 7          # shipped builds carry 7; raise this number to use more (README: Voices in settings.json)
MAX_SETS = 8             # voice sets (models) one source may hold; raise this number to use more
MAX_CHARS = 800          # a longer reply is spoken from its first sentence or two only
MAX_BODY = 100_000       # the most bytes this program reads from one request: a reply, not a payload
MAX_QUEUE = 24           # replies waiting at most; past this the queue answers 429 and logs it
REQUEST_GAP = 1.5        # seconds between two requests to the same source
REST_AFTER_429 = 60      # seconds a source rests when a 429 names no wait
REFUSED = (401, 402, 403)  # the key itself is turned away: asking again soon gets the same answer
REST_AFTER_REFUSAL = 3600
REST_MAX = 86400         # the longest rest Talkback will honour from a provider: Gemini's daily reset is under a day away
GEMINI_DAILY_RESET_UTC_HOUR = 8   # ~midnight US Pacific in winter; fixed UTC because Windows Python has no zone data
_SAVE_LOCK = threading.Lock()   # one writer of settings.json, whichever thread asks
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
DEFAULTS = {"version": SETTINGS_VERSION, "enabled": True, "port": 47800, "volume": 100, "lower_others": 30,
            "sources": SOURCES, "talkers": {}, "pythonw": "", "say_names": True, "waiting_sound": True}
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


def _strip_for_speech(text):
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`([^`]+)`", _spoken_code, text)
    text = re.sub(r"#{1,6}\s+", "", text)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"(?<!\w)_{1,2}(?=[^\s_])(.+?)(?<=[^\s_])_{1,2}(?!\w)", r"\1", text)    # not inside a word
    text = re.sub(r"~~([^~]+)~~", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\|.*\|$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[-*_]{3,}$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)
    for dash in ("\u2014", "\u2013", "\u2012", "\u2212"):
        text = text.replace(dash, ", ")
    text = re.sub(r"\s+-\s+", ", ", text)
    text = re.sub(r"\s+,", ",", text)
    for symbol, word in {"\u20ac": "euros", "\u00a3": "pounds", "$": "dollars"}.items():
        text = re.sub(re.escape(symbol) + r"\s*(\d[\d,]*(?:\.\d+)?)", lambda m: f"{m.group(1)} {word}", text)
        text = text.replace(symbol, " " + word + " ")
    text = text.replace("%", " percent ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    for pattern, said in {r"\bWACC\b": "wack", r"\bJSON\b": "jason", r"\bf2f\b": "face to face", r"\bLLM\b": "L L M",
                          r"\bMCP\b": "M C P", r"\bAPI\b": "A P I", r"\bTTS\b": "T T S", r"\bDCF\b": "D C F",
                          r"\bROIC\b": "R O I C", r"\bCAGR\b": "C A G R", r"\bHTML\b": "H T M L", r"\bURL\b": "U R L",
                          r"\bPR\b": "P R"}.items():
        text = re.sub(pattern, said, text)
    return text.strip()


_HEADER_LABEL = re.compile(r"^\s*(?:>\s*)?\*\*(In short|From you):\*\*\s*(.*)$", re.IGNORECASE)


def _spoken_header(text):
    """From 'In short:' to the end of the 'From you:' paragraph; each runs to the next blank line."""
    parts, label = {}, None
    for line in text.splitlines()[:40]:
        m = _HEADER_LABEL.match(line)
        if m:
            label = m.group(1).lower()
            parts[label] = [m.group(2).strip()]
        elif label and line.strip():
            parts[label].append(re.sub(r"^\s*>\s*", "", line).strip())
        else:
            label = None
    summary = _strip_for_speech(" ".join(parts.get("in short", [])))
    ask = _strip_for_speech(" ".join(parts.get("from you", [])))
    if not summary:
        return ""
    return summary + (" From you: " + ask if ask else "")


def _first_sentences(text, limit=220):
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip() or re.match(r"^\s*(#{1,6}\s|\||[-*+]\s|\d+\.\s|>)", line):
            continue
        para = _strip_for_speech(line)
        if len(para) < 10:
            continue
        if len(para) <= limit:
            return para
        cut = max(para.rfind(". ", 0, limit), para.rfind("? ", 0, limit), para.rfind("! ", 0, limit))
        return para[: cut + 1] if cut > 30 else para[:limit].rsplit(" ", 1)[0]
    return ""


def what_to_say(message):
    """(text, how): the header if there is one; a short plain reply whole; else its first sentence or two."""
    said = _spoken_header(message)
    if said:
        return said, "header"
    if len(message) > MAX_CHARS or _is_mostly_code(message) or _looks_like_tool_output(message) or _is_multi_bullet(message):
        return _first_sentences(message), "first sentences"
    return _strip_for_speech(message), "whole"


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
    """The name Voices by Agent shows in bold for a talker, and the one that is said: its folder's own name, else the
    name it sent."""
    hint = named.get("folder") or named.get("name") or ""
    return hint.rsplit("/", 1)[-1] or hint


def waiting_line(row, talker):
    """What is said for an agent that waits, naming it as Voices by Agent does."""
    named = row or talker
    return f"{shown_name(named) if named else 'An agent'} is waiting for you."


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


def adopt_key(entry):
    """Copy a key kept outside secrets/ into secrets/ and point the source at the copy; '' when there is none."""
    source_path = _key_path(entry)
    target = secret_path(entry["id"])
    if source_path is None or source_path == target or not source_path.is_file():
        return ""
    save_secret(entry["id"], _spec_key(entry))
    entry["key"] = f"file:secrets/{target.name}"
    return str(target)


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

    def __init__(self):
        saved, self.problems = {}, []
        if SETTINGS.exists():
            try:
                saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                self.problems.append(f"settings.json unreadable ({e}); the built-in settings are in use")
                try:                       # keep what was there for inspection, then start clean
                    os.replace(SETTINGS, SETTINGS.with_name("settings.bad.json"))
                except OSError:
                    pass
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
        talkers, problems = clean_talkers(saved.get("talkers"),          # an older row's voice was the top one's
                                          next((entry for entry in sources if entry.get("enabled", True)), None))
        self.problems += problems
        volume, lower_others = (self._percent(saved, name) for name in ("volume", "lower_others"))
        self.data = {"version": SETTINGS_VERSION, "enabled": saved.get("enabled") is not False, "port": port,
                     "volume": volume, "lower_others": lower_others,
                     "sources": sources, "talkers": talkers,
                     "pythonw": str(saved.get("pythonw") or ""),
                     "say_names": saved.get("say_names") is not False,
                     "waiting_sound": saved.get("waiting_sound") is not False}
        self.save()
        for problem in self.problems:
            log("settings: " + problem)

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
        self.data[key] = value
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
        """Re-read settings.json, keeping whether speaking is on."""
        speaking = self.data["enabled"]
        self.__init__()
        self.data["enabled"] = speaking

    def save(self):
        """Write through a staging file and a replace, so no reader ever sees half a file, one writer at a time."""
        text = json.dumps(self.data, indent=2) + "\n"
        with _SAVE_LOCK:
            staging = SETTINGS.with_name("settings.json.tmp")
            staging.write_text(text, encoding="utf-8")
            os.replace(staging, SETTINGS)


def log(line):
    """One line per item or error; never the reply text."""
    line = "".join(c if c.isprintable() else " " for c in line)   # a caller's line break would forge a second line
    if LOG.exists() and LOG.stat().st_size > 200_000:
        os.replace(LOG, LOG.with_name(LOG.name + ".old"))
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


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
_SPEAK_REQUESTS = None     # [count] for the reply in speak(); None between replies


def wait_turn(source_id):
    """Sleep until REQUEST_GAP has passed since this source's last request, then stamp now."""
    with _PACE_LOCK:
        now = time.monotonic()
        last = _LAST_REQUEST.get(source_id)
        if last is not None:
            due = last + REQUEST_GAP
            if now < due:
                time.sleep(due - now)
                now = time.monotonic()
        _LAST_REQUEST[source_id] = now


def _note_provider_request():
    if _SPEAK_REQUESTS is not None:
        _SPEAK_REQUESTS[0] += 1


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
    log(f"{source_id}/{set_name}{which} rests {seconds} s after a {error.code}" + (f" ({why})" if why else ""))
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


def _reset_pacing_state():
    """Clear pacing memory; for tests only."""
    with _PACE_LOCK:
        _LAST_REQUEST.clear()
        _REST_UNTIL.clear()
        _LAST_KEY.clear()


# ── Voices and playback ────────────────────────────────────────────────────────────────────────────

def _audio_file(suffix):
    """A fresh file in this process's own folder, never a predictable name another program could claim first."""
    global AUDIO
    with _AUDIO_LOCK:
        if AUDIO is None:
            AUDIO = tempfile.mkdtemp(prefix="talkback-audio-")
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


def skip_asked(stop):
    """Skip current in the tray, or F9."""
    return stop.is_set() or bool(ctypes.WinDLL("user32").GetAsyncKeyState(0x78) & 0x8000)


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
        log("waiting chime: the file is missing")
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
            log(f"phonon: not loaded ({_error_name(e)})")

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
        log(f"other sounds: {skipped} sessions skipped ({_error_name(failed)})")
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
        log(f"other sounds: crash file left in place ({_error_name(e)})")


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
                log(f"other sounds: session {session.pid} not changed ({_error_name(e)})")
                continue
            still.append(session)
            if session not in changed:
                changed.append(session)
        pending = still
        if pending and step < _FADE_STEPS:
            time.sleep(_FADE_SECONDS / (_FADE_STEPS - 1))
    return changed


@contextlib.contextmanager
def other_sounds_lowered(level):
    """Fade other apps to `level` percent of their own volume, then back. At 100 or above, do nothing."""
    changed = []
    try:
        if isinstance(level, (int, float)) and level < 100:
            remembered = [session for session in audio_sessions() if session.pid != os.getpid()]
            if remembered:
                _write_lowered(remembered)  # before the fade, so a crash still has the old levels
                changed = _fade(remembered, lambda session: session.level * level / 100.0)
                if not changed:
                    _delete_lowered()
    except Exception as e:
        log(f"other sounds: not lowered ({_error_name(e)})")
    try:
        yield
    finally:
        if changed:  # no return here: a return in finally would swallow a failure from play()
            try:
                brought_back = _fade(changed, lambda session: session.level)
            except Exception as e:
                log(f"other sounds: not restored ({_error_name(e)})")
            else:
                if len(brought_back) == len(changed):
                    _delete_lowered()


def restore_lowered_sounds():
    """A crash mid-reply leaves lowered.json. Put those sessions back and delete the file."""
    if not LOWERED.is_file():
        return
    try:
        saved = json.loads(LOWERED.read_text(encoding="utf-8"))
        wanted = {(int(item["pid"]), str(item["session"])): float(item["level"]) for item in saved}
    except (OSError, ValueError, KeyError, TypeError) as e:
        log(f"other sounds: crash file not read ({_error_name(e)})")
        _delete_lowered()
        return
    try:
        found = audio_sessions()
    except Exception as e:
        log(f"other sounds: crash file not restored ({_error_name(e)})")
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
            log(f"other sounds: session {session.pid} not restored ({_error_name(e)})")
    if ok:
        _delete_lowered()


# ── The speaker: one item at a time ─────────────────────────────────────────────────────────────────

class Speaker(threading.Thread):
    def __init__(self, settings):
        super().__init__(daemon=True)
        self.settings, self.items, self.stop = settings, queue.Queue(), threading.Event()

    def run(self):
        try:
            _com_init()  # the speaker thread is not the one that imported comtypes
        except Exception as e:
            log(f"other sounds: COM not started ({_error_name(e)})")
        while True:
            item = self.items.get()
            source = item.get("source", "unknown")
            try:
                self.speak(item.get("text", ""), source, item.get("only", ""),
                           item.get("set", ""), item.get("voice", ""), item.get("talker"),
                           item.get("queued"), item.get("waiting", False))
            except Exception as e:
                log(f"{source}: FAILED {_error_name(e)}")

    def speak(self, message, source, only="", set_name="", voice="", talker=None, queued=None, waiting=False):
        """Speak this reply. `only` is the one source a test line may use; `set_name`/`voice` the one voice in it.

        A test passes a voice without choosing it, so testing a voice changes nothing about what speaks next.
        With `waiting` there is no reply: a chime plays, then the line that says which agent waits.
        """
        what = "waiting notice" if waiting else f"{len(message)}-char reply"
        if not self.settings["enabled"]:
            log(f"{source}: not spoken (speaking is off), {what}")
            return
        row = self.settings["talkers"].get(talker["id"]) if talker else None
        if row and row.get("speaks") is False:     # before any words are picked or any provider is asked
            log(f"{source}: not spoken ({row['name']} is off)")
            return
        if waiting and not self.settings["waiting_sound"]:
            log(f"{source}: not spoken (the waiting sound is off)")
            return
        if waiting:
            message = text = waiting_line(row, talker)    # said as it is: a name is not markdown
            how = "waiting"
        else:
            text, how = what_to_say(message)
        if len(text) < 10:
            log(f"{source}: nothing to say ({what})")
            return
        chars = len(text)                          # the reply alone: what the log counts
        if talker and not (waiting or only or voice) and self.settings["say_names"]:    # not on waiting or tests
            text = after_name(shown_name(row or talker), text)
        self.stop.clear()
        asked = time.monotonic() if queued is None else queued
        waited_for = time.monotonic() - queued if queued is not None else 0     # in the queue, before any request
        waited = f", waited {int(waited_for)} s" if waited_for >= 1 else ""
        skipped, given = [], {}
        global _SPEAK_REQUESTS
        _SPEAK_REQUESTS = [0]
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
                rest_left = _set_rest(entry["id"], item["name"], keys)
                if rest_left and not force:
                    skipped.append(f"{entry['id']}/{item['name']} (resting {rest_left} s)")
                    continue
                if voice:
                    voice_set = dict(item, voice=voice)
                elif custom and entry["id"] == custom[0]["id"] and item["name"] == custom[1]["name"]:
                    voice_set = custom[1]
                elif talker:
                    chosen = given_voice(self.settings["talkers"], talker["id"], entry["id"], item)
                    if len(item.get("voices", [])) > 1 and chosen in item["voices"]:
                        given.setdefault(entry["id"], {})[item["name"]] = chosen
                    voice_set = dict(item, voice=chosen)
                else:
                    voice_set = item
                request = request_entry(entry, voice_set)
                sounded = []                       # seconds from the request to this source's first sound

                def heard():
                    if not sounded:
                        sounded.append(time.monotonic() - asked)

                try:
                    with speech(text, entry, request, voice_set["name"], keys) as say, \
                            other_sounds_lowered(self.settings["lower_others"]):
                        why = "ended"
                        if waiting:
                            heard()
                            why = play_chime(self.stop, self.settings["volume"])
                        if why == "ended":              # skipped during the chime: the line goes too
                            why = say(self.stop, self.settings["volume"], heard)
                except Exception as e:
                    log(f"{source}: {entry['id']}/{voice_set['name']} did not speak ({_error_name(e)}), "
                        f"{chars} chars; the next source is tried")
                    skipped.append(f"{entry['id']}/{voice_set['name']} (failed)")
                    continue
                requests = _SPEAK_REQUESTS[0] if _SPEAK_REQUESTS else 0
                first_sound = f", first sound {sounded[0]:.1f} s" if sounded else ""
                skipped_text = f"; skipped {', '.join(skipped)}" if skipped else ""
                log(f"{source}: spoke {how}, {chars} of {len(message)} chars, "
                    f"{entry['id']}/{voice_set['name']} {request['voice'][:80]}, {why}{first_sound}{skipped_text}"
                    f"{waited}, {requests} requests")
                if talker and not voice:
                    self.settings.note_talker(talker, given=given)
                _SPEAK_REQUESTS = None
                return
        _SPEAK_REQUESTS = None
        log(f"{source}: nothing spoke, {what}; tried {', '.join(skipped) or 'no source'}")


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


def make_handler(settings, speaker, on_change=None):
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            """A local client, never a page: the Host is loopback, and any Origin must be this program's own."""
            port = self.server.server_address[1]
            mine = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if (self.headers.get("Host") or "").strip().lower() not in mine:
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            return not origin or origin in {f"http://{name}" for name in mine}

        def posted(self):
            """The JSON body; a page cannot send this shape without a preflight, which this program never grants."""
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise ValueError("application/json only")
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:          # read(-1) would take everything the client sends
                raise ValueError(f"body over {MAX_BODY} bytes, or no real length")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_POST(self):
            if not self.allowed():
                return self.send_error(403)
            if self.path == "/reload":  # console.py has just written settings.json
                settings.reload()
                forget_rests()
                log("settings: reloaded on request")
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/enabled":  # the console's Talkback Voice switch
                try:
                    enabled = bool(self.posted()["enabled"])
                except Exception:
                    return self.send_error(400, 'send JSON {"enabled": true}')
                settings["enabled"] = enabled
                if not enabled:
                    speaker.stop.set()          # what is playing stops now, and nothing queued is spoken
                if on_change is not None:
                    on_change()                 # the tray repaints its icon, title and menu
                log(f"settings: speaking {'on' if enabled else 'off'}, set by the console")
                self.send_response(204)
                self.end_headers()
                return
            if self.path != "/say":
                return self.send_error(404)
            try:
                body = self.posted()
                text = body["text"]
                only = str(body.get("only") or "")     # a test line: this one source, and maybe one voice
                set_name = str(body.get("set") or "")
                voice = str(body.get("voice") or "")
                talker = clean_talker(body.get("talker"))
                waiting = body.get("waiting") is True  # an agent waits: no reply, see Speaker.speak
                source = str(body.get("source", "unknown"))[:60]    # only the log reads it
            except Exception:
                return self.send_error(400, "send JSON {\"text\": ..., \"source\": ...}")
            if speaker.items.qsize() >= MAX_QUEUE:
                log(f"{source}: dropped, {speaker.items.qsize()} replies were waiting")
                return self.send_error(429)
            speaker.items.put({"text": text, "source": source,
                               "only": only, "set": set_name, "voice": voice, "talker": talker,
                               "queued": time.monotonic(), **({"waiting": True} if waiting else {})})
            self.send_response(202)
            self.end_headers()

        def do_GET(self):
            if not self.allowed():
                return self.send_error(403)
            if self.path != "/status":
                return self.send_error(404)
            out = json.dumps({**status_view(settings), "waiting": speaker.items.qsize()}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):
            pass
    return Handler


# ── Tray (the brand's chevron; left-click toggles ON/OFF; right-click menu) ────────────────────────

# The mark is the chevron of alts-agency's brand/logo/svg/mark-white.svg — its own path, not a redrawing of it:
# white on black, with the `\` stroke of that lockup left out, because on its own the chevron is the play sign.
ICON_BLACK = "#000000"
ICON_WHITE = "#FFFFFF"
ICON_OFF = "#75797F"            # the same chevron while Talkback Voice is off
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


def icon_image(size=256, playing=True, supersample=4, share=0.60):
    """The app mark: the brand's chevron white on black, one geometry for the tray and for assets/.

    Drawn at 4x and scaled down, which is what keeps the 16 px version from going soft.
    """
    from PIL import Image, ImageDraw
    big = size * supersample
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=big * 0.22, fill=ICON_BLACK)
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

    The items are made when the menu is opened rather than once at startup (`pystray.Menu` takes the generator), so
    "Running" and every tick say what is true at that moment. Built from data with the handlers passed in, so the
    menu can be checked without a screen.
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
        yield pystray.MenuItem("Toggle", actions["toggle"], default=True, visible=False)
        yield pystray.MenuItem("Agent Talkback", actions["toggle"], checked=lambda item: settings["enabled"])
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
        return icon_image(64, settings["enabled"])

    def title():
        entry, state = settings.source(), "ON" if settings["enabled"] else "OFF"
        if not entry:
            return f"Agent Talkback \u00b7 {state}"
        parts = [entry["label"]] + ([entry["set"]] if len(entry["sets"]) > 1 else []) + [state]
        return "Agent Talkback \u00b7 " + " \u00b7 ".join(parts)

    def set_enabled(value):
        def choose(icon, item):
            settings["enabled"] = value
            icon.icon = image()
            icon.title = title()
            if not value:
                speaker.stop.set()
        return choose

    def toggle(icon, item):
        set_enabled(not settings["enabled"])(icon, item)

    def pick(source_id, set_name, voice):
        def choose(icon, item):
            settings.pick_voice(source_id, set_name, voice)
            icon.title = title()
            icon.update_menu()
        return choose

    def set_volume(level):
        def choose(icon, item):
            settings["volume"] = level
            icon.update_menu()
        return choose

    def reload_(icon, item):
        settings.reload()
        forget_rests()
        icon.icon = image()
        icon.title = title()
        icon.update_menu()

    def stop_(icon, item):
        speaker.stop.set()

    def open_(icon, item):
        """Open the setup console beside this process, so the tray keeps running."""
        try:
            subprocess.Popen([sys.executable, str(HERE / "console.py")], creationflags=0x08000000)
        except OSError as e:
            log(f"console did not open: {e!r}")

    def quit_(icon, item):
        speaker.stop.set()
        server.shutdown()
        icon.stop()

    def nothing_(icon, item):
        """The menu's first item: it names the program, and doing nothing when clicked is the whole point."""

    actions = {"nothing": nothing_, "on": set_enabled(True), "off": set_enabled(False), "toggle": toggle,
               "pick": pick, "volume": set_volume, "open": open_, "reload": reload_, "stop": stop_, "quit": quit_}
    icon = pystray.Icon("talkback", image(), title(), tray_menu(settings, actions))

    def repaint():
        """Move the tray to what the console just changed: /enabled reaches here through the wake list."""
        icon.icon = image()
        icon.title = title()
        icon.update_menu()

    if wake is not None:
        wake.append(repaint)
    icon.run()


class LocalServer(ThreadingHTTPServer):
    """The server every copy binds.

    No SO_REUSEADDR: Windows lets two sockets bind the same port when it is set (which HTTPServer does by default),
    so a second copy would start a second tray icon and take half the replies. Turned off, the second bind fails.
    """

    allow_reuse_address = False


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
            "Click the tray icon to switch speaking on or off. Right-click it for the menu; "
            "Open console there changes the voices.")


def notice(words):
    """A plain Windows message box: under pythonw there is no console to print to."""
    try:
        ctypes.windll.user32.MessageBoxW(None, words, "Agent Talkback", 0x40)  # 0x40: the information icon
    except (AttributeError, OSError):
        pass                                   # a machine without a window station still exits cleanly


def second_copy(port):
    """The copy that finds one running: it says so in the log, and in a message box unless a sender started it."""
    log(f"a second copy stopped: port {port} is taken by the copy that is already running")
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
        log("stopped: an older copy is running and could not be closed; settings.json was not touched")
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
    log("started")
    tray(settings, speaker, server, wake)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"stopped: {e!r}")
        raise
