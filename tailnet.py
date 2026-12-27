"""What Tailscale says of this PC: its name, its account and the devices beside it. And the one entry in
`tailscale serve` that carries Talkback's port.

Talkback's server for other devices lets in only this PC's own account, so it asks here who that is. People use
`tailscale serve` for other things too: only an entry that is exactly Talkback's own is ever changed. Nothing in this
module is ours to import: talkback.py runs as `__main__`, and importing it from here would load a second copy.
"""
import ipaddress
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

ANSWER_SECONDS = 5       # an answer that takes longer counts as Tailscale not running
COMPUTERS = ("windows", "macos", "linux")      # what Tailscale calls them, in small letters; a phone is none


class Tailnet(NamedTuple):
    name: str            # this PC's full name, without the last dot
    short: str           # its first label
    login: str           # the account this PC is signed in with
    peers: dict          # address -> (device id, short name), for every other device
    computers: frozenset = frozenset()     # the ids of the computers among them that are of this account


def command():
    """The Tailscale program as the start of a command line, or None when it is not installed."""
    installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"
    found = str(installed) if installed.is_file() else shutil.which("tailscale")
    return [found] if found else None


def run(*args):
    """What `tailscale <args>` prints, as bytes; None when it is not installed, fails or takes over ANSWER_SECONDS."""
    program = command()
    if program is None:
        return None
    try:
        ran = subprocess.run([*program, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=ANSWER_SECONDS, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return None
    return ran.stdout if ran.returncode == 0 else None


def status():
    """The Tailnet this PC is in, or None when Tailscale is not installed, not running, not signed in or unreadable."""
    answer = run("status", "--json")
    if answer is None:
        return None
    try:
        found = json.loads(answer)
        if found["BackendState"] != "Running":
            return None
        name = found["Self"]["DNSName"].rstrip(".").lower()
        account = found["Self"]["UserID"]
        login = found["User"][str(account)]["LoginName"]
        if not (name and login and isinstance(login, str)):
            return None
        peers, computers = {}, set()
        for peer in (found.get("Peer") or {}).values():          # null when this PC is the only device
            device = (peer.get("DNSName") or "").partition(".")[0].lower()
            for address in (peer.get("TailscaleIPs") or []) if device else []:
                peers[str(ipaddress.ip_address(address))] = (peer["ID"], device)
                if _is_computer_of(peer, account):
                    computers.add(peer["ID"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return Tailnet(name, name.partition(".")[0], login, peers, frozenset(computers))


def _is_computer_of(peer, account):
    """Whether this peer is a computer of this account. One that Tailscale describes in an odd way is not, and never an
    error: that would shut every other device out."""
    return (isinstance(peer["ID"], str) and str(peer.get("OS")).lower() in COMPUTERS
            and peer.get("UserID") == account and not peer.get("Tags"))


def entry_on(port, name):
    """What `tailscale serve` has on this port of this PC (`name`, its full name): "ours" for plain http with only `/`,
    to the same port on 127.0.0.1; "renamed" for the same under a name this PC had before; "other" for anything else; ""
    for nothing; None when it cannot be read."""
    answer = run("serve", "status", "--json")
    if answer is None:
        return None
    try:
        found = json.loads(answer) or {}
        for running in (found.get("Foreground") or {}).values():     # `tailscale serve` left open in a terminal
            if str(port) in (running.get("TCP") or {}):
                return "other"
        kind = (found.get("TCP") or {}).get(str(port))
        if kind is None:
            return ""
        web = {host.lower(): entry.get("Handlers") or {} for host, entry in (found.get("Web") or {}).items()
               if host.endswith(f":{port}")}
        ours = kind.get("HTTP") is True and web and all(
            list(paths) == ["/"] and paths["/"].get("Proxy") == _target(port) for paths in web.values())
    except (AttributeError, TypeError, ValueError):
        return None
    if not ours:
        return "other"
    return "ours" if f"{name}:{port}" in web else "renamed"


def add_entry(port):
    """Let Tailscale carry this port to the same one on 127.0.0.1, inside the tailnet only; whether it does."""
    return run("serve", "--bg", "--http", str(port), _target(port)) is not None


def remove_entry(port):
    """Take away the entry on this port, and no other; whether it is gone. Tailscale looks for it only under the name
    this PC has now, and closes the port for every name with it."""
    return run("serve", "--http", str(port), "off") is not None


def _target(port):
    return f"http://127.0.0.1:{port}"
