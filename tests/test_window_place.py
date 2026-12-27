"""Where the setup window stands: whole on a small screen when it opens, and after that where the user put it.

    python -m unittest discover -s tests -p test_window_place.py

The window is the real one; the work area is replaced, because a test cannot count on a second monitor.
No test makes a sound, runs the real tailscale or leaves 127.0.0.1.
"""
import ctypes
import json
import unittest
from unittest import mock

from test_devices import TALKER, device
from test_devices_window import Window
from test_setup import HAVE_CONSOLE, talkback

if HAVE_CONSOLE:
    import console

SMALL = (0, 0, 1093, 566)             # 1366 x 768 at 125 %, less the taskbar
LARGE = (0, 0, 2560, 1392)
MINIMISE, RESTORE = 0xF020, 0xF120
RIGHT, LEFT = (2560, 0, 4480, 1040), (-1920, 0, 0, 1040)


class Place(Window):
    def on(self, area, screen=1440):
        for patched in (mock.patch.object(console, "work_area", lambda window: area),
                        mock.patch.object(console.Console, "winfo_screenheight", lambda window: screen)):
            patched.start()
            self.addCleanup(patched.stop)

    def opened(self, area, screen=1440, first=None):
        """A window that is done opening; `first` is where Windows placed it."""
        self.on(area, screen)
        if first:
            set_up = console.Console._build
            placed = mock.patch.object(console.Console, "_build",
                                       lambda window: (set_up(window), window.geometry("+{}+{}".format(*first))))
            placed.start()
            self.addCleanup(placed.stop)
        window = self.open()
        window.maxsize(5000, 5000)                             # else Windows cuts it to the real screen
        window.update()
        return window

    def put(self, x, y):
        self.window.geometry(f"+{x}+{y}")
        self.window.update()
        self.assertEqual(self.at(), (x, y))

    def at(self):
        return self.window.winfo_x(), self.window.winfo_y()

    def end(self):
        """The lower edge of the window with its frame."""
        window = self.window
        return window.winfo_rooty() + window.winfo_height() + window.winfo_rootx() - window.winfo_x()

    def words(self, count):
        """Give a row of the tallest page this many lines more than fit into the lowest window."""
        self.window.skip_switch.master.note.configure(text="\n".join(["words"] * (8 + count)))

    def lines(self, count):
        """The same, and fit the window; the height it gained."""
        before = self.window.winfo_height()
        self.words(count)
        self.window.fit()
        self.window.update()
        return self.window.winfo_height() - before


class AtOpening(Place):
    def test_a_small_screen_shows_it_whole_and_it_scrolls_to_the_last_row(self):
        self.saved(tailscale_devices=True)
        (self.dir / "devices.json").write_text(json.dumps({"a": device()}), encoding="utf-8")
        window = self.opened(SMALL, 614, first=(286, 286))
        x, y = self.at()
        self.assertGreaterEqual((x, y), (0, 0))
        self.assertLessEqual(2 * window.winfo_rootx() - x + window.winfo_width(), 1093)
        self.assertLessEqual(self.end(), 566)
        self.show("General")
        window.scroller.canvas.yview_moveto(1)
        window.update()
        last, canvas = self.button("Remove"), window.scroller.canvas
        self.assertGreater(canvas.canvasy(0), 0)
        self.assertLessEqual(last.winfo_rooty() + last.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height())
        self.assertLessEqual(canvas.winfo_rooty() + canvas.winfo_height(),
                             window.winfo_rooty() + window.winfo_height())

    def test_one_that_is_inside_is_not_moved(self):
        self.opened(LARGE, first=(130, 20))
        self.assertEqual(self.at(), (130, 20))

    def test_on_another_monitor_it_goes_inside_that_one(self):
        for area, first in ((RIGHT, (4000, 700)), (LEFT, (-2100, 700)), (LEFT, (-500, 700))):
            with self.subTest(first=first):
                window = self.opened(area, 900, first=first)
                self.assertGreaterEqual(window.winfo_x(), area[0])
                self.assertLessEqual(2 * window.winfo_rootx() - window.winfo_x() + window.winfo_width(), area[2])
                self.assertLessEqual(self.end(), area[3])
                self.close()


class AfterThat(Place):
    def test_a_spoken_reply_leaves_it_where_the_user_put_it(self):
        window = self.opened(LARGE)
        for spot in ((300, 200), (2200, 200), (300, 1200), (-400, 100)):
            with self.subTest(spot=spot):
                self.put(*spot)
                talkback.Settings().note_talker(TALKER)
                window.stamp = 0                               # two writes can fall in one tick of the file's clock
                with mock.patch.object(window, "after"), \
                        mock.patch.object(window, "fit", side_effect=window.fit) as fitted:
                    window.watch()
                window.update()
                self.assertTrue(fitted.called)
                self.assertEqual(window.status.cget("text"), "")          # the row was taken
                self.assertEqual(self.at(), spot)

    def test_growth_past_the_taskbar_moves_it_up_by_what_is_missing(self):
        for area, x in ((RIGHT, 2700), (LEFT, -1500)):
            with self.subTest(x=x):
                window = self.opened(area, 1000)
                self.lines(1)
                self.put(x, 40)
                window.fit()
                window.update()
                self.assertEqual(self.at(), (x, 40))
                y = area[3] - (self.end() - 40) - 10           # 10 px are left below it
                self.on(area, 1100)
                self.put(x, y)
                gained = self.lines(3)
                self.assertGreater(gained, 10)
                self.assertEqual((self.at(), self.end()), ((x, y - gained + 10), area[3]))
                self.close()

    def test_one_put_partly_below_the_edge_goes_up_by_no_more_than_it_gained(self):
        self.opened(LARGE, 5000)
        self.put(2200, 900)
        gained = self.lines(6)
        self.assertGreater(gained, 0)
        self.assertEqual(self.at(), (2200, 900 - gained))

    def test_growth_that_fits_and_a_window_that_gets_lower_stay(self):
        self.opened((0, 0, 2560, 4000), 5000)
        self.put(300, 200)
        self.assertGreater(self.lines(6), 0)
        self.assertEqual(self.at(), (300, 200))
        self.on((0, 0, 2560, 800), 5000)
        self.assertLess(self.lines(1), 0)
        self.assertEqual(self.at(), (300, 200))

    def test_the_title_bar_stays_in_sight_when_it_is_higher_than_the_monitor(self):
        self.opened((0, 0, 2560, 700), 5000)
        self.put(300, 20)
        self.assertGreater(self.lines(6), 20)
        self.assertEqual(self.at(), (300, 0))

    def test_minimised_it_comes_back_where_it_was(self):
        window = self.opened(LARGE, 5000)
        self.put(300, 600)
        self.title_bar(MINIMISE)
        self.wait(lambda: window.state() == "iconic")
        with mock.patch.object(window, "geometry", side_effect=window.geometry) as asked:
            self.lines(6)
        self.assertNotIn("+", "".join(str(call) for call in asked.call_args_list))
        self.title_bar(RESTORE)
        self.wait(lambda: window.state() == "normal")
        self.assertEqual((self.at(), window.winfo_width()), ((300, 600), 1000))
        self.show("Playback")
        self.assertGreater(window.winfo_height(), 560)
        self.assertEqual(window.scroller.canvas.yview(), (0.0, 1.0), "cut off")

    def title_bar(self, command):
        """What a click on the window's own button, or on the taskbar, sends it; Tk's iconify() goes another way."""
        user32 = ctypes.windll.user32
        user32.PostMessageW(user32.GetParent(self.window.winfo_id()), 0x112, command, 0)


class WhileOtherWindowsMove(Place):
    """Windows changes the order or the frame of the window right after its place was set. Tk forgets a place it has
    not given to Windows by then."""

    def changes(self):
        """What Windows can do, by name; each takes the Tk window. None of them moves it or changes its size."""
        user32 = ctypes.windll.user32

        def change(*steps):
            def now(window):
                for after, flags in steps:
                    user32.SetWindowPos(user32.GetParent(window.winfo_id()), after, 0, 0, 0, 0, 1 | 2 | 16 | flags)
            return now
        return {"order": change((1, 0)), "frame": change((0, 4 | 32)), "order twice": change((1, 0), (0, 0))}

    def test_the_move_at_opening_is_not_lost(self):
        self.on(SMALL, 614)
        build = console.Console._build
        for name, change in self.changes().items():
            with self.subTest(name), mock.patch.object(
                    console.Console, "_build", lambda window: (build(window), window.geometry("+286+286"))):
                self.window = console.Console()
                change(self.window)
                self.window.update()
                x, edge = self.window.winfo_x(), self.window.winfo_rootx() - self.window.winfo_x()
                self.assertEqual((x + self.window.winfo_width() + 2 * edge, self.end()), SMALL[2:])
            self.close()

    def test_the_move_up_is_not_lost(self):
        window = self.opened(LARGE, 5000)
        for name, change in self.changes().items():
            with self.subTest(name):
                self.lines(1)
                self.put(300, LARGE[3] - (self.end() - window.winfo_y()))
                y = window.winfo_y()
                self.words(3)
                window.fit()
                change(window)
                window.update()
                self.assertLess(window.winfo_y(), y)
                self.assertEqual((window.winfo_x(), self.end()), (300, LARGE[3]))

    def test_a_dialog_stays_in_the_middle(self):
        window = self.opened(LARGE)
        self.put(700, 100)
        for name, change in self.changes().items():
            with self.subTest(name):
                dialog = console.Dialog(window, "A dialog", 400, 300)
                with mock.patch.object(dialog, "wait_window"):
                    dialog.show()
                change(dialog)
                window.update()
                self.assertEqual(dialog.winfo_x(), window.winfo_rootx() + (window.winfo_width() - 400) // 2)
                dialog.destroy()


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class WhatWindowsSays(Window):
    def test_the_work_area_of_the_monitor_it_stands_on(self):
        left, top, right, bottom = console.work_area(self.open())
        self.assertLess((left, top), (right, bottom))
        self.assertLessEqual(bottom - top, self.window.winfo_screenheight())


# Imported to build on, not to run here a second time.
del Window

if __name__ == "__main__":
    unittest.main()
