"""Hold: what arrives is parked as text; when Hold is switched off all of it is spoken, one after another, what needs
the user first.

    python -m unittest discover -s tests -p test_hold.py

Every item is posted to the real server and taken from the real queue by the real speaker thread; only the synthesis
stands in. No test makes a sound, calls a provider or leaves 127.0.0.1.
"""
import contextlib
import ctypes
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from serving import serve
from test_priority import CANARY, SILENT, Served, agent, asking, finished, said
from test_sources import SettingsFile, talkback
from test_voices_by_agent import row

PLAYING = "The first reply is playing."
# what is heard of six() once Hold goes off
ALL_SIX = [said("margincheck", True), said("buffbuy", True), said("one"), said("two"), said("three"), said("four")]


class Holding(Served):
    def setUp(self):
        super().setUp()
        self.chimes = []
        patch = mock.patch.object(talkback, "play_chime", lambda *args: self.chimes.append(1) or "ended")
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, path, body, headers=None):
        """The status of a POST to this PC's server. One it refuses before it has read the body can lose its connection,
        and with it the answer, on a busy PC; such a request changed nothing, so it is asked again."""
        request = urllib.request.Request(self.url + path, json.dumps(body).encode("utf-8"),
                                         {"Content-Type": "application/json", **(headers or {})})
        for last in (False,) * 9 + (True,):
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    return response.status
            except urllib.error.HTTPError as refused:
                refused.close()
                return refused.code
            except (ConnectionError, urllib.error.URLError):
                if last:
                    raise

    def switch(self, hold):
        self.assertEqual(self.ask("/hold", {"hold": hold}), 204)

    def status_page(self):
        with urllib.request.urlopen(self.url + "/status", timeout=5) as response:
            return json.load(response)

    def counts(self):
        """(held, waiting) as /status says them."""
        status = self.status_page()
        return status["held"], status["waiting"]

    def hears(self, *lines):
        """The voice gets exactly these, in this order, and no more."""
        until = time.monotonic() + 10
        while (len(self.voiced) < len(lines) or sum(self.speaker.items.counts())) and time.monotonic() < until:
            time.sleep(0.01)
        time.sleep(0.1)                          # one too many would come now
        self.assertEqual(self.voiced, list(lines))

    def saved(self):
        """The file, tried again for a moment: Windows refuses a read while the program replaces it."""
        return json.loads(talkback._once_free(lambda: talkback.SETTINGS.read_text(encoding="utf-8")))

    def tray(self):
        """The real tray() with a stand-in for the icon: what it gives is a click on a line of its menu."""
        import pystray

        @contextlib.contextmanager
        def opened():
            icon = mock.Mock()
            with mock.patch.object(pystray, "Icon", return_value=icon) as made, \
                    mock.patch.object(talkback, "follow_system_theme"):
                talkback.tray(self.config, self.speaker, None)
            menu = made.call_args.args[3]
            yield lambda words: next(item for item in menu.items if item.text == words)(icon)
        return opened()

    def six(self):
        """Two agents that ask and four that finished are parked."""
        self.switch(True)
        for name, reply in (("one", finished), ("margincheck", asking), ("two", finished), ("three", finished),
                            ("buffbuy", asking), ("four", finished)):
            self.assertEqual(self.post(reply(name), name), 202)

    def busy_with(self, text):
        """The voice stays busy with this line until `go` is set."""
        speech = talkback.speech

        @contextlib.contextmanager
        def slow(words, *args):
            with speech(words, *args) as say:
                def wait(stop, volume, heard=lambda: None):
                    how = say(stop, volume, heard)
                    if words == text:
                        self.busy.set()
                        self.go.wait(10)
                        self.stopped.append(stop.is_set())
                    return how
                yield wait
        patch = mock.patch.object(talkback, "speech", slow)
        patch.start()
        self.addCleanup(patch.stop)


class Parked(Holding):
    def test_three_agents_are_parked_and_then_heard_in_order(self):
        self.switch(True)
        self.assertEqual(self.post(finished("one"), "one"), 202)
        self.assertEqual(self.post(asking("two"), "two"), 202)
        self.assertEqual(self.post("", "three", waiting=True), 202)
        time.sleep(0.2)
        self.assertEqual((self.counts(), self.voiced), ((3, 0), []))
        self.switch(False)
        self.hears("three is waiting for you.", said("two", True), said("one"))
        self.assertEqual((self.counts(), self.chimes), ((0, 0), [1]))

    def test_the_reply_that_plays_ends_and_the_one_that_waits_is_parked(self):
        self.hold()
        self.post(finished("shop"), "shop")
        self.switch(True)
        self.assertEqual(self.counts(), (1, 0))
        self.go.set()
        time.sleep(0.2)
        self.assertEqual((self.voiced, self.stopped, self.counts()), ([PLAYING], [False], (1, 0)))
        self.switch(False)
        self.hears(PLAYING, said("shop"))

    def test_a_finished_reply_takes_the_place_of_the_notice(self):
        self.switch(True)
        self.post("", "shop", waiting=True)
        self.post(finished("shop"), "shop")
        self.assertEqual(self.counts(), (1, 0))
        self.switch(False)
        self.hears(said("shop"))
        self.assertEqual(self.chimes, [])

    def test_a_folder_that_is_not_active_is_not_parked(self):
        self.switch(True)
        self.post(finished("shop"), "shop")
        self.config["talkers"] = {agent("shop")["id"]: row(name="Ren", folder="alts/shop", speaks=False)}
        for waiting_sound in (True, False):
            self.config["waiting_sound"] = waiting_sound
            self.assertEqual(self.post(asking("shop"), "shop"), 202)
            self.assertEqual(self.post("", "shop", waiting=True), 202)
        self.assertEqual(self.counts(), (1, 0))
        self.config["talkers"] = {}
        self.switch(False)
        self.hears(said("shop"))

    def test_a_test_line_is_heard_and_leaves_the_rest_parked(self):
        self.switch(True)
        self.post(finished("shop"), "shop")
        self.assertEqual(self.post("This is a test line.", only="openrouter"), 202)
        until = time.monotonic() + 5
        while not self.voiced and time.monotonic() < until:
            time.sleep(0.01)
        time.sleep(0.1)
        self.assertEqual((self.voiced, self.counts()), (["This is a test line."], (1, 0)))

    def test_holding_again_parks_what_was_not_spoken(self):
        self.switch(True)
        self.post(PLAYING, "one")
        self.switch(False)
        self.assertTrue(self.busy.wait(5))
        self.post(finished("two"), "two")
        self.post(finished("three"), "three")
        for hold in (True, False, True, False, True):
            self.switch(hold)
        self.go.set()
        time.sleep(0.2)
        self.assertEqual((self.voiced, self.counts()), ([PLAYING], (2, 0)))
        self.switch(False)
        self.hears(PLAYING, said("two"), said("three"))


class NothingToSay(Holding):
    """An agent asked, was answered in its window, and finished with a reply that is too short to speak."""

    def tip(self):
        return self.icon.title.split("holding, ")[1]

    def setUp(self):
        super().setUp()
        import pystray
        self.icon = mock.Mock()
        with mock.patch.object(pystray, "Icon", return_value=self.icon), \
                mock.patch.object(talkback, "follow_system_theme"):
            talkback.tray(self.config, self.speaker, None)
        self.switch(True)

    def test_the_notice_goes_and_the_tip_says_so(self):
        for silent in SILENT:
            with self.subTest(silent):
                self.voiced.clear()
                self.switch(True)
                self.post("", "a", waiting=True)
                self.assertEqual(self.tip(), "1 reply waits")
                self.post(silent, "a")
                self.assertEqual((self.tip(), self.counts()), ("nothing waits", (0, 0)))
                self.switch(False)
                self.hears()
                self.switch(True)
                self.post("", "a", waiting=True)
                self.post(silent, "a")
                self.post(finished("b"), "b")
                self.assertEqual(self.tip(), "1 reply waits")
                self.switch(False)
                self.hears(said("b"))
        self.assertEqual(self.chimes, [])

    def test_a_finished_reply_of_its_agent_stays_at_its_place(self):
        self.switch(False)
        self.hold()
        self.six()
        self.post("Done.", "one")
        self.switch(False)
        self.post("Done.", "two")
        self.go.set()
        self.hears(PLAYING, *ALL_SIX)


class SilentNotice(Holding):
    """The waiting sound is off: a notice is refused while holding too, and costs nobody a reply or a place."""

    SILENT = "not spoken (the waiting sound is off)"

    def test_it_takes_no_place_and_the_held_reply_of_its_agent_stays(self):
        self.config["waiting_sound"] = False
        self.switch(True)
        self.post(finished("a"), "a")
        for name in ("a", "b"):
            self.assertEqual(self.post("", name, waiting=True), 202)
            self.assertIn(f"{name}: {self.SILENT}", self.logged())
        self.assertEqual(self.counts(), (1, 0))
        self.post(finished("c"), "c")
        self.switch(False)
        self.hears(said("a"), said("c"))
        self.assertEqual(self.chimes, [])

    def test_one_held_before_the_sound_went_off_is_silent_at_its_turn(self):
        self.switch(True)
        self.post(finished("shop"), "shop")
        self.post("", "margincheck", waiting=True)
        self.config["waiting_sound"] = False
        self.assertEqual(self.counts(), (2, 0))
        self.assertNotIn(self.SILENT, self.logged())
        self.switch(False)
        self.hears(said("shop"))
        self.assertEqual((self.chimes, self.logged().count(f"margincheck: {self.SILENT}")), ([], 1))


class LetGo(Holding):
    """All that was held is heard, one after another, and nothing else."""

    def off(self, *names):
        self.config["talkers"] = {agent(name)["id"]: row(name=name, folder=f"alts/{name}", speaks=False)
                                  for name in names}

    def test_six_agents(self):
        self.six()
        time.sleep(0.2)
        self.assertEqual((self.counts(), self.voiced), ((6, 0), []))
        self.switch(False)
        self.hears(*ALL_SIX)
        status = self.status_page()
        self.assertEqual((status["held"], status["waiting"], "rest" in status), (0, 0, False))
        self.assertIn("settings: hold off, 6 held\n", self.logged())

    def test_one_agent(self):
        for reply, words in ((finished("shop"), said("shop")), (asking("shop"), said("shop", True))):
            with self.subTest(words):
                self.voiced.clear()
                self.switch(True)
                self.post(reply, "shop")
                self.switch(False)
                self.hears(words)

    def test_nothing_arrived(self):
        self.switch(True)
        self.switch(False)
        self.hears()

    def test_holding_again_during_the_second_keeps_the_other_four(self):
        self.busy_with(said("buffbuy", True))
        self.six()
        self.switch(False)
        self.assertTrue(self.busy.wait(5))
        self.switch(True)
        self.assertEqual(self.counts(), (4, 0))
        self.go.set()
        time.sleep(0.3)
        self.assertEqual((self.voiced, self.stopped, self.counts()), (ALL_SIX[:2], [False], (4, 0)))
        self.switch(False)
        self.hears(*ALL_SIX)

    def test_a_newer_reply_of_an_agent_takes_the_place_of_the_one_that_was_held(self):
        self.hold()
        self.six()
        self.switch(False)
        self.post("**In short:** The page of one is live.", "one")
        self.go.set()
        self.hears(PLAYING, *ALL_SIX[:2], *ALL_SIX[3:], "The page of one is live.")

    def test_holding_again_and_again_keeps_the_order_of_arrival(self):
        self.hold()
        self.six()
        self.switch(False)
        self.post(finished("five"), "five")
        self.switch(True)
        self.assertEqual(self.counts(), (7, 0))
        self.post(finished("six"), "six")
        self.switch(False)
        self.go.set()
        self.hears(PLAYING, *ALL_SIX, said("five"), said("six"))

    def test_sends_without_a_talker_are_all_heard(self):
        self.switch(True)
        self.post("The first script is done.")
        self.post("The second script is done.")
        self.post("", waiting=True)
        self.switch(False)
        self.hears("An agent is waiting for you.", "The first script is done.", "The second script is done.")

    def test_a_folder_switched_off_meanwhile_is_thrown_away(self):
        self.six()
        self.off("margincheck", "one")
        self.switch(False)
        self.hears(ALL_SIX[1], *ALL_SIX[3:])
        self.assertIn("hold off, 6 held, 2 of them thrown away: the folder is off", self.logged())

    def test_a_folder_switched_off_since_is_not_heard(self):
        self.hold()
        self.six()
        self.switch(False)
        self.off("margincheck", "one")
        self.go.set()
        self.hears(PLAYING, ALL_SIX[1], *ALL_SIX[3:])

    def test_a_test_line_and_a_later_notice_go_first(self):
        self.hold()
        self.six()
        self.switch(False)
        self.assertEqual(self.counts(), (0, 6))
        self.post("", "late", waiting=True)
        self.post("This is a test line.", only="openrouter")
        self.go.set()
        self.hears(PLAYING, "This is a test line.", "late is waiting for you.", *ALL_SIX)

    def test_skip_current_goes_on_to_the_next(self):
        self.busy_with(ALL_SIX[0])
        self.six()
        self.switch(False)
        self.assertTrue(self.busy.wait(5))
        self.assertEqual(self.voiced, ALL_SIX[:1])
        with self.tray() as click:
            click("Skip current")
        self.go.set()
        self.hears(*ALL_SIX)
        self.assertEqual(self.stopped, [True])

    def test_speaking_off_throws_away_what_still_waits(self):
        self.busy_with(ALL_SIX[0])
        self.six()
        self.switch(False)
        self.assertTrue(self.busy.wait(5))
        self.ask("/enabled", {"enabled": False})
        self.assertEqual(self.counts(), (0, 0))
        self.ask("/enabled", {"enabled": True})
        self.go.set()
        self.hears(ALL_SIX[0])
        self.assertIn("5 waiting or held thrown away", self.logged())

    def test_when_no_voice_can_say_one_the_others_are_still_heard(self):
        speech = talkback.speech

        def failing(words, *args):
            if words == ALL_SIX[0]:
                raise OSError("no voice")
            return speech(words, *args)

        with mock.patch.object(talkback, "speech", failing):
            self.six()
            self.switch(False)
            self.hears(*ALL_SIX[1:])
        self.assertIn("margincheck: nothing spoke, ", self.logged())

    def test_a_folder_keeps_its_custom_voice(self):
        asked, speech = {}, talkback.speech

        def heard(words, entry, request, *args):
            asked[words] = entry["id"], request["voice"]
            return speech(words, entry, request, *args)

        custom = {"source": "groq", "set": "Orpheus", "voice": "troy"}
        self.config["talkers"] = {agent("margincheck")["id"]: row(folder="alts/margincheck", voice=custom)}
        with mock.patch.object(talkback, "speech", heard):
            self.six()
            self.switch(False)
            self.hears(*ALL_SIX)
        self.assertEqual(asked.pop(ALL_SIX[0]), ("groq", "troy"))
        self.assertEqual({source for source, _ in asked.values()}, {"openrouter"})


@unittest.skipUnless(sys.platform == "win32", "the Windows tray")
class MenuAtClick(Holding):
    """The real pystray icon and real Windows menus; only the call that puts one on the screen stands in."""

    def test_the_words_are_right_at_each_click_and_an_open_menu_stays(self):
        import pystray
        from pystray._util import win32
        user32, made = ctypes.windll.user32, []
        with mock.patch.object(pystray.Icon, "run", lambda icon: made.append(icon)), \
                mock.patch.object(talkback, "follow_system_theme"):
            wake = []
            talkback.tray(self.config, self.speaker, None, wake)
        icon, seen = made[0], []
        self.addCleanup(icon._unregister_class, icon._atom)
        meanwhile, choose = [], []

        def words(menu):
            text = ctypes.create_unicode_buffer(100)
            lines = []
            for at in range(user32.GetMenuItemCount(menu)):
                user32.GetMenuStringW(menu, at, text, 100, 0x400)
                lines.append((text.value, user32.GetMenuItemID(menu, at)))
            return lines

        def opened(menu, *args):
            before = words(menu)
            seen.append(next(text for text, _ in before if text.endswith("unning")))
            for happens in meanwhile:
                happens()
            self.assertEqual(words(menu), before)
            shown.append(menu)
            return next((number for text, number in before if choose and text.startswith(choose[0])), 0)

        def right_click():
            icon._message_handlers[win32.WM_NOTIFY](0, win32.WM_RBUTTONUP)

        shown = []
        with mock.patch.multiple(win32, TrackPopupMenuEx=opened, SetForegroundWindow=lambda *args: None), \
                mock.patch.object(pystray.Icon, "_message"):
            right_click()
            self.ask("/enabled", {"enabled": False})   # no click and no repaint in between
            right_click()
            self.ask("/enabled", {"enabled": True})
            right_click()
            meanwhile += [lambda: len(seen) < 5 and self.ask("/enabled", {"enabled": False}), lambda: wake[0](),
                          icon.update_menu, lambda: len(seen) < 5 and right_click()]     # a second click while it is open
            choose.append("Agent Talkback")
            right_click()
            self.assertEqual(seen, ["Running", "Not running", "Running", "Running", "Not running"])
        self.assertEqual(self.logged().count("set by the tray"), 2)       # the choice in each of the two
        self.assertFalse(any(user32.IsMenu(menu) for menu in shown))      # none is left behind


class Off(Holding):
    def three(self):
        self.switch(True)
        for name in ("one", "two", "three"):
            self.post(finished(name), name)

    def assert_thrown_away(self):
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual((self.config["hold"], self.saved()["hold"]), (False, False))
        self.assertEqual((self.config["enabled"], self.saved()["enabled"]), (True, True))
        self.assertEqual(self.logged().count("3 waiting or held thrown away"), 1)
        self.post(finished("four"), "four")
        self.hears(said("four"))

    def test_speaking_off_and_on_throws_the_parked_away(self):
        self.three()
        for enabled in (False, True):
            self.assertEqual(self.ask("/enabled", {"enabled": enabled}), 204)
        self.assert_thrown_away()

    def test_the_tray_does_the_same(self):
        self.three()
        with self.tray() as click:
            click("Agent Talkback")
            self.assertEqual((self.counts(), self.config["hold"]), ((0, 0), False))
            click("Agent Talkback")
        self.assert_thrown_away()

    def test_what_waits_is_thrown_away_too(self):
        self.hold()
        for name in ("one", "two", "three"):
            self.post(finished(name), name)
        self.ask("/enabled", {"enabled": False})
        self.post(finished("meanwhile"), "meanwhile")     # it came while speaking was off
        self.ask("/enabled", {"enabled": True})
        self.go.set()
        time.sleep(0.1)
        self.assertEqual(self.stopped, [True])
        self.voiced.clear()
        self.assert_thrown_away()

    def test_hold_is_refused_while_speaking_is_off(self):
        self.ask("/enabled", {"enabled": False})
        before = talkback.SETTINGS.read_bytes()
        self.assertEqual(self.ask("/hold", {"hold": True}), 409)
        self.assertEqual((self.config["hold"], talkback.SETTINGS.read_bytes()), (False, before))
        self.assertEqual(self.ask("/hold", {"hold": False}), 204)

    def test_the_tray_line_holds_and_lets_go(self):
        with self.tray() as click:
            click("Hold replies")
            self.post(finished("one"), "one")
            self.assertEqual((self.counts(), self.saved()["hold"]), ((1, 0), True))
            click("Hold replies")
        self.hears(said("one"))


class Request(Holding):
    def test_only_a_true_or_false_from_this_pc_is_taken(self):
        for body in ({}, [], {"hold": 1}, {"hold": "true"}, {"hold": None}, {"enabled": True}):
            self.assertEqual(self.ask("/hold", body), 400, body)
        self.assertEqual(self.ask("/hold", {"hold": True}, {"Content-Type": "text/plain"}), 400)
        self.assertEqual(self.ask("/hold", {"hold": True}, {"Origin": "https://evil.example"}), 403)
        self.assertEqual(self.ask("/hold", {"hold": True}, {"Host": "rebind.example"}), 403)
        self.assertFalse(self.config["hold"])

    def test_the_tray_repaints_once_for_each_change(self):
        painted = []
        server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(
            self.config, self.speaker, lambda: painted.append(self.config["hold"])))
        serve(self, server)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        for hold in (True, True, False, False):
            self.switch(hold)
        self.assertEqual(painted, [True, False])
        self.assertEqual((self.logged().count("hold on"), self.logged().count("hold off")), (1, 1))


class Bound(Holding):
    def test_200_agents_are_parked_and_a_release_leaves_room_for_new_ones(self):
        self.hold()
        self.switch(True)
        for number in range(talkback.MAX_HELD):
            self.assertEqual(self.post(asking(f"a{number}"), f"a{number}"), 202)
        self.assertEqual(self.post(finished("late"), "late"), 429)
        self.assertEqual(self.logged().count("late: dropped, 200 replies were held"), 1)
        self.assertEqual(self.post("**From you:** Pick a new colour.", "a0"), 202)
        self.assertEqual(self.counts(), (200, 0))

        self.switch(False)
        self.assertEqual(self.counts(), (0, 200))
        for number in range(100):               # each in place of one that came out of Hold
            self.assertEqual(self.post(finished(f"a{number + 50}"), f"a{number + 50}"), 202)
        for number in range(talkback.MAX_QUEUE):
            self.assertEqual(self.post(finished(f"b{number}"), f"b{number}"), 202)
        self.assertEqual(self.post(finished("late"), "late"), 429)
        for hold, counts in ((True, (224, 0)), (False, (0, 224))):       # nothing that was accepted is dropped
            self.switch(hold)
            self.assertEqual(self.counts(), counts)
            self.assertEqual(self.post(finished("late"), "late"), 429)
        self.assertEqual(self.voiced, [PLAYING])
        self.assertEqual(self.ask("/enabled", {"enabled": False}), 204)
        self.go.set()


class Kept(SettingsFile):
    """The setting itself, without a server."""

    def saved(self):
        return json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))

    def test_only_a_real_true_holds_and_never_while_speaking_is_off(self):
        self.assertFalse(self.settings()["hold"])
        for value, holds in ((True, True), (False, False), ("true", False), (1, False), (None, False)):
            self.assertIs(self.settings({"version": 7, "hold": value})["hold"], holds, value)
        self.assertIs(self.settings({"version": 7, "enabled": False, "hold": True})["hold"], False)
        settings = self.settings({"version": 7})
        self.assertEqual((settings["hold"], settings["version"], self.saved()["version"]), (False, 7, 7))

    def test_it_is_kept_over_a_restart_and_goes_off_with_speaking(self):
        self.settings({"version": 7})["hold"] = True
        settings = talkback.Settings()
        self.assertTrue(settings["hold"])
        settings["enabled"] = False
        self.assertEqual((settings["hold"], self.saved()["hold"]), (False, False))

    def test_no_thread_sees_the_files_value_during_a_reload(self):
        settings = self.settings({"version": 7, "hold": True})
        seen, done = set(), threading.Event()

        def look():
            while not done.is_set():
                seen.add((settings["enabled"], settings["hold"]))

        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        sys.setswitchinterval(0.0005)              # look() never waits: at the usual 5 ms each step of reload() does
        looking = threading.Thread(target=look)
        looking.start()
        for number in range(30):
            changed = {"hold": False} if number % 2 else {"enabled": False, "hold": False}
            talkback.SETTINGS.write_text(json.dumps({**self.saved(), **changed}), encoding="utf-8")
            settings.reload()
        done.set()
        looking.join()
        self.assertEqual(seen, {(True, True)})
        self.assertEqual((self.saved()["enabled"], self.saved()["hold"]), (True, True))

    def test_a_switch_during_reloads_is_not_lost(self):
        settings = self.settings({"version": 7})
        done = threading.Event()

        def reload():
            while not done.is_set():
                settings.reload()

        reloading = threading.Thread(target=reload)
        reloading.start()
        for number in range(40):
            settings["hold"] = number % 2 == 0
            self.assertEqual(settings["hold"], number % 2 == 0)
            time.sleep(0.002)
            self.assertEqual(settings["hold"], number % 2 == 0)
        done.set()
        reloading.join()
        self.assertEqual(self.saved()["hold"], settings["hold"])


class Window(Holding):
    def test_a_window_with_an_old_copy_does_not_end_hold(self):
        window = talkback.Settings()
        self.switch(True)
        window.reload()
        window["volume"] = 35
        self.assertFalse(self.saved()["hold"])
        self.assertEqual(self.ask("/reload", {}), 204)
        self.assertEqual((self.config["hold"], self.saved()["hold"], self.saved()["volume"]), (True, True, 35))


class Private(Holding):
    def test_lines_written_at_the_same_moment_are_all_in_the_log(self):
        def write(number):
            for count in range(300):
                talkback.note(f"writer {number}: line {count} " + "x" * number * 20)
        writers = [threading.Thread(target=write, args=(number,)) for number in range(4)]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join(30)
        self.assertEqual(self.logged().count("writer "), 1200)

    def test_no_word_and_no_name_of_what_is_held_is_written(self):
        words = f"**In short:** {CANARY} is done.\n**From you:** {CANARY}?"
        self.switch(True)
        self.post(words, source="claude", talker=agent("shop-canary"))
        self.assertIn("claude: held, 1 in all", self.logged())
        self.assertNotIn("shop-canary", self.logged())
        self.assert_nowhere()
        self.switch(False)
        self.hears(f"{CANARY} is done. From you: {CANARY}?")
        self.switch(True)
        self.post(words, "shop")
        self.ask("/enabled", {"enabled": False})
        self.assert_nowhere()

    def test_a_release_leaves_no_word_and_no_name(self):
        self.switch(True)
        for name in ("canary-one", "canary-two"):
            self.post(f"**In short:** {CANARY} is done.\n**From you:** {CANARY}?", source="claude", talker=agent(name))
            self.post(f"**In short:** {CANARY} is done.", source="claude", talker=agent(name + "-finished"))
        self.switch(False)
        asked = f"{CANARY} is done. From you: {CANARY}?"
        self.hears(asked, asked, f"{CANARY} is done.", f"{CANARY} is done.")
        self.assertIn("hold off, 4 held\n", self.logged())
        self.assertNotIn("canary", self.logged())
        self.assert_nowhere()

    def assert_nowhere(self):
        for path in self.dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(CANARY.encode(), path.read_bytes(), path.name)


if __name__ == "__main__":
    unittest.main()
