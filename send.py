"""Send a reply to Talkback; for agents' turn-end hooks. Never blocks or fails the agent.

Hook use: the hook's JSON arrives on stdin (Claude Code, Hermes) or as the last argument (Codex notify).
By hand:  python send.py --source myagent --text "reply text"
Waiting:  add --waiting on the hook an agent runs when it needs you; only the agent's folder is read from its JSON.

Each folder an agent runs in gets an identity, `.talkback.json`, on its first send: Talkback gives it its own voice.
"""
import argparse
import base64
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).parent
PORT = 47800
ADDRESS_SECONDS = 3      # the most an agent waits for the Talkback at another address
ID_FILE = ".talkback.json"


def _body(text, source, only=None, set_name=None, voice=None, talker=None, waiting=False):
    """The JSON of one reply, or with `waiting` of the notice that an agent waits. `only` names the one source, `voice`
    the one voice, which is how the console tests."""
    body = {"text": text, "source": source}
    if waiting:
        body["waiting"] = True
    if only:
        body["only"] = only
    if voice:
        body.update(voice=voice, set=set_name or "")
    if talker:
        body["talker"] = talker
    return json.dumps(body).encode("utf-8")


def post(port, *args):
    """Queue one reply or notice, the arguments of _body(), on this PC."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/say", method="POST", data=_body(*args),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=1).read()


def post_to_address(address, body):
    """Post once to `address`/say. True when it was taken; anything else is a silent False, ADDRESS_SECONDS at most.

    http.client uses no proxy and follows no redirect. The wait is on a thread because a socket's timeout covers neither
    the name lookup nor the whole answer.
    """
    taken = []

    def attempt():
        try:
            url = urllib.parse.urlsplit(address.strip().rstrip("/") + "/say")
            if url.scheme != "http":
                return
            connection = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=ADDRESS_SECONDS)
            connection.request("POST", url.path, body, {"Content-Type": "application/json"})
            if 200 <= connection.getresponse().status < 300:
                taken.append(True)
        except Exception:                                     # an agent is never held up or failed
            pass

    thread = threading.Thread(target=attempt, daemon=True)
    thread.start()
    thread.join(ADDRESS_SECONDS)
    return bool(taken)


def saved_settings():
    """settings.json as a dict: {} when there is none, None when it cannot be read.

    json.loads() is given the bytes, so it also reads the UTF-16 that PowerShell's `>` writes."""
    try:
        saved = json.loads((HERE / "settings.json").read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return saved if isinstance(saved, dict) else None


def saved_setting(name, default):
    """One value from settings.json; a missing or broken file never stops a reply."""
    return (saved_settings() or {}).get(name, default)


def _hook(raw):
    """The hook's JSON as a dict; {} for plain text or anything else."""
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def agent_folder(raw=None):
    """The folder the agent runs in. For a hook: Claude Code's project folder (its hook `cwd` follows every `cd`),
    else the hook JSON's `cwd`. By hand: the current folder."""
    if raw:
        return os.environ.get("CLAUDE_PROJECT_DIR") or _hook(raw).get("cwd") or os.getcwd()
    return os.getcwd()


def talker_for(folder):
    """{"id", "name", "folder"} from <folder>/.talkback.json, written if there is none; None when that cannot be done.

    An existing file is never rewritten, so the id never changes. `folder` is the last two parts of the path: Voices by
    Agent shows them, and Talkback says the folder's own name (`name` only for a send with no folder).
    """
    try:
        folder = Path(folder).resolve()
        path = folder / ID_FILE
        try:
            with open(path, "x", encoding="utf-8") as f:      # exclusive: two sends at once keep one id
                f.write(json.dumps({"id": str(uuid.uuid4()), "name": folder.name}, indent=2) + "\n")
        except FileExistsError:
            pass
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
        return {"id": str(uuid.UUID(saved["id"])), "name": str(saved.get("name") or folder.name),
                "folder": "/".join(folder.parts[-2:])}
    except Exception:                                         # the reply is still spoken, in the usual voice
        return None


def pythonw():
    """The Python that runs Talkback, as it stored it; before its first start, the one beside the caller's."""
    stored = saved_setting("pythonw", "")
    if stored and Path(stored).is_file():
        return stored
    return str(Path(sys.executable).with_name("pythonw.exe"))


def start_talkback():
    """Start Talkback through WMI so it is not a child of the hook: some agents end the hook's process tree.

    It is started with `--quiet`: if another copy already has the port, that copy says nothing rather than waiting
    on a message box, because this runs while an agent is finishing a reply.
    """
    command = f'"{pythonw()}" "{HERE / "talkback.py"}" --quiet'
    script = "Invoke-CimMethod Win32_Process -MethodName Create -Arguments @{CommandLine=" + quoted(command) + "}"
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", _encoded(script)],
                   capture_output=True, creationflags=0x08000000)


def quoted(text):
    """One PowerShell single-quoted string, nothing in it interpreted. PowerShell also ends such a string at the curly
    quotes U+2018 to U+201B, so all five are doubled."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", str(text)) + "'"


def _encoded(script):
    """PowerShell's -EncodedCommand: base64 UTF-16, so no command-line quoting touches the script. A path inside the
    script still goes through quoted()."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def deliver(text, source="agent", port=None, only=None, set_name=None, voice=None, talker=None, waiting=False):
    """Queue this text, starting Talkback if it is not running. True when the program took it.

    With an `address` in settings.json it goes there, and no Talkback is ever started. Nor is one when the file cannot
    be read and there is no talkback.py here: this is another computer, and its address is lost."""
    settings = saved_settings()
    if settings is None and not (HERE / "talkback.py").is_file():
        return False
    settings = settings or {}
    address = settings.get("address", "")
    if address:
        return post_to_address(address, _body(text, source, only, set_name, voice, talker, waiting))
    try:
        post(port or settings.get("port", PORT), text, source, only, set_name, voice, talker, waiting)
        return True
    except OSError:
        pass
    start_talkback()
    for _ in range(50):
        time.sleep(0.1)
        try:                      # the port is read again: Talkback puts a file it cannot read aside, with its port
            post(port or saved_setting("port", PORT), text, source, only, set_name, voice, talker, waiting)
            return True
        except OSError:
            continue
    return False


REPLY_FIELDS = ("lastassistantmessage", "assistantresponse", "response", "message", "text")


def _plain(key):
    """A field name without case, `_` or `-`: last_assistant_message, last-assistant-message and lastAssistantMessage
    are one name."""
    return re.sub(r"[_-]", "", str(key)).casefold()


def reply_text(raw, field=None):
    """The reply an agent hands over: plain text, or hook JSON. In JSON, `field` (a dotted path such as
    extra.assistant_response) when given, else the first of REPLY_FIELDS found at the top level or under `extra`,
    in any spelling of the name."""
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return (raw or "").strip()
    if not isinstance(data, dict):
        return data if isinstance(data, str) else ""
    if field:
        for part in field.split("."):
            data = data.get(part) if isinstance(data, dict) else None
        return data if isinstance(data, str) else ""
    for scope in (data, data.get("extra") if isinstance(data.get("extra"), dict) else {}):
        found = {_plain(key): value for key, value in scope.items() if isinstance(value, str) and value.strip()}
        for name in REPLY_FIELDS:
            if name in found:
                return found[name]
    return ""


def is_quiet(raw=None):
    """True for a session that must not speak, such as another agent's helper. One format for every agent:
    TALKBACK_QUIET=1 in the environment, or a file `~/.talkback/quiet/<session id>`, the id being the hook JSON's.
    """
    if os.environ.get("TALKBACK_QUIET") == "1":
        return True
    data = _hook(raw)
    for scope in (data, data.get("extra") if isinstance(data.get("extra"), dict) else {}):
        for key, session in scope.items():
            # the id becomes a file name: nothing that could be a path
            if _plain(key) == "sessionid" and re.fullmatch(r"(?!\.+$)[0-9A-Za-z._-]{1,128}", str(session)):
                if (Path.home() / ".talkback" / "quiet" / str(session)).is_file():
                    return True
    return False


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--source", default="agent")
    args.add_argument("--text")
    args.add_argument("--field", help="where the reply is in the hook's JSON, as a dotted path (extra.assistant_response)")
    args.add_argument("--waiting", action="store_true",
                      help="the agent waits for you: for its permission or question hook")
    args.add_argument("payload", nargs="?", help="hook JSON as an argument (Codex notify passes it here)")
    a = args.parse_args()
    text, raw = a.text, None
    if a.waiting:     # nothing the hook says is sent on: it can quote a command or a question
        text = ""
        raw = a.payload or ("" if sys.stdin.isatty() else sys.stdin.buffer.read().decode("utf-8"))
    elif text is None:
        raw = a.payload or sys.stdin.buffer.read().decode("utf-8")
        text = reply_text(raw, a.field)
    if (text or a.waiting) and not is_quiet(raw):
        deliver(text, a.source, talker=talker_for(agent_folder(raw)), waiting=a.waiting)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
