"""The setup window's four tabs: what stands on each, how they open, and that the window stays as it is meanwhile.

    python -m unittest discover -s tests -p test_tabs.py

The window is the real one, clicked and typed into as its user does; the program, Tailscale and the shortcuts stand in.
No test makes a sound, runs the real tailscale, writes a shortcut or leaves 127.0.0.1.
"""
import json
import threading
import time
import unittest
from unittest import mock

from test_devices import LAPTOP_ID, device
from test_devices_window import ADD, NOT_RUNNING, SHUT, Window, inside
from test_setup import HAVE_CONSOLE, talkback
import tailnet

if HAVE_CONSOLE:
    import console
    PROGRAM_STATE = console.program_state

NAMES = ["Voices", "Playback", "Agents", "General"]
WAITS = "Replies wait here. Switch this off to hear them one after another."
NOTHING_KEPT = "Talkback Voice is off, so nothing is kept."
NO_AGENTS = "No agent folders yet. Your agents' folders are listed after their first spoken replies."
SPEAKS, HOLDS, OFF = ({"enabled": enabled, "hold": hold} for enabled, hold in ((True, False), (True, True),
                                                                              (False, False)))
SMALL = (0, 0, 1093, 566)             # 1366 x 768 at 125 %, less the taskbar


class Tabs(Window):
    def setUp(self):
        super().setUp()
        self.state = SPEAKS                    # what the running program answers
        for patched in (mock.patch.object(console, "program_state", lambda port: self.state),
                        mock.patch.object(console, "set_speaking", lambda port, on: True),
                        mock.patch.object(console, "set_hold", lambda port, on: True),
                        mock.patch.object(console, "startup_enabled", lambda: False),
                        mock.patch.object(console, "desktop_enabled", lambda: False),
                        mock.patch.object(console, "missing_packages", lambda: [])):
            patched.start()
            self.addCleanup(patched.stop)

    def look(self):
        """One round of watch(), which books no second row of rounds beside the window's own."""
        with mock.patch.object(self.window, "after"):
            self.window.watch()
        self.window.update()

    def shown(self):
        """The open tab, by what can be seen: its page, its bold name and its line all agree."""
        self.window.update()
        pages = [name for name, page in self.window.pages.items() if page.winfo_viewable()]
        bold = [name for name, tab in self.window.tabs.items() if "bold" in str(tab.cget("font"))]
        lines = [name for name, tab in self.window.tabs.items() if tab.mark.cget("bg") == self.window.c["accent"]]
        self.assertTrue(pages == bold == lines and len(pages) == 1, (pages, bold, lines))
        return pages[0]

    def words(self, widget=None):
        """Every label and button that can be seen."""
        self.window.update()
        return [found.cget("text") for found in inside(widget or self.window)
                if found.winfo_class() in ("Label", "Button") and found.winfo_viewable() and found.cget("text")]

    def rows(self):
        """The names of the rows on the open tab, from top to bottom."""
        found = [row for row in inside(self.window.pages[self.shown()]) if hasattr(row, "note")]
        return [row.note.master.winfo_children()[0].cget("text")
                for row in sorted(found, key=lambda row: row.winfo_rooty())]

    def key(self, keys, widget=None):
        (widget or self.window).event_generate(keys)
        return self.shown()

    def focused(self, name):
        """Give a tab the focus by a click."""
        self.window.focus_force()
        self.show(name)
        self.wait(lambda: self.window.focus_get() is self.window.tabs[name])

    def ringed(self):
        """The tabs with a ring round them. It is a Frame's: Windows draws none round a Label."""
        rings = {name: tab.master for name, tab in self.window.tabs.items()}
        self.assertEqual({(ring.winfo_class(), str(ring.cget("highlightthickness")), ring.cget("highlightcolor"))
                          for ring in rings.values()}, {("Frame", "1", self.window.c["accent"])})
        return [name for name, ring in rings.items() if ring.cget("highlightbackground") == self.window.c["accent"]]

    def place(self):
        window = self.window
        window.update()
        return window.winfo_width(), window.winfo_height(), window.winfo_x(), window.winfo_y()

    def out_of_reach(self, turns):
        """What stands on the open tab and does not come into view, whole, in this many turns of the wheel."""
        window, canvas, rows = self.window, self.window.scroller.canvas, self.window.agents
        listed = set(inside(rows.body))
        left = {found for found in inside(window.pages[self.shown()]) if found.winfo_viewable()
                and found.winfo_class() in ("Label", "Button", "Menubutton", "Canvas")}
        self.assertTrue(left)

        def seen(found):
            return all(frame.winfo_rooty() <= found.winfo_rooty() and found.winfo_rooty() + found.winfo_height()
                       <= frame.winfo_rooty() + frame.winfo_height()
                       for frame in ((canvas, rows.canvas) if found in listed else (canvas,)))
        for _ in range(turns):
            left -= {found for found in left if seen(found)}
            window.event_generate("<MouseWheel>", delta=-120)
            window.update()
        return left

    def on_file(self, key):
        return json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))[key]


class WhatStandsWhere(Tabs):
    def test_it_opens_on_the_voice_order(self):
        window = self.open()
        self.assertEqual([tab.cget("text") for tab in sorted(window.tabs.values(), key=lambda tab: tab.winfo_rootx())],
                         NAMES)
        self.assertEqual(self.shown(), "Voices")
        words = self.words()
        for expected in ("Voice order", "+  Add provider", "PRIORITY", "Phonon (on your PC)", "OpenRouter (no key)"):
            self.assertIn(expected, words)
        self.assertNotIn("open source", " ".join(words))
        with mock.patch.object(console.webbrowser, "open") as opened:
            window.link.event_generate("<Button-1>", x=5, y=5)
        opened.assert_called_once_with("https://alts.agency")

    def test_each_control_stands_on_one_tab(self):
        self.open()
        rows = {}
        for name in NAMES:
            self.show(name)
            rows[name] = self.rows()
        self.assertEqual(rows, {
            "Voices": [], "Agents": ["Reads Agent Names before talkback"],
            "Playback": ["Talkback Voice", "Hold replies", "Skip summaries", "Volume", "Other sounds while speaking"],
            "General": ["Start with Windows", "Desktop shortcut", "Tailscale devices"]})
        self.assertIn("This PC", self.words())
        self.assertIn("Your other computers", self.words())
        self.assertIn(ADD, self.words())

    def test_a_click_on_each_writes_what_it_did_before(self):
        window = self.open()
        self.show("Playback")
        for switch, key, value in ((window.hold_switch, "hold", True), (window.skip_switch, "skip_summaries", True),
                                   (window.voice_switch, "enabled", False)):
            switch.event_generate("<Button-1>", x=5, y=5)
            self.assertEqual((self.on_file(key), switch.on), (value, value), key)
        for slider, key in ((window.volume_slider, "volume"), (window.lower_slider, "lower_others")):
            for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
                slider.canvas.event_generate(event, x=90, y=12)          # the middle
            self.assertEqual(self.on_file(key), 50)
        self.show("Agents")
        window.names_switch.event_generate("<Button-1>", x=5, y=5)
        self.assertEqual((self.on_file("say_names"), window.names_switch.on), (False, False))
        self.show("General")
        self.click()
        self.assertTrue(self.on_file("tailscale_devices"))
        with mock.patch.object(console, "set_startup", return_value=True) as startup, \
                mock.patch.object(console, "set_desktop", return_value=True) as desktop, \
                mock.patch.object(console, "startup_enabled", lambda: True), \
                mock.patch.object(console, "desktop_enabled", lambda: True):
            window.switch.event_generate("<Button-1>", x=5, y=5)
            window.desktop_switch.event_generate("<Button-1>", x=5, y=5)
            self.wait(lambda: startup.called and desktop.called and window.results.empty())
        startup.assert_called_once_with(True)
        desktop.assert_called_once_with(True)

    def test_a_new_install_says_something_on_each(self):
        with mock.patch.object(tailnet, "command", lambda: None):
            talkback.SETTINGS.write_text(json.dumps({"version": 7, "port": self.port, "sources": [
                next(source for source in talkback.SOURCES if source["id"] == "phonon")]}), encoding="utf-8")
            self.open()
            for name, expected in zip(NAMES, ("Phonon (on your PC)", "Hold replies", NO_AGENTS, "Get Tailscale")):
                self.show(name)
                self.assertIn(expected, self.words(self.window.body))

    def test_the_line_at_the_bottom_shows_on_every_tab(self):
        for problem, missing, says in ((["settings.json could not be read"], [], "settings.json could not be read"),
                                       ([], ["pystray"], "Missing: pystray")):
            with self.subTest(says), mock.patch.object(console, "missing_packages", lambda: missing):
                window = self.open()
                window.settings.problems = problem
                window.refresh()
                for name in NAMES:
                    self.show(name)
                    self.assertIn(says, self.words())
                    self.assertLessEqual(window.status.winfo_rooty() + window.status.winfo_height(),
                                         window.winfo_rooty() + window.winfo_height())
                self.close()


class HowTheyOpen(Tabs):
    def test_a_click_and_ctrl_tab_round_the_ends(self):
        self.open()
        for name in ("General", "Playback", "Agents", "Voices"):
            self.show(name)
            self.assertEqual(self.shown(), name)
        self.window.focus_force()
        self.wait(lambda: self.window.focus_get() is not None)
        self.assertEqual([self.key("<Control-Tab>") for _ in range(4)], ["Playback", "Agents", "General", "Voices"])
        self.assertEqual([self.key("<Control-Shift-Tab>") for _ in range(4)],
                         ["General", "Agents", "Playback", "Voices"])

    def test_ctrl_tab_moves_no_other_focus(self):
        window = self.open()
        other = console.entry_box(window.top, window.c)       # any control that Tk's own Tab reaches
        other.pack()
        window.focus_force()
        other.focus_set()
        self.wait(lambda: window.focus_get() is other)
        for keys, name in (("<Control-Tab>", "Playback"), ("<Control-Shift-Tab>", "Voices")):
            self.assertEqual(self.key(keys, other), name)
            self.assertIs(window.focus_get(), other)

    def test_the_arrows_go_to_the_tab_beside_and_stop_at_the_ends(self):
        self.open()
        self.focused("Playback")
        seen = []
        for keys in ("<Right>", "<Left>", "<Left>", "<Left>", "<Right>", "<Right>", "<Right>", "<Right>"):
            seen.append(self.key(keys, self.window.focus_get()))
            self.assertIs(self.window.focus_get(), self.window.tabs[seen[-1]])
        self.assertEqual(seen, ["Agents", "Playback", "Voices", "Voices", "Playback", "Agents", "General", "General"])
        self.assertEqual(self.key("<Control-Tab>", self.window.focus_get()), "Voices")
        self.assertIs(self.window.focus_get(), self.window.tabs["Voices"])

    def test_the_arrows_do_nothing_while_no_tab_has_the_focus(self):
        self.open()
        self.window.focus_force()
        self.assertEqual(self.key("<Right>"), "Voices")

    def test_the_tab_key_reaches_the_open_tab_which_shows_it(self):
        window = self.open()
        self.show("Agents")
        window.focus_force()
        window.focus_set()
        self.wait(lambda: window.focus_get() is window)
        window.event_generate("<Tab>")
        window.update()
        tab = window.tabs["Agents"]
        self.assertIs(window.focus_get(), tab)
        self.assertEqual(self.ringed(), ["Agents"])
        self.key("<Right>", tab)
        self.assertEqual(self.ringed(), ["General"])
        window.focus_set()
        window.update()
        self.assertEqual(self.ringed(), [])


class TheWindowStays(Tabs):
    def test_the_names_stand_still(self):
        for dark in (False, True):
            with mock.patch.object(console, "windows_is_dark", lambda dark=dark: dark):
                window = self.open()
            seen = {}
            for name in NAMES:
                self.show(name)
                self.assertEqual(self.shown(), name)
                seen[name] = [(tab.winfo_rootx(), tab.winfo_rooty(), tab.winfo_width(), tab.mark.winfo_rootx(),
                               tab.mark.winfo_width()) for tab in window.tabs.values()]
                tab = window.tabs[name]
                self.assertEqual(tab.winfo_width(), tab.winfo_reqwidth(), "more room than the bold name needs")
                self.assertEqual(tab.mark.winfo_width(), tab.master.winfo_width())
            self.assertEqual([seen[name] for name in NAMES], [seen["Voices"]] * 4, dark)
            self.assertEqual({tab.cget("anchor") for tab in window.tabs.values()}, {"w"})
            self.close()

    def test_one_size_and_one_place_for_all_tabs(self):
        window = self.open()
        for problems in ([], ["a problem"]):
            window.settings.problems = problems
            window.refresh()
            before = self.place()
            for state in (SPEAKS, HOLDS, OFF):
                self.state = state
                self.look()
                for name in NAMES:
                    self.show(name)
                    self.assertEqual((self.place(), name), (before, name), (state, problems))
                    self.assertEqual(window.scroller.canvas.yview(), (0.0, 1.0), "cut off")

    def test_many_devices_make_all_tabs_as_tall(self):
        self.saved(tailscale_devices=True)
        (self.dir / "devices.json").write_text(json.dumps({str(n): device(f"pc-{n}") for n in range(9)}),
                                               encoding="utf-8")
        window = self.open()
        before = self.place()
        for name in NAMES:
            self.show(name)
            self.assertEqual(self.place(), before)
        self.assertGreater(before[1], 560)

    def test_the_wheel_moves_nothing_that_fits(self):
        window = self.open()
        for name in NAMES:
            self.show(name)
            for delta in (120, -120, -120, 120, 120):
                window.event_generate("<MouseWheel>", delta=delta)
                window.update()
                self.assertEqual(window.scroller.canvas.canvasy(0), 0, name)

    def test_on_a_small_screen_the_wheel_brings_everything_into_view(self):
        for problem in ([], ["a problem"]):
            with self.subTest(problem), mock.patch.object(console, "work_area", lambda window: SMALL), \
                    mock.patch.object(console.Console, "winfo_screenheight", lambda window: 614):
                window = self.open()
                window.settings.problems = problem
                window.refresh()
                window.update()
                x, y, wider, higher = window._frame()
                self.assertGreaterEqual((x, y), (0, 0))
                self.assertLessEqual(x + window.winfo_width() + wider, SMALL[2])
                self.assertLessEqual(y + window.winfo_height() + higher, SMALL[3])
                canvas, scrolled = window.scroller.canvas, False
                for name in NAMES:
                    self.show(name)
                    self.assertEqual(canvas.canvasy(0), 0, "it opens at its top")
                    self.assertEqual(self.out_of_reach(12), set(), name)
                    scrolled = scrolled or canvas.canvasy(0) > 0
                self.assertTrue(scrolled, "nothing had to scroll")
                self.close()


class ThePageStaysWhereItWasScrolled(Tabs):
    """Rows that are drawn again are lower than they will be for a moment. The page must not follow that."""

    def on_screen(self, height):
        for patched in (mock.patch.object(console, "work_area", lambda window: (0, 0, 1920, height - 48)),
                        mock.patch.object(console.Console, "winfo_screenheight", lambda window: height)):
            patched.start()
            self.addCleanup(patched.stop)

    def in_view(self, widget):
        canvas = self.window.scroller.canvas
        return canvas.winfo_rooty() <= widget.winfo_rooty() and \
            widget.winfo_rooty() + widget.winfo_height() <= canvas.winfo_rooty() + canvas.winfo_height()

    def test_remove_and_allow_leave_the_row_in_view(self):
        self.saved(tailscale_devices=True)
        for height, count in ((1080, 9), (864, 6), (614, 1), (614, 9)):
            with self.subTest(height=height, count=count):
                self.on_screen(height)
                (self.dir / "devices.json").write_text(json.dumps(
                    {str(n): device(f"pc-{n}", f"2026-12-{28 - n:02} 10:00") for n in range(count)}), encoding="utf-8")
                window = self.open()
                self.show("General")
                canvas, last = window.scroller.canvas, f"pc-{count - 1}"
                canvas.yview_moveto(1)
                window.update()
                top = canvas.canvasy(0)
                self.assertGreater(top, 0)
                for words, after in (("Remove", "Allow"), ("Allow", "Remove")):
                    seen = []
                    canvas.configure(yscrollcommand=lambda *view: seen.append(canvas.canvasy(0)))
                    self.press(words, under=last)
                    window.update()
                    self.assertEqual((canvas.canvasy(0), set(seen) - {top}), (top, set()), "it jumped")
                    self.assertTrue(self.in_view(self.button(after, under=last)))
                self.close()

    def test_a_list_that_got_shorter_ends_at_its_last_row(self):
        self.saved(tailscale_devices=True)
        self.on_screen(614)
        rows = {str(n): device(f"pc-{n}") for n in range(9)}
        (self.dir / "devices.json").write_text(json.dumps(rows), encoding="utf-8")
        window = self.open()
        self.show("General")
        window.scroller.canvas.yview_moveto(1)
        (self.dir / "devices.json").write_text(json.dumps({"0": rows["0"]}), encoding="utf-8")
        self.look()
        self.assertEqual(window.scroller.canvas.yview()[1], 1.0)
        self.assertTrue(self.in_view(self.button("Remove")))

    def test_a_provider_that_changed_leaves_the_voice_order_where_it_was(self):
        self.on_screen(500)
        window = self.open()
        canvas = window.scroller.canvas
        canvas.yview_moveto(1)
        window.update()
        top, drawn = canvas.canvasy(0), window.provider_body
        self.assertGreater(top, 0)
        window.settings["sources"][0]["label"] = "Another name"
        window.save_and_reload()
        window.update()
        self.assertIsNot(window.provider_body, drawn)
        self.assertEqual(canvas.canvasy(0), top)


class WhileAnotherTabIsOpen(Tabs):
    def hold_row(self):
        switch = self.window.hold_switch
        return (switch.master.note.cget("text") if switch.master.note.winfo_viewable() else None), switch.on, \
            switch.faded

    def test_hold_by_the_tray_is_right_when_playback_opens_and_at_once_while_it_is_open(self):
        self.open()
        self.show("General")
        self.state = HOLDS
        self.look()
        self.show("Playback")
        self.assertEqual(self.hold_row(), (WAITS, True, False))
        for state, row in ((SPEAKS, (None, False, False)), (OFF, (NOTHING_KEPT, False, True)),
                           (HOLDS, (WAITS, True, False)), (SPEAKS, (None, False, False))):
            self.state = state
            self.look()
            self.assertEqual(self.hold_row(), row)

    def test_a_change_of_settings_by_hand_too(self):
        window = self.open()
        self.show("Playback")
        self.saved(volume=35, tailscale_devices=True, sources=talkback.SOURCES[:1])
        window.stamp = 0                       # two writes can fall in one tick of the file's clock
        self.look()
        self.assertEqual((window.volume_slider.value, window.devices_switch.on), (35, True))
        self.show("Voices")
        self.assertEqual(len(window.provider_order), 1)
        self.assertNotIn("Groq (no key)", self.words())


class RightAtTheMomentItOpens(Tabs):
    """What changed since the last round of watch(). No round comes in these tests: the window's own never runs."""

    hold_row = WhileAnotherTabIsOpen.hold_row

    def setUp(self):
        super().setUp()
        still = mock.patch.object(console.Console, "watch")
        still.start()
        self.addCleanup(still.stop)

    def seen_first(self, name, look):
        """What look() finds at the first moment the page of this tab can be seen, opened from Voices."""
        self.show("Voices")
        found, page = [], self.window.pages[name]
        bound = page.bind("<Map>", lambda event: found.append(look()))
        self.show(name)
        page.unbind("<Map>", bound)
        self.assertEqual(len(found), 1)
        self.assertEqual(look(), found[0], "it changed after it was seen")
        return found[0]

    def playback(self):
        return self.window.voice_switch.on, self.window.hold_switch.on, self.window.hold_switch.faded, \
            self.window.hold_switch.master.note.cget("text")

    def test_hold_and_talkback_voice_as_the_program_has_them(self):
        self.open()
        for state, row in ((HOLDS, (True, True, False, WAITS)), (SPEAKS, (True, False, False, "")),
                           (OFF, (False, False, True, NOTHING_KEPT)), (SPEAKS, (True, False, False, ""))):
            self.state = state
            self.assertEqual(self.seen_first("Playback", self.playback), row)

    def test_the_keyboard_opens_it_as_right(self):
        self.open()
        self.focused("Voices")
        self.state = HOLDS
        self.assertEqual(self.key("<Right>", self.window.focus_get()), "Playback")
        self.assertEqual(self.hold_row(), (WAITS, True, False))
        self.state = OFF
        self.assertEqual([self.key("<Control-Tab>") for _ in range(4)][-1], "Playback")
        self.assertEqual(self.hold_row(), (NOTHING_KEPT, False, True))

    def test_playback_as_settings_json_has_it(self):
        window = self.open()

        def look():
            return window.skip_switch.on, window.volume_slider.value, window.lower_slider.value
        self.saved(skip_summaries=True, volume=35, lower_others=60)
        window.stamp = 0                       # two writes can fall in one tick of the file's clock
        self.assertEqual(self.seen_first("Playback", look), (True, 35, 60))
        self.saved(volume=80, lower_others=10)
        window.toggle_names(False)             # a save on another tab reads the file, so its stamp is no news
        self.assertEqual(self.seen_first("Playback", look), (False, 80, 10))

    def test_a_new_computer_on_general(self):
        self.saved(tailscale_devices=True)
        self.open()
        devices = {}
        for name in ("desk", "travellaptop"):
            devices[name] = device(name)
            (self.dir / "devices.json").write_text(json.dumps(devices), encoding="utf-8")
            self.assertEqual(self.seen_first("General", self.panel)[::3], list(devices))
        self.door('{"entry": 0, "problem": "port"}')
        self.assertEqual(self.seen_first("General", self.panel)[0], SHUT)

    def test_a_voice_picked_in_the_tray_on_voices(self):
        window = self.open()
        self.show("General")
        self.saved(sources=talkback.SOURCES[::-1])
        window.stamp = 0
        self.show("Voices")
        self.assertEqual(window.provider_order, [source["id"] for source in window.settings["sources"]])
        self.assertEqual(window.provider_order[0], talkback.SOURCES[-1]["id"])

    def test_a_click_on_its_way_stays_and_what_comes_after_it_shows(self):
        for name, clicked, row, then, after in (
                ("hold_switch", "set_hold", (True, True, False, WAITS), OFF, (False, False, True, NOTHING_KEPT)),
                ("voice_switch", "set_speaking", (False, False, True, NOTHING_KEPT), HOLDS,
                 (True, True, False, WAITS))):
            with self.subTest(name):
                go = threading.Event()
                self.addCleanup(go.set)
                self.saved()
                self.state = SPEAKS
                window = self.open()
                self.show("Playback")
                with mock.patch.object(console, clicked, lambda port, on: go.wait(10)):
                    getattr(window, name).event_generate("<Button-1>", x=5, y=5)
                    for tab in ("General", "Voices"):
                        self.show(tab)
                        self.show("Playback")
                        self.assertEqual((self.playback(), window.untold), (row, 1))
                    go.set()
                    self.wait(lambda: not window.untold)
                self.state = then
                self.assertEqual(self.seen_first("Playback", self.playback), after)
                self.close()

    def test_it_starts_while_the_program_writes_settings_json(self):
        for number, step in enumerate(("_tab_bar", "_voices_page", "_playback_page", "_agents_page", "_general_page")):
            with self.subTest(step):
                self.saved()
                build = getattr(console.Console, step)

                def meanwhile(window, *page):
                    build(window, *page)
                    talkback.Settings().note_talker({"id": f"00000000-0000-4000-8000-{number:012}", "name": "shop",
                                                     "folder": "work/shop"}, "2026-12-20 10:00:00")
                    self.saved(**{**json.loads(talkback.SETTINGS.read_text(encoding="utf-8")), "volume": 35})
                    window.stamp = 0           # two writes can fall in one tick of the file's clock
                with mock.patch.object(console.Console, step, meanwhile):
                    window = self.open()
                self.assertEqual((self.shown(), window.volume_slider.value), ("Voices", 35))
                self.show("Agents")
                self.assertEqual([line["folder"].cget("text") for line in window.agents.lines.values()], ["shop"])
                self.close()

    def test_no_talkback_runs(self):
        with mock.patch.object(console, "program_state", PROGRAM_STATE):       # nothing answers on this port
            window = self.open()
            self.assertEqual(self.shown(), "Voices")
            self.saved(hold=True)
            window.stamp = 0
            self.assertEqual(self.seen_first("Playback", self.playback), (True, True, False, WAITS))
            for name in NAMES:
                start = time.monotonic()
                self.show(name)
                self.assertLess(time.monotonic() - start, 0.9, name)
                self.assertEqual(self.shown(), name)


class TheWholeWalk(Tabs):
    """The way of a user through the real tabs: a new install, then many agents and another computer, then a small
    screen, then a program that changes things while another tab is open."""

    def speaks(self, number):
        """The program hears an agent, and writes it to settings.json."""
        name = f"project-{number}"
        talkback.Settings().note_talker({"id": f"00000000-0000-4000-8000-{number:012}", "name": name,
                                         "folder": f"work/{name}"}, f"2026-12-20 10:{number:02}:00")
        self.window.stamp = 0                  # two writes can fall in one tick of the file's clock

    def agents(self):
        """The bold names in the list that are in view, whole, from top to bottom."""
        self.window.update()
        view = self.window.agents.canvas
        seen = [line for line in self.window.agents.lines.values() if line["holder"].winfo_viewable()
                and view.winfo_rooty() <= line["holder"].winfo_rooty() and line["holder"].winfo_rooty()
                + line["holder"].winfo_height() <= view.winfo_rooty() + view.winfo_height()]
        return [line["folder"].cget("text") for line in sorted(seen, key=lambda line: line["holder"].winfo_rooty())]

    def test_from_a_new_install_to_a_program_that_changes_things(self):
        running = tailnet.status()
        with mock.patch.object(tailnet, "status", lambda: None):
            window = self.open()
            self.assertEqual(self.shown(), "Voices")
            for name, expected in zip(NAMES, ({"Phonon (on your PC)", "Free"}, {"Talkback Voice", "Volume"},
                                              {NO_AGENTS}, {NOT_RUNNING, "Get Tailscale", ADD})):
                self.show(name)
                self.assertLessEqual(expected, set(self.words(window.pages[name])), name)

        window.tailnet_answered(window.asked, running)
        for number in range(19):
            self.speaks(number)
        self.show("General")
        self.click()
        (self.dir / "devices.json").write_text(json.dumps({LAPTOP_ID: device("travellaptop01")}), encoding="utf-8")
        self.look()
        self.assertEqual(self.panel()[::2], ["travellaptop01", "Remove"])
        size = self.place()
        for name in NAMES:
            self.show(name)
            self.assertEqual((self.place(), window.scroller.canvas.yview()), (size, (0.0, 1.0)), name)
        self.show("Agents")
        self.assertEqual(self.agents()[:5], [f"project-{number}" for number in (18, 17, 16, 15, 14)])
        self.assertNotIn("project-0", self.agents())
        for _ in range(40):
            window.event_generate("<MouseWheel>", delta=-120)
        self.assertEqual(self.agents()[-1], "project-0")
        self.close()

        with mock.patch.object(console, "work_area", lambda window: SMALL), \
                mock.patch.object(console.Console, "winfo_screenheight", lambda window: 614):
            window = self.open()
            size = self.place()
            for name in NAMES:
                self.show(name)
                self.assertEqual(self.place(), size, name)
                self.assertEqual(self.out_of_reach(90 if name == "Agents" else 12), set(), name)
            self.press("Remove")                       # General is still open, scrolled to its end
            self.assertEqual(self.panel(), ["travellaptop01", "Removed", "Allow"])
            self.close()

        window = self.open()
        self.show("Voices")
        self.state = HOLDS
        self.speaks(20)
        self.look()
        self.show("Playback")
        self.assertIn(WAITS, self.words())
        self.assertTrue(window.hold_switch.on)
        self.state = SPEAKS
        self.look()
        self.assertNotIn(WAITS, self.words())
        self.assertFalse(window.hold_switch.on)
        self.show("Agents")
        self.assertEqual(self.agents()[:2], ["project-20", "project-18"])
        self.speaks(21)
        self.look()
        self.assertEqual(self.agents()[:2], ["project-21", "project-20"])


# Imported to build on, not to run here a second time.
del Window

if __name__ == "__main__":
    unittest.main()
