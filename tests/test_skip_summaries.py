"""skip_summaries: only what an agent needs from the user is spoken, or that it is done.

    python -m unittest discover -s tests -p test_skip_summaries.py

Every item is posted to the real server and taken from the real queue by the real speaker thread; only the synthesis
stands in. No test makes a sound, calls a provider or leaves 127.0.0.1.
"""
import json
import time
import unittest

from test_hold import PLAYING, Holding
from test_priority import CANARY, SILENT, agent
from test_sources import SettingsFile, talkback
from test_voices_by_agent import row

AUDIT = "**In short:** The audit is done.\n**From you:** Is the page fine?"
PASS = "**In short:** All tests pass.\n**From you:** Nothing."
ALONE = "**In short:** All tests pass."
TYPO = "Fixed the typo in the README."
COLOUR = "**From you:** Nothing is blocked, but which colour?"
SHORT = "**In short:** Done."
# (agent, reply, today's words, the words with the setting on), with names on
CASES = [
    ("talkback", AUDIT, "talkback. The audit is done. From you: Is the page fine?", "talkback. Is the page fine?"),
    ("buffbuy", PASS, "buffbuy. All tests pass. From you: Nothing.", "buffbuy is done."),
    ("shop", ALONE, "shop. All tests pass.", "shop is done."),
    (None, ALONE, "All tests pass.", "An agent is done."),
    ("shop", TYPO, "shop. Fixed the typo in the README.", "shop. Fixed the typo in the README."),
    ("shop", COLOUR, "shop. From you: Nothing is blocked, but which colour?",
     "shop. Nothing is blocked, but which colour?"),
]
WORK = "**In short:** All work is done now."
# a From you part that is not read as one, and today's words for the reply
UNREAD = [(WORK + rest, "All work is done now." + words) for rest, words in (
    ("\n\nFROM YOU : Pick a colour.", ""),
    ("\r\n\r\n- **From you:** Pick a colour.", ""),
    ("\n\n## From you\nPick a colour.", ""),
    ("\n\n> **From you**\n\nPick a colour.", ""),
    ("\n\n1. __From you__\nPick a colour.", ""),
    ("\n\n<b>From you</b>: Pick a colour.", ""),
    ("\n\n**From you:**\n\nPick a colour.", ""),
    ("\n" * 45 + "**From you:** Pick a colour.", ""),
    ("\n\n**From you:** Pick a colour.\n\n**From you:** Nothing.", " From you: Nothing."),
    ("\n\n**From you:** Pick a colour.\n**From you:** Nothing.", " From you: Nothing."),
    ("\n\n**From you:** Nothing.\n\nFrom you: Nothing is blocked, but which colour?", " From you: Nothing."),
)]
DONE = [WORK + rest for rest in (
    "\n\n**From you:** Nothing.", "\n\n**From you:**", "\n\nTwo files changed.\n\n**From you:**\n\n---\n",
    "\n\n**From you:** Nothing.\n\nTwo files changed.", "\n\n**From you:**\n1. Nothing for now",
    "\n\n**From you:** Nothing.\n\nTwo files changed.\n\n**From you:** Nothing.",
    "\n\nI kept the text from your page: it is fine.")]


class Skipping(Holding):
    def setUp(self):
        super().setUp()
        self.config["say_names"] = True
        self.config["skip_summaries"] = True

    def says(self, text, name=None, **more):
        """What the voice gets for this one reply."""
        self.voiced.clear()
        self.assertEqual(self.post(text, name, **more), 202)
        until = time.monotonic() + 5
        while not self.voiced and time.monotonic() < until:
            time.sleep(0.005)
        self.assertEqual(len(self.voiced), 1, text)
        return self.voiced[0]


class Words(Skipping):
    def test_only_what_the_agent_needs_or_that_it_is_done(self):
        for name, reply, _, words in CASES:
            self.assertEqual(self.says(reply, name), words)

    def test_off_and_absent_give_todays_words(self):
        for name, reply, words, _ in CASES:
            self.config["skip_summaries"] = False
            self.assertEqual(self.says(reply, name), words)
        saved = self.saved()
        del saved["skip_summaries"]
        talkback.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")
        self.config.reload()
        for name, reply, words, _ in CASES:
            self.assertEqual(self.says(reply, name), words)

    def test_with_names_off_a_question_has_no_name_and_done_has(self):
        self.config["say_names"] = False
        self.assertEqual(self.says(AUDIT, "talkback"), "Is the page fine?")
        self.assertEqual(self.says(PASS, "buffbuy"), "buffbuy is done.")

    def test_the_name_is_the_one_in_voices_by_agent(self):
        self.config["talkers"] = {agent("shop")["id"]: row(name="Ren", folder="alts/margincheck")}
        self.assertEqual(self.says(PASS, "shop"), "margincheck is done.")

    def test_short_words_are_spoken(self):
        self.assertEqual(self.says(SHORT, "shop"), "shop is done.")
        self.assertEqual(self.says("**In short:** The audit is done.\n**From you:** Go?", "shop"), "shop. Go?")
        self.config["say_names"] = False
        self.assertEqual(self.says("**From you:** Go?", "shop"), "Go?")

    def test_the_name_is_judged_by_the_words_that_are_said(self):
        self.assertEqual(self.says("**In short:** Talkback - The audit is done.\n**From you:** Is the page fine?",
                                   "talkback"), "talkback. Is the page fine?")
        self.assertEqual(self.says("**In short:** The audit is done.\n**From you:** Talkback - is the page fine?",
                                   "talkback"), "Talkback, is the page fine?")

    def test_a_from_you_part_that_is_not_read_is_never_done(self):
        for skip in (True, False):
            self.config["skip_summaries"] = skip
            for reply, words in UNREAD:
                with self.subTest(reply, skip=skip):
                    self.assertEqual(self.says(reply, "shop"), "shop. " + words)

    def test_a_from_you_part_without_the_usual_bold_is_read(self):
        for rest in (" **From you:** Pick a colour.", "\n**From you**: Pick a colour.",
                     "\n\n**From you**: Pick a colour.", "\n\nFrom you: Pick a colour."):
            with self.subTest(rest):
                self.assertEqual(self.says(WORK + rest, "shop"), "shop. Pick a colour.")
        self.assertEqual(self.says("In short: Done.", "shop"), "shop. In short: Done.")

    def test_a_question_before_a_closing_in_short_is_heard(self):
        reply = "I found two old tables. Should I delete them?\n\nIn short: they take up 3 GB."
        for skip in (True, False):
            self.config["skip_summaries"] = skip
            self.assertEqual(self.says(reply, "shop"), "shop. " + reply)

    def test_a_from_you_part_that_asks_nothing_is_done(self):
        for reply in DONE:
            with self.subTest(reply):
                self.assertEqual(self.says(reply, "shop"), "shop is done.")

    def test_test_lines_and_notices_stay_as_they_are(self):
        self.assertEqual(self.says(AUDIT, "shop", only="openrouter"),
                         "The audit is done. From you: Is the page fine?")
        self.assertEqual(self.says("", "shop", waiting=True), "shop is waiting for you.")

    def test_other_replies_with_nothing_to_say_are_dropped_as_before(self):
        for silent in SILENT[:3]:
            self.post(silent, "shop")
        self.post(SHORT, "shop", only="openrouter")
        self.hears()

    def test_a_reply_never_reaches_the_log(self):
        self.says(f"**In short:** {CANARY}.\n**From you:** {CANARY}?", "shop")
        self.says(f"**In short:** {CANARY}.", "shop")
        self.says(f"**In short:** {CANARY}.\n\nFrom you: {CANARY}", "shop")
        until = time.monotonic() + 5
        while self.logged().count(": spoke ") < 3 and time.monotonic() < until:
            time.sleep(0.01)
        self.assertIn("shop: spoke question, ", self.logged())
        self.assertIn("shop: spoke done, ", self.logged())
        self.assertNotIn(CANARY, self.logged())


class LongReplies(unittest.TestCase):
    def test_no_marks_after_from_you_take_long(self):
        """A pattern that can read a mark in two ways doubles its time with each one, and every thread waits for it."""
        for mark in ("</_>", "</b>", "</_b>", "</1>", "</", "<", "_", "*", "**", "> ", "- ", "1", "1_", " ", "\t", "\r",
                     "\n", "\n1. ", "From you", "From you</_>"):
            for end in (" and more.", "\nand more.", ": and more."):
                with self.subTest(mark=mark, end=end):
                    started = time.perf_counter()
                    talkback.what_to_say(WORK + "\n\nIt came from you" + mark * 24 + end, "shop is done.")
                    self.assertLess(time.perf_counter() - started, 1)


class Changed(Skipping):
    """The setting changes while a reply waits or is held."""

    def test_a_reply_that_waits_or_is_held_follows_the_new_state(self):
        for held in (False, True):
            for skip in (True, False):
                for name, reply, today, skipped in CASES[:2]:
                    with self.subTest(name, held=held, skip=skip):
                        self.voiced.clear()
                        self.go.clear()
                        self.busy.clear()
                        self.config["skip_summaries"] = not skip
                        self.switch(True) if held else self.hold()
                        self.post(reply, name)
                        self.config["skip_summaries"] = skip
                        self.switch(False) if held else self.go.set()
                        self.hears(*([] if held else [PLAYING]), skipped if skip else today)

    def test_a_short_reply_that_was_accepted_is_heard(self):
        quoted = "> **From you:** Go?\n\n- one\n- two\n- three\n- four"      # today there is nothing to say of it
        self.assertLess(len(talkback.what_to_say(quoted)[0]), talkback.MIN_CHARS)
        for held in (False, True):
            for reply, words in ((SHORT, "shop. Done."), (quoted, "shop. Go?")):
                with self.subTest(reply, held=held):
                    self.voiced.clear()
                    self.go.clear()
                    self.busy.clear()
                    self.config["skip_summaries"] = True
                    self.switch(True) if held else self.hold()
                    self.post("**From you:** Which colour?", "shop")
                    self.post(reply, "shop")
                    self.config["skip_summaries"] = False
                    self.switch(False) if held else self.go.set()
                    self.hears(*([] if held else [PLAYING]), words)

    def test_off_from_the_start_it_is_dropped_and_the_older_one_heard(self):
        self.config["skip_summaries"] = False
        self.hold()
        self.post("**From you:** Which colour?", "shop")
        self.post(SHORT, "shop")
        self.config["skip_summaries"] = True
        self.go.set()
        self.hears(PLAYING, "shop. Which colour?")
        self.assertIn("shop: nothing to say (19-char reply)", self.logged())

    def test_after_hold_the_questions_come_first_and_the_others_are_done(self):
        self.config["say_names"] = False
        self.six()
        self.switch(False)
        self.hears("Pick a colour for margincheck.", "Pick a colour for buffbuy.", *(f"{name} is done." for name in ("one", "two", "three", "four")))


class Setting(SettingsFile):
    def test_it_is_kept_and_only_true_switches_it_on(self):
        self.assertIs(self.settings()["skip_summaries"], False)
        for value, kept in ((True, True), ("true", False), (1, False), (None, False)):
            config = self.settings({"version": 7, "skip_summaries": value})
            config["volume"] = 50
            config.reload()
            self.assertIs(config["skip_summaries"], kept)
            saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
            self.assertEqual((saved["skip_summaries"], saved["version"]), (kept, 7))


if __name__ == "__main__":
    unittest.main()
