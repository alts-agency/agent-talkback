"""The second server: a reply from another device of this PC's Tailscale account, and nothing else. The entry in
Tailscale that carries its port is in test_devices_entry.py, the setup window's part in test_devices_window.py.

    python -m unittest discover -s tests -v

`tailscale` is a stand-in that prints tests/tailscale-status.json, a real answer with its keys, names, addresses and
login made up. No test makes a sound, runs the real tailscale or leaves 127.0.0.1.
"""
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest import mock

from serving import serve
from test_setup import FolderSettings, ROOT, end, talkback
import tailnet

STATUS = json.loads((ROOT / "tests" / "tailscale-status.json").read_text(encoding="utf-8"))
LOGIN = "someone@example.test"
LAPTOP, LAPTOP_6 = "100.64.10.20", "fd7a:115c:a1e0::3333:4444"
FULL_NAME = "studydesktop-01.tail0000.ts.net"
TALKER = {"id": "11111111-1111-4111-8111-111111111111", "name": "shop", "folder": "work/shop"}
CANARY = "The canary sings about a purple submarine. It has a second sentence."


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as taken:
        return taken.getsockname()[1]


def answers(port):
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=0.5):
        return True
    return False


def until(happened, seconds=3):
    """Whether it happened within these seconds."""
    deadline = time.monotonic() + seconds
    while not happened():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


class Tailscale(FolderSettings):
    """A stand-in for the tailscale program, which counts how often it was run. What it only prints, it answers without
    a process: on a busy PC one can take longer to start than the 5 s after which tailnet.run() gives up."""

    always_a_process = False

    def setUp(self):
        super().setUp()
        self.at_once = None        # gives (exit code, output) for its arguments; None: only the process can
        self.calls = self.dir / "calls"
        self.stand_in = self.dir / "stand_in.py"
        self.says(json.dumps(STATUS))
        patched = mock.patch.object(tailnet, "command", lambda: [sys._base_executable, "-I", str(self.stand_in)])
        patched.start()
        self.addCleanup(patched.stop)
        programs = mock.patch.object(tailnet, "subprocess",
                                     SimpleNamespace(**{**vars(subprocess), "run": self.started}))
        programs.start()
        self.addCleanup(programs.stop)

    def started(self, command, **how):
        """subprocess.run() for tailnet.run()."""
        if self.at_once is None or self.always_a_process:
            return subprocess.run(command, **how)
        args = command[3:]                     # after the three of the stand-in
        with open(self.calls, "a") as calls:
            calls.write(" ".join(args) + "\n")
        code, words = self.at_once(args, **how)
        return subprocess.CompletedProcess(command, code, words)

    def says(self, words, then="", first=""):
        self.at_once = None if then or first else lambda args, **how: (0, words.encode("utf-8"))
        self.stand_in.write_text(
            f"import sys, time\nopen({str(self.calls)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n{first}\n"
            f"sys.stdout.buffer.write({words.encode('utf-8')!r})\n{then}\n", encoding="utf-8")

    def ran(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def logged(self):
        return talkback.LOG.read_text(encoding="utf-8") if talkback.LOG.exists() else ""


class WhatTailscaleSays(Tailscale):
    always_a_process = True                    # as the product runs the real one

    def test_an_entry_is_added_and_taken_away_by_the_words_tailscale_knows(self):
        self.assertTrue(tailnet.add_entry(50123))
        self.assertTrue(tailnet.remove_entry(50123))
        self.assertEqual(self.ran(), ["serve --bg --http 50123 http://127.0.0.1:50123", "serve --http 50123 off"])
        self.says("", then="sys.exit(1)")
        self.assertEqual((tailnet.add_entry(50123), tailnet.remove_entry(50123)), (False, False))

    def test_a_real_answer_gives_the_name_the_login_and_the_devices(self):
        found = tailnet.status()
        self.assertEqual(found[:3], (FULL_NAME, "studydesktop-01", LOGIN))
        self.assertEqual(found.peers, {LAPTOP: ("nExamplePC11CNTRL", "travellaptop01"),
                                       LAPTOP_6: ("nExamplePC11CNTRL", "travellaptop01")})
        self.assertEqual(self.ran(), ["status --json"])

    def test_a_pc_that_is_alone_has_no_devices(self):
        self.says(json.dumps({**STATUS, "Peer": None}))
        self.assertEqual(tailnet.status().peers, {})

    def test_a_device_without_an_address_or_a_name_hides_no_other(self):
        self.says(json.dumps({**STATUS, "Peer": {"a": {"ID": "x", "DNSName": "", "TailscaleIPs": ["100.1.1.1"]},
                                                 "b": {"ID": "y", "DNSName": "new.", "TailscaleIPs": None},
                                                 **STATUS["Peer"]}}))
        self.assertEqual(set(tailnet.status().peers), {LAPTOP, LAPTOP_6})

    def test_no_real_answer_is_none(self):
        signed_out = {**STATUS, "BackendState": "NeedsLogin", "User": None}
        no_login = {**STATUS, "User": {}}
        no_name = {**STATUS, "Self": {**STATUS["Self"], "DNSName": ""}}
        for words in ("", "rubbish", "[]", "null", '"Running"', "{}", json.dumps({**STATUS, "BackendState": "Stopped"}),
                      json.dumps(signed_out), json.dumps(no_login), json.dumps(no_name)):
            self.says(words)
            self.assertIsNone(tailnet.status(), words[:60])
        self.says(json.dumps(STATUS), then="sys.exit(1)")
        self.assertIsNone(tailnet.status(), "it failed")

    def test_not_installed_is_none(self):
        with mock.patch.object(tailnet, "command", lambda: None):
            self.assertIsNone(tailnet.status())
        with mock.patch.object(tailnet, "command", lambda: [str(self.dir / "gone.exe")]):
            self.assertIsNone(tailnet.status())

    def test_the_program_folder_comes_before_path(self):
        exe = self.dir / "Tailscale" / "tailscale.exe"
        with mock.patch.dict("os.environ", ProgramFiles=str(self.dir)), \
                mock.patch.object(tailnet.shutil, "which", lambda name: "on path"):
            self.assertEqual(TAILNET_COMMAND(), ["on path"])
            exe.parent.mkdir()
            exe.touch()
            self.assertEqual(TAILNET_COMMAND(), [str(exe)])


TAILNET_COMMAND = tailnet.command       # the real one, before any test puts its stand-in there


class AskedByTailscale(Tailscale):
    """The second server, and requests as Tailscale passes them on."""

    def setUp(self):
        super().setUp()
        self.speaker = talkback.Speaker(self.settings({"version": 7, "port": free_port()}))
        self.server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_devices_handler(self.speaker))
        self.port = self.server.server_address[1]
        serve(self, self.server)

    def ask(self, method="GET", path="/send.py", body=b"", login=LOGIN, address=LAPTOP, host=None, more=(),
            content_type="application/json"):
        """(status, body) of a request as Tailscale passes it on; a login or address of None leaves the header out."""
        head = [f"{method} {path} HTTP/1.1", f"Host: {host or f'studydesktop-01:{self.port}'}",
                f"Content-Type: {content_type}", f"Content-Length: {len(body)}", *more]
        head += [f"Tailscale-User-Login: {login}"] if login is not None else []
        head += [f"X-Forwarded-For: {address}"] if address is not None else []
        with socket.create_connection(("127.0.0.1", self.port), timeout=15) as sock:
            sock.sendall(("\r\n".join(head) + "\r\n\r\n").encode("utf-8") + body)
            reply = b"".join(iter(lambda: sock.recv(65536), b""))
        return int(reply.split(b" ", 2)[1]), reply.split(b"\r\n\r\n", 1)[1]

    def say(self, body, **changes):
        return self.ask("POST", "/say", json.dumps(body).encode("utf-8"), **changes)[0]

    def assert_refused(self, why, **changes):
        for method, path in (("GET", "/send.py"), ("POST", "/say"), ("GET", "/status"), ("OPTIONS", "/say")):
            self.assertEqual(self.ask(method, path, **changes)[0], 403, (why, method, path))


class SecondServer(AskedByTailscale):
    def test_a_reply_from_the_laptop_is_queued_with_its_device(self):
        body = {"text": "Klaar, met groeten uit Zürich 你好.", "source": "claude", "talker": TALKER,
                "only": "groq", "set": "HeyGen", "voice": "weston"}
        for changes in ({}, {"address": LAPTOP_6}, {"host": f"{FULL_NAME}:{self.port}"}, {"host": FULL_NAME.upper()}):
            self.assertEqual(self.say(body, **changes), 202, changes)
            item = self.speaker.items.get_nowait()
            item.pop("queued")
            self.assertEqual(item, {"text": body["text"], "source": "claude on travellaptop01", "talker": TALKER,
                                    "only": "", "set": "", "voice": ""})
        self.assertEqual(self.ran(), ["status --json"])         # one answer serves them all

    def test_a_waiting_notice_is_passed_on(self):
        self.assertEqual(self.say({"text": "", "source": "codex", "waiting": True}), 202)
        self.assertIs(self.speaker.items.get_nowait()["waiting"], True)

    def test_a_long_source_leaves_the_device_whole(self):
        self.assertEqual(self.say({"text": CANARY, "source": "x" * 5000}), 202)
        self.assertEqual(self.speaker.items.get_nowait()["source"], "x" * 60 + " on travellaptop01")

    def test_send_py_is_given_as_it_is(self):
        (self.dir / "send.py").write_bytes((ROOT / "send.py").read_bytes() + b"\r\n# \xc3\xa9\n")
        self.assertEqual(self.ask(), (200, (self.dir / "send.py").read_bytes()))

    def test_nothing_else_is_here(self):
        for path in ("/enabled", "/hold", "/reload", "/status", "/", "/say", "/settings.json", "/../settings.json"):
            self.assertEqual(self.ask(path=path)[0], 404, path)
        for path in ("/enabled", "/hold", "/reload", "/status", "/", "/send.py"):
            self.assertEqual(self.ask("POST", path, b'{"enabled": false, "hold": true}')[0], 404, path)
        self.assertTrue(self.speaker.settings["enabled"])
        self.assertFalse(self.speaker.settings["hold"])

    def test_who_may_not_enter(self):
        (self.dir / "send.py").write_bytes(b"x")
        self.assertEqual(self.ask()[0], 200)
        for why, changes in {
                "no login": {"login": None}, "an empty login": {"login": ""}, "another login": {"login": "x@else.test"},
                "two logins": {"more": [f"Tailscale-User-Login: {LOGIN}"]},
                "no address": {"address": None}, "an unknown address": {"address": "100.1.2.3"},
                "two addresses": {"address": f"{LAPTOP}, {LAPTOP}"},
                "two address headers": {"more": [f"X-Forwarded-For: {LAPTOP}"]},
                "this PC itself": {"address": "100.101.10.10"}, "no address at all": {"address": "laptop"},
                "a foreign host": {"host": f"rebind.example:{self.port}"},
                "the first server's host": {"host": f"127.0.0.1:{self.port}"},
                "a page": {"more": ["Origin: https://evil.example"]},
                "a page of its own name": {"more": [f"Origin: http://studydesktop-01:{self.port}"]},
                "a page without a name": {"more": ["Origin: null"]}}.items():
            self.assert_refused(why, **changes)
        self.assertEqual(self.speaker.items.qsize(), 0)

    def test_a_login_past_ascii_is_read_as_tailscale_writes_it(self):
        login = "zoë@example.test"
        self.says(json.dumps({**STATUS, "User": {key: {"LoginName": login} for key in STATUS["User"]}}))
        self.assertEqual(self.say({"text": CANARY}, login="=?utf-8?q?zo=C3=AB@example.test?="), 202)
        self.assert_refused("another", login="=?utf-8?q?zoe@example.test?=")
        self.assert_refused("no such charset", login="=?none?q?zo=C3=AB?=")

    def test_without_an_answer_of_tailscale_nobody_enters(self):
        for words in (json.dumps({**STATUS, "BackendState": "Stopped"}),
                      json.dumps({**STATUS, "BackendState": "NeedsLogin"}), "rubbish"):
            self.says(words)
            self.server.RequestHandlerClass = talkback.make_devices_handler(self.speaker)
            self.assert_refused(words[:40])

    def test_an_answer_that_takes_over_five_seconds_is_none(self):
        self.says(json.dumps(STATUS), first="time.sleep(30)")
        start = time.monotonic()
        self.assertEqual(self.ask()[0], 403)
        self.assertLess(time.monotonic() - start, 8)

    def test_how_often_tailscale_is_asked(self):
        now = [1000.0]
        devices = talkback.KnownDevices()
        with mock.patch.object(talkback.time, "monotonic", lambda: now[0]), \
                mock.patch.object(tailnet, "status", side_effect=lambda: found[0]) as asked:
            found = [None]
            self.assertEqual(devices.look_up(LAPTOP), (None, ""))
            found = [tailnet.Tailnet(FULL_NAME, "pc", LOGIN, {LAPTOP: ("id", "laptop")})]
            for later, address, device, times in (
                    (4, LAPTOP, "", 1), (1, LAPTOP, "laptop", 2),              # signed in: known 5 seconds later
                    (4, "100.1.1.1", "", 2), (1, "100.1.1.1", "", 3), (1, "100.1.1.1", "", 3),
                    (58, LAPTOP, "laptop", 3), (1, LAPTOP, "laptop", 4)):
                now[0] += later
                self.assertEqual((devices.look_up(address)[1], asked.call_count), (device, times), (now, address))

    def test_the_body_rules_of_the_first_server_hold(self):
        self.assertEqual(self.say({"text": CANARY}, content_type="text/plain"), 400)
        for body in (b"", b"[]", b"{}", b"\xff", b'"text"'):
            self.assertEqual(self.ask("POST", "/say", body)[0], 400, body)
        with contextlib.suppress(ConnectionError):       # closed before the whole body was read: also a refusal
            self.assertEqual(self.say({"text": "a" * talkback.MAX_BODY}), 400)
        self.assertEqual(self.ask("OPTIONS", "/say")[0], 501)
        self.assertEqual(self.speaker.items.qsize(), 0)

    def test_a_full_queue_says_so_with_the_device(self):
        for _ in range(talkback.MAX_QUEUE):
            self.speaker.items.put({})
        self.assertEqual(self.say({"text": CANARY, "source": "claude"}), 429)
        self.assertIn("claude on travellaptop01: dropped", self.logged())
        self.assertNotIn("canary", self.logged())

    def test_the_log_names_the_device_and_never_the_words(self):
        spoken = []

        @contextlib.contextmanager
        def speech(text, *args):
            spoken.append(text)
            if len(spoken) > 1:
                raise ValueError(f"cannot say {text}")
            yield lambda stop, volume, heard: heard() or "ended"

        with mock.patch.object(talkback, "speech", speech), mock.patch.object(talkback, "audio_sessions", lambda: []), \
                mock.patch.object(talkback, "_com_init", lambda: None):
            self.speaker.start()
            self.addCleanup(end, self.speaker)
            for words in ("spoke whole", "nothing spoke"):
                self.assertEqual(self.say({"text": CANARY, "source": "claude", "talker": TALKER}), 202)
                self.assertTrue(until(lambda: words in self.logged()), self.logged())
        self.assertIn("purple submarine", spoken[0])
        lines = [line for line in self.logged().splitlines() if "settings:" not in line]
        self.assertGreaterEqual(len(lines), 3)
        for line in lines:
            self.assertIn(" claude on travellaptop01: ", line)
        for word in ("canary", "purple", "submarine"):
            self.assertNotIn(word, self.logged())
        self.assertIn(TALKER["id"], talkback.Settings()["talkers"])      # on the tab Agents like a local one


class EveryAnswerArrives(AskedByTailscale):
    """Windows can end a connection that is closed with an unread body before its answer is read."""

    def setUp(self):
        super().setUp()
        patched = mock.patch.object(talkback, "REQUEST_SECONDS", 1)
        patched.start()
        self.addCleanup(patched.stop)
        first = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(self.speaker.settings, self.speaker))
        serve(self, first)
        self.first = first.server_address[1]

    def answer(self, port, path, length, *parts, headers=(), pause=0.1):
        """(status, seconds) of a POST that announces `length` and sends its body in these parts, each after a pause."""
        host = f"127.0.0.1:{port}" if port == self.first else f"{FULL_NAME}:{port}"
        head = [f"POST {path} HTTP/1.1", f"Host: {host}", *headers, "Content-Type: application/json"]
        head += [f"Content-Length: {length}"] if length is not None else []
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            start = time.monotonic()
            sock.sendall(("\r\n".join(head) + "\r\n\r\n").encode("ascii"))
            for part in parts:
                time.sleep(pause)
                sock.sendall(part)
            reply = b"".join(iter(lambda: sock.recv(65536), b""))
        return int(reply.split(b" ", 2)[1]), time.monotonic() - start

    def test_a_body_that_comes_after_its_headers_does_not_cost_the_answer(self):
        page = ["Origin: https://evil.example"]
        for port, path, headers, status in (
                (self.first, "/reload", (), 204), (self.first, "/reload", page, 403), (self.first, "/gone", (), 404),
                (self.first, "/say", ["Content-Type: text/plain"], 400), (self.port, "/say", (), 403),
                (self.port, "/gone", [f"Tailscale-User-Login: {LOGIN}", f"X-Forwarded-For: {LAPTOP}"], 404)):
            with self.subTest(port=port, path=path, status=status):
                self.assertEqual(self.answer(port, path, 40, b"a" * 20, b"b" * 20, headers=headers)[0], status)
        self.assertEqual(self.speaker.items.qsize(), 0)
        self.assertNotIn("aaa", self.logged())

    def test_one_after_another_all_get_their_answer(self):
        for port, path, status in ((self.first, "/reload", 204), (self.port, "/say", 403)):
            self.assertEqual({self.answer(port, path, 2, b"{}", pause=0)[0] for _ in range(100)}, {status})

    def test_a_sender_that_stops_or_trickles_is_let_go_and_holds_up_nobody(self):
        for port, path, status in ((self.first, "/reload", 204), (self.port, "/say", 403)):
            for parts in ((), (b"a",) * 5):
                with self.subTest(path=path, parts=len(parts)):
                    found = []
                    slow = threading.Thread(
                        target=lambda: found.append(self.answer(port, path, 50_000, *parts, pause=0.15)))
                    slow.start()
                    time.sleep(0.2)
                    self.assertLess(self.answer(port, path, 2, b"{}", pause=0)[1], 0.7)
                    self.assertEqual(found, [], "it was not waited for")
                    slow.join()
                    self.assertEqual(found[0][0], status)
                    self.assertLess(found[0][1], 2)

    def test_without_a_length_that_counts_nothing_is_waited_for(self):
        for length in (None, "", 0, -1, "ten", talkback.MAX_BODY + 1):
            for port, path, status in ((self.first, "/reload", 204), (self.port, "/say", 403)):
                with self.subTest(path=path, length=length):
                    found, seconds = self.answer(port, path, length)
                    self.assertEqual(found, status)
                    self.assertLess(seconds, 0.7)


class TheSwitch(Tailscale):
    def kept(self, data):
        port = data.get("port") or free_port()
        return self.settings({"version": 7, "sources": talkback.SOURCES, **data, "port": port})

    def test_a_file_without_the_keys_changes_nothing(self):
        for port in (free_port(), 47810):                 # 47810: someone's first server, long before this one
            settings = self.kept({"port": port})
            self.assertIs(settings["tailscale_devices"], False)
            self.assertNotEqual(settings["tailscale_port"], port)
        self.assertEqual(self.logged(), "")
        server = talkback.DevicesServer(settings, None)
        with mock.patch.object(talkback, "LocalServer", self.fail):
            server.follow()
        self.assertEqual((self.logged(), self.ran()), ("", []))

    def test_only_true_is_on(self):
        for value in ("true", 1, None, "yes", [True]):
            self.assertIs(self.kept({"tailscale_devices": value})["tailscale_devices"], False, value)
        self.assertIs(self.kept({"tailscale_devices": True})["tailscale_devices"], True)

    def test_a_port_that_cannot_be_used_is_the_default(self):
        for value, port in (("47900", 50000), (1023, 50000), (65536, 50000), (True, 50000), (2000.5, 50000),
                            (None, 50000), (50000, 50000)):
            before = len(self.logged().splitlines())
            self.assertEqual(self.kept({"port": port, "tailscale_port": value})["tailscale_port"], 47810, value)
            added = self.logged().splitlines()[before:]
            self.assertEqual(len(added), 1, added)
            self.assertIn("tailscale_port", added[0])
        self.assertEqual(self.kept({"port": 47810, "tailscale_port": 47810})["tailscale_port"], 47811)

    def test_the_keys_outlive_a_save_and_a_reply(self):
        settings = self.kept({"tailscale_devices": True, "tailscale_port": 50123})
        settings.note_talker(TALKER)
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual((saved["version"], saved["tailscale_devices"], saved["tailscale_port"]), (7, True, 50123))

    def test_a_taken_port_is_logged_once_and_tried_again(self):
        port = free_port()
        server = talkback.DevicesServer(self.kept({"tailscale_devices": True, "tailscale_port": port}), None)
        with socket.create_server(("127.0.0.1", port)):
            for _ in range(3):
                server.follow()
        self.assertEqual(self.logged().count("did not open"), 1)
        server.follow()
        self.assertTrue(answers(port))
        server.settings.data["tailscale_devices"] = False
        server.follow()
        self.assertFalse(answers(port))

    @contextlib.contextmanager
    def log_that_cannot_be_written(self):
        """The log at the size where it is put aside, while another program reads it: Windows refuses the rename."""
        talkback.LOG.write_text("x" * 200_001, encoding="utf-8")
        with open(talkback.LOG, "rb"):
            with self.assertRaises(PermissionError):
                talkback.log("refused")
            yield

    def test_a_log_that_cannot_be_written_does_not_end_the_thread(self):
        port, moved, taken = free_port(), free_port(), free_port()
        settings = self.kept({"tailscale_devices": True, "tailscale_port": port})
        server = talkback.DevicesServer(settings, None)
        with self.log_that_cannot_be_written(), socket.create_server(("127.0.0.1", taken)):
            server.start()
            self.addCleanup(end, server)
            self.assertTrue(until(lambda: answers(port)))
            settings.data["tailscale_port"] = moved
            self.assertTrue(until(lambda: answers(moved) and not answers(port)), "it did not move")
            settings.data["tailscale_port"] = taken
            self.assertTrue(until(lambda: server.taken == taken), "it did not try the taken port")
        settings.data["tailscale_port"] = moved
        self.assertTrue(until(lambda: answers(moved)), "it did not open again")
        settings.data["tailscale_devices"] = False
        self.assertTrue(until(lambda: not answers(moved)), "it did not close")
        self.assertTrue(server.is_alive())

    def test_a_log_that_cannot_be_written_does_not_end_the_speaker(self):
        settings = self.kept({"enabled": False})               # one log line per reply, and no sound
        speaker, speak, done = talkback.Speaker(settings), talkback.Speaker.speak, []
        speaker.speak = lambda *item: (speak(speaker, *item), done.append(item[1]))
        with mock.patch.object(talkback, "_com_init", side_effect=OSError), self.log_that_cannot_be_written():
            speaker.start()
            self.addCleanup(end, speaker)
            speaker.items.put({"text": CANARY, "source": "claude on travellaptop01"})
            self.assertTrue(until(lambda: done), "the reply ended in an error")
        speaker.items.put({"text": CANARY, "source": "second"})
        self.assertTrue(until(lambda: "second" in done), "the speaker thread is gone")
        self.assertIn("second: not spoken", self.logged())     # read once it is written: a reader holds the log too

    def test_a_log_that_cannot_be_written_does_not_cost_the_answer(self):
        settings = self.kept({})
        speaker = talkback.Speaker(settings)
        server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(settings, speaker))
        serve(self, server)

        def post(path, body):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}",
                                             json.dumps(body).encode() if body else b"",
                                             {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=2) as response:
                    return response.status
            except urllib.error.HTTPError as refused:
                refused.close()
                return refused.code

        with self.log_that_cannot_be_written():
            self.assertEqual(post("/enabled", {"enabled": False}), 204)
            saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
            talkback.SETTINGS.write_text(json.dumps({**saved, "enabled": True, "tailscale_devices": True,
                                                     "tailscale_port": 1}), encoding="utf-8")       # a problem line
            self.assertEqual(post("/reload", {}), 204)
            self.assertEqual((settings["tailscale_devices"], settings["enabled"]), (True, False))
            for _ in range(talkback.MAX_QUEUE):
                speaker.items.put({})
            self.assertEqual(post("/say", {"text": CANARY}), 429)


LAPTOP_ID = "nExamplePC11CNTRL"
BROKEN = '{"nExamplePC11CNTRL": {"name": "travellaptop01", "removed": tr'


def device(name="travellaptop01", last="2026-12-24 09:00:00", removed=False):
    return {"name": name, "last": last, "removed": removed}


class TheListOfDevices(AskedByTailscale):
    """devices.json, which the program and the window both write."""

    def listed(self):
        path = self.dir / "devices.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def holds(self, devices):
        (self.dir / "devices.json").write_text(json.dumps(devices), encoding="utf-8")

    def knows(self, *peers):
        """Tailscale knows these devices: (id, name, address)."""
        self.says(json.dumps({**STATUS, "Peer": {device_id: {"ID": device_id, "DNSName": f"{name}.tail0000.ts.net.",
                                                             "TailscaleIPs": [address]}
                                                 for device_id, name, address in peers}}))
        self.server.RequestHandlerClass = talkback.make_devices_handler(self.speaker)

    def test_a_device_is_noted_once_a_day_and_when_it_is_renamed(self):
        self.assertEqual(self.ask("POST", "/say", b"{}")[0], 400)
        self.assertIsNone(self.listed(), "a refused request changed the file")
        self.assertEqual(self.say({"text": CANARY}), 202)
        row = self.listed()[LAPTOP_ID]
        self.assertEqual((row["name"], row["removed"]), ("travellaptop01", False))
        self.assertEqual(row["last"][:10], time.strftime("%Y-%m-%d"))
        with mock.patch.object(talkback, "change_devices", side_effect=AssertionError("written for nothing")):
            self.assertEqual(self.say({"text": CANARY}), 202)
        self.holds({LAPTOP_ID: device(last="2026-12-03 09:00:00")})
        self.assertEqual(self.say({"text": CANARY}), 202)
        self.assertEqual(self.listed()[LAPTOP_ID]["last"][:10], time.strftime("%Y-%m-%d"))
        self.knows((LAPTOP_ID, "workshop", LAPTOP))
        self.assertEqual(self.say({"text": CANARY}), 202)
        self.assertEqual(self.listed()[LAPTOP_ID]["name"], "workshop")
        self.assertFalse((self.dir / "devices.json.tmp").exists())

    def test_a_removed_device_is_refused_by_its_id_whatever_its_name_and_address(self):
        (self.dir / "send.py").write_bytes(b"x")
        self.holds({LAPTOP_ID: device(removed=True)})
        before = (self.dir / "devices.json").read_bytes()
        self.assert_refused("removed")
        self.knows((LAPTOP_ID, "renamed", "100.77.1.2"), ("other", "travellaptop01", LAPTOP))
        self.assert_refused("renamed", address="100.77.1.2")
        self.assertEqual((self.dir / "devices.json").read_bytes(), before)
        self.assertEqual(self.speaker.items.qsize(), 0)
        self.assertEqual(self.say({"text": CANARY}), 202, "another device with the old name and address")
        talkback.set_device_removed(LAPTOP_ID, False)
        self.assertEqual(self.say({"text": CANARY}, address="100.77.1.2"), 202)

    def test_remove_while_a_reply_of_that_device_comes_in(self):
        self.holds({LAPTOP_ID: device(last="2026-12-03 09:00:00")})
        change = talkback.change_devices

        def removed_first(noted):
            with mock.patch.object(talkback, "change_devices", change):
                talkback.set_device_removed(LAPTOP_ID, True)
            change(noted)

        with mock.patch.object(talkback, "change_devices", removed_first):
            self.assertEqual(self.say({"text": CANARY}), 202)
        self.assertIs(self.listed()[LAPTOP_ID]["removed"], True)
        self.assert_refused("removed")

    def test_devices_that_send_at_the_same_time_are_all_there(self):
        peers = [(f"id{number}", f"pc{number}", f"100.77.0.{number}") for number in range(1, 9)]
        self.knows(*peers)
        self.assertEqual(self.say({"text": CANARY}, address="100.77.0.1"), 202)
        talkback.set_device_removed("id1", True)
        threads = [threading.Thread(target=self.say, args=({"text": CANARY},), kwargs={"address": address})
                   for _, _, address in peers[1:]]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual({key: row["removed"] for key, row in self.listed().items()},
                         {device_id: device_id == "id1" for device_id, _, _ in peers})

    def test_a_file_that_is_held_for_a_moment(self):
        self.holds({LAPTOP_ID: device()})
        real, fails = talkback.Path.read_bytes, []

        def held(path):
            if path.name == "devices.json" and fails and fails.pop():
                raise PermissionError
            return real(path)

        with mock.patch.object(talkback.Path, "read_bytes", held):
            fails[:] = [True, True]
            self.assertEqual(self.say({"text": CANARY}), 202)
            fails[:] = [True] * 1000
            self.assertEqual(self.say({"text": CANARY}), 403)
        self.assertNotIn("devices", self.logged())
        self.assertFalse((self.dir / "devices.bad.json").exists())

    def test_what_a_program_that_ended_left_behind_does_not_block_the_list(self):
        staging = self.dir / "devices.json.tmp"
        staging.touch()
        self.assertEqual(self.say({"text": CANARY}), 202)
        self.assertIsNone(self.listed(), "written while another one was writing")
        self.assertIn("travellaptop01 is not in devices.json yet", self.logged())
        os.utime(staging, (time.time() - 60,) * 2)
        self.assertEqual(self.say({"text": CANARY}), 202)
        self.assertIn(LAPTOP_ID, self.listed())
        self.assertFalse(staging.exists())

    def test_whatever_is_not_a_list_of_devices_shuts_the_door(self):
        for words in ("", "[]", "null", BROKEN, '{"a": 1}', '{"a": {"name": "x", "last": "2026-12-24"}}',
                      json.dumps({"a": device(removed="yes")}), json.dumps({"a": device(last="soon")}), "[" * 100_000):
            with self.subTest(words[:60]):
                talkback.LOG.unlink(missing_ok=True)
                self.speaker.settings["tailscale_devices"] = True
                self.server.RequestHandlerClass = talkback.make_devices_handler(self.speaker)
                (self.dir / "devices.json").write_text(words, encoding="utf-8")
                asked = [threading.Thread(target=self.assert_refused, args=(words[:60],)) for _ in range(3)]
                for thread in asked:
                    thread.start()
                for thread in asked:
                    thread.join()
                self.assert_refused("the old list is put aside, and the door not closed yet")
                self.assertEqual((self.dir / "devices.bad.json").read_text(encoding="utf-8"), words)
                self.assertIsNone(self.listed())
                self.assertIs(json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))["tailscale_devices"], False)
                self.assertEqual(self.logged().count("could not be read"), 1)
        self.assertEqual(self.speaker.items.qsize(), 0)

    def test_what_the_window_wrote_is_kept_when_the_door_is_shut(self):
        self.speaker.settings["tailscale_devices"] = True
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        talkback.SETTINGS.write_text(json.dumps({**saved, "volume": 35}), encoding="utf-8")
        (self.dir / "devices.json").write_text(BROKEN, encoding="utf-8")
        self.assert_refused("broken")
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual((saved["volume"], saved["tailscale_devices"]), (35, False))

    def test_git_ignores_the_files(self):
        names = ["devices.json", "devices.bad.json", "devices.json.tmp"]
        ran = subprocess.run(["git", "check-ignore", *names], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(ran.stdout.split(), names)


class LinksInTheDocuments(unittest.TestCase):
    def test_each_leads_to_a_file_and_a_heading_that_exist(self):
        def anchors(path):
            words = re.sub(r"^```.*?^```", "", path.read_text(encoding="utf-8"), flags=re.M | re.S)
            return {re.sub(r"[^\w\- ]", "", line.strip().lower()).replace(" ", "-")
                    for line in re.findall(r"^#+ (.+)$", words, flags=re.M)}
        for path in (ROOT / "README.md", ROOT / "SECURITY.md", *(ROOT / "docs").glob("*.md")):
            for link in re.findall(r"\]\(([^)\s]+)\)", path.read_text(encoding="utf-8")):
                if "://" in link:
                    continue
                name, _, heading = link.partition("#")
                target = (path.parent / name).resolve() if name else path
                self.assertTrue(target.exists(), f"{path.name}: {link}")
                if heading:
                    self.assertIn(heading, anchors(target), f"{path.name}: {link}")

    def test_who_looks_for_the_how_to_is_sent_to_the_settings_guide(self):
        # the README is the short front page: the window, the tray and the settings are told in docs/settings.md
        def text(name):
            return (ROOT / name).read_text(encoding="utf-8")
        opening = text("docs/console.md").split("\n\n", 1)[0]
        self.assertIn("(settings.md#the-setup-window)", opening)
        self.assertIn("(settings.md#the-tray-icon)", opening)
        heading = re.search(r"^MAX_SOURCES = .*\(docs/settings\.md: (.+)\)$", text("talkback.py"), re.M)
        self.assertIsNotNone(heading, "talkback.py: MAX_SOURCES")
        self.assertIn(f"\n## {heading.group(1)}\n", text("docs/settings.md"))
        self.assertRegex(text("STYLE.md"), r"A new key needs a default, a line in `docs/settings\.md`")


if __name__ == "__main__":
    unittest.main()
