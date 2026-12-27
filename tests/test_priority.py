"""What is spoken first: an agent that waits, then a reply that asks, then the rest, with one place for each agent.

    python -m unittest discover -s tests -p test_priority.py

Every item is posted to the real server and taken from the real queue by the real speaker thread; only the synthesis
stands in. No test makes a sound, calls a provider or leaves 127.0.0.1.
"""
import contextlib
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from unittest import mock

from serving import serve
from test_setup import end
from test_sources import SettingsFile, talkback
from helpers import _strip_for_speech
from test_voices_by_agent import row, two_providers

CANARY = "canary-7731"
SILENT = ("Done.", "", "```\nprint('a line of code')\n```", "**In short:** Done.")      # nothing to say


def agent(name):
    """The talker of the folder with this name, the same one each time."""
    return {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, name)), "name": name, "folder": f"alts/{name}"}


def finished(name):
    return f"**In short:** The work of {name} is done.\n**From you:** Nothing."


def asking(name):
    return f"**In short:** The work of {name} is done.\n**From you:** Pick a colour for {name}."


class Served(SettingsFile):
    """A real server and speaker thread. `hold()` keeps the voice busy with one reply until `go` is set."""

    def setUp(self):
        super().setUp()
        self.config = self.settings({"version": talkback.SETTINGS_VERSION, "say_names": False,
                                     "sources": two_providers(self.dir)})
        self.voiced, self.go, self.busy = [], threading.Event(), threading.Event()
        self.stopped = []

        @contextlib.contextmanager
        def speech(text, *args):
            def say(stop, volume, heard=lambda: None):
                self.voiced.append(text)         # what is heard: the next reply is made before that, or for nothing
                heard()
                if text == "The first reply is playing.":
                    self.busy.set()
                    self.go.wait(10)
                    self.stopped.append(stop.is_set())
                return "ended"
            yield say

        patch = mock.patch.multiple(talkback, speech=speech, play_chime=lambda *args: "ended",
                                    audio_sessions=lambda: [], _com_init=lambda: None)
        patch.start()
        self.addCleanup(patch.stop)
        self.speaker = talkback.Speaker(self.config)
        server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(self.config, self.speaker))
        serve(self, server)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        self.speaker.start()
        self.addCleanup(end, self.speaker)
        self.addCleanup(self.go.set)

    def post(self, text="", name=None, **more):
        body = {"text": text, "source": name or "script", **({"talker": agent(name)} if name else {}), **more}
        request = urllib.request.Request(self.url + "/say", json.dumps(body).encode("utf-8"),
                                         {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as refused:
            refused.close()
            return refused.code

    def hold(self):
        self.assertEqual(self.post("The first reply is playing."), 202)
        self.assertTrue(self.busy.wait(5))

    def waits(self):
        with urllib.request.urlopen(self.url + "/status", timeout=5) as response:
            return json.load(response)["waiting"]

    def rest(self, count):
        """What the voice gets once the reply that plays has ended: `count` lines, and no more."""
        self.go.set()
        until = time.monotonic() + 10
        while (len(self.voiced) <= count or self.speaker.items.qsize()) and time.monotonic() < until:
            time.sleep(0.01)
        time.sleep(0.1)                          # one too many would come now
        self.assertEqual(self.voiced[0], "The first reply is playing.")
        return self.voiced[1:]

    def logged(self):
        return talkback.LOG.read_text(encoding="utf-8")


def said(name, asks=False):
    return f"The work of {name} is done. From you: " + (f"Pick a colour for {name}." if asks else "Nothing.")


class Order(Served):
    def test_a_waiting_notice_goes_before_the_finished_replies(self):
        self.hold()
        self.post(finished("margincheck"), "margincheck")
        self.post(finished("buffbuy"), "buffbuy")
        self.post("", "shop_front", waiting=True)
        self.assertEqual(self.voiced, ["The first reply is playing."])
        self.assertEqual(self.rest(3), ["shop_front is waiting for you.", said("margincheck"), said("buffbuy")])
        self.assertEqual(self.stopped, [False])          # the one that played was not cut off

    def test_a_reply_that_asks_goes_before_one_that_does_not(self):
        self.hold()
        for name, reply in (("one", finished), ("two", asking), ("three", finished), ("four", asking)):
            self.post(reply(name), name)
        self.assertEqual(self.rest(4), [said("two", True), said("four", True), said("one"), said("three")])

    def test_a_reply_on_one_line_that_asks_goes_before_a_finished_one(self):
        self.hold()
        self.post(finished("one"), "one")
        self.post(f"In short: The work of two is done. From you: Pick a colour for {CANARY}.", "two")
        self.assertEqual(self.rest(2), [f"The work of two is done. From you: Pick a colour for {CANARY}.", said("one")])
        self.assertNotIn(CANARY, self.logged())

    def test_nothing_asks_only_with_a_question_in_it(self):
        self.hold()
        for name, ask in (("one", "Nothing."), ("two", "Nothing now. The post goes up at 9pm."),
                          ("three", "Nothing is blocked, but which colour?")):
            self.assertEqual(self.post(f"**In short:** The work of {name} is done.\n**From you:** {ask}", name), 202)
        self.assertEqual(self.rest(3), [
            "The work of three is done. From you: Nothing is blocked, but which colour?",
            "The work of one is done. From you: Nothing.",
            "The work of two is done. From you: Nothing now. The post goes up at 9pm."])

    def test_a_test_line_goes_before_a_notice(self):
        self.hold()
        self.post("", "shop", waiting=True)
        self.post("This is a test line.", only="openrouter")
        self.assertEqual(self.rest(2), ["This is a test line.", "shop is waiting for you."])

    def test_a_single_reply_goes_to_the_voice_at_once(self):
        started = time.monotonic()
        self.post(finished("shop"), "shop")
        while not self.voiced and time.monotonic() - started < 5:
            time.sleep(0.001)
        self.assertEqual(self.voiced, [said("shop")])
        self.assertLess(time.monotonic() - started, 0.5)


class OnePlace(Served):
    def test_a_finished_reply_replaces_the_notice_of_its_agent(self):
        self.hold()
        self.post(asking("buffbuy"), "buffbuy")
        self.post("", "shop", waiting=True)
        self.post(finished("shop"), "shop")
        self.assertEqual(self.rest(2), [said("buffbuy", True), said("shop")])
        self.assertEqual(self.logged().count("took its place"), 1)
        self.assertIn("shop: not spoken (a newer one of the same agent took its place), waiting notice", self.logged())

    def test_what_replaces_goes_to_the_end_of_its_kind(self):
        self.hold()
        for name in ("one", "two", "one"):
            self.post(finished(name), name)
        self.assertEqual(self.rest(2), [said("two"), said("one")])

    def test_the_log_has_none_of_the_words_that_were_replaced(self):
        self.hold()
        self.post(f"**In short:** {CANARY} is done.\n**From you:** {CANARY}?", "shop")
        self.post(finished("shop"), "shop")
        self.assertEqual(self.rest(1), [said("shop")])
        self.assertIn("took its place", self.logged())
        self.assertNotIn(CANARY, self.logged())

    def test_sends_without_a_talker_and_test_lines_keep_their_places(self):
        self.hold()
        self.post("The first script is done.")
        self.post("The second script is done.")
        self.post(finished("shop"), "shop")
        self.post("This is a test line.", "shop", only="openrouter")
        self.post("", "shop", waiting=True)
        self.assertEqual(self.rest(4), ["This is a test line.", "shop is waiting for you.", "The first script is done.",
                                        "The second script is done."])

    def test_a_silent_notice_takes_no_place(self):
        self.config["waiting_sound"] = False
        self.hold()
        self.post(finished("margincheck"), "margincheck")
        self.assertEqual(self.post("", "margincheck", waiting=True), 202)
        self.assertEqual(self.waits(), 1)
        self.assertEqual(self.rest(1), [said("margincheck")])
        self.assertIn("margincheck: not spoken (the waiting sound is off)", self.logged())

    def test_a_reply_with_nothing_to_say_takes_out_only_the_notice_of_its_agent(self):
        for silent in SILENT:
            with self.subTest(silent):
                self.voiced.clear()
                self.go.clear()
                self.busy.clear()
                self.hold()
                self.post(asking("shop"), "shop")
                self.post(finished("buffbuy"), "buffbuy")
                self.post("", "a", waiting=True)
                for name in ("shop", "a", "a"):
                    self.assertEqual(self.post(silent, name), 202)
                self.assertEqual(self.waits(), 2)
                self.assertEqual(self.rest(2), [said("shop", True), said("buffbuy")])
                self.assertIn(f"shop: nothing to say ({len(silent)}-char reply)", self.logged())
        self.assertEqual(self.logged().count("took its place"), len(SILENT))
        self.assertIn("a: not spoken (a newer reply of the same agent took its place), waiting notice", self.logged())

    def test_a_reply_with_nothing_to_say_leaves_the_notices_of_others(self):
        self.hold()
        self.post("", "shop", waiting=True)
        self.post("", waiting=True)
        self.post("Done.", "a")
        self.post("Done.")                                   # no talker
        self.post("Done.", "shop", only="openrouter")        # a test line
        self.assertEqual(self.waits(), 2)
        self.assertEqual(self.rest(2), ["shop is waiting for you.", "An agent is waiting for you."])
        self.assertNotIn("took its place", self.logged())

    def test_a_folder_that_is_not_active_takes_no_place(self):
        self.config["talkers"] = {agent("shop")["id"]: row(name="Ren", folder="alts/shop", speaks=False)}
        self.hold()
        self.post(finished("margincheck"), "margincheck")
        self.assertEqual(self.post(asking("shop"), "shop"), 202)
        self.assertEqual(self.waits(), 1)
        self.assertEqual(self.rest(1), [said("margincheck")])
        self.assertIn("shop: not spoken (Ren is off)", self.logged())

    def test_a_folder_switched_off_while_its_reply_waits_is_silent(self):
        self.hold()
        self.post(finished("shop"), "shop")
        self.post(finished("margincheck"), "margincheck")
        self.config["talkers"] = {agent("shop")["id"]: row(name="Ren", folder="alts/shop", speaks=False)}
        self.assertEqual(self.rest(1), [said("margincheck")])

    def test_a_body_that_is_no_reply_takes_no_place(self):
        self.hold()
        self.post(finished("shop"), "shop")
        self.assertEqual(self.post(None, "shop"), 400)
        self.assertEqual(self.post(None, "margincheck", waiting=True), 202)      # its text is ignored
        self.assertEqual(self.rest(2), ["margincheck is waiting for you.", said("shop")])


class Bound(Served):
    def test_a_full_queue_refuses_another_agent_and_takes_one_that_waits(self):
        self.hold()
        for number in range(talkback.MAX_QUEUE):
            self.assertEqual(self.post(finished(f"a{number}"), f"a{number}"), 202)
        self.assertEqual(self.post(finished("late"), "late"), 429)
        self.assertEqual(self.logged().count("late: dropped, 24 replies were waiting"), 1)
        self.assertEqual(self.post(asking("a5"), "a5"), 202)
        self.assertEqual(self.waits(), 24)
        heard = self.rest(24)
        self.assertEqual(heard[0], said("a5", True))
        self.assertEqual(heard[1:], [said(f"a{number}") for number in range(24) if number != 5])

    def test_many_senders_at_once_stay_within_the_bound(self):
        self.hold()
        answers = []
        senders = [threading.Thread(target=lambda name: answers.append(self.post(finished(name), name)),
                                    args=(f"a{number % 40}",)) for number in range(80)]
        for sender in senders:
            sender.start()
        for sender in senders:
            sender.join(20)
        self.assertEqual((len(answers), set(answers)), (80, {202, 429}))
        self.assertEqual(self.waits(), 24)
        heard = self.rest(24)
        self.assertEqual(len(set(heard)), 24)

    def test_senders_wait_while_the_server_is_slow_to_take_them(self):
        """Windows refuses a sender that finds no place in line for about two seconds."""
        slow, take, answers = [True], talkback.LocalServer.get_request, []

        def get_request(server):
            if slow:
                slow.clear()
                time.sleep(3)
            return take(server)

        with mock.patch.object(talkback.LocalServer, "get_request", get_request):
            senders = [threading.Thread(target=lambda name: answers.append(self.post(finished(name), name)),
                                        args=(f"a{number}",)) for number in range(20)]
            for sender in senders:
                sender.start()
            for sender in senders:
                sender.join(20)
        self.assertEqual(answers, [202] * 20)


class Asks(unittest.TestCase):
    def test_a_reply_asks_when_its_from_you_part_does(self):
        for reply in ("**From you:** Nothing is blocked, but which colour?",
                      "**In short:** Done.\n**From you:** Pick a colour.",
                      "**From you:**\nPick a colour.", "> **From you:** Nonetheless, pick one.",
                      "**In short:** Done.\r\n\r\n**from you:** None of the keys work. Which one is new?",
                      "**From you:** Kies een kleur.", "**From you:** 色を選んでください。"):
            self.assertTrue(talkback.asks(reply), reply)

    def test_nothing_to_do_does_not_ask(self):
        for reply in ("**From you:** Nothing.", "**From you:** Nothing now. The post goes up at 9pm.",
                      "**From you:** *None*, all good", "**From you:**", "**From you:** NO ACTION needed.",
                      "**From you:** No actions.", "**From you:** `nothing`", "**From you:**\n- Nothing",
                      "**From you:** —",
                      "**From you:** (none)", "**From you:** Nothing. See https://example.test/?page=2", "",
                      "Which colour do you want for the button?"):
            self.assertFalse(talkback.asks(reply), reply)

    def test_what_is_spoken_is_unchanged(self):
        self.assertEqual(talkback.what_to_say("**In short:** Done now.\n**From you:** Pick *one*."),
                         ("Done now. From you: Pick one.", "header"))
        self.assertEqual(talkback.what_to_say("**From you:** Nothing is blocked, but which colour?"),
                         ("From you: Nothing is blocked, but which colour?", "whole"))

    def test_the_two_parts_are_found_in_each_form(self):
        parts = ("The audit is done.", "Six choices, say OK to all.")
        for reply in ("**In short:** {}\n**From you:** {}", "**In short:** {}\n\n**From you:** {}",
                      "**In short:** {} **From you:** {}", "In short: {} From you: {}", "**In short**: {} **From you**: {}",
                      "IN SHORT: {}\r\nfrom you: {}", "> In short: {}\n> From you: {}", "**In short:** {}\n\nFrom you: {}",
                      "In short: {}\n\nTwo files changed.\n\n**From you**: {}"):
            with self.subTest(reply):
                self.assertEqual(talkback._header_parts(reply.format(*parts)), parts)
                self.assertTrue(talkback.asks(reply.format(*parts)))
                self.assertEqual(talkback.what_to_say(reply.format(*parts)), (" From you: ".join(parts), "header"))
        self.assertTrue(talkback.asks("**In short:** It is done. **From you:** Is the page fine?"))
        self.assertTrue(talkback.asks("From you: Pick a colour."))
        self.assertFalse(talkback.asks("In short: Done. From you: Nothing."))

    def test_the_words_in_a_sentence_are_no_label(self):
        for reply in ("I sent the mail from you: it is out.", "**In short:** The mail from you: it is out.",
                      "**In short:** The mail is out. It was from you: it is fine.", "It is done. From you: a mail.",
                      "It is done. **From you:** a mail.", "**In short:** The label `**From you:**` is read now.",
                      "The format is:\n```\nIn short: It is done.\nFrom you: Pick one.\n```", "**From you: it is out."):
            with self.subTest(reply):
                self.assertEqual(talkback._header_parts(reply)[1], "")
                self.assertFalse(talkback.asks(reply))

    def test_a_label_never_takes_the_place_of_a_bold_one(self):
        reply = "**In short:** All is done.\n**From you:** Nothing.\n\nIn short: a word.\n\nFrom you: a mail."
        self.assertEqual(talkback.what_to_say(reply), ("All is done. From you: Nothing.", "header"))
        self.assertFalse(talkback.asks(reply))

    def test_an_in_short_without_bold_and_without_from_you_is_ordinary_text(self):
        for reply in ("In short: Which colour do you want for the button?", "In short: The audit is done.",
                      "I found two old tables. Should I delete them?\n\nIn short: they take up 3 GB.",
                      "Should I delete them?\n\n**In short**: they take up 3 GB.\n**From you:**"):
            for done in ("", "shop is done."):
                with self.subTest(reply, done=done):
                    self.assertEqual(talkback.what_to_say(reply, done), (_strip_for_speech(reply), "whole"))

    def test_an_in_short_without_bold_does_not_end_the_ask(self):
        reply = "**From you:** Nothing is broken.\nIn short: which one do you want?"
        self.assertTrue(talkback.asks(reply))
        self.assertEqual(talkback.what_to_say(reply, "shop is done."),
                         ("Nothing is broken. In short: which one do you want?", "question"))

    def test_bold_over_both_parts_leaves_no_asterisks(self):
        parts = ("All is done.", "pick one.")
        for reply in ("In short: **All is done. From you: pick one.**", "In short: *All is done. From you: pick one.*",
                      "**In short:** **All is done.\nFrom you: pick one.**", "In short: __All is done.\nFrom you: pick one.__",
                      "In short: ~~All~~ is **done. From you: pick** one.", "In short: All is done. From you:\n- pick one."):
            with self.subTest(reply):
                self.assertEqual(talkback._header_parts(reply), parts)
                self.assertEqual(talkback.what_to_say(reply), (" From you: ".join(parts), "header"))
                self.assertEqual(talkback.what_to_say(reply, "shop is done."), ("pick one.", "question"))

    def test_a_header_too_short_to_speak_changes_nothing(self):
        for reply, words, how in (
                ("**In short:** Done.\n\nTwo files changed.", "Done.", "header"),            # silent, and stays so
                ("**In short:** Done.\n\nFrom you: Pick a colour.", "Done.", "header"),
                ("> In short: The audit is done.\n\n- a\n- b\n- c", "", "first sentences"),
                ("In short: Done.\n\nTwo files changed.", "In short: Done.\n\nTwo files changed.", "whole"),
                ("**In short**: Done.", "In short: Done.", "whole"),
                ("**In short:** Done. **From you:**", "Done. From you:", "header")):
            with self.subTest(reply):
                self.assertEqual(talkback.what_to_say(reply), (words, how))


if __name__ == "__main__":
    unittest.main()
