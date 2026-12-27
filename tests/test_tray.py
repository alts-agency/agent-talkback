"""The tray: a click holds and the next one plays, and icon, tip and menu show what is true after every change.

    python -m unittest discover -s tests -p test_tray.py

The speaker, the menu and both servers are the real ones; pystray's icon and the synthesis stand in. No test shows an
icon, makes a sound, calls a provider or leaves 127.0.0.1.
"""
import contextlib
import http.client
import json
import os
import stat
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from serving import serve
from test_hold import ALL_SIX, Holding
from test_priority import CANARY, agent, asking, finished, said
from test_sources import HAVE_TRAY, talkback
import tailnet

BARS, WHITE, GREY = "bars", "white mark", "grey mark"
ADDRESS = "100.64.10.20"
TIP = "Agent Talkback \u00b7 holding, "
MINT = (0x8F, 0xCF, 0xC2, 255)


class Icon:
    """What tray() needs of pystray.Icon. It is shown nowhere, and `first` is the image it was made with."""

    def __init__(self, name, icon, title, menu):
        self.first = self.icon = icon
        self.title, self.menu, self._message_handlers = title, menu, {}

    def _update_menu(self):
        pass

    def _on_notify(self, wparam, lparam):
        pass

    def run(self):
        pass


@unittest.skipUnless(HAVE_TRAY, "pystray is not installed here")
class Tray(Holding):
    def setUp(self):
        super().setUp()
        self.open_tray()

    def open_tray(self):
        """The tray, and this PC's server with the tray's repaint in it, as main() makes them."""
        import pystray
        made, wake = [], []
        with mock.patch.object(pystray, "Icon", lambda *args: made.append(Icon(*args)) or made[0]), \
                mock.patch.object(talkback, "follow_system_theme"):
            talkback.tray(self.config, self.speaker, None, wake)
        self.icon = made[0]
        self.url = self.serve(talkback.make_handler(self.config, self.speaker, lambda: [paint() for paint in wake]))

    def serve(self, handler):
        server = talkback.LocalServer(("127.0.0.1", 0), handler)
        serve(self, server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def click(self):
        self.icon.menu(self.icon)              # what pystray does at a left click

    def line(self, words):
        return next(item for item in self.icon.menu.items if item.text == words)

    def choose(self, words):
        self.line(words)(self.icon)

    def drawn(self, image):
        looks = {BARS: talkback.icon_image(64, holding=True), WHITE: talkback.icon_image(64),
                 GREY: talkback.icon_image(64, False)}
        return next(name for name, look in looks.items() if look.tobytes() == image.tobytes())

    def shows(self, drawn, words):
        """The icon, the tip and both ticks agree, with each other and with the settings."""
        self.assertEqual((self.drawn(self.icon.icon), self.icon.title), (drawn, words))
        ticks = self.line("Agent Talkback").checked, self.line("Hold replies").checked
        self.assertEqual(ticks, (drawn != GREY, drawn == BARS))
        self.assertEqual((self.config["enabled"], self.config["hold"]), ticks)

    def shows_speaking(self):
        self.shows(WHITE, "Agent Talkback \u00b7 OpenRouter \u00b7 ON")

    def shows_off(self):
        self.shows(GREY, "Agent Talkback \u00b7 OpenRouter \u00b7 OFF")

    def three(self):
        self.switch(True)
        for name in ("one", "two", "three"):
            self.post(finished(name), name)
        self.shows(BARS, TIP + "3 replies wait")


class Click(Tray):
    def test_three_clicks_hold_speak_and_hold(self):
        self.shows_speaking()
        self.click()
        self.shows(BARS, TIP + "nothing waits")
        self.click()
        self.shows_speaking()
        self.click()
        self.shows(BARS, TIP + "nothing waits")

    def test_from_off_one_click_speaks(self):
        self.choose("Agent Talkback")
        self.shows_off()
        self.click()
        self.shows_speaking()
        self.post(finished("shop"), "shop")
        self.hears(said("shop"))

    def test_a_click_plays_all_that_was_held(self):
        self.click()
        for name, reply in (("one", finished), ("margincheck", asking), ("two", finished), ("three", finished),
                            ("buffbuy", asking), ("four", finished)):
            self.post(reply(name), name)
        self.shows(BARS, TIP + "6 replies wait")
        self.assertEqual(self.voiced, [])
        self.click()
        self.hears(*ALL_SIX)
        self.shows_speaking()
        self.click()
        self.shows(BARS, TIP + "nothing waits")

    def test_agent_talkback_turns_all_off_and_nothing_of_it_is_heard(self):
        self.three()
        self.choose("Agent Talkback")
        self.shows_off()
        self.assertEqual(self.counts(), (0, 0))
        self.choose("Agent Talkback")
        self.shows_speaking()
        self.post(finished("four"), "four")
        self.hears(said("four"))

    def test_a_silent_notice_does_not_count_and_the_click_says_nothing(self):
        self.config["waiting_sound"] = False
        self.click()
        self.post("", "margincheck", waiting=True)
        self.shows(BARS, TIP + "nothing waits")
        self.click()
        self.hears()
        self.assertEqual(self.chimes, [])


class FileInUse(Tray):
    """Another program has settings.json open at the moment of a switch: Windows then refuses to replace the file."""

    def switches(self):
        """Each switch over HTTP, with what the tray shows after it."""
        return (("/hold", "hold", True, lambda: self.shows(BARS, TIP + "nothing waits")),
                ("/hold", "hold", False, self.shows_speaking),
                ("/enabled", "enabled", False, self.shows_off),
                ("/enabled", "enabled", True, self.shows_speaking))

    def test_a_switch_waits_for_a_reader_of_100_ms(self):
        for path, name, on, shown in self.switches():
            with self.subTest(path, on=on):
                reader = open(talkback.SETTINGS, "rb")
                self.addCleanup(reader.close)
                threading.Timer(0.1, reader.close).start()
                self.assertEqual(self.ask(path, {name: on}), 204)
                self.assertEqual(self.saved()[name], on)
                shown()
        self.assertNotIn("not saved", self.logged())

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses it")
    def test_a_file_that_stays_refused_leaves_the_switch_in_memory(self):
        self.post(f"All is done. The {CANARY} sings.", "shop")
        self.hears(f"All is done. The {CANARY} sings.")
        until = time.monotonic() + 5                       # the speaker saves the reply's agent after it was heard
        while agent("shop")["id"] not in self.saved()["talkers"] and time.monotonic() < until:
            time.sleep(0.02)
        before = talkback.SETTINGS.read_bytes()
        with open(talkback.SETTINGS, "rb"):
            for path, name, on, shown in self.switches():
                with self.subTest(path, on=on):
                    for last_try in (False, True):         # a busy PC can hold up one try, not two
                        if last_try:
                            self.ask(path, {name: not on})     # back, or there is nothing left to switch
                        lines, began = len(self.logged().splitlines()), time.monotonic()
                        self.assertEqual(self.ask(path, {name: on}), 204)
                        took = time.monotonic() - began
                        shown()
                        new = self.logged().splitlines()[lines:]
                        self.assertEqual([line.endswith("; not saved (PermissionError)") for line in new], [True], new)
                        if took < 1 or last_try:
                            break
                    self.assertLess(took, 1)                               # the setup window waits no longer
            self.ask("/hold", {"hold": True})
        self.assertEqual(talkback.SETTINGS.read_bytes(), before)
        self.assertNotIn(CANARY, self.logged())
        self.assertEqual(self.ask("/reload", {}), 204)
        self.assertTrue(self.saved()["hold"])                              # the next save has it

    @unittest.skipUnless(sys.platform == "win32", "only Windows shuts a file to readers")
    def test_a_file_shut_to_readers_is_never_replaced_by_the_built_in_settings(self):
        import ctypes
        self.config["volume"] = 35
        before, kernel = talkback.SETTINGS.read_bytes(), ctypes.WinDLL("kernel32")
        kernel.CreateFileW.restype = ctypes.c_void_p
        for seconds in (0.1, 0.6):                 # freed while it is read, and only once that was given up
            with self.subTest(seconds):
                shut = ctypes.c_void_p(kernel.CreateFileW(str(talkback.SETTINGS), 0x80000000, 0, None, 3, 0, None))
                self.assertNotEqual(shut.value, ctypes.c_void_p(-1).value)
                freed = threading.Timer(seconds, kernel.CloseHandle, (shut,))
                freed.start()
                with contextlib.suppress(PermissionError):
                    self.config.reload()
                freed.join()
                self.assertEqual((self.config["volume"], talkback.SETTINGS.read_bytes()), (35, before))

    def test_a_broken_file_is_kept_however_long_another_program_reads_it(self):
        bad = talkback.SETTINGS.with_name("settings.bad.json")
        self.config["volume"] = 35
        broken = talkback.SETTINGS.read_text(encoding="utf-8").replace(",", "", 1)

        def kept(load):
            with contextlib.suppress(OSError):
                load()
            files = [path.read_text(encoding="utf-8") for path in bad.parent.glob("settings*.json") if path.is_file()]
            self.assertIn(broken, files)

        for load in (talkback.Settings, self.config.reload):
            for seconds in (0.1, 0.6, 0.75, 0.9, 1.2):     # around one and two times SAVE_PATIENCE
                with self.subTest(load.__qualname__, seconds=seconds):
                    bad.unlink(missing_ok=True)
                    talkback.SETTINGS.write_text(broken, encoding="utf-8")
                    reader = open(talkback.SETTINGS, "rb")
                    self.addCleanup(reader.close)
                    freed = threading.Timer(seconds, reader.close)
                    freed.start()
                    kept(load)
                    freed.join()
            with self.subTest(load.__qualname__, bad="cannot be written"):
                bad.unlink(missing_ok=True)
                bad.mkdir()
                talkback.SETTINGS.write_text(broken, encoding="utf-8")
                kept(load)
                bad.rmdir()

    def test_a_copy_that_cannot_be_written_never_stops_the_start(self):
        bad = talkback.SETTINGS.with_name("settings.bad.json")
        own = talkback.SETTINGS.with_name(f"settings.bad.{os.getpid()}.json")
        bad.write_text("an older one", encoding="utf-8")
        bad.chmod(stat.S_IREAD)
        self.addCleanup(bad.chmod, stat.S_IWRITE)
        for broken in ("{broken", "{broken again"):
            with self.subTest(broken):
                talkback.SETTINGS.write_text(broken, encoding="utf-8")
                self.assertTrue(talkback.Settings()["sources"])
                self.assertEqual((bad.read_text(encoding="utf-8"), own.read_text(encoding="utf-8")),
                                 ("an older one", broken))
                self.assertEqual(self.saved()["version"], talkback.SETTINGS_VERSION)
                self.assertIn(own.name, self.logged())

    @unittest.skipUnless(sys.platform == "win32", "the rights are Windows'")
    def test_a_file_nobody_may_read_never_stops_the_start(self):
        def rights(path, *change):
            subprocess.run(["icacls", str(path), *change], check=True, stdout=subprocess.DEVNULL)

        everyone = "*S-1-1-0"
        for name in ("settings.bad.json", f"settings.bad.{os.getpid()}.json"):     # the second beside the first
            with self.subTest(name):
                broken = f"{{broken {name}"
                talkback.SETTINGS.write_text(broken, encoding="utf-8")
                rights(talkback.SETTINGS, "/deny", everyone + ":(RD)")
                self.assertTrue(talkback.Settings()["sources"])
                kept = talkback.SETTINGS.with_name(name)
                rights(kept, "/remove:d", everyone)
                self.assertEqual(kept.read_text(encoding="utf-8"), broken)

    def test_two_programs_that_load_a_broken_file_at_once_keep_it(self):
        """The tray and the setup window: the one that comes second finds the built-in settings of the first."""
        load = ("import sys, pathlib, talkback; talkback.SETTINGS = pathlib.Path(sys.argv[1]); "
                "talkback.LOG = talkback.SETTINGS.with_name('two.log'); print(flush=True); input(); talkback.Settings()")
        broken = talkback.SETTINGS.read_text(encoding="utf-8").replace(",", "", 1)
        for turn in range(4):
            with self.subTest(turn=turn):
                talkback.SETTINGS.write_text(broken, encoding="utf-8")
                programs = [subprocess.Popen([sys.executable, "-c", load, str(talkback.SETTINGS)],
                                             cwd=Path(talkback.__file__).parent, text=True,
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
                            for _ in range(2)]
                for program in programs:
                    program.stdout.readline()                      # it has started and waits for the word
                with open(talkback.SETTINGS, "rb"):                # both wait for the same release
                    for program in programs:
                        program.stdin.write("\n")
                        program.stdin.flush()
                        time.sleep(0.01)
                    time.sleep(0.1)
                for program in programs:
                    program.communicate(timeout=10)
                    self.assertEqual(program.returncode, 0)
                bad = talkback.SETTINGS.with_name("settings.bad.json")
                self.assertEqual(bad.read_text(encoding="utf-8"), broken)
                self.assertIsInstance(self.saved(), dict)
        self.assertEqual(list(talkback.SETTINGS.parent.glob("settings.json.*")), [])


class Tip(Tray):
    def from_the_laptop(self, name, text):
        """A reply through the handler for other devices, as Tailscale passes it on."""
        known = tailnet.Tailnet("pc.tail0000.ts.net", "pc", "someone@example.test", {ADDRESS: ("laptop-id", "laptop")})
        patch = mock.patch.object(tailnet, "status", lambda: known)
        patch.start()
        self.addCleanup(patch.stop)
        url = self.serve(talkback.make_devices_handler(self.speaker))
        connection = http.client.HTTPConnection(url.removeprefix("http://"), timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", "/say", json.dumps({"text": text, "source": "claude", "talker": agent(name)}), {
            "Content-Type": "application/json", "Host": "pc", "Tailscale-User-Login": known.login,
            "X-Forwarded-For": ADDRESS})
        self.assertEqual(connection.getresponse().status, 202)

    def test_it_is_right_after_each_arrival_from_both_servers(self):
        self.click()
        self.shows(BARS, TIP + "nothing waits")
        bars = self.icon.icon
        self.post(finished("one"), "one")
        self.assertEqual(self.icon.title, TIP + "1 reply waits")
        self.from_the_laptop("two", finished("two"))
        self.assertEqual(self.icon.title, TIP + "2 replies wait")
        self.post(f"**From you:** Which colour, {CANARY}?", "three")
        self.assertEqual(self.icon.title, TIP + "3 replies wait")
        self.post(asking("one"), "one")                                    # in place of its first
        self.post("This is a test line.", only="openrouter")
        self.assertEqual(self.icon.title, TIP + "3 replies wait")
        self.assertIs(self.icon.icon, bars)                                # no new icon at an arrival
        self.assertNotIn(CANARY, self.logged())

    def test_the_reply_that_plays_is_not_counted_and_the_one_behind_it_is(self):
        self.hold()
        self.post(finished("shop"), "shop")
        self.click()
        self.shows(BARS, TIP + "1 reply waits")

    def test_replies_that_arrive_together_leave_the_last_number(self):
        self.click()
        posts = [threading.Thread(target=self.post, args=(finished(f"a{n}"), f"a{n}")) for n in range(20)]
        for post in posts:
            post.start()
        for post in posts:
            post.join()
        self.assertEqual(self.icon.title, TIP + "20 replies wait")

    def test_while_speaking_an_arrival_changes_nothing(self):
        self.hold()
        self.post(finished("shop"), "shop")
        self.shows_speaking()


class Follows(Tray):
    """A change that is no click on the icon."""

    def test_the_menu_line(self):
        self.choose("Hold replies")
        self.shows(BARS, TIP + "nothing waits")
        self.choose("Hold replies")
        self.shows_speaking()

    def test_hold_and_enabled_of_the_server(self):
        self.three()
        self.switch(False)
        self.shows_speaking()
        self.three()
        self.ask("/enabled", {"enabled": False})
        self.shows_off()
        self.ask("/enabled", {"enabled": True})
        self.shows_speaking()

    def test_reload_settings_and_another_voice_keep_it(self):
        self.three()
        self.choose("Reload settings")
        self.shows(BARS, TIP + "3 replies wait")
        entry = self.config.source()
        voice_set = talkback.active_set(entry)
        provider = next(item for item in self.line("Voice").submenu.items if item.text == entry["label"])
        models = next(item for item in provider.submenu.items if item.text == voice_set["name"])
        next(iter(models.submenu.items))(self.icon)
        self.shows(BARS, TIP + "3 replies wait")

    def test_a_start_with_hold_on(self):
        self.three()
        self.assertTrue(self.saved()["hold"])
        self.config = talkback.Settings()                      # the file, as a new start reads it
        self.speaker = talkback.Speaker(self.config)
        self.open_tray()
        self.assertEqual(self.drawn(self.icon.first), BARS)
        self.shows(BARS, TIP + "nothing waits")


@unittest.skipUnless(HAVE_TRAY, "Pillow is not installed here")
class Drawn(unittest.TestCase):
    def test_the_bars_are_two_in_mint_and_no_other_icon(self):
        for size in (16, 64):
            bars = talkback.icon_image(size, holding=True)
            for playing in (True, False):
                self.assertNotEqual(bars.tobytes(), talkback.icon_image(size, playing).tobytes())
            row = [bars.getpixel((x, size // 2)) for x in range(size)]
            lit = "".join("#" if pixel[1] > 100 else "." for pixel in row).strip(".")
            self.assertEqual([bool(part) for part in lit.split(".") if part], [True, True], (size, lit))
        self.assertEqual(max(bars.getcolors(4096), key=lambda found: found[0] * (found[1] == MINT))[1], MINT)


class SecondCopy(unittest.TestCase):
    def test_it_says_what_a_click_does(self):
        words = talkback.already_running(47999)
        self.assertIn("port 47999, so this copy stopped", words)
        self.assertIn("A click on the tray icon holds replies, and the next click plays them", words)
        self.assertIn("Right-click", words)
        self.assertNotIn("switch speaking on or off", words)


if __name__ == "__main__":
    unittest.main()
