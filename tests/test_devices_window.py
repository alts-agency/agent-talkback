"""Tailscale devices in the setup window: the row that switches them on, the row of each device, and the whole way
from an agent on the other computer to the speaker.

    python -m unittest discover -s tests -p test_devices_window.py

A file of its own beside test_devices.py: tests that open a window run one after another, and the rest need not wait.
No test makes a sound, runs the real tailscale or leaves 127.0.0.1.
"""
import contextlib
import datetime
import gc
import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from serving import serve
from test_devices import BROKEN, CANARY, FULL_NAME, LAPTOP, LAPTOP_ID, LOGIN, STATUS, Tailscale, answers, device, \
    free_port, until
from test_devices_entry import KeepsEntries, OTHERS
from test_setup import HAVE_CONSOLE, ROOT, end, talkback
import tailnet

if HAVE_CONSOLE:
    import console
    RELOAD_RUNNING = console.reload_running

NOT_RUNNING = "Tailscale is not running on this PC. Install it and sign in, then switch this on."
NO_TAILSCALE = [NOT_RUNNING, "Get Tailscale"]
ADD = "+  Add a computer"
SHUT = "Your other computers cannot reach this PC yet. talkback.log says why."


def inside(widget):
    """The widget and all in it."""
    return [widget] + [found for child in widget.winfo_children() for found in inside(child)]


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class Window(Tailscale):
    """A real window with the stand-in for tailscale. Nothing here answers /reload but `reloads`."""

    tab = None                                 # the one a test clicks after opening; None leaves the first

    def setUp(self):
        self.addCleanup(gc.collect)            # last, on Tk's thread: elsewhere a collection of the window ends the run
        super().setUp()
        self.port, self.window = free_port(), None
        self.saved()
        self.reloads = []
        for patched in (mock.patch.object(talkback, "close_older", lambda port: None),
                        mock.patch.object(console, "program_state", lambda port: None),
                        mock.patch.object(console, "reload_running", lambda port: self.reloads.append(port) or True)):
            patched.start()
            self.addCleanup(patched.stop)

    def saved(self, **data):
        self.settings({"version": 7, "sources": talkback.SOURCES, "port": self.port, **data})

    def on_file(self):
        return json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))["tailscale_devices"]

    def open(self, answered=True):
        self.window = console.Console()
        self.addCleanup(self.close)
        if answered:
            self.wait(lambda: self.window.answered)
        if self.tab:
            self.show(self.tab)
        return self.window

    def show(self, name):
        """A click on a tab."""
        self.window.update()
        self.window.tabs[name].event_generate("<Button-1>", x=5, y=5)
        self.window.update()

    def close(self):
        if self.window:
            for after_id in self.window.tk.call("after", "info"):
                self.window.after_cancel(after_id)
            self.window.destroy()
            self.window = None

    def wait(self, happened, seconds=8):
        """Let the window work until it happened."""
        def looked():
            self.window.update()
            return happened()
        self.assertTrue(until(looked, seconds), "it did not happen")

    def click(self, widget=None):
        """A click on the switch, handled once Tailscale answered."""
        (widget or self.window.devices_switch).event_generate("<Button-1>", x=5, y=5)
        self.wait(lambda: not self.window.devices_click)

    def panel(self):
        """What stands under the switch: the words of each line or row, then its button; [] while nothing does."""
        if not self.window.devices_panel.winfo_manager():
            return []
        return [part.cget("text") for line in self.window.devices_panel.winfo_children()
                for kind in ("Label", "Button") for part in inside(line) if part.winfo_class() == kind]

    def button(self, words, under=None):
        """The one button with these words on General, or in the row with this name."""
        parts = inside(self.window.pages["General"])
        if under:
            name = next(part for part in parts if part.winfo_class() == "Label" and part.cget("text") == under)
            parts = inside(name.master.master)
        found, = [part for part in parts if part.winfo_class() == "Button" and part.cget("text") == words]
        return found

    def press(self, words, under=None):
        """A real click on it."""
        found = self.button(words, under)
        self.window.update()
        for event in ("<Enter>", "<ButtonPress-1>", "<ButtonRelease-1>"):
            found.event_generate(event, x=5, y=5)

    def door(self, words):
        (self.dir / "door.json").write_text(words, encoding="utf-8")


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class TheRowInTheWindow(Window):
    tab = "General"

    def test_a_click_switches_on_and_the_next_one_off(self):
        window = self.open()
        closed = window.body.winfo_reqheight()
        self.assertEqual((self.panel(), window.devices_switch.on, self.on_file()),
                         ([], False, False))
        self.click()
        self.wait(lambda: self.reloads == [self.port])
        self.assertEqual((self.panel(), window.devices_switch.on, self.on_file()),
                         ([], True, True))
        self.assertEqual(window.body.winfo_reqheight(), closed)
        self.click()
        self.wait(lambda: self.reloads == [self.port] * 2)
        self.assertEqual((self.panel(), window.devices_switch.on, self.on_file()),
                         ([], False, False))
        window.update()
        self.assertEqual(window.body.winfo_reqheight(), closed)
        self.assertEqual(set(self.ran()), {"status --json"}, "the window may only ask")

    def test_without_tailscale_it_stays_off_and_says_why_until_tailscale_runs(self):
        stopped, signed_out = (json.dumps({**STATUS, "BackendState": state}) for state in ("Stopped", "NeedsLogin"))
        cases = {"not installed": lambda: mock.patch.object(tailnet, "command", lambda: None),
                 "stopped": lambda: self.says(stopped), "signed out": lambda: self.says(signed_out),
                 "too slow": lambda: (self.says(json.dumps(STATUS), first="time.sleep(3)"),
                                      mock.patch.object(tailnet, "ANSWER_SECONDS", 0.5))[1]}
        for name, make in cases.items():
            with self.subTest(name), make() or contextlib.nullcontext():
                window = self.open()
                before = talkback.SETTINGS.read_bytes()
                self.assertEqual(self.panel(), NO_TAILSCALE)
                self.click()
                self.assertEqual((self.panel(), window.devices_switch.on), (NO_TAILSCALE, False))
                self.assertEqual((talkback.SETTINGS.read_bytes(), self.reloads), (before, []))
                self.assertEqual(self.logged(), "")
                with mock.patch.object(console.webbrowser, "open") as opened:
                    self.press("Get Tailscale")
                opened.assert_called_once_with("https://tailscale.com/download")
            self.says(json.dumps(STATUS))
            self.click()
            self.assertEqual((self.panel(), self.on_file()), ([], True))
            self.close()
            self.saved()
            self.reloads.clear()

    def test_tailscale_stops_while_it_is_on(self):
        self.saved(tailscale_devices=True)
        window = self.open()
        self.assertEqual(self.panel(), [])
        self.says("")
        window.ask_tailnet()
        self.wait(lambda: window.answered == window.asked)
        self.assertEqual((self.panel(), window.devices_switch.on), (NO_TAILSCALE, True))
        self.click()
        self.assertEqual((window.devices_switch.on, self.on_file()), (False, False))
        self.assertEqual(self.panel(), NO_TAILSCALE)

    def test_add_a_computer_stands_beside_the_heading_whatever_tailscale_says(self):
        running = tailnet.status()
        with mock.patch.object(console, "TAILNET_EVERY", 60000), \
                mock.patch.object(console.ComputerDialog, "wait_window"):      # the test goes on beside it
            for says, found in (("no answer yet", ()), ("missing", (None,)), ("running", (running,))):
                with self.subTest(says):
                    window = self.open(answered=False)
                    window.asked += 1                      # the answer that is on its way is an older one from now on
                    for answer in found:
                        window.tailnet_answered(window.asked, answer)
                    window.update()
                    add = self.button(ADD)
                    heading = next(part for part in inside(window.pages["General"]) if part.winfo_class() == "Label"
                                   and part.cget("text") == "Your other computers")
                    self.assertIs(add.master, heading.master.master)
                    self.assertGreater(add.winfo_rootx(), heading.winfo_rootx() + heading.winfo_width())
                    self.assertEqual(self.panel(), NO_TAILSCALE if says == "missing" else [])
                    with mock.patch.object(tailnet, "status", lambda: found[0] if found else running):
                        self.press(ADD)
                        self.assertEqual(window.adding.title(), "Add a computer")
                        window.adding.destroy()
                    self.close()

    def test_it_asks_again_by_itself(self):
        with mock.patch.object(console, "TAILNET_EVERY", 200), mock.patch.object(tailnet, "status", lambda: None):
            window = self.open()
            self.wait(lambda: window.answered >= 3)

    def test_a_shut_door_is_said_and_goes_by_itself(self):
        self.saved(tailscale_devices=True)
        window = self.open()
        for problem in ("port", "used", "failed"):
            self.door(json.dumps({"entry": 0, "problem": problem}))
            window.watch()
            self.assertEqual(self.panel(), [SHUT], problem)
            drawn = window.devices_panel.winfo_children()
            window.watch()
            self.assertEqual(window.devices_panel.winfo_children(), drawn, "drawn again for nothing")
            self.door('{"entry": 47810, "problem": ""}')
            window.watch()
            self.assertEqual(self.panel(), [])
        for broken in ("", "[]", "null", '{"problem": ["port"]}', '{"entry": 1}', '{"problem": "po'):
            self.door(broken)
            window.watch()
            self.assertEqual(self.panel(), [], broken)
        (self.dir / "door.json").write_bytes(b"\xff\xfe")
        window.watch()
        self.assertEqual(self.panel(), [])

    def test_it_follows_the_file(self):
        window = self.open()
        self.saved(tailscale_devices=True)
        window.stamp = 0                       # the file's time can be the same within a tick
        window.watch()
        self.assertEqual((self.panel(), window.devices_switch.on), ([], True))

    def test_an_older_answer_does_not_replace_a_newer_one(self):
        window = self.open()
        running, window.asked = window.tailnet, window.asked + 2
        window.tailnet_answered(window.asked, running)
        window.tailnet_answered(window.asked - 1, None)
        self.assertEqual((window.tailnet, self.panel()), (running, []))

    def test_a_slow_tailscale_holds_nothing_up(self):
        self.says(json.dumps(STATUS), first="time.sleep(4)")
        start = time.monotonic()
        window = self.open(answered=False)
        window.update()
        self.assertEqual((window.answered, self.panel(), window.devices_switch.on), (0, [], False))
        self.show("Playback")
        window.voice_switch.event_generate("<Button-1>", x=5, y=5)
        self.show("General")
        window.devices_switch.event_generate("<Button-1>", x=5, y=5)
        window.devices_switch.event_generate("<Button-1>", x=5, y=5)
        window.update()
        self.assertFalse(json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))["enabled"])
        self.assertEqual((window.answered, window.asked), (0, 2), "one question for a click that waits")
        self.assertLess(time.monotonic() - start, 4)
        results = window.results
        self.close()
        self.assertTrue(until(lambda: results.qsize() >= 2, 8), "the answers came after the window was closed")
        self.assertFalse(self.on_file())


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class TheDevicesInThePanel(Window):
    tab = "General"

    def holds(self, words):
        (self.dir / "devices.json").write_text(words if isinstance(words, str) else json.dumps(words), encoding="utf-8")

    def on_day(self, *day):
        date = mock.Mock(wraps=datetime.date, today=lambda: datetime.date(*day))
        return mock.patch.object(console, "datetime", mock.Mock(wraps=datetime, date=date))

    def test_the_days_and_midnight(self):
        self.saved(tailscale_devices=True)
        self.holds({"c": device("attic", "2026-12-03 23:59:59"), "a": device("desk", "2026-12-24 00:00:00"),
                    "b": device("laptop", "2026-12-23 23:59:59"), "d": device("old", "2025-12-24 10:00:00"),
                    "e": device("gone", "2026-12-24 08:00:00", removed=True)})
        with self.on_day(2026, 12, 24):
            window = self.open()
            self.assertEqual(self.panel(), ["gone", "Removed", "Allow", "desk", "Last heard today", "Remove",
                                            "laptop", "Last heard yesterday", "Remove",
                                            "attic", "Last heard 3 December", "Remove",
                                            "old", "Last heard 24 December 2025", "Remove"])
            drawn = window.devices_panel.winfo_children()
            window.watch()
            self.assertEqual(window.devices_panel.winfo_children(), drawn, "drawn again for nothing")
        with self.on_day(2026, 12, 25):
            window.watch()
            self.assertEqual(self.panel()[3:9], ["desk", "Last heard yesterday", "Remove",
                                                 "laptop", "Last heard 23 December", "Remove"])

    def test_a_real_click_changes_only_that_device(self):
        self.saved(tailscale_devices=True)
        self.holds({"a": device("desk"), "b": device("laptop", "2026-12-23 09:00:00")})
        with self.on_day(2026, 12, 24):
            window = self.open()
            self.holds({"a": device("desk"), "b": device("laptop"), "c": device("new")})       # the program, meanwhile
            for removed, words in ((True, ["laptop", "Removed", "Allow"]),
                                   (False, ["laptop", "Last heard today", "Remove"])):
                self.press("Remove" if removed else "Allow", under="laptop")
                self.assertEqual(self.panel()[3:6], words)
                drawn = window.devices_panel.winfo_children()
                window.watch()
                self.assertEqual(window.devices_panel.winfo_children(), drawn, "drawn again for nothing")
                self.assertEqual(json.loads((self.dir / "devices.json").read_text(encoding="utf-8")),
                                 {"a": device("desk"), "b": device("laptop", removed=removed), "c": device("new")})
        self.assertEqual(self.reloads, [])

    def test_the_longest_name_leaves_room_for_its_button(self):
        self.saved(tailscale_devices=True)
        names = [letter * talkback.MAX_NAME for letter in "iamw"]
        self.holds({name: device(name, removed=name[0] == "a") for name in names})
        window = self.open()
        self.assertEqual(len(self.panel()), 12)
        self.assertEqual(self.panel()[0], names[0])
        for part in inside(window.devices_panel):
            if part.winfo_class() in ("Label", "Button"):
                self.assertEqual(part.winfo_width(), part.winfo_reqwidth(), "cut off")
                self.assertLessEqual(part.winfo_rootx() + part.winfo_width(),
                                     window.devices_switch.winfo_rootx() + window.devices_switch.winfo_width())

    def test_no_device_rows_without_a_list_or_with_the_switch_off(self):
        self.saved(tailscale_devices=True)
        window = self.open()
        self.assertEqual(self.panel(), [])
        self.assertFalse((self.dir / "devices.json").exists())
        self.holds(BROKEN)
        window.remove_device(LAPTOP_ID, True)
        window.watch()
        self.assertEqual(self.panel(), [])
        self.assertEqual((self.dir / "devices.json").read_text(encoding="utf-8"), BROKEN, "the window changed it")
        self.assertTrue(self.on_file())
        self.holds({"a": device()})
        self.click()
        self.assertEqual(self.panel(), [])


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class FromTheOtherComputerToTheSpeaker(KeepsEntries, Window):
    """The user's way, with the real window, both servers, the queue and a copy of send.py as a hook. Tailscale is played
    by a stand-in for its program and a small server that passes a request on as `tailscale serve` does."""

    tab = "General"

    def setUp(self):
        super().setUp()
        self.keep_entries(OTHERS)
        self.second = free_port()
        self.saved(tailscale_port=self.second)
        shutil.copy(ROOT / "send.py", self.dir)
        self.config = talkback.Settings()
        self.spoken, self.answers = [], []
        self.speaker = talkback.Speaker(self.config)

        @contextlib.contextmanager
        def speech(text, entry, request, *args):
            yield lambda stop, volume, heard: self.spoken.append((text, request["voice"])) or heard() or "ended"

        for patched in (mock.patch.object(talkback, "speech", speech), mock.patch.object(talkback, "_com_init"),
                        mock.patch.object(talkback, "audio_sessions", lambda: []),
                        mock.patch.object(console, "reload_running", RELOAD_RUNNING)):
            patched.start()
            self.addCleanup(patched.stop)
        self.serve(talkback.LocalServer(("127.0.0.1", self.port), talkback.make_handler(self.config, self.speaker)))
        self.speaker.start()
        self.addCleanup(end, self.speaker)
        door_keeper = talkback.DevicesServer(self.config, self.speaker)
        door_keeper.start()
        self.addCleanup(end, door_keeper)
        self.other = self.dir / "other computer"
        self.sender = self.other / ".talkback"
        self.sender.mkdir(parents=True)
        shutil.copy(ROOT / "send.py", self.sender)
        relay = self.serve(ThreadingHTTPServer(("127.0.0.1", 0), self.tailscale_serve()))
        (self.sender / "settings.json").write_text(
            json.dumps({"address": f"http://127.0.0.1:{relay.server_address[1]}"}), encoding="utf-8")
        self.relay = relay.server_address[1]

    def serve(self, server):
        return serve(self, server)

    def tailscale_serve(test):
        class Relay(BaseHTTPRequestHandler):
            def pass_on(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                there = http.client.HTTPConnection("127.0.0.1", test.second, timeout=5)
                there.request(self.command, self.path, body, {
                    "Content-Type": self.headers.get("Content-Type") or "", "Host": f"{FULL_NAME}:{test.second}",
                    "Tailscale-User-Login": LOGIN, "X-Forwarded-For": LAPTOP})
                answer = there.getresponse()
                test.answers.append(answer.status)
                self.send_response(answer.status)
                self.end_headers()
                self.wfile.write(answer.read())
            do_GET = do_POST = pass_on

            def log_message(self, *args):
                pass
        return Relay

    def hook(self, program, folder, text):
        """An agent's turn ends in this folder: its hook runs send.py."""
        folder.mkdir(exist_ok=True)
        env = {key: value for key, value in os.environ.items() if key != "TALKBACK_QUIET"}
        ran = subprocess.run([sys.executable, str(program / "send.py"), "--source", "claude"], capture_output=True,
                             input=json.dumps({"session_id": "s1", "last_assistant_message": text}).encode("utf-8"),
                             env={**env, "CLAUDE_PROJECT_DIR": str(folder)}, timeout=30)
        self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, b"", b""))

    def fetched(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.relay}/send.py", timeout=5) as answer:
                return answer.status
        except urllib.error.HTTPError as refused:
            refused.close()
            return refused.code

    def talkers_on_file(self):
        """Read only. talkback.Settings() saves what it read, and so can undo what the speaker writes meanwhile."""
        return json.loads(talkback._once_free(talkback.SETTINGS.read_bytes))["talkers"]

    def device_row(self):
        self.window.watch()
        return self.panel()

    def test_switch_on_hear_the_laptop_remove_it_and_allow_it(self):
        shop, heard, removed = self.other / "shop", ["travellaptop01", "Last heard today", "Remove"], \
            ["travellaptop01", "Removed", "Allow"]
        window = self.open()
        self.assertEqual(self.panel(), [])
        self.click()
        self.wait(lambda: answers(self.second))
        self.assertEqual(self.device_row(), [])
        self.assertFalse((self.dir / "devices.json").exists())

        self.hook(self.sender, shop, CANARY)
        self.wait(lambda: self.spoken and "devices.json" in os.listdir(self.dir) and "spoke whole" in self.logged())
        shop_id = json.loads((shop / ".talkback.json").read_text(encoding="utf-8"))["id"]
        self.wait(lambda: shop_id in self.talkers_on_file())
        settings = talkback.Settings()
        text, voice = self.spoken[0]
        self.assertEqual(text, "shop. " + CANARY)
        self.assertEqual(settings["talkers"][shop_id]["given"], {"phonon": {"Phonon 31M": voice}})
        row = next(row for row in console.talker_rows(settings) if row["id"] == shop_id)
        self.assertEqual((row["folder"], row["choice"]["voice"]), ("other computer/shop", voice))
        self.wait(lambda: self.device_row() == heard)
        self.assertIn("claude on travellaptop01: spoke", self.logged())

        self.press("Remove")
        self.assertEqual(self.device_row(), removed)
        self.answers.clear()
        self.hook(self.sender, shop, CANARY)
        self.assertEqual((self.answers, self.speaker.items.qsize()), ([403], 0))
        self.assertEqual(self.fetched(), 403)
        self.hook(self.dir, self.dir / "here", "A local reply is spoken as before.")
        self.wait(lambda: len(self.spoken) > 1)
        self.assertEqual(self.spoken[1][0], "here. A local reply is spoken as before.")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/status", timeout=5) as status:
            self.assertNotIn(b"travellaptop01", status.read())
        self.assertEqual(self.device_row(), removed)

        self.press("Allow")
        self.assertEqual(self.device_row(), heard)
        self.hook(self.sender, shop, CANARY)
        self.wait(lambda: len(self.spoken) > 2)
        self.assertEqual((self.spoken[2], self.fetched()), ((text, voice), 200))

        self.press("Remove")
        (self.dir / "devices.json").write_text(BROKEN, encoding="utf-8")
        self.answers.clear()
        self.hook(self.sender, shop, CANARY)
        self.assertEqual((self.answers, self.speaker.items.qsize()), ([403], 0))
        self.wait(lambda: not answers(self.second))
        self.assertEqual((self.dir / "devices.bad.json").read_text(encoding="utf-8"), BROKEN)
        self.assertIs(self.on_file(), False)
        window.stamp = 0                       # the file's time can be the same within a tick
        window.watch()
        self.assertEqual((self.panel(), window.devices_switch.on), ([], False))
        self.assertTrue(window.status.winfo_exists() and not window.bottom.winfo_manager(), "the window shows a problem")
        self.hook(self.dir, self.dir / "here", "A local reply is still spoken.")
        self.wait(lambda: len(self.spoken) > 3)
        self.wait(lambda: self.served() == OTHERS)

        self.click()                           # the user switches it on again: an empty list
        self.wait(lambda: answers(self.second))
        self.assertEqual(self.device_row(), [])
        self.assertEqual(self.logged().count("could not be read"), 1)
        for word in ("canary", "purple", "submarine", "Error"):
            self.assertNotIn(word, self.logged())


if __name__ == "__main__":
    unittest.main()
