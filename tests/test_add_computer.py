"""Add a computer: the dialog of four steps, each with a tick that comes by itself.

    python -m unittest discover -s tests -p test_add_computer.py

The window, the dialog and the files are the real ones; Tailscale is the stand-in of test_devices.py. No test makes a
sound, runs the real tailscale, leaves 127.0.0.1 or touches the clipboard of this PC.
"""
import json
import re
import time
import unittest
from unittest import mock

import test_devices_window
from test_devices import CANARY, FULL_NAME, LAPTOP, LAPTOP_ID, STATUS, Tailscale, device
from test_devices_window import ADD, NO_TAILSCALE
from test_setup import HAVE_CONSOLE, talkback
import tailnet

if HAVE_CONSOLE:
    import console

RUNS, STOPPED = "Tailscale runs on this PC", "Tailscale is not running on this PC"
INSTALL = "Install Tailscale on the other computer and sign in with the same account"
PASTE = "Copy the setup, then paste it to an AI agent on the other computer"
ASK, HEAR = "Ask that agent anything", "You hear its reply here"
DOWNLOAD = "https://tailscale.com/download"
TICK = "\u2713"


def with_peer(**changed):
    """Tailscale's real answer with something else said of the one other device."""
    (key, peer), = STATUS["Peer"].items()
    return json.dumps({**STATUS, "Peer": {key: {**peer, **changed}}})


class Steps:
    """What a test does with the dialog, for a class that has a Window."""

    tab = "General"

    def setUp(self):
        super().setUp()
        self.copied, self.dialog = [], None
        for patched in (mock.patch.object(console, "STEPS_EVERY", 100),
                        mock.patch.object(console.Console, "clipboard_clear", lambda window: self.copied.append("")),
                        mock.patch.object(console.Console, "clipboard_append",
                                          lambda window, words: self.copied.append(words)),
                        mock.patch.object(console.ComputerDialog, "wait_window")):      # the test goes on beside it
            patched.start()
            self.addCleanup(patched.stop)

    def holds(self, words):
        (self.dir / "devices.json").write_text(words if isinstance(words, str) else json.dumps(words), encoding="utf-8")

    def add(self):
        """Click Add a computer beside the heading."""
        self.press(ADD)
        self.dialog = self.window.adding
        return self.dialog

    def close(self):
        if self.window and self.window.adding:
            self.window.adding.destroy()               # its timer is its own to cancel
        super().close()

    def shut(self):
        self.dialog.destroy()
        self.window.update()
        self.assertIsNone(self.window.adding)

    def buttons(self):
        """Every button of the dialog by its words."""
        found, look = {}, [self.dialog]
        while look:
            widget = look.pop()
            look += widget.winfo_children()
            if widget.winfo_class() == "Button":
                found[widget.cget("text")] = widget
        return found

    def seen(self):
        """Each step as (its number or tick, its words, the small line, its button), and the button at the bottom."""
        *lines, bar = self.dialog.steps.winfo_children()
        steps = []
        for line in lines:
            dot = next(part for part in line.winfo_children() if part.winfo_class() == "Canvas")
            words = [label.cget("text") for part in line.winfo_children() if part.winfo_class() == "Frame"
                     for label in part.winfo_children()]
            steps.append((dot.itemcget(2, "text"), words[0], "".join(words[1:]),
                          "".join(part.cget("text") for part in line.winfo_children()
                                  if part.winfo_class() == "Button")))
        return steps, bar.winfo_children()[0].cget("text")

    def lines(self):
        """The lines on which the words of each step stand, and then those of its small line, as Tk breaks them."""
        self.window.update()
        found = []
        for line in self.dialog.steps.winfo_children()[:-1]:
            text = next(part for part in line.winfo_children() if part.winfo_class() == "Frame")
            pressed = [part for part in line.winfo_children() if part.winfo_class() == "Button"]
            for label in text.winfo_children():
                self.assertEqual(label.winfo_width(), label.winfo_reqwidth(), "cut off")
                for part in pressed:
                    self.assertLessEqual(text.winfo_x() + label.winfo_x() + label.winfo_width() + 16, part.winfo_x())
                # A canvas breaks a text as a label does, and tells where.
                canvas = console.tk.Canvas(self.dialog)
                item = canvas.create_text(0, 0, anchor="nw", text=label.cget("text"), font=label.cget("font"),
                                          width=label.cget("wraplength"))
                height = console.tkfont.Font(font=label.cget("font")).metrics("linespace")
                count = round(label.winfo_reqheight() / height)
                starts = [canvas.index(item, f"@0,{height * number + 1}") for number in range(count)] + [None]
                found.append([label.cget("text")[start:end].strip() for start, end in zip(starts, starts[1:])])
                canvas.destroy()
        return found

    def ticks(self):
        return "".join(step[0] for step in self.seen()[0])

    def stands_out(self):
        """The numbers of the steps that are not done and have the ring of the next one."""
        rings = [line.winfo_children()[0] for line in self.dialog.steps.winfo_children()[:-1]]
        return [ring.itemcget(2, "text") for ring in rings if ring.itemcget(2, "text") != TICK
                and ring.itemcget(1, "outline") == self.window.c["accent"]]

    def looks(self, times=2):
        """Let the dialog ask Tailscale so many times more, and hear the answers."""
        until = self.window.asked + times
        self.wait(lambda: self.window.answered >= until)


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class TheFourSteps(Steps, test_devices_window.Window):
    def test_the_other_computer_has_spoken_already(self):
        for removed in (False, True):
            with self.subTest(removed=removed):
                self.holds({LAPTOP_ID: device("travellaptop01", removed=removed)})
                self.open()
                self.add()
                self.looks()
                self.assertEqual(self.seen(), ([(TICK, RUNS, "studydesktop-01", ""), ("2", INSTALL, "", "Copy link"),
                                                ("3", PASTE, "", "Copy setup"), ("4", ASK, HEAR, "")], "Close"))
                self.assertEqual(self.stands_out(), ["2"])
                self.close()

    def test_no_word_stands_alone_on_a_line(self):
        install = ["Install Tailscale on the other computer and sign in with the", "same account"]
        with mock.patch.object(console, "STEPS_EVERY", 60000):
            for dark in (False, True):
                with self.subTest(dark=dark), mock.patch.object(console, "windows_is_dark", lambda: dark):
                    self.open()
                    self.add()
                    self.assertEqual(self.lines(), [[RUNS], ["studydesktop-01"], install, [PASTE], [ASK], [HEAR]])
                    self.buttons()["Copy setup"].invoke()
                    self.assertIn("Copied", self.buttons())
                    self.assertEqual(self.lines()[3], [PASTE])
                    # "<name> is" reaches the end of a line of 440 pixels, and of the room there is
                    for name in ("a" * 60, "a" * 63, "m" * 52, "w" * 63):
                        self.dialog.connected = name
                        self.dialog.draw()
                        for lines in self.lines():
                            self.assertTrue(len(lines) == 1 or " " in lines[-1], lines)
                    self.close()

    def test_the_other_computer_never_spoke(self):
        self.open()
        self.add()
        self.assertEqual((self.ticks(), self.stands_out()), (TICK + TICK + "34", ["3"]))

    def test_tailscale_is_installed_while_it_is_open(self):
        with mock.patch.object(tailnet, "command", lambda: None):
            window = self.open()
            self.assertEqual(self.panel(), NO_TAILSCALE)
            self.add()
            self.looks()
            self.assertEqual(self.seen()[0][0], ("1", STOPPED, "", "Get Tailscale"))
            self.assertEqual((self.stands_out(), self.seen()[0][2][3]), (["1"], ""), "there is no setup to copy yet")
            with mock.patch.object(console.webbrowser, "open") as opened:
                self.buttons()["Get Tailscale"].invoke()
            opened.assert_called_once_with(DOWNLOAD)
            self.assertFalse(self.on_file())
        self.wait(self.on_file)
        self.assertEqual(self.seen()[0][0], (TICK, RUNS, "studydesktop-01", ""))
        self.assertTrue(window.devices_switch.on)
        self.assertIn("Copy setup", self.buttons())

    def test_before_the_first_answer_step_1_says_nothing(self):
        self.says(json.dumps(STATUS), first="time.sleep(1)")
        self.open(answered=False)
        self.window.add_computer()
        self.dialog = self.window.adding
        self.assertEqual(self.seen()[0][0], ("1", RUNS, "", ""))
        self.wait(lambda: self.ticks().startswith(TICK))

    def test_closed_after_step_3_the_computer_comes_into_the_list(self):
        self.saved(tailscale_devices=True)
        window = self.open()
        with mock.patch.object(window, "report_callback_exception") as failed:
            self.add()
            self.buttons()["Copy setup"].invoke()
            self.shut()
            self.holds({LAPTOP_ID: device("travellaptop01")})
            window.watch()
            name, heard, button = self.panel()
            self.assertEqual((name, button), ("travellaptop01", "Remove"))
            self.assertTrue(heard.startswith("Last heard "))
            self.add()
            self.assertEqual(self.ticks(), TICK + "234")
            self.shut()
            asked = window.asked
            end = time.monotonic() + 0.5
            self.wait(lambda: time.monotonic() > end)
            self.assertEqual(window.asked, asked, "a closed dialog still looks")
        failed.assert_not_called()

    def test_a_computer_speaks_for_the_first_time(self):
        self.holds({"other": device("attic")})
        self.open()
        self.add()
        self.holds({"other": device("attic"), LAPTOP_ID: device("travellaptop01")})
        self.wait(lambda: self.ticks() == TICK + TICK + "3" + TICK)
        self.assertEqual(self.seen()[0][3], (TICK, ASK, "travellaptop01 is connected", ""))
        self.assertEqual((self.seen()[1], self.stands_out()), ("Close", ["3"]))
        self.buttons()["Copy setup"].invoke()
        self.assertEqual((self.ticks(), self.seen()[1]), (TICK * 4, "Done"))
        self.assertEqual(self.buttons()["Done"].cget("fg"), self.window.c["accent"])
        self.looks()
        self.assertEqual(self.ticks(), TICK * 4)
        self.buttons()["Done"].invoke()
        self.assertIsNone(self.window.adding)

    def test_step_2_comes_with_step_4_at_the_latest(self):
        self.says(json.dumps({**STATUS, "Peer": None}))
        self.open()
        self.add()
        self.looks()
        self.assertEqual(self.ticks(), TICK + "234")
        self.holds({LAPTOP_ID: device("travellaptop01")})
        self.wait(lambda: self.ticks() == TICK + TICK + "3" + TICK)

    def test_a_list_that_cannot_be_read_at_first(self):
        self.holds("{")
        self.open()
        self.add()
        self.looks()
        self.assertEqual(self.ticks(), TICK + "234")
        self.holds({LAPTOP_ID: device("travellaptop01")})
        self.looks()
        self.assertEqual(self.ticks(), TICK + "234", "it spoke before")

    def test_step_3_first(self):
        self.saved(tailscale_port=47991)
        self.holds({LAPTOP_ID: device("travellaptop01")})
        self.open()
        self.add()
        self.buttons()["Copy setup"].invoke()
        self.assertEqual((self.ticks(), self.stands_out()), (TICK + "2" + TICK + "4", ["2"]))
        self.buttons()["Copied"].invoke()
        self.buttons()["Copy link"].invoke()
        self.assertEqual(self.copied, ["", console.setup_text(FULL_NAME, 47991)] * 2 + ["", DOWNLOAD])
        text, address = self.copied[1], f"http://{FULL_NAME}:47991"
        self.assertIn(address + "/send.py", text.splitlines())
        self.assertIn('"Tailscale devices" switched on in the tab General of its setup window', text)
        self.assertEqual([json.loads(line) for line in text.splitlines() if line.startswith("{")],
                         [{"address": address}])
        self.assertEqual(set(re.findall(r"http://[^/\s\"]+", text)), {address})
        self.assertNotRegex(text, r"\d+\.\d+\.\d+\.\d+|\.:")
        for words in ("Python 3", ".talkback", "talkback.log", "Tailscale devices", "--text", console.AGENT_GUIDE):
            self.assertIn(words, text)

    def test_only_a_computer_of_this_account_counts(self):
        self.open()
        for changed, ticks in (({"OS": "iOS"}, "2"), ({"OS": "android"}, "2"), ({"UserID": 7}, "2"),
                               ({"Tags": ["tag:server"]}, "2"), ({"OS": "macOS"}, TICK), ({"OS": "linux"}, TICK)):
            with self.subTest(changed):
                self.says(with_peer(**changed))
                self.window.ask_tailnet()
                self.wait(lambda: self.window.answered == self.window.asked)
                self.add()
                self.looks(1)
                self.assertEqual(self.ticks(), TICK + ticks + "34")
                self.shut()

    def test_a_slow_tailscale_holds_nothing_up(self):
        self.open()
        self.says(json.dumps(STATUS), first="time.sleep(4)")
        asked, start = self.window.asked, time.monotonic()
        self.add()
        self.window.update()
        self.assertLess(time.monotonic() - start, 1)
        self.wait(lambda: time.monotonic() - start > 1.5)
        self.assertEqual(self.window.asked, asked + 1, "a second question while one is open")
        start = time.monotonic()
        self.shut()
        self.assertLess(time.monotonic() - start, 1)


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class TheSwitchGoesOn(Steps, test_devices_window.Window):
    def test_once_for_each_opening(self):
        for on in (False, True):
            with self.subTest(on=on):
                self.saved(tailscale_devices=on)
                self.reloads.clear()
                window = self.open()
                self.add()
                self.wait(self.on_file)
                self.looks()
                self.assertEqual((window.devices_switch.on, self.reloads), (True, [] if on else [self.port]))
                self.saved(tailscale_devices=False)          # the program, for a broken devices.json
                window.stamp = 0                             # the file's time can be the same within a tick
                window.watch()
                self.looks(3)
                self.assertEqual((window.devices_switch.on, self.on_file()), (False, False))
                self.shut()
                self.add()
                self.wait(self.on_file)
                self.close()

    def test_a_switch_the_window_still_remembers_as_on(self):
        self.saved(tailscale_devices=True)
        window = self.open()
        self.saved(tailscale_devices=False)
        window.stamp = 0
        self.add()
        self.wait(self.on_file)

    def test_a_click_that_came_to_nothing_is_made_again(self):
        window, found = self.open(), tailnet.status()
        answers = [None]              # until it was seen here: one update() of a busy window can bring several answers
        with mock.patch.object(tailnet, "status", lambda: answers[-1]):
            self.add()
            self.wait(lambda: not window.devices_click)
            self.assertEqual((window.tailnet, self.on_file()), (None, False))
            answers.append(found)
            self.wait(self.on_file)
        self.assertTrue(window.devices_switch.on and self.dialog.winfo_exists())


class WhatIsAComputer(Tailscale):
    def test_an_odd_device_shuts_nobody_out(self):
        peers = tailnet.status().peers
        self.assertEqual(tailnet.status().computers, {LAPTOP_ID})
        for changed in ({"OS": None}, {"OS": 5}, {"OS": ["linux"]}, {"UserID": None}, {"UserID": {}}, {"Tags": 1}):
            self.says(with_peer(**changed))
            found = tailnet.status()
            self.assertEqual((found.peers, found.computers), (peers, frozenset()), changed)
        self.says(with_peer(ID=["x"]))
        self.assertEqual((tailnet.status().peers[LAPTOP][1], tailnet.status().computers), ("travellaptop01", set()))
        (key, peer), = STATUS["Peer"].items()
        bare = {name: value for name, value in peer.items() if name not in ("OS", "UserID", "Tags")}
        self.says(json.dumps({**STATUS, "Peer": {key: bare}}))
        self.assertEqual((tailnet.status().peers, tailnet.status().computers), (peers, frozenset()))


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class FromTheOtherComputer(Steps, test_devices_window.FromTheOtherComputerToTheSpeaker):
    test_switch_on_hear_the_laptop_remove_it_and_allow_it = None      # it runs in its own file

    def test_its_first_reply_ticks_the_last_step(self):
        self.open()
        self.add()
        self.wait(lambda: test_devices_window.answers(self.second))
        self.buttons()["Copy setup"].invoke()
        self.assertEqual((self.ticks(), self.seen()[1]), (TICK * 3 + "4", "Close"))
        self.assertEqual(self.fetched(), 200)
        self.looks()
        self.assertEqual(self.ticks(), TICK * 3 + "4", "send.py was only fetched")
        self.hook(self.sender, self.other / "shop", CANARY)
        self.wait(lambda: self.seen()[1] == "Done")
        self.assertEqual(self.seen()[0][3], (TICK, ASK, "travellaptop01 is connected", ""))
        self.wait(lambda: self.spoken)
        self.assertEqual(self.spoken[0][0], "shop. " + CANARY)


if __name__ == "__main__":
    unittest.main()
