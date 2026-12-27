"""Hold replies and Skip summaries in the setup window: the row, the tray and the program agree whichever was used, and
all of both as their user meets them, from an agent's hook to the voice.

    python -m unittest discover -s tests -p test_hold_window.py

The window, the server, the queue, the menu and send.py are the real ones; pystray's icon and the synthesis stand in.
No test makes a sound, calls a provider, runs tailscale or leaves 127.0.0.1.
"""
import gc
import json
import shutil
import threading
import time
import unittest
import urllib.request
from unittest import mock

import test_devices_window
from test_hold import ALL_SIX
from test_priority import CANARY, asking, finished, said
from test_setup import HAVE_CONSOLE, ROOT
from test_skip_summaries import AUDIT, PASS
from test_sources import HAVE_TRAY, talkback
from test_tray import BARS, TIP, Tray
import tailnet

if HAVE_CONSOLE:
    import console

PARKS = ""                  # no line while replies are spoken
WAITS = "Replies wait here. Switch this off to hear them one after another."
NOTHING_KEPT = "Talkback Voice is off, so nothing is kept."
SKIPS = "Hear only what an agent needs from you, or that it is done."


@unittest.skipUnless(HAVE_CONSOLE and HAVE_TRAY, "the console needs tkinter, the tray pystray")
class HoldWindow(Tray):
    """The real window beside the tray of test_tray, both on the port of its server."""

    open, show, close, wait = (getattr(test_devices_window.Window, name) for name in ("open", "show", "close", "wait"))
    tab = "Playback"
    hook = test_devices_window.FromTheOtherComputerToTheSpeaker.hook

    def setUp(self):
        self.addCleanup(gc.collect)            # last, on Tk's thread: elsewhere a collection of the window ends the run
        self.window = None
        for patched in (mock.patch.object(tailnet, "command", lambda: None),
                        mock.patch.object(talkback, "close_older", lambda port: None)):
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        self.config["port"] = int(self.url.rpartition(":")[2])

    def press(self, switch):
        """A click on a switch of the window, and what the program made of it."""
        switch.event_generate("<Button-1>", x=5, y=5)
        self.told()

    def told(self):
        self.wait(lambda: not self.window.untold)

    def look(self):
        """One round of watch(), which books no second row of rounds beside the window's own."""
        with mock.patch.object(self.window, "after"):
            self.window.watch()

    def row(self):
        """(the words under Hold replies, whether its switch is on, whether it is grey)."""
        switch = self.window.hold_switch
        self.assertEqual(bool(switch.master.note.winfo_manager()), bool(switch.master.note.cget("text")), "a gap")
        return switch.master.note.cget("text"), switch.on, switch.faded

    def all_speak(self):
        self.shows_speaking()
        self.assertEqual((self.row(), self.window.voice_switch.on), ((PARKS, False, False), True))

    def all_hold(self, words="nothing waits"):
        self.shows(BARS, TIP + words)
        self.assertEqual((self.row(), self.window.voice_switch.on), ((WAITS, True, False), True))

    def all_off(self):
        self.shows_off()
        self.assertEqual((self.row(), self.window.voice_switch.on), ((NOTHING_KEPT, False, True), False))

    def status(self):
        return console.program_state(self.config["port"])

    def nothing_runs(self):
        """The window looks for the program on a port where nobody answers, and gives up after 0.2 s in place of its 1 s:
        Windows takes two to say that nobody is there, so either way it is the window that ends the wait."""
        self.config["port"] = test_devices_window.free_port()
        urlopen = urllib.request.urlopen
        impatient = mock.patch.object(urllib.request, "urlopen", lambda request, timeout: urlopen(request, timeout=0.2))
        impatient.start()
        self.addCleanup(impatient.stop)


class Row(HoldWindow):
    def test_it_stands_between_talkback_voice_and_skip_summaries(self):
        rows = [row for row in self.open().voice_switch.master.master.pack_slaves() if hasattr(row, "note")]
        titles = [row.note.master.winfo_children()[0].cget("text") for row in rows]
        self.assertEqual(titles, ["Talkback Voice", "Hold replies", "Skip summaries"])

    def test_a_click_holds_and_the_next_one_plays(self):
        window = self.open()
        self.all_speak()
        window.hold_switch.event_generate("<Button-1>", x=5, y=5)
        self.assertEqual((self.row(), self.saved()["hold"]), ((WAITS, True, False), True))      # at once
        self.told()
        self.assertEqual(self.status(), {"enabled": True, "hold": True})
        self.all_hold()
        self.post(finished("shop"), "shop")
        self.all_hold("1 reply waits")
        self.press(window.hold_switch)
        self.assertFalse(self.saved()["hold"])
        self.all_speak()
        self.hears(said("shop"))

    def test_it_follows_the_tray_the_menu_and_the_server_within_one_round(self):
        window = self.open()
        changes = {"click": self.click, "menu": lambda: self.choose("Hold replies"),
                   "/hold": lambda: self.switch(not self.config["hold"])}
        for name, change in changes.items():
            with self.subTest(name):
                change()
                self.look()
                self.all_hold()
                change()
                self.look()
                self.all_speak()
        self.click()
        for name, turn in {"menu": lambda on: self.choose("Agent Talkback"),
                           "/enabled": lambda on: self.ask("/enabled", {"enabled": on})}.items():
            with self.subTest(name):
                turn(False)
                self.look()
                self.all_off()
                turn(True)
                self.look()
                self.all_speak()
                self.click()

    def test_a_round_asks_the_program_once(self):
        window = self.open()
        with mock.patch.object(console, "program_state", side_effect=console.program_state) as asked:
            self.look()
            window.stamp = 0                                   # and once when the file changed too
            self.look()
        self.assertEqual(asked.call_count, 2)

    def test_it_opens_on_what_the_program_does(self):
        self.click()
        self.open()
        self.all_hold()

    def test_talkback_voice_off_throws_away_what_was_parked(self):
        window = self.open()
        self.three()
        self.look()
        self.all_hold("3 replies wait")
        window.voice_switch.event_generate("<Button-1>", x=5, y=5)
        self.assertEqual(self.row(), (NOTHING_KEPT, False, True))                               # at once
        self.told()
        self.all_off()
        before = talkback.SETTINGS.read_bytes()
        self.press(window.hold_switch)
        self.assertEqual((talkback.SETTINGS.read_bytes(), self.status()), (before, {"enabled": False, "hold": False}))
        self.all_off()
        self.press(window.voice_switch)
        self.all_speak()
        self.post(finished("four"), "four")
        self.hears(said("four"))

    def test_a_save_before_the_next_round_leaves_hold_as_the_tray_set_it(self):
        window, on_file = self.open(), []
        reload_running = console.reload_running

        def reload(port):
            on_file.append(self.saved()["hold"])               # as the window wrote it, before the program does
            return reload_running(port)
        with mock.patch.object(console, "reload_running", reload):
            for held in (True, False):
                self.click()
                window.set_volume(50 if held else 60)
                self.wait(lambda: len(on_file) == (1 if held else 2))
                self.wait(lambda: self.config["volume"] == (50 if held else 60))
                self.assertEqual((on_file[-1], self.config["hold"], self.saved()["hold"]), (held,) * 3)
                self.look()
                (self.all_hold if held else self.all_speak)()

    def test_the_tray_turned_talkback_off_and_the_row_did_not_show_it_yet(self):
        window = self.open()
        self.choose("Agent Talkback")
        self.press(window.hold_switch)                         # the program refuses: 409
        self.all_off()
        self.assertEqual((self.saved()["enabled"], self.saved()["hold"]), (False, False))

    def test_quick_clicks_reach_the_program_in_their_order(self):
        window = self.open()
        self.press(window.voice_switch)
        set_speaking = console.set_speaking
        with mock.patch.object(console, "set_speaking", lambda *args: time.sleep(0.3) or set_speaking(*args)):
            for switch in (window.voice_switch, window.hold_switch):
                switch.event_generate("<Button-1>", x=5, y=5)
            self.told()
        self.all_hold()

    def test_a_round_between_a_click_and_its_arrival_leaves_the_row(self):
        window, set_hold, go = self.open(), console.set_hold, threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(console, "set_hold", lambda *args: go.wait(10) and set_hold(*args)):
            window.hold_switch.event_generate("<Button-1>", x=5, y=5)
            self.look()
            self.assertEqual((self.row(), self.config["hold"]), ((WAITS, True, False), False))
            go.set()
            self.told()
        self.look()
        self.all_hold()

    def test_the_window_fits_its_content_in_both_palettes(self):
        for dark in (False, True):
            with self.subTest(dark=dark), mock.patch.object(console, "windows_is_dark", lambda: dark), \
                    mock.patch.object(console.Console, "winfo_screenheight", lambda window: 5000), \
                    mock.patch.object(console.Console, "watch"):       # a round would put the real words back
                window = self.open()
                window.maxsize(5000, 5000)                     # else Windows cuts it to the real screen
                note = window.hold_switch.master.note
                self.assertEqual((note.cget("fg"), note.cget("bg")), (window.c["muted"], window.c["card"]))
                for words, enabled, hold in ((PARKS, True, False), (WAITS, True, True), (NOTHING_KEPT, False, False)):
                    with mock.patch.dict(console.HOLD_WORDS, {hold if enabled else None: words * 30}):  # wraps
                        window.show_hold(enabled, hold)
                    window.update()
                    extra = window.bottom.winfo_reqheight() if window.bottom.winfo_manager() else 0
                    self.assertEqual(window.scroller.canvas.yview(), (0.0, 1.0), "cut off")
                    if words:
                        self.assertEqual(window.winfo_height(),
                                         window.top.winfo_reqheight() + window.body.winfo_reqheight() + extra + 2)
                self.close()


class WithoutIt(HoldWindow):
    """A program that does not know Hold, and none at all."""

    def test_an_older_talkback_that_still_runs(self):
        class Older(talkback.make_handler(self.config, self.speaker)):
            def do_POST(self):
                self.send_error(404) if self.path == "/hold" else super().do_POST()
        view = talkback.status_view
        without = mock.patch.object(talkback, "status_view", lambda settings: {
            key: value for key, value in view(settings).items() if key != "hold"})
        without.start()
        self.addCleanup(without.stop)
        self.config["port"] = int(self.serve(Older).rpartition(":")[2])
        window = self.open()
        for _ in range(2):                                     # a second click ends the same
            self.press(window.hold_switch)
            self.assertEqual((self.row(), self.saved()["hold"]), ((PARKS, False, False), False))
        self.look()
        self.all_speak()

    def test_no_program_runs(self):
        self.config["hold"] = True
        self.nothing_runs()
        window = self.open()
        for hold, words in ((False, PARKS), (True, WAITS)):
            self.press(window.hold_switch)
            self.look()
            self.assertEqual((self.row(), self.saved()["hold"]), ((words, hold, False), hold))
        self.assertTrue(talkback.Settings()["hold"])           # the next start


class SkipRow(HoldWindow):
    def states(self):
        """The switch, the file and the running program."""
        return self.window.skip_switch.on, self.saved()["skip_summaries"], self.config["skip_summaries"]

    def by_hand(self, **changes):
        with talkback._SAVE_LOCK:      # a reload shows its values before it saves them: that save would undo this one
            talkback.SETTINGS.write_text(json.dumps({**self.saved(), **changes}), encoding="utf-8")
        self.window.stamp = 0                                  # two writes can fall in one tick of the file's clock

    def click_skip(self):
        self.window.skip_switch.event_generate("<Button-1>", x=5, y=5)

    def test_a_click_switches_it_on_and_the_next_one_off(self):
        saved = self.saved()
        del saved["skip_summaries"]
        talkback.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")
        window = self.open()
        self.assertEqual(window.skip_switch.master.note.cget("text"), SKIPS)
        self.assertEqual(self.states(), (False, False, False))
        for on in (True, False):
            self.click_skip()
            self.assertEqual(self.states()[:2], (on, on))      # at once
            self.wait(lambda: self.config["skip_summaries"] is on)
            self.look()
            self.assertEqual(self.states(), (on, on, on))

    def test_it_opens_on_what_the_file_says(self):
        self.config["skip_summaries"] = True
        self.assertTrue(self.open().skip_switch.on)

    def test_a_change_by_hand_moves_it_in_one_round_and_the_volume_leaves_it(self):
        window = self.open()
        for on, volume in ((True, 50), (False, 60)):
            self.by_hand(skip_summaries=on)
            self.look()
            self.assertEqual(window.skip_switch.on, on)
            window.set_volume(volume)
            self.wait(lambda: self.config["volume"] == volume)
            self.assertEqual(self.states(), (on, on, on))

    def test_a_save_before_the_next_round_does_not_hide_a_change_by_hand(self):
        window = self.open()
        self.by_hand(skip_summaries=True)
        window.set_volume(50)                                  # reads the file, so its stamp is no news any more
        self.look()
        self.assertEqual(self.states()[:2], (True, True))

    def test_it_works_while_speaking_is_off_and_with_no_program(self):
        self.config["enabled"] = False
        self.nothing_runs()
        window = self.open()
        for on in (True, False):
            self.click_skip()
            self.look()
            self.assertEqual((window.skip_switch.on, window.skip_switch.faded, self.saved()["skip_summaries"]),
                             (on, False, on))


class WholeEpic(HoldWindow):
    def files(self):
        return {path: path.read_bytes() for path in self.dir.rglob("*") if path.is_file()}

    def test_six_agents_reply_while_the_user_is_away(self):
        shutil.copy(ROOT / "send.py", self.dir)                # beside the settings.json that names this port
        window = self.open()
        self.press(window.hold_switch)
        replies = {"one": finished, "margincheck": asking, "two": finished, "three": finished, "buffbuy": asking,
                   "four": finished}
        for name, reply in replies.items():
            words = reply(name) + (f"\n\nThe {CANARY} sings." if name == "two" else "")
            self.hook(self.dir, self.dir / name, words)
        self.look()
        self.all_hold("6 replies wait")
        self.assertEqual((self.counts(), self.voiced), ((6, 0), []))
        self.assertIn(CANARY, json.dumps([item["text"] for item in self.speaker.items.queue]))
        self.assertIn(talkback.LOG, self.files())
        self.assertEqual([path for path, words in self.files().items() if CANARY.encode() in words], [])

        self.press(window.hold_switch)
        self.hears(*ALL_SIX)
        self.all_speak()
        self.assertNotIn(CANARY, self.logged())

    def test_only_what_an_agent_needs_while_the_switch_is_on(self):
        shutil.copy(ROOT / "send.py", self.dir)
        self.config["say_names"] = True
        window, heard = self.open(), []

        def skip(on):
            window.skip_switch.event_generate("<Button-1>", x=5, y=5)
            self.wait(lambda: self.config["skip_summaries"] is on)

        def reply(name, text, words):
            self.hook(self.dir, self.dir / name, text)
            heard.append(words)
            self.hears(*heard)
        whole = "talkback. The audit is done. From you: Is the page fine?"
        reply("talkback", AUDIT, whole)
        skip(True)
        reply("talkback", AUDIT, "talkback. Is the page fine?")
        reply("buffbuy", PASS, "buffbuy is done.")
        skip(False)
        reply("talkback", AUDIT, whole)

        for on, words in ((True, "talkback. Is the page fine?"), (False, whole)):
            self.press(window.hold_switch)
            self.hook(self.dir, self.dir / "talkback", AUDIT)
            self.assertEqual((self.counts(), self.voiced), ((1, 0), heard))
            skip(on)
            self.press(window.hold_switch)
            heard.append(words)
            self.hears(*heard)


if __name__ == "__main__":
    unittest.main()
