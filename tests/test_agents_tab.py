"""The tab Agents of the setup window: the list of agents, what a click in it writes, and that it follows the program
while no row in view moves.

    python -m unittest discover -s tests -p test_agents_tab.py

A file of its own beside test_tabs.py, whose window and stand-ins it uses, so that neither runs for too long.
No test makes a sound, runs the real tailscale, writes a shortcut or leaves 127.0.0.1.
"""
import ctypes
import json
import unittest
from unittest import mock

from test_setup import HAVE_CONSOLE, talkback
from test_tabs import NO_AGENTS, SMALL, Tabs
from test_voices_by_agent import two_providers

if HAVE_CONSOLE:
    import console


def folder(number):
    """A made-up agent, as send.py names it."""
    name = ("web-shop", "blog")[number] if number < 2 else f"project-{number}"
    return {"id": f"00000000-0000-4000-8000-{number:012}", "name": name, "folder": f"work/{name}"}


class TheAgents(Tabs):
    """The list on Agents. Folder 0 was heard last."""

    def folders(self, count, **changed):
        """settings.json with this many folders; `changed` is by "f<number>"."""
        self.saved(sources=two_providers(self.dir), talkers={
            folder(number)["id"]: {"name": folder(number)["name"], "folder": folder(number)["folder"], "voice": None,
                                   "first": "2026-12-01 01:00:00",
                                   "last": f"2026-12-20 {23 - number // 60:02}:{59 - number % 60:02}:00",
                                   **changed.get(f"f{number}", {})}
            for number in range(count)})

    def opened(self, count=19, **changed):
        self.folders(count, **changed)
        self.open()
        self.show("Agents")
        return self.window.agents

    def round(self):
        self.window.stamp = 0                  # two writes can fall in one tick of the file's clock
        self.look()

    def speaks(self, number, now="2026-12-26 01:00:00"):
        talkback.Settings().note_talker(folder(number), now)
        self.round()

    def on_disk(self, change):
        """A change of the talkers in settings.json, then a round of watch()."""
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        change(saved["talkers"])
        talkback.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")
        self.round()

    def line(self, number):
        return self.window.agents.lines[folder(number)["id"]]

    def names(self):
        """The bold names as they stand on the screen, from top to bottom, each in a row of its own."""
        self.window.update()
        lines = sorted(self.window.agents.lines.values(), key=lambda line: line["holder"].winfo_rooty())
        for above, below in zip(lines, lines[1:]):
            self.assertEqual(above["holder"].winfo_rooty() + above["holder"].winfo_height(),
                             below["holder"].winfo_rooty())
        return [line["folder"].cget("text") for line in lines]

    def in_view(self, widget):
        """Whether all of it is inside the list, and that inside the window."""
        self.window.update()
        top, bottom = widget.winfo_rooty(), widget.winfo_rooty() + widget.winfo_height()
        for frame in (self.window.agents.canvas, self.window.scroller.canvas, self.window):
            if top < frame.winfo_rooty() or bottom > frame.winfo_rooty() + frame.winfo_height():
                return False
        return bool(widget.winfo_viewable())

    def wheel(self, widget, times, delta=-120):
        for _ in range(times):
            widget.event_generate("<MouseWheel>", delta=delta)
        self.window.update()

    def middle(self):
        """Scroll to the middle of 19 folders: the number of the third row in view, and where it is on the screen."""
        self.window.agents.canvas.yview_moveto(0.4)
        self.window.update()
        seen = [number for number in range(19) if self.in_view(self.line(number)["holder"])]
        self.assertGreater(seen[0], 3)
        return seen[2], self.line(seen[2])["holder"].winfo_rooty()

    def click_on(self, switch):
        switch.event_generate("<Button-1>", x=5, y=5)
        self.window.update()

    def talkers(self, number):
        return self.on_file("talkers")[folder(number)["id"]]

    def menu(self, number):
        """What the voice menu of a row holds when it opens: {provider: {model: the menu of its voices}}."""
        def under(menu):
            return {menu.entrycget(index, "label"): menu.nametowidget(menu.entrycget(index, "menu"))
                    for index in range(menu.index("end") + 1)}
        selector = self.line(number)["selector"]
        menu = selector.nametowidget(selector.cget("menu"))
        menu.tk.call(menu.cget("postcommand"))
        return {provider: under(models) for provider, models in under(menu).items()}

    def test_nineteen_folders_the_last_heard_first_and_the_wheel_over_a_row(self):
        self.folders(19)
        window = self.open()
        size = self.place()
        self.show("Agents")
        self.assertEqual(self.place(), size)
        self.assertEqual(self.names(), [folder(number)["name"] for number in range(19)])
        self.assertIn("Your agent's names are as registered in the list below.", self.words())
        self.assertTrue(window.names_switch.winfo_viewable())
        self.assertTrue(all(self.in_view(self.line(number)["holder"]) for number in range(5)))
        self.assertFalse(self.in_view(self.line(18)["holder"]))
        self.wheel(self.line(0)["selector"], 40)
        self.assertTrue(self.in_view(self.line(18)["holder"]))
        self.assertEqual(window.scroller.canvas.canvasy(0), 0)
        self.show("Playback")
        self.show("Agents")
        self.assertTrue(self.in_view(self.line(0)["holder"]), "it opens at its top")

    def test_the_switches_and_the_menu_write_and_show(self):
        window = self.window = self.opened(3, f1={"given": {"openrouter": {"HeyGen": "weston"}}}).app
        line = self.line(1)
        self.assertEqual((line["selector"].cget("text"), line["selector"].cget("state")),
                         ("weston (HeyGen | OpenRouter)  \u25be", "disabled"))
        self.click_on(line["switch"])
        self.assertEqual(self.talkers(1)["voice"], {"source": "openrouter", "set": "HeyGen", "voice": "weston"})
        self.assertEqual((line["switch"].on, line["selector"].cget("state")), (True, "normal"))
        voices = self.menu(1)["Groq"]["Orpheus"]
        voices.invoke([voices.entrycget(index, "label") for index in range(voices.index("end") + 1)].index("troy"))
        window.update()
        self.assertEqual(self.talkers(1)["voice"], {"source": "groq", "set": "Orpheus", "voice": "troy"})
        self.assertEqual(line["selector"].cget("text"), "troy (Orpheus | Groq)  \u25be")
        self.click_on(line["speaks"])
        self.assertEqual((self.talkers(1)["speaks"], line["folder"].cget("fg"), line["selector"].cget("state")),
                         (False, window.c["muted"], "disabled"))
        self.click_on(line["speaks"])
        self.click_on(line["switch"])
        self.assertEqual((self.talkers(1).get("speaks", True), self.talkers(1)["voice"], line["folder"].cget("fg")),
                         (True, None, window.c["text"]))
        self.assertIs(self.line(1), line)

    def test_a_known_agent_that_replies_moves_nothing(self):
        self.opened()
        self.middle()
        before = dict(self.window.agents.lines), self.names(), self.window.agents.canvas.canvasy(0)
        self.speaks(17)
        self.assertEqual((self.window.agents.lines, self.names(), self.window.agents.canvas.canvasy(0)), before)
        self.show("Voices")
        self.show("Agents")
        self.assertEqual(self.names()[:2], ["project-17", "web-shop"])

    def test_scrolled_down_what_comes_and_goes_above_leaves_the_rows_in_view(self):
        rows = self.opened()
        seen, where = self.middle()
        gone = {"voice": {"source": "groq", "set": "Orpheus", "voice": "gone"}}
        for change in (lambda: self.speaks(30),
                       lambda: self.on_disk(lambda talkers: talkers.pop(folder(1)["id"])),
                       lambda: self.on_disk(lambda talkers: talkers[folder(2)["id"]].update(gone)),
                       lambda: self.on_disk(lambda talkers: talkers[folder(2)["id"]].update(voice=None))):
            top = rows.canvas.canvasy(0)
            change()
            self.assertEqual(self.line(seen)["holder"].winfo_rooty(), where)
            self.assertNotEqual(rows.canvas.canvasy(0), top)
        self.assertEqual(self.names()[:3], ["project-30", "web-shop", "project-2"])
        self.assertFalse(self.in_view(self.line(30)["holder"]))
        self.wheel(self.line(seen)["folder"], 40, 120)
        self.assertTrue(self.in_view(self.line(30)["holder"]))

    def title_bar(self, command, state):
        """Minimise (0xF020) or restore (0xF120) as a click on the window's own button or on the taskbar does."""
        user32 = ctypes.windll.user32
        user32.PostMessageW(user32.GetParent(self.window.winfo_id()), 0x112, command, 0)
        self.wait(lambda: self.window.state() == state)

    def test_what_changes_while_the_window_is_minimised_leaves_the_rows_in_view(self):
        rows = self.opened()
        seen, where = self.middle()
        where -= rows.canvas.winfo_rooty()
        gone = {"voice": {"source": "groq", "set": "Orpheus", "voice": "gone"}}
        for change in (lambda: self.speaks(30),
                       lambda: self.on_disk(lambda talkers: talkers.pop(folder(1)["id"])),
                       lambda: self.on_disk(lambda talkers: talkers[folder(2)["id"]].update(gone))):
            self.title_bar(0xF020, "iconic")
            top = rows.canvas.canvasy(0)
            change()
            self.assertNotEqual(rows.canvas.canvasy(0), top)
            self.title_bar(0xF120, "normal")
            self.window.update()
            self.assertEqual(self.line(seen)["holder"].winfo_rooty() - rows.canvas.winfo_rooty(), where)
            self.assertEqual(rows.body.winfo_y(), -rows.canvas.canvasy(0))
        self.speaks(31)
        self.assertEqual(self.line(seen)["holder"].winfo_rooty() - rows.canvas.winfo_rooty(), where)

    def test_a_list_that_became_too_short_ends_at_its_last_row(self):
        rows = self.opened()
        rows.canvas.yview_moveto(1)
        self.on_disk(lambda talkers: [talkers.pop(folder(number)["id"]) for number in range(12)])
        self.assertEqual(rows.canvas.yview()[1], 1.0)
        self.assertTrue(self.in_view(self.line(18)["holder"]))
        self.on_disk(lambda talkers: [talkers.pop(folder(number)["id"]) for number in range(12, 17)])
        self.assertEqual((rows.canvas.canvasy(0), self.names()), (0, ["project-17", "project-18"]))
        self.on_disk(lambda talkers: talkers.clear())
        self.assertIn(NO_AGENTS, self.words())
        self.speaks(0)
        self.assertNotIn(NO_AGENTS, self.words())
        self.assertEqual(self.names(), ["web-shop"])

    def test_at_the_top_a_new_agent_is_seen_at_once(self):
        for count in (19, 2, 0):
            with self.subTest(count):
                self.opened(count)
                self.speaks(30)
                self.assertEqual(self.names()[:2], ["project-30", "web-shop"][:count + 1])
                self.assertTrue(self.in_view(self.line(30)["holder"]))
                self.close()

    def test_one_that_spoke_while_another_tab_was_open(self):
        window = self.opened(3).app
        for number, meanwhile in ((30, lambda: window.toggle_hold(True)), (31, lambda: window.set_volume(50)),
                                  (32, self.look), (33, lambda: setattr(window, "stamp", 0))):
            self.show("Playback")
            talkback.Settings().note_talker(folder(number), f"2026-12-26 01:00:{number}")
            meanwhile()
            self.assertNotIn(folder(number)["id"], window.agents.lines)
            self.show("Agents")
            self.assertEqual(self.names()[0], folder(number)["name"])

    def test_a_click_on_this_tab_that_read_the_file_first(self):
        window = self.opened(3).app
        talkback.Settings().note_talker(folder(30), "2026-12-26 01:00:00")
        self.click_on(window.names_switch)
        self.look()
        self.assertEqual(self.names()[0], "project-30")
        self.assertFalse(window.names_switch.on)

    def test_another_order_of_voices_and_a_new_provider(self):
        window = self.opened(3).app
        self.assertIn("(HeyGen | OpenRouter)", self.line(0)["selector"].cget("text"))
        self.menu(0)
        self.show("Voices")
        window.provider_lines["groq"]["up"].invoke()
        window.settings["sources"].append(dict(two_providers(self.dir)[1], id="third", label="Third"))
        window.save_and_reload()
        self.show("Agents")
        for number in range(3):
            self.assertIn("(Orpheus | Groq)", self.line(number)["selector"].cget("text"))
        self.assertEqual(list(self.menu(0)), ["Groq", "OpenRouter", "Phonon (on your PC)", "Third"])

    def test_no_row_is_made_before_the_tab_opens(self):
        self.folders(200)
        with mock.patch.object(console.AgentList, "_line", autospec=True, side_effect=console.AgentList._line) as made:
            window = self.open()
            for name in ("Playback", "General", "Voices"):
                self.show(name)
                self.speaks(0)
            self.assertEqual((made.call_count, window.agents.lines), (0, {}))

    def test_past_the_most_folders_the_one_unheard_for_longest_makes_room(self):
        with mock.patch.object(talkback, "MAX_TALKERS", 19):          # 200 rows take Windows long to make and end
            rows = self.opened()
            before = dict(rows.lines)
            self.speaks(30)
        self.assertEqual(self.names()[:2] + self.names()[-1:], ["project-30", "web-shop", "project-17"])
        self.assertTrue(all(rows.lines[key] is line for key, line in before.items() if key != folder(18)["id"]))

    def test_a_click_on_a_folder_that_is_no_longer_listed(self):
        window = self.opened(3).app
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        del saved["talkers"][folder(1)["id"]]
        talkback.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")
        self.click_on(self.line(1)["speaks"])
        self.assertEqual(self.on_file("talkers"), saved["talkers"])
        self.assertEqual(self.names(), ["web-shop", "project-2"])

    def test_on_a_small_screen_the_list_gets_shorter(self):
        for problem in ([], ["a problem"]):
            with self.subTest(problem), mock.patch.object(console, "work_area", lambda window: SMALL), \
                    mock.patch.object(console.Console, "winfo_screenheight", lambda window: 614):
                window = self.opened().app
                window.settings.problems = problem
                window.refresh()
                window.update()
                self.assertEqual(window.scroller.canvas.yview(), (0.0, 1.0))
                self.assertTrue(window.names_switch.winfo_viewable())
                self.assertTrue(self.in_view(self.line(1)["holder"]))
                self.wheel(self.line(0)["folder"], 90)
                self.assertTrue(self.in_view(self.line(18)["holder"]))
                self.close()

    def test_the_whole_path_shows_beside_a_cut_name_and_goes_with_its_tab(self):
        path = "work/a-name-that-is-far-too-long-to-stand-in-a-row"
        rows = self.opened(3, f0={"folder": path})
        self.assertIn("\u2026", self.line(0)["folder"].cget("text"))
        row = self.line(0)["folder"].master.master
        for leaves in (lambda: self.show("Voices"),
                       lambda: self.on_disk(lambda talkers: talkers.pop(folder(0)["id"]))):
            self.show("Agents")
            row.event_generate("<Enter>")
            self.wait(lambda: rows.tip)
            self.assertEqual(rows.tip.winfo_children()[0].cget("text"), path)
            leaves()
            self.assertIsNone(rows.tip)


if __name__ == "__main__":
    unittest.main()
