"""The spoken words are the product: these tests freeze them.

    python -m unittest discover -s tests -v

Fixture names carry the expected decision as their prefix: `header-*` is spoken
from the In short / From you header, `whole-*` whole, `first-*` first sentences.
"""
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import send  # noqa: E402
import talkback  # noqa: E402
from helpers import _strip_for_speech  # noqa: E402
from test_priority import Served  # noqa: E402

REPLIES = ROOT / "tests" / "replies"
JSON_PART = '{"a":[1,2],"_id":"_x"},'       # minified JSON, all on one line: marks that begin and none that ends
HOW = {"header": "header", "whole": "whole", "first": "first sentences"}


class SpokenWords(unittest.TestCase):
    def test_golden_replies(self):
        """Every fixture says exactly what its .txt says, by the named route."""
        fixtures = sorted(REPLIES.glob("*.md"))
        self.assertTrue(fixtures, "no reply fixtures found")
        for reply in fixtures:
            prefix, _, _ = reply.stem.partition("-")
            expected = reply.with_suffix(".txt").read_text(encoding="utf-8").rstrip("\n")
            with self.subTest(reply=reply.name):
                said, how = talkback.what_to_say(reply.read_text(encoding="utf-8"))
                self.assertEqual(how, HOW[prefix])
                self.assertEqual(said, expected)

    def test_header_stops_at_the_end_of_each_paragraph(self):
        said, how = talkback.what_to_say("**In short:** One.\n\nNot spoken.\n\n**From you:** Two.")
        self.assertEqual((said, how), ("One. From you: Two.", "header"))

    def test_header_without_from_you_is_summary_only(self):
        said, how = talkback.what_to_say("**In short:** Just the summary, nothing else.")
        self.assertEqual((said, how), ("Just the summary, nothing else.", "header"))

    def test_plain_short_reply_is_spoken_whole(self):
        text = "The build is green again."
        self.assertEqual(talkback.what_to_say(text), (text, "whole"))

    def test_long_reply_falls_back_to_first_sentences(self):
        text = " ".join(["The parser now keeps its place in the file."] * 30)
        said, how = talkback.what_to_say(text)
        self.assertEqual(how, "first sentences")
        self.assertLessEqual(len(said), 220)

    def test_empty_reply_has_nothing_to_say(self):
        self.assertEqual(talkback.what_to_say("")[0], "")


class StripForSpeech(unittest.TestCase):
    def test_markdown_is_removed(self):
        self.assertEqual(_strip_for_speech("Run `pip install talkback` and read **the docs**."),
                         "Run pip install talkback and read the docs.")

    def test_links_and_urls_go_but_their_words_stay(self):
        self.assertEqual(_strip_for_speech("See [the log](https://example.com/a/b)."),
                         "See the log.")

    def test_acronyms_are_said_as_words(self):
        self.assertEqual(_strip_for_speech("The API returns JSON."),
                         "The A P I returns jason.")

    def test_dashes_become_commas(self):
        self.assertEqual(_strip_for_speech("Fast \u2014 and cheap."), "Fast, and cheap.")


    def test_underscores_go_round_words_and_stay_in_names(self):
        for text, words in (("Read _this_ and __that__ now.", "Read this and that now."),
                            ("_One_ here, _two is open.", "One here, _two is open."),
                            ("An _id and a_name stay.\nA _word_ goes.", "An _id and a_name stay.\nA word goes."),
                            ("It ends (_here_)_ and _there.", "It ends (here)_ and _there.")):
            with self.subTest(text):
                self.assertEqual(_strip_for_speech(text), words)


class LongLine(Served):
    """A reply of many KB on one line: send.py waits 1 s for the answer, then sends it again."""

    def test_its_words_are_found_at_once(self):
        for text in (*(JSON_PART * count for count in (1000, 1800, 4130)),
                     "The parser now keeps its place in the file. " * 2160):
            for done in ("", "shop is done."):
                with self.subTest(text[:20], length=len(text), done=done):
                    started = time.thread_time()         # its own work, not that of a busy PC
                    said, how = talkback.what_to_say(text, done)
                    self.assertLess(time.thread_time() - started, 0.2)
                    self.assertEqual(how, "first sentences")
                    self.assertTrue(text.startswith(said) and said)

    def test_it_is_queued_once_and_its_agent_goes_on(self):
        self.hold()
        with mock.patch.object(send, "HERE", self.dir), \
                mock.patch.object(send, "start_talkback", side_effect=InterruptedError) as start:
            started = time.monotonic()
            self.assertTrue(send.deliver(JSON_PART * 1800, "script", int(self.url.rsplit(":", 1)[1])))
            self.assertLess(time.monotonic() - started, 1)
        start.assert_not_called()
        self.assertEqual(self.waits(), 1)
        self.assertEqual(self.rest(1), [talkback.what_to_say(JSON_PART * 1800)[0]])


class GroqPieces(unittest.TestCase):
    def test_every_piece_fits_the_200_character_request(self):
        text = " ".join(["This sentence is here to be split up sensibly."] * 12)
        pieces = talkback._pieces(text)
        self.assertTrue(all(pieces))
        self.assertTrue(all(len(piece) <= 200 for piece in pieces))
        self.assertEqual(" ".join(pieces), " ".join(text.split()))

    def test_short_text_is_one_piece(self):
        self.assertEqual(talkback._pieces("A short reply."), ["A short reply."])


if __name__ == "__main__":
    unittest.main()
