"""The entry in Tailscale that carries the port of the second server: made, moved, taken away, and never another's.

    python -m unittest discover -s tests -p test_devices_entry.py

A file of its own beside test_devices.py: the entry has many ways to go wrong.
No test makes a sound, runs the real tailscale or leaves 127.0.0.1.
"""
import json
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from unittest import mock

from serving import serve
from test_devices import FULL_NAME, STATUS, Tailscale, answers, free_port, until
from test_setup import end, looping, talkback
import tailnet


class KeepsEntries:
    """The stand-in that also keeps entries, as the real one prints them. Anything it does not know, `reset` or `funnel`
    too, is written to `forbidden`, which fails the test. Files in the test's folder make it fail, stop or hang."""

    def keep_entries(self, entries):
        (self.dir / "status.json").write_text(json.dumps(STATUS), encoding="utf-8")
        self.serves(entries)
        self.at_once = self.keeps_entries
        self.addCleanup(lambda: self.assertFalse((self.dir / "forbidden").exists(), "a command nobody may run"))

    def serves(self, entries):
        self.entries = json.dumps(entries)     # words, so nobody sees a change that is half made

    def served(self):
        return json.loads(self.entries)

    def keeps_entries(self, args, **how):
        if (self.dir / "hangs").exists():
            subprocess.run([sys._base_executable, "-I", "-c", "import time; time.sleep(30)"], **how)
        now = self.served()
        status = (self.dir / "status.json").read_bytes()
        host = json.loads(status)["Self"]["DNSName"].rstrip(".")
        if args == ["serve", "status", "--json"]:
            return 0, self.entries.encode("utf-8")
        if (self.dir / "stopped").exists():
            return 1, b""
        if args == ["status", "--json"]:
            return 0, status
        if args[:3] == ["serve", "--bg", "--http"] and len(args) == 5:
            if (self.dir / "fails").exists():
                return 1, b""
            now.setdefault("TCP", {})[args[3]] = {"HTTP": True}
            now.setdefault("Web", {})[host + ":" + args[3]] = {"Handlers": {"/": {"Proxy": args[4]}}}
        elif args[:2] == ["serve", "--http"] and args[3:] == ["off"]:     # as removeWebServe does in Tailscale 1.104.7
            if (self.dir / "fails").exists() or not now.get("Web", {}).pop(host + ":" + args[2], None):
                return 1, b""
            now["TCP"].pop(args[2], None)
        else:
            (self.dir / "forbidden").write_text(" ".join(args))
            return 1, b""
        self.serves(now)
        return 0, b""


def on(port):
    return f"serve --bg --http {port} http://127.0.0.1:{port}"


def off(port):
    return f"serve --http {port} off"


def entry(port, proxy, host=FULL_NAME, kind="HTTP"):
    return {"TCP": {str(port): {kind: True}}, "Web": {f"{host}:{port}": {"Handlers": {"/": {"Proxy": proxy}}}}}


def together(*parts):
    return {key: {name: value for part in parts for name, value in part[key].items()} for key in ("TCP", "Web")}


OTHERS = together(entry(443, "http://127.0.0.1:3001", kind="HTTPS"), entry(8080, "http://127.0.0.1:3000"))


class TheEntryInTailscale(KeepsEntries, Tailscale):
    """Each `run_of()` is one run of the program: a DevicesServer with nothing in memory."""

    def setUp(self):
        super().setUp()
        self.keep_entries(OTHERS)
        self.first, self.port = free_port(), free_port()

    def flag(self, name, up=True):
        (self.dir / name).touch() if up else (self.dir / name).unlink()

    def door(self):
        path = self.dir / "door.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def changes(self):
        return [line for line in self.ran() if "status" not in line]

    def saved(self, **data):
        return self.settings({"version": 7, "sources": talkback.SOURCES, "port": self.first,
                              "tailscale_port": self.port, **data})

    def run_of(self, settings):
        server = talkback.DevicesServer(settings, None)

        def end():
            if server.server:
                server.server.shutdown()
                server.server.server_close()
                server.server = None
        server.end = end
        self.addCleanup(end)
        server.follow()
        return server

    def switch(self, server, **data):
        server.settings.data.update(data)
        server.follow()

    def again(self, server):
        """The next try, without its half minute of waiting."""
        self.assertIsNotNone(server.due, "it does not try again")
        server.due = 0
        server.follow()

    def test_on_adds_one_entry_and_off_takes_away_that_one(self):
        server = self.run_of(self.saved(tailscale_devices=True))
        ours = entry(self.port, f"http://127.0.0.1:{self.port}")
        self.assertEqual(self.served(), together(OTHERS, ours))
        self.assertEqual(self.door(), {"entry": self.port, "problem": ""})
        asked = self.ran()
        server.follow()
        self.assertEqual(self.ran(), asked, "Tailscale is asked again for nothing")
        self.switch(server, tailscale_devices=False)
        self.assertEqual(self.served(), OTHERS)
        self.assertEqual(self.changes(), [on(self.port), off(self.port)])
        self.assertEqual(self.door(), {"entry": 0, "problem": ""})
        asked = self.ran()
        server.follow()
        self.assertEqual(self.ran(), asked)

    def test_the_port_is_remembered_before_the_entry_is_there(self):
        seen = []
        with mock.patch.object(tailnet, "add_entry", lambda port: seen.append(self.door()) or True):
            self.run_of(self.saved(tailscale_devices=True))
        self.assertEqual(seen, [{"entry": self.port, "problem": ""}])

    def test_without_a_memory_no_entry_is_added(self):
        (self.dir / "door.json.tmp").mkdir()                   # door.json cannot be written
        server = self.run_of(self.saved(tailscale_devices=True))
        self.again(server)
        self.assertEqual((self.changes(), self.logged().count("door.json cannot be written")), ([], 1))
        (self.dir / "door.json.tmp").rmdir()
        self.again(server)
        self.assertEqual((self.changes(), self.door()["entry"]), ([on(self.port)], self.port))

    def test_an_entry_of_something_else_is_left_alone(self):
        target = f"http://127.0.0.1:{self.port}"
        ours, foreground = entry(self.port, target), entry(self.port, "http://127.0.0.1:3000")
        two_paths, text = json.loads(json.dumps(ours)), json.loads(json.dumps(ours))
        two_paths["Web"][f"{FULL_NAME}:{self.port}"]["Handlers"]["/api"] = {"Proxy": target}
        text["Web"][f"{FULL_NAME}:{self.port}"]["Handlers"]["/"] = {"Text": "hello"}
        for why, theirs in {"another target": together(OTHERS, foreground),
                            "https": entry(self.port, target, kind="HTTPS"),
                            "two paths": two_paths, "a text": text,
                            "tcp": {"TCP": {str(self.port): {"TCPForward": f"127.0.0.1:{self.port}"}}},
                            "in a terminal": {"Foreground": {"1a2b": foreground}}}.items():
            with self.subTest(why):
                self.serves(theirs)
                before = self.logged().count("used by something else")
                server = self.run_of(self.saved(tailscale_devices=True))
                self.again(server)
                self.assertEqual(self.door(), {"entry": 0, "problem": "used"})
                self.assertEqual(self.logged().count("used by something else") - before, 1)
                self.switch(server, tailscale_devices=False)
                self.assertEqual(self.door(), {"entry": 0, "problem": ""})
                self.assertEqual((self.served(), self.changes()), (theirs, []))

    def test_an_entry_replaced_by_someone_else_is_not_taken_away(self):
        server = self.run_of(self.saved(tailscale_devices=True))
        theirs = entry(self.port, "http://127.0.0.1:3000")
        self.serves(theirs)
        self.switch(server, tailscale_devices=False)
        self.assertEqual((self.served(), self.changes(), self.door()["entry"]), (theirs, [on(self.port)], 0))

    def test_a_port_that_comes_free_on_tailscale_is_taken(self):
        self.serves(entry(self.port, "http://127.0.0.1:3000"))
        server = self.run_of(self.saved(tailscale_devices=True))
        self.serves({})
        self.again(server)
        self.assertEqual((self.changes(), self.door()), ([on(self.port)], {"entry": self.port, "problem": ""}))

    def test_a_port_taken_on_this_pc(self):
        with socket.create_server(("127.0.0.1", self.port)):
            server = self.run_of(self.saved(tailscale_devices=True))
            server.follow()
            self.assertEqual((self.door(), self.changes()), ({"entry": 0, "problem": "port"}, []))
        server.follow()
        self.assertEqual((self.door(), self.changes()), ({"entry": self.port, "problem": ""}, [on(self.port)]))

    def test_a_serve_command_that_fails(self):
        self.flag("fails")
        server = self.run_of(self.saved(tailscale_devices=True))
        self.again(server)
        self.assertEqual(self.door()["problem"], "failed")
        self.assertEqual(self.logged().count("did not carry"), 1)
        self.flag("fails", False)
        self.again(server)
        self.assertEqual(self.door(), {"entry": self.port, "problem": ""})
        self.flag("fails")
        self.switch(server, tailscale_devices=False)
        self.again(server)
        self.assertEqual(self.door(), {"entry": self.port, "problem": ""}, "the entry is forgotten while it is there")
        self.flag("fails", False)
        self.again(server)
        self.assertEqual((self.served(), self.door()["entry"]), (OTHERS, 0))

    def test_a_start_puts_a_missing_entry_back_and_leaves_one_that_is_there(self):
        settings = self.saved(tailscale_devices=True)
        self.run_of(settings).end()
        self.run_of(settings).end()
        self.assertEqual(self.changes(), [on(self.port)])
        self.serves(OTHERS)
        self.run_of(settings).end()
        self.assertEqual(self.changes(), [on(self.port)] * 2)
        (self.dir / "door.json").unlink()                      # ours, and nobody remembers it
        self.run_of(settings)
        self.assertEqual((self.changes(), self.door()["entry"]), ([on(self.port)] * 2, self.port))

    def test_a_pc_with_a_new_name_gets_its_entry_under_that_name(self):
        self.serves(entry(self.port, f"http://127.0.0.1:{self.port}", host="old-name.tail0000.ts.net"))
        self.run_of(self.saved(tailscale_devices=True))
        self.assertEqual(self.changes(), [on(self.port)])
        self.assertIn(f"{FULL_NAME}:{self.port}", self.served()["Web"])

    def rename(self):
        (self.dir / "status.json").write_text(json.dumps(
            {**STATUS, "Self": {**STATUS["Self"], "DNSName": "newname.tail0000.ts.net."}}), encoding="utf-8")

    def test_a_pc_with_a_new_name_still_loses_its_entry(self):
        for change in ({"tailscale_devices": False}, {"tailscale_port": free_port()}):
            with self.subTest(change):
                self.serves(OTHERS)
                (self.dir / "status.json").write_text(json.dumps(STATUS), encoding="utf-8")
                server = self.run_of(self.saved(tailscale_devices=True))
                self.rename()
                self.flag("fails")
                self.switch(server, **change)
                self.assertEqual(self.door()["entry"], self.port, "forgotten while it is there")
                self.assertIn(f"did not take away the entry on port {self.port}", self.logged())
                self.flag("fails", False)
                self.again(server)
                self.assertNotIn(str(self.port), self.served()["TCP"])
                self.assertEqual(self.door(), {"entry": change.get("tailscale_port", 0), "problem": ""})
                for host in OTHERS["Web"]:
                    self.assertEqual(self.served()["Web"][host], OTHERS["Web"][host])
                server.end()

    def test_a_new_name_and_someone_elses_entry_on_the_port(self):
        server = self.run_of(self.saved(tailscale_devices=True))
        self.rename()
        theirs = together(self.served(), entry(self.port, "http://127.0.0.1:3000", host="newname.tail0000.ts.net"))
        self.serves(theirs)
        self.switch(server, tailscale_devices=False)
        self.assertEqual((self.served(), self.changes(), self.door()["entry"]), (theirs, [on(self.port)], 0))

    def test_the_entry_does_not_lead_to_another_program(self):
        settings = self.saved(tailscale_devices=True)
        self.run_of(settings).end()
        self.flag("stopped")
        with socket.create_server(("127.0.0.1", self.port)):
            server = self.run_of(settings)
            self.assertEqual(self.door(), {"entry": self.port, "problem": "port"})
            self.flag("stopped", False)
            self.again(server)
            self.assertEqual((self.served(), self.door()), (OTHERS, {"entry": 0, "problem": "port"}))
            server.follow()
            self.assertEqual(self.changes(), [on(self.port), off(self.port)])
        server.follow()
        self.assertEqual(self.changes(), [on(self.port), off(self.port), on(self.port)])
        self.assertEqual(self.door(), {"entry": self.port, "problem": ""})

    def test_a_new_name_and_a_port_taken_on_this_pc(self):
        settings = self.saved(tailscale_devices=True)
        self.run_of(settings).end()
        self.rename()
        with socket.create_server(("127.0.0.1", self.port)):
            server = self.run_of(settings)                     # nothing is added that leads to the other program
            self.assertNotIn(on(self.port), self.changes()[1:])
            self.assertEqual(self.door(), {"entry": self.port, "problem": "port"})
            self.assertIn("did not take away", self.logged())
        server.follow()
        self.assertEqual((self.changes()[-1], self.door()), (on(self.port), {"entry": self.port, "problem": ""}))

    def test_tailscale_that_comes_later(self):
        self.flag("stopped")
        with mock.patch.object(talkback, "RETRY_SECONDS", 0.1), \
                mock.patch.object(talkback, "time", mock.Mock(wraps=time, sleep=lambda seconds: time.sleep(0.05))):
            settings = self.saved(tailscale_devices=True)
            server = talkback.DevicesServer(settings, None)
            server.start()
            self.addCleanup(end, server)
            self.assertTrue(until(lambda: self.ran().count("status --json") > 2), "it does not try again")
            self.assertEqual((self.changes(), self.door()), ([], None))
            self.flag("stopped", False)
            self.assertTrue(until(lambda: self.served() != OTHERS), "the entry did not appear")
            self.assertEqual(self.logged().count("waiting for Tailscale"), 1)
            settings.data["tailscale_devices"] = False
            self.assertTrue(until(lambda: self.door() == {"entry": 0, "problem": ""}))

    def test_switched_off_while_it_was_not_running_or_tailscale_was_stopped(self):
        self.run_of(self.saved(tailscale_devices=True)).end()
        self.run_of(self.saved()).end()
        self.assertEqual((self.served(), self.door()["entry"]), (OTHERS, 0))
        server = self.run_of(self.saved(tailscale_devices=True))
        self.flag("stopped")
        self.switch(server, tailscale_devices=False)
        self.assertEqual(self.door()["entry"], self.port)
        server = self.run_of(self.saved())
        self.assertEqual(self.door()["entry"], self.port)
        self.flag("stopped", False)
        self.again(server)
        self.assertEqual((self.served(), self.door()["entry"]), (OTHERS, 0))

    def test_another_port_moves_the_entry(self):
        server, moved, last = self.run_of(self.saved(tailscale_devices=True)), free_port(), free_port()
        self.switch(server, tailscale_port=moved)
        self.assertEqual(self.changes(), [on(self.port), off(self.port), on(moved)])
        self.assertEqual(self.served(), together(OTHERS, entry(moved, f"http://127.0.0.1:{moved}")))
        server.end()
        self.run_of(self.saved(tailscale_devices=True, tailscale_port=last))      # changed while it was not running
        self.assertEqual(self.served(), together(OTHERS, entry(last, f"http://127.0.0.1:{last}")))
        self.assertEqual(self.door()["entry"], last)

    def test_a_broken_settings_file_does_not_leave_the_entry_behind(self):
        self.run_of(self.saved(tailscale_devices=True)).end()
        broken = '{"tailscale_devices": true, "tailscale_port": '
        talkback.SETTINGS.write_text(broken, encoding="utf-8")
        settings = talkback.Settings()
        self.run_of(settings)
        self.assertEqual((self.dir / "settings.bad.json").read_text(encoding="utf-8"), broken)
        self.assertIs(settings["tailscale_devices"], False)
        self.assertEqual((self.served(), self.door()["entry"]), (OTHERS, 0))

    def test_a_broken_door_file_counts_as_the_present_port(self):
        for words in (b"", b"{", b"\xff", b"[]", b"null", b"{}", b'{"entry": "47810", "problem": ""}',
                      b'{"entry": true, "problem": ""}', b'{"entry": -1, "problem": ""}'):
            with self.subTest(words):
                self.serves(together(OTHERS, entry(self.port, f"http://127.0.0.1:{self.port}")))
                (self.dir / "door.json").write_bytes(words)
                self.run_of(self.saved())
                self.assertEqual((self.served(), self.door()), (OTHERS, {"entry": 0, "problem": ""}))

    def test_off_with_nothing_remembered_does_nothing(self):
        settings = self.saved()
        before = self.logged()
        for _ in range(2):
            self.run_of(settings).follow()
        self.assertEqual((self.ran(), self.door(), self.logged()), ([], None, before))

    def test_what_serve_status_says_of_a_port(self):
        for words, found in ((b"{}", ""), (b"null", ""), (b'{"TCP": null, "Web": null}', ""), (b"", None),
                             (b"rubbish", None), (b"[1]", None), (None, None),
                             (b'{"TCP": {"47810": {"HTTP": true}}}', "other")):
            with mock.patch.object(tailnet, "run", lambda *args: words):
                self.assertEqual(tailnet.entry_on(47810, FULL_NAME), found, words)

    def test_a_tailscale_that_hangs_delays_no_answer(self):
        self.flag("hangs")
        settings = self.saved()
        speaker = talkback.Speaker(settings)
        first = talkback.LocalServer(("127.0.0.1", self.first), talkback.make_handler(settings, speaker))
        serve(self, first)
        server = talkback.DevicesServer(settings, speaker)
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        talkback.SETTINGS.write_text(json.dumps({**saved, "tailscale_devices": True}), encoding="utf-8")
        following = threading.Thread(target=lambda: (server.follow(), server.follow_port(None)))
        start = time.monotonic()
        for path, body in (("/reload", b""), ("/say", b'{"text": "hello"}'), ("/reload", b"")):
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.first}{path}", body,
                                                          {"Content-Type": "application/json"}), timeout=3).close()
            if not following.ident:
                following.start()
                self.assertTrue(until(lambda: self.ran()), "Tailscale was not asked")
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(following.is_alive(), "the stand-in did not hang")
        following.join()

    def test_main_follows_the_file_after_a_reload(self):
        """The whole program but for its tray: on, moved to another port, off, each by /reload on the first server."""
        port, first, second = free_port(), free_port(), free_port()
        self.saved(port=port)

        def change(**values):
            saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
            talkback.SETTINGS.write_text(json.dumps({**saved, **values}), encoding="utf-8")
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/reload", b""), timeout=2).close()

        def tray(settings, speaker, server, wake):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            for thread in looping():
                self.addCleanup(end, thread)
            self.assertFalse(answers(first))
            change(tailscale_devices=True, tailscale_port=first)
            self.assertTrue(until(lambda: answers(first)), "it did not open")
            change(tailscale_port=second)
            self.assertTrue(until(lambda: answers(second) and not answers(first)), "it did not move")
            with socket.create_connection(("127.0.0.1", second)):        # someone is still connected
                change(tailscale_devices=False)
                self.assertTrue(until(lambda: "port %d closed" % second in self.logged()), "it did not close")
            self.assertTrue(until(lambda: self.door() == {"entry": 0, "problem": ""}), "the entry stayed")
            for freed in (first, second):
                talkback.LocalServer(("127.0.0.1", freed), None).server_close()
            ran.append(True)

        ran = []
        with mock.patch.object(talkback, "tray", tray), mock.patch.object(talkback, "keep_pythonw"), \
                mock.patch.object(talkback, "restore_lowered_sounds"), mock.patch.object(talkback, "preload_local"), \
                mock.patch.object(talkback.Speaker, "start"):
            talkback.main()
        self.assertEqual((ran, self.changes()), ([True], [on(first), off(first), on(second), off(second)]))

if __name__ == "__main__":
    unittest.main()
