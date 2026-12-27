"""The next reply is made ready while one is spoken, and thrown away when it is no longer next.

    python -m unittest discover -s tests -p test_ahead.py

The real server, queue, speaker thread, requests and audio files; a provider on 127.0.0.1 answers with audio that holds
the words, so what a stand-in for the player reads back from the file is what is heard. No test makes a sound.
"""
import contextlib
import ctypes
import io
import json
import sys
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

try:
    import pystray
except ImportError:
    pystray = None                      # HAVE_TRAY is False then

from test_hold import ALL_SIX, PLAYING, Holding
from test_other_sounds import FakeSession
from test_priority import CANARY, agent, asking, finished, said
from test_sources import HAVE_TRAY, talkback
from test_voices_by_agent import row

SPEECH = talkback.speech             # Served puts its stand-in there
WINDLL = ctypes.WinDLL


def audio_of(words):
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(1)
        clip.setframerate(8000)
        clip.writeframes(words.encode("utf-8"))
    return out.getvalue()


class Provided(Holding):
    def setUp(self):
        super().setUp()
        self.asked, self.played, self.refused = [], [], {}      # (words, voice, when), (words, from, to), {words: codes}
        self.answers_in, self.lasts, self.answer = 0, {}, threading.Event()
        self.hangs, self.stops, self.key = {}, [], False        # {source: seconds}, how each ended, whether F9 is down
        self.answer.set()
        provider = ThreadingHTTPServer(("127.0.0.1", 0), self.provider())
        provider.daemon_threads = True
        threading.Thread(target=provider.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(provider.server_close)
        self.addCleanup(provider.shutdown)
        self.addCleanup(self.answer.set)
        sources = self.config["sources"]
        for entry in sources[:2]:
            entry["base_url"] = f"http://127.0.0.1:{provider.server_address[1]}/{entry['id']}"
        self.config["sources"] = [dict(entry, enabled=entry["id"] != "phonon") for entry in sources]
        for patch in (mock.patch.multiple(talkback, speech=SPEECH, play=self.play, REQUEST_GAP=0.05,
                                          LOWERED=self.dir / "lowered.json"),
                      mock.patch.object(ctypes, "WinDLL", self.dll),
                      mock.patch.object(talkback, "AUDIO", None)):
            patch.start()
            self.addCleanup(patch.stop)

    def provider(test):
        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.asked.append((body["input"], body["voice"], time.monotonic()))
                time.sleep(test.answers_in)
                if body["input"] != PLAYING:
                    test.answer.wait(10)
                codes = test.refused.get(body["input"])
                for source, seconds in test.hangs.items():
                    if source in self.path and body["input"] != PLAYING:
                        time.sleep(seconds)
                        codes = [500]
                sound = audio_of(body["input"])
                self.send_response(codes.pop(0) if codes else 200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(sound)))
                self.end_headers()
                self.wfile.write(sound)

            def log_message(self, *args):
                pass
        return Provider

    def dll(self, name):
        if name == "user32":
            return mock.Mock(GetAsyncKeyState=lambda key: -0x8000 if self.key else 0)
        return WINDLL(name)

    def play(self, path, stop, volume=100):
        self.assertEqual(Path(path).parent, Path(talkback.AUDIO))
        with wave.open(str(path)) as clip:
            words = clip.readframes(clip.getnframes()).decode("utf-8")
        began = time.monotonic()
        self.voiced.append(words)
        if words == PLAYING:
            self.busy.set()
            self.go.wait(10)
        ends, why = time.monotonic() + self.lasts.get(words, 0), "ended"
        while time.monotonic() < ends and why == "ended":
            why = "stopped" if talkback.skip_asked(stop) else why
            time.sleep(0.01)
        self.stops.append(why)
        self.played.append((words, began, time.monotonic()))
        return why

    def until(self, true, why):
        end = time.monotonic() + 20
        while not true() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(true(), why)

    def logged(self):
        return super().logged() if talkback.LOG.exists() else ""

    def takes_less(self, limit, seconds):
        """A busy PC can hold up one try, a fault holds up each."""
        tries = []
        while not tries or tries[-1] >= limit and len(tries) < 3:
            for seen in (self.asked, self.played, self.voiced):
                seen.clear()
            tries.append(seconds())
        self.assertLess(tries[-1], limit, tries)

    def requests(self):
        return [words for words, *_ in self.asked]

    def files(self):
        return len(list(Path(talkback.AUDIO).iterdir()))

    def ready(self, words):
        """Wait until these words are ready, while the first reply still plays."""
        def made():
            ahead = self.speaker.items.ahead
            return ahead and ahead.text == words and ahead.say
        self.until(made, f"not made ready: {words}")
        self.assertEqual((self.voiced, self.files()), ([PLAYING], 2))

    def gone(self):
        self.until(lambda: self.files() == 1, "what was thrown away still has its file")

    def all_heard(self, *lines):
        self.go.set()
        self.hears(*lines)
        self.until(lambda: not self.files(), "an audio file is left")
        self.until(lambda: self.logged().count(": spoke ") >= len(lines), "not all are in the log")    # after the file
        self.assertEqual(self.logged().count(": spoke "), len(lines))


class Silence(Provided):
    """A voice that needs 8 s or 3 s, a first reply of 5 s and 1.5 s between two requests, all of it `faster`."""

    def after_hold(self, answers_in, faster):
        lines = [said("margincheck", True), said("one"), said("two")]
        self.answers_in, self.lasts = answers_in / faster, {lines[0]: 5 / faster}
        self.switch(True)
        for name, reply in (("one", finished), ("margincheck", asking), ("two", finished)):
            self.post(reply(name), name)
        self.assertEqual(self.asked, [])
        with mock.patch.object(talkback, "REQUEST_GAP", 1.5 / faster):
            self.switch(False)
            self.until(lambda: len(self.played) == 3, "not all were heard")
            self.hears(*lines)
        self.assertEqual(self.requests(), lines)
        times = [when for *_, when in self.asked]
        self.assertTrue(all(later - before > 1.5 / faster - 0.05 for before, later in zip(times, times[1:])), times)
        return (self.played[1][1] - self.played[0][2]) * faster

    def test_a_voice_that_needs_8_seconds(self):
        self.takes_less(4, lambda: self.after_hold(8, faster=2))

    def test_a_voice_that_needs_3_seconds(self):
        self.takes_less(0.5, lambda: self.after_hold(3, faster=1))

    def test_a_look_that_is_held_up_is_not_followed_by_a_long_rest(self):
        """On a busy PC a look takes a while without any work of its own; the next one comes soon all the same."""
        look, began, ended = self.speaker.look_ahead, [], []

        def held_up():
            began.append(time.monotonic())
            time.sleep(0.4)
            look()
            ended.append(time.monotonic())

        with mock.patch.object(self.speaker, "look_ahead", held_up):
            self.hold()
            self.until(lambda: len(began) > 4, "it looks no more")
        rests = [after - before for before, after in zip(ended, began[1:])]
        self.assertLess(min(rests), 1, rests)                     # five times the look would be 2 s, each time

    def test_one_reply_alone_is_asked_for_once_and_at_once(self):
        began = time.monotonic()
        self.post(finished("shop"), "shop")
        self.all_heard(said("shop"))
        self.assertEqual(self.requests(), [said("shop")])
        self.assertLess(self.played[0][1] - began, 0.5)

    def test_one_that_is_on_its_way_at_its_turn_is_not_asked_for_again(self):
        self.answer.clear()
        self.hold()
        self.post(finished("shop"), "shop")
        self.until(lambda: len(self.asked) == 2, "not asked for")
        self.go.set()
        time.sleep(0.3)
        self.answer.set()
        self.all_heard(PLAYING, said("shop"))
        self.assertEqual(self.requests(), [PLAYING, said("shop")])
        self.assertRegex(self.logged(), r"shop: spoke .*, 1 requests")

    def test_what_is_next_changes_when_an_agent_sends_something_newer(self):
        self.hold()
        self.six()
        self.switch(False)
        self.ready(ALL_SIX[0])
        self.post(finished("margincheck"), "margincheck")
        self.ready(ALL_SIX[1])
        self.all_heard(PLAYING, *ALL_SIX[1:], said("margincheck"))

    def test_after_hold_each_is_asked_for_once_and_no_more_than_one_ahead(self):
        self.answers_in, self.lasts = 0.1, dict.fromkeys(ALL_SIX, 0.4)
        self.six()
        time.sleep(0.4)
        self.assertEqual(self.asked, [])
        self.switch(False)
        self.all_heard(*ALL_SIX)
        self.assertEqual(self.requests(), ALL_SIX)
        for (words, _, when), (_, began, _) in zip(self.asked[1:], self.played):
            self.assertGreaterEqual(when, began, words)            # not before the one ahead of it is spoken

    def test_no_more_than_one_ahead(self):
        self.hold()
        for name in ("one", "two", "three"):
            self.post(finished(name), name)
        self.ready(said("one"))
        time.sleep(0.4)
        self.assertEqual(self.requests(), [PLAYING, said("one")])
        self.all_heard(PLAYING, said("one"), said("two"), said("three"))
        self.assertEqual(len(self.asked), 4)

    def test_agents_that_are_new_get_the_voice_they_would_have_had(self):
        """The voice of a new agent depends on those the agents before it got."""
        names = [f"new{number}" for number in range(8)]
        self.hold()
        for name in names:
            self.post(finished(name), name)
        self.all_heard(PLAYING, *map(said, names))
        self.assertEqual(self.requests(), [PLAYING, *map(said, names)])
        self.assertEqual(len({voice for _, voice, _ in self.asked[1:]}), len(names))


class ThrownAway(Provided):
    def setUp(self):
        super().setUp()
        self.hold()
        self.post(finished("shop"), "shop")
        self.ready(said("shop"))

    def test_a_newer_reply_of_the_same_agent(self):
        self.post("**In short:** The shop is open now.", "shop")
        self.ready("The shop is open now.")
        self.all_heard(PLAYING, "The shop is open now.")

    def test_the_same_words_again_are_a_newer_reply(self):
        self.post(finished("shop"), "shop")
        self.all_heard(PLAYING, said("shop"))

    def test_something_that_goes_before_it(self):
        self.post("", "late", waiting=True)
        self.ready("late is waiting for you.")
        self.all_heard(PLAYING, "late is waiting for you.", said("shop"))
        self.assertEqual(self.chimes, [1])

    def test_a_test_line_goes_before_it(self):
        self.post("This is a test line.", only="groq")
        self.ready("This is a test line.")
        self.all_heard(PLAYING, "This is a test line.", said("shop"))

    def test_hold(self):
        self.switch(True)
        self.gone()
        self.post(finished("late"), "late")
        self.go.set()
        time.sleep(0.4)
        self.assertEqual((self.voiced, self.requests()), ([PLAYING], [PLAYING, said("shop")]))
        self.post(finished("shop"), "shop")
        self.post("", "late", waiting=True)
        self.switch(False)
        self.hears(PLAYING, "late is waiting for you.", said("shop"))

    def test_hold_once_the_reply_before_it_has_ended(self):
        """The file goes also when nothing is spoken any more."""
        with self.speaker.items.mutex:
            self.go.set()
            self.until(lambda: not self.speaker.sounding.is_set(), "the first reply did not end")
            self.config["hold"] = True
        self.until(lambda: not self.files(), "an audio file is left")
        self.assertEqual(self.voiced, [PLAYING])

    def test_speaking_off(self):
        self.ask("/enabled", {"enabled": False})
        self.gone()
        self.ask("/enabled", {"enabled": True})
        self.all_heard(PLAYING)

    def test_its_folder_switched_off(self):
        self.config["talkers"] = {agent("shop")["id"]: row(name="shop", folder="alts/shop", speaks=False)}
        self.gone()
        self.all_heard(PLAYING)

    def test_another_voice(self):
        self.config.pick_voice("groq", "Orpheus", "troy")
        self.until(lambda: len(self.asked) == 3, "not asked for with the other voice")
        self.ready(said("shop"))
        self.all_heard(PLAYING, said("shop"))
        self.assertIn("groq/Orpheus", self.logged().splitlines()[-1])
        self.assertEqual(len(self.asked), 3)

    def test_skip_summaries(self):
        self.config["skip_summaries"] = True
        self.ready("shop is done.")
        self.all_heard(PLAYING, "shop is done.")

    def test_changed_at_the_last_moment(self):
        """Its turn comes before anyone looked again: the settings of that moment still decide."""
        with mock.patch.object(self.speaker, "look_ahead"):
            time.sleep(0.2)
            self.config["skip_summaries"] = True
            self.all_heard(PLAYING, "shop is done.")

    def test_what_was_thrown_away_gives_its_agent_no_voice(self):
        self.config["talkers"] = {}
        self.switch(True)
        self.gone()
        self.assertEqual(self.config["talkers"], {})


class Asking(Provided):
    def test_hold_stops_a_request_that_waits_for_its_turn(self):
        with mock.patch.object(talkback, "REQUEST_GAP", 1):
            self.hold()
            self.post(finished("shop"), "shop")
            self.until(lambda: self.speaker.items.ahead, "nothing was begun")
            self.switch(True)
            time.sleep(1.3)
        self.assertEqual(self.requests(), [PLAYING])

    def test_one_that_failed_is_tried_again_at_its_turn(self):
        self.refused[said("shop")] = [500]
        self.hold()
        self.post(f"{finished('shop')}\n\n{CANARY}", "shop")
        self.until(lambda: "did not make it ready (HTTPError 500)" in self.logged(), "it did not fail")
        time.sleep(0.4)
        self.assertEqual(self.requests(), [PLAYING, said("shop")])         # not again before its turn
        self.all_heard(PLAYING, said("shop"))
        self.assertEqual(self.requests(), [PLAYING, said("shop"), said("shop")])
        self.assertRegex(self.logged(), r"shop: spoke .*openrouter/HeyGen .*, 2 requests")
        for words in (CANARY, "The work of"):
            self.assertNotIn(words, self.logged())

    def test_a_source_that_rests_since_is_not_asked_at_its_turn(self):
        self.refused[said("shop")] = [429]
        self.hold()
        self.post(finished("shop"), "shop")
        self.until(lambda: "did not make it ready (HTTPError 429)" in self.logged(), "it did not fail")
        self.all_heard(PLAYING, said("shop"))
        self.assertRegex(self.logged(), r"shop: spoke .*groq/Orpheus .*skipped openrouter/HeyGen \(resting")
        self.assertEqual(len(self.asked), 3)

    def test_a_silent_notice_is_no_reason_to_wait(self):
        self.hold()
        self.post("", "quiet", waiting=True)
        self.post(asking("shop"), "shop")
        self.config["waiting_sound"] = False                      # the notice waits, and says nothing at its turn
        self.ready(said("shop", True))
        self.all_heard(PLAYING, said("shop", True))

    def test_a_source_that_hangs_is_waited_for_once(self):
        self.hangs = {"openrouter": 1}
        self.hold()
        self.post(finished("shop"), "shop")
        self.until(lambda: len(self.asked) == 2, "not asked for")
        time.sleep(0.3)
        self.all_heard(PLAYING, said("shop"))
        self.assertEqual(len(self.asked), 3)
        self.assertLess(self.played[1][1] - self.played[0][2], 1)
        self.assertRegex(self.logged(), r"shop: spoke .*groq/Orpheus .*skipped openrouter/HeyGen \(failed\).* 2 requests")
        self.assertNotIn("tried again at its turn", self.logged())


class PiecesFirst(Provided):
    """A reply in two pieces: both are asked for before anything that follows it."""

    WORDS = "All of it works now, on each page. " * 9

    def setUp(self):
        super().setUp()
        openrouter, groq, phonon = self.config["sources"]
        groq["sets"][0]["request_limit"] = 200
        self.config["sources"] = [groq, openrouter, phonon]
        self.answers_in = 0.6                                     # past the pause, so the next could go between
        patch = mock.patch.object(talkback, "REQUEST_GAP", 0.4)
        patch.start()
        self.addCleanup(patch.stop)

    def both(self):
        self.post(f"**In short:** {self.WORDS}\n**From you:** Pick a colour.", "long")
        self.post(finished("shop"), "shop")

    def pieces_first(self, requests):
        self.assertEqual(len(requests), 3)
        self.assertTrue(requests[0].startswith("All of it"), requests)
        self.assertTrue(requests[1].endswith("From you: Pick a colour."), requests)
        self.assertEqual(requests[2], said("shop"))

    def test_as_hold_goes_off(self):
        def between_both():
            self.switch(True)
            self.both()
            self.switch(False)
            self.until(lambda: len(self.played) == 2, "not all were heard")
            self.pieces_first(self.requests())
            return self.asked[1][2] - self.asked[0][2]
        self.takes_less(0.9, between_both)                        # at the answer after 0.6, not a pause of 0.4 later

    def test_when_its_turn_comes_while_it_is_made_ready(self):
        self.hold()
        self.both()
        self.until(lambda: len(self.asked) == 2, "the reply is not made ready")
        self.go.set()
        self.until(lambda: len(self.played) == 3, "not all were heard")
        self.pieces_first(self.requests()[1:])

    def test_when_a_source_fails_after_its_first_sound(self):
        """The next is begun at that sound, and waits until the source that is tried then has got both pieces."""
        groq, openrouter, phonon = self.config["sources"]
        self.config["sources"] = [openrouter, groq, phonon]
        play, broken = talkback.play, []

        def breaks_once(*args):
            if not broken:
                broken.append(1)
                raise OSError("no sound")
            return play(*args)

        with mock.patch.multiple(talkback, play=breaks_once, REQUEST_GAP=1):      # the next waits for its pause
            self.switch(True)
            self.both()
            self.switch(False)
            self.until(lambda: len(self.played) == 2, "not all were heard")
        self.assertIn("did not speak (OSError)", self.logged())
        sent = {words: when for words, _, when in self.asked[1:]}
        last = next(when for words, when in sent.items() if words.endswith("Pick a colour."))
        self.assertEqual((len(self.asked), len(sent)), (4, 3))
        self.assertGreater(sent[said("shop")], last - 0.3)        # two sources: they may be asked at the same moment


class StillMade(Provided):
    """Hold, or speaking off, while the reply whose turn it is has not sounded yet."""

    WORDS = " ".join(f"Page {number} of the shop works now, also on a small screen." for number in range(1, 10))
    LONG = f"**In short:** {WORDS}"

    def setUp(self):
        super().setUp()
        openrouter, groq, phonon = self.config["sources"]
        groq["sets"][0]["request_limit"] = 200                    # as it is shipped
        self.config["sources"] = [groq, openrouter, phonon]
        self.pieces = talkback._pieces(self.WORDS)
        self.assertEqual(len(self.pieces), 3)
        self.gap(1)                                               # a busy PC still gets to Hold within it

    def gap(self, seconds):
        patch = mock.patch.object(talkback, "REQUEST_GAP", seconds)
        patch.start()
        self.addCleanup(patch.stop)

    def being_made(self, text=LONG, name="long", **more):
        """The first of its requests is answered, and the pause before the second runs."""
        self.assertEqual(self.post(text, name, **more), 202)
        self.until(lambda: self.asked, "not asked for")
        time.sleep(0.1)

    def nothing_since(self, requests, held):
        time.sleep(1.3)                                           # the next request would have gone, or the sound
        self.assertEqual((len(self.asked), self.voiced, self.counts()), (requests, [], (held, 0)))
        self.assertNotIn("did not speak", self.logged())
        self.assertEqual(talkback._REST_UNTIL, {})

    def test_it_is_held_and_then_heard_once_in_full_at_its_place(self):
        self.being_made()
        self.post(finished("late"), "late")
        self.switch(True)
        self.assertEqual(self.counts(), (2, 0))
        self.assertIn("settings: hold on, 2 held\n", self.logged())
        self.post(finished("later"), "later")
        self.nothing_since(requests=1, held=3)
        self.assertEqual(self.logged().count("long: not spoken (held before its first sound), "), 1)
        let_go = time.monotonic()
        self.post(asking("asks"), "asks")
        self.switch(False)
        self.all_heard(said("asks", True), "".join(self.pieces), said("late"), said("later"))
        since = [words for words, _, when in self.asked if when > let_go]
        self.assertEqual(since, [said("asks", True), *self.pieces, said("late"), said("later")])
        self.assertEqual(self.logged().count(" groq/Orpheus "), 4)                       # no other source was tried

    def test_let_go_and_held_again_at_once(self):
        self.being_made()
        for hold in (True, False, True, False, True):
            self.switch(hold)
        time.sleep(0.3)                                           # one may go while Hold is off for a moment
        sent = len(self.asked)
        self.nothing_since(requests=sent, held=1)
        self.switch(False)
        self.all_heard("".join(self.pieces))
        self.assertEqual(self.requests()[sent:], self.pieces)

    def test_let_go_while_its_request_is_on_its_way(self):
        self.answer.clear()
        self.being_made(finished("shop"), "shop")
        self.switch(True)
        self.switch(False)
        self.answer.set()
        self.all_heard(said("shop"))
        self.assertEqual(self.requests(), [said("shop")] * 2)

    def test_in_the_pause_between_two_replies(self):
        self.gap(1)
        self.post(finished("one"), "one")
        self.until(lambda: self.played, "the first was not heard")
        self.post(finished("two"), "two")
        time.sleep(0.2)
        self.switch(True)
        self.assertEqual(self.counts(), (1, 0))
        time.sleep(1.2)
        self.assertEqual((self.requests(), self.voiced), ([said("one")], [said("one")]))
        self.switch(False)
        self.all_heard(said("one"), said("two"))

    def test_its_last_request_is_on_its_way(self):
        """What comes back is thrown away, an error too: no other source is tried."""
        for code in (200, 500):
            with self.subTest(code):
                self.asked.clear()
                self.refused[said("shop")] = [code]
                self.answer.clear()
                self.being_made(finished("shop"), "shop")
                self.switch(True)
                self.answer.set()
                self.nothing_since(requests=1, held=1)
                self.assertEqual(self.files(), 0)
                self.ask("/enabled", {"enabled": False})
                self.ask("/enabled", {"enabled": True})

    def test_when_it_was_begun_while_the_one_before_it_was_spoken(self):
        self.hold()
        self.post(self.LONG, "long")
        self.until(lambda: len(self.asked) == 2, "the reply is not made ready")
        self.go.set()
        self.until(lambda: self.played and not self.speaker.items.ahead, "its turn did not come")
        self.switch(True)
        time.sleep(1.3)
        self.assertEqual((len(self.asked), self.voiced, self.counts()), (2, [PLAYING], (1, 0)))
        self.switch(False)
        self.all_heard(PLAYING, "".join(self.pieces))

    def test_a_newer_one_of_its_agent_is_the_only_one_heard(self):
        for before in (True, False):
            with self.subTest(before_hold=before):
                self.asked.clear()
                self.voiced.clear()
                self.being_made()
                if before:
                    self.post(finished("long"), "long")
                self.switch(True)
                if not before:
                    self.post(finished("long"), "long")
                self.nothing_since(requests=1, held=1)
                self.switch(False)
                self.hears(said("long"))
        self.assertEqual(self.logged().count("long: not spoken (a newer one of the same agent took its place)"), 2)

    def test_a_notice_is_held_with_its_chime(self):
        self.gap(1)
        self.post(finished("one"), "one")
        self.until(lambda: self.played, "the first was not heard")
        self.post("", "shop", waiting=True)
        time.sleep(0.2)
        self.switch(True)
        time.sleep(1.2)
        self.assertEqual((len(self.asked), self.chimes, self.counts()), (1, [], (1, 0)))
        self.switch(False)
        self.all_heard(said("one"), "shop is waiting for you.")
        self.assertEqual(self.chimes, [1])

    def test_one_that_sounds_is_heard_to_its_end(self):
        self.lasts = {"".join(self.pieces): 0.5}
        self.post(self.LONG, "long")
        self.until(lambda: self.voiced, "not heard")
        self.switch(True)
        self.assertEqual(self.counts(), (0, 0))
        self.until(lambda: self.stops, "it did not end")
        self.assertEqual(self.stops, ["ended"])

    def test_a_notice_whose_chime_sounds_is_heard_to_its_end(self):
        def chime(stop, volume):
            self.switch(True)
            return "stopped" if stop.is_set() else "ended"

        with mock.patch.object(talkback, "play_chime", chime):
            self.post("", "shop", waiting=True)
            self.all_heard("shop is waiting for you.")
        self.assertEqual(self.counts(), (0, 0))

    def test_a_test_line_is_spoken_all_the_same(self):
        self.being_made(self.LONG, only="groq")
        self.switch(True)
        self.assertEqual(self.counts(), (0, 0))
        self.all_heard("".join(self.pieces))
        self.assertEqual(self.requests(), self.pieces)

    def test_speaking_off_throws_it_away(self):
        for more in ({}, {"only": "groq"}):
            for on_again in (0, 0.7):
                with self.subTest(more, on_again=on_again):
                    self.asked.clear()
                    self.being_made(**more)
                    self.ask("/enabled", {"enabled": False})
                    time.sleep(on_again)
                    self.ask("/enabled", {"enabled": True})
                    self.nothing_since(requests=1, held=0)
        self.assertEqual(self.logged().count("off, set by the console; 1 waiting or held thrown away"), 4)

    def test_other_sounds_stay_as_they_are(self):
        music, moved = FakeSession(1, "music", 0.8), []
        set_level = music.set_level
        music.set_level = lambda new: moved.append(new) or set_level(new)
        self.answer.clear()
        with mock.patch.object(talkback, "audio_sessions", lambda: [music]):
            self.being_made(finished("shop"), "shop")
            self.switch(True)
            self.answer.set()
            self.nothing_since(requests=1, held=1)
        self.assertEqual(moved, [])

    def test_phonon_is_stopped_before_its_first_sound(self):
        """Its speakers take a moment to open: Hold comes then."""
        opening, opened, written = threading.Event(), threading.Event(), []

        class Tts:
            sample_rate = 100

            @contextlib.contextmanager
            def stream(self, text, voice):
                yield [Chunk([0.0] * 5)]

        class Chunk(list):
            __mul__ = lambda chunk, volume: chunk

        class Out:
            def __enter__(self):
                opening.set()
                opened.wait(5)
                return self

            __exit__ = abort = lambda *args: None
            write = lambda self, sound: written.append(sound)

        self.config["sources"] = [dict(entry, enabled=entry["id"] == "phonon") for entry in self.config["sources"]]
        with mock.patch.multiple(talkback, local_tts=Tts, follow_speakers=lambda sounddevice: None), \
                mock.patch.dict(sys.modules, sounddevice=mock.Mock(OutputStream=lambda **how: Out())):
            self.post(finished("shop"), "shop")
            self.assertTrue(opening.wait(5))
            self.switch(True)
            opened.set()
            time.sleep(0.3)
            self.assertEqual((written, self.counts()), ([], (1, 0)))
            self.assertNotIn(": spoke ", self.logged())
            self.switch(False)
            self.until(lambda: ": spoke " in self.logged(), "not spoken once Hold is off")
        self.assertEqual(len(written), 1)


class F9(Provided):
    def test_one_press_ends_one_reply(self):
        names = ("a", "b", "c")
        self.lasts = {said(name): 0.6 for name in names}
        self.hold()
        for name in names:
            self.post(finished(name), name)
        self.ready(said("a"))
        self.go.set()
        for count in (2, 4):                                      # a is skipped, and c by a press of its own
            self.until(lambda: len(self.voiced) == count, "the next one did not begin")
            time.sleep(0.2)
            self.key = True
            time.sleep(0.25)
            self.key = False
        self.all_heard(PLAYING, *map(said, names))
        self.assertEqual(self.stops, ["ended", "stopped", "ended", "stopped"])

    def test_a_press_during_the_chime_ends_the_notice_only(self):
        self.lasts = {said("b"): 0.4}
        self.hold()
        self.post("", "a", waiting=True)
        self.post(finished("b"), "b")

        def chime(stop, volume):
            time.sleep(0.4)                                       # b is made ready meanwhile
            self.key = True
            threading.Timer(0.2, setattr, (self, "key", False)).start()
            return "stopped"

        with mock.patch.object(talkback, "play_chime", chime):
            self.all_heard_but_the_line(PLAYING, said("b"))
        self.assertEqual(self.stops, ["ended", "ended"])

    def all_heard_but_the_line(self, *lines):
        self.go.set()
        self.hears(*lines)
        self.until(lambda: len(self.played) == len(lines), "it did not end")


class OtherSounds(Provided):
    """Another app plays: it stays down between two replies that follow at once, and comes back when none does."""

    def setUp(self):
        super().setUp()
        self.music, self.late = FakeSession(1, "music", 0.8), FakeSession(2, "late", 0.5)
        self.sessions, self.down = [self.music], []
        patch = mock.patch.object(talkback, "audio_sessions", lambda: list(self.sessions))
        patch.start()
        self.addCleanup(patch.stop)

    def play(self, *args):
        self.down.append((round(self.music.volume, 2), round(self.late.volume, 2)))
        return super().play(*args)

    def back(self):
        self.until(lambda: (self.music.volume, self.late.volume) == (0.8, 0.5), "another app stays down")
        self.until(lambda: not talkback.LOWERED.exists(), "the crash file is left")

    def test_the_next_follows_without_the_fades(self):
        self.lasts, self.answers_in, moved = {said("one"): 2.5}, 1.5, []
        set_level = self.music.set_level
        self.music.set_level = lambda new: moved.append(time.monotonic()) or set_level(new)
        self.switch(True)
        for name in ("one", "two"):
            self.post(finished(name), name)
        self.switch(False)
        self.until(lambda: len(self.played) == 2, "not all were heard")
        self.assertTrue(moved)
        self.assertEqual([when for when in moved if self.played[0][2] < when < self.played[1][1]], [])
        self.back()

    def test_an_app_that_began_to_play_and_another_level(self):
        self.hold()
        for name in ("one", "two"):
            self.post(finished(name), name)
        self.ready(said("one"))
        self.lasts = {said("one"): 0.5}
        self.sessions.append(self.late)
        self.go.set()
        self.until(lambda: len(self.voiced) == 2, "the next one did not begin")
        saved = json.loads(talkback.LOWERED.read_text(encoding="utf-8"))
        self.assertEqual([(one["session"], one["level"]) for one in saved], [("music", 0.8), ("late", 0.5)])
        self.config["lower_others"] = 50
        self.all_heard(PLAYING, said("one"), said("two"))
        self.assertEqual(self.down, [(0.24, 0.5), (0.24, 0.15), (0.4, 0.25)])
        self.back()

    def test_hold_as_the_reply_ends(self):
        """The one that was ready is thrown away after the other app was left down for it."""
        follows = self.speaker._follows_at_once

        def then_hold():
            answer = follows()
            threading.Thread(target=self.speaker.set_hold, args=(True,)).start()
            time.sleep(0.1)
            return answer

        with mock.patch.object(self.speaker, "_follows_at_once", then_hold):
            self.hold()
            self.post(finished("shop"), "shop")
            self.ready(said("shop"))
            self.go.set()
            self.until(lambda: self.config["hold"], "not held")
            self.back()
        self.assertEqual(self.voiced, [PLAYING])

    def quit(self):
        """Quit in the real tray menu; how many seconds it took. The process ends right after it."""
        server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(self.config, self.speaker))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        with mock.patch.object(pystray, "Icon") as made, mock.patch.object(talkback, "follow_system_theme"):
            talkback.tray(self.config, self.speaker, server)
            began = time.monotonic()
            next(item for item in made.call_args.args[3].items if item.text == "Quit")(made.return_value)
        return time.monotonic() - began

    def nothing_more(self, *lines):
        self.assertEqual((self.music.volume, talkback.LOWERED.exists()), (0.8, False))
        time.sleep(0.7)
        self.assertEqual((self.voiced, self.music.volume), (list(lines), 0.8))
        self.assertEqual(self.files(), 0)

    @unittest.skipUnless(HAVE_TRAY, "pystray is not installed here")
    def test_quit_while_the_next_is_ready(self):
        self.lasts = {said("a"): 5}
        self.hold()
        for name in ("a", "b", "c"):
            self.post(finished(name), name)
        self.go.set()
        self.until(lambda: getattr(self.speaker.items.ahead, "say", None) and len(self.voiced) == 2, "b is not ready")
        self.assertLess(self.quit(), 1.5)
        self.nothing_more(PLAYING, said("a"))
        self.assertEqual(self.stops[-1], "stopped")
        self.assertNotIn(said("c"), self.requests())

    @unittest.skipUnless(HAVE_TRAY, "pystray is not installed here")
    def test_quit_between_two_that_follow_at_once(self):
        """The first has ended by itself and the other app was left down for the next."""
        follows, seen = self.speaker._follows_at_once, threading.Event()

        def then_quit():
            answer = follows()
            seen.set()
            self.until(self.speaker.ending.is_set, "no quit")
            return answer

        with mock.patch.object(self.speaker, "_follows_at_once", then_quit):
            self.hold()
            self.post(finished("shop"), "shop")
            self.ready(said("shop"))
            self.go.set()
            self.assertTrue(seen.wait(5))
            self.assertLess(self.quit(), 1.5)
        self.nothing_more(PLAYING)

    @unittest.skipUnless(HAVE_TRAY, "pystray is not installed here")
    def test_quit_does_not_wait_for_a_voice_that_is_still_made(self):
        self.answer.clear()
        self.post(finished("shop"), "shop")
        self.until(lambda: self.asked, "not asked for")
        self.assertLess(self.quit(), 1)
        self.answer.set()
        time.sleep(0.3)
        self.nothing_more()


if __name__ == "__main__":
    unittest.main()
