"""Several keys for one provider: files in secrets/, used in turn, one resting after a 429 while the others go on.

No test makes a sound or touches the network. Every key here is made up.
"""
import io
import json
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

from test_sources import SettingsFile, talkback
from test_pacing import SHIPPED, local_voice
import console

REPLY = "**In short:** The build is green again. **From you:** Nothing."


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(8000)
        clip.writeframes(b"\0\0" * 8)
    return out.getvalue()


class Answer(io.BytesIO):
    headers = {"Content-Type": "audio/wav"}


class Keys(SettingsFile):
    def setUp(self):
        super().setUp()
        talkback.SECRETS.mkdir()
        self.config = self.settings()
        self.groq = self.config.source("groq")

    def put(self, name, value):
        (talkback.SECRETS / name).write_text(value + "\n", encoding="utf-8")

    def files(self):
        return {path.name: path.read_text(encoding="utf-8").strip() for path in talkback.SECRETS.iterdir()}


class Held(Keys):
    def test_the_sources_own_key_is_first_and_numbered_files_follow(self):
        self.put("groq.10.local", "ten")
        self.put("groq.local", "one")
        self.put("groq.2.local", "two")
        self.put("groq-2.local", "another-provider")
        self.put("groq-2.2.local", "another-provider")
        self.assertEqual(talkback.keys_of(self.groq), [(1, "one"), (2, "two"), (10, "ten")])
        self.assertEqual(talkback.key_for(self.groq), "one")

    def test_a_key_that_cannot_be_sent_or_is_empty_is_left_out(self):
        self.put("groq.2.local", "two\nlines")
        self.put("groq.3.local", "")
        self.put("groq.4.local", "four")
        self.assertEqual(talkback.keys_of(self.groq), [(4, "four")])
        self.assertEqual((talkback.key_for(self.groq), talkback.secret_state(self.groq)), ("four", "ready"))

    def test_phonon_holds_none_and_an_entry_without_an_id_only_its_own(self):
        self.put("phonon.2.local", "nothing")
        self.assertEqual(talkback.keys_of(self.config.source("phonon")), [])
        self.put("x.local", "k")
        self.assertEqual(talkback.key_for({"key": "file:secrets/x.local"}), "k")

    def test_nothing_about_keys_reaches_the_settings_or_the_status(self):
        self.put("groq.local", "made-up-one")
        self.put("groq.2.local", "made-up-two")
        self.config.save()
        for text in (talkback.SETTINGS.read_text(encoding="utf-8"), json.dumps(talkback.status_view(self.config))):
            self.assertNotIn("made-up", text)
            self.assertNotIn("groq.2", text)


class Saved(Keys):
    def test_new_keys_take_the_first_free_files(self):
        talkback.save_keys(self.groq, [(None, "one"), (None, "two"), (None, "three")])
        self.assertEqual(self.files(), {"groq.local": "one", "groq.2.local": "two", "groq.3.local": "three"})

    def test_a_blank_field_keeps_the_saved_key_and_a_blank_new_row_is_nothing(self):
        self.put("groq.local", "one")
        self.put("groq.2.local", "two")
        talkback.save_keys(self.groq, [(1, ""), (2, "changed"), (None, "")])
        self.assertEqual(self.files(), {"groq.local": "one", "groq.2.local": "changed"})

    def test_a_removed_key_loses_its_file_and_the_others_stay(self):
        self.put("groq.local", "one")
        self.put("groq.2.local", "two")
        talkback.save_keys(self.groq, [(2, "")])
        self.assertEqual(self.files(), {"groq.2.local": "two"})
        self.assertEqual(talkback.keys_of(self.groq), [(2, "two")])
        talkback.save_keys(self.groq, [(2, ""), (None, "new")])
        self.assertEqual(talkback.keys_of(self.groq), [(1, "new"), (2, "two")])

    def test_the_last_key_cannot_be_removed_by_leaving_only_an_empty_row(self):
        self.put("groq.local", "one")
        with self.assertRaises(ValueError):
            talkback.save_keys(self.groq, [(None, "")])
        self.assertEqual(self.files(), {"groq.local": "one"})
        talkback.save_keys(self.groq, [(None, "next")])                 # replaced in one go: removed, and a new one
        self.assertEqual(self.files(), {"groq.local": "next"})

    def test_removing_a_key_kept_elsewhere_leaves_that_file_alone(self):
        outside = self.dir / "mine.txt"
        outside.write_text("theirs", encoding="utf-8")
        self.groq["key"] = f"file:{outside}"
        self.put("groq.2.local", "two")
        talkback.save_keys(self.groq, [(2, "")])
        self.assertEqual(outside.read_text(encoding="utf-8"), "theirs")
        self.assertEqual(self.groq["key"], "file:secrets/groq.local")
        self.assertEqual(talkback.keys_of(self.groq), [(2, "two")])

    def test_a_bad_key_stops_the_save_before_anything_is_written(self):
        self.put("groq.local", "one")
        with self.assertRaises(ValueError):
            talkback.save_keys(self.groq, [(None, "fine"), (None, "two\nlines")])
        self.assertEqual(self.files(), {"groq.local": "one"})

    def test_a_new_provider_never_takes_an_id_that_still_has_numbered_keys(self):
        self.put("mine.2.local", "left-over")
        self.assertIn("mine", talkback.ids_with_keys())
        self.assertEqual(console.new_id("Mine", talkback.ids_with_keys()), "mine-2")


class InTurn(Keys):
    def setUp(self):
        super().setUp()
        self.put("groq.local", "k1")
        self.put("groq.2.local", "k2")
        self.put("groq.3.local", "k3")
        for patch in (mock.patch.object(talkback, "REQUEST_GAP", 0),):
            patch.start()
            self.addCleanup(patch.stop)
        self.sent = []

    def ask(self, limited=(), text="Hello there.", status=429, limit=0):
        def open_(request):
            key = request.headers["Authorization"].split()[-1]
            self.sent.append(key)
            if key in limited:
                raise urllib.error.HTTPError(request.full_url, status, "no", {"Retry-After": "30"}, io.BytesIO(b"{}"))
            return Answer(wav_bytes())

        entry = talkback.request_entry(self.groq, dict(talkback.active_set(self.groq), request_limit=limit))
        with mock.patch.object(talkback, "_open_provider", open_):
            talkback.openai_to_file(text, entry, "k1", str(self.dir / "a.wav"), source_id="groq",
                                    set_name="Orpheus", keys=talkback.keys_of(self.groq))

    def test_each_request_takes_the_next_key(self):
        for _ in range(4):
            self.ask()
        self.assertEqual(self.sent, ["k1", "k2", "k3", "k1"])

    def test_the_pieces_of_one_reply_take_the_keys_in_turn(self):
        self.ask(text="This is the first sentence of it. And here is the second one of it.", limit=40)
        self.assertEqual(self.sent, ["k1", "k2"])

    def test_a_limited_key_rests_while_the_others_carry_on(self):
        self.ask(limited=("k1",))
        self.assertEqual(self.sent, ["k1", "k2"])
        self.ask()
        self.ask()
        self.assertEqual(self.sent[2:], ["k3", "k2"])
        self.assertGreater(talkback.resting_seconds("groq", "Orpheus"), 0)
        self.assertEqual(talkback.resting_seconds("groq", "Orpheus", 2), 0)
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("groq/Orpheus rests 30 s", log)
        self.assertNotIn("k1", log)

    def test_when_every_key_is_limited_the_reply_fails_once_each(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.ask(limited=("k1", "k2", "k3"))
        self.assertEqual(self.sent, ["k1", "k2", "k3"])
        self.assertIn("groq/Orpheus key 3 rests", talkback.LOG.read_text(encoding="utf-8"))

    def test_another_error_is_not_tried_with_another_key(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.ask(limited=("k1",), status=500)
        self.assertEqual(self.sent, ["k1"])

    def speak(self):
        asked = []
        with mock.patch.multiple(talkback, play=lambda *a: "ended", audio_sessions=lambda: [],
                                 openai_to_file=lambda *a, **k: asked.append(k["keys"]),
                                 **local_voice(made=lambda *a: asked.append("phonon"))):
            talkback.Speaker(self.config).speak(REPLY, "test", only="")
        return asked

    def test_a_set_is_skipped_only_when_all_its_keys_rest(self):
        self.config["sources"] = [self.groq, self.config.source("phonon")]
        talkback._REST_UNTIL["groq/Orpheus"] = 1e12
        talkback._REST_UNTIL["groq/Orpheus#2"] = 1e12
        self.assertEqual(self.speak(), [[(1, "k1"), (2, "k2"), (3, "k3")]])
        talkback._REST_UNTIL["groq/Orpheus#3"] = 1e12
        self.assertEqual(self.speak(), ["phonon"])
        self.assertIn("groq/Orpheus (resting", talkback.LOG.read_text(encoding="utf-8"))


class Words(Keys):
    def test_the_key_column_counts_more_than_one(self):
        self.assertEqual(console.key_words(self.groq), "")
        self.put("groq.local", "one")
        self.assertEqual(console.key_words(self.groq), "Set")
        self.put("groq.2.local", "two")
        self.assertEqual(console.key_words(self.groq), "2 keys")

    def test_the_rows_of_edit_provider_say_what_is_saved(self):
        self.assertEqual(console.key_slots(self.groq), [None])
        self.put("groq.local", "one")
        self.put("groq.3.local", "three")
        self.assertEqual(console.key_slots(self.groq), [1, 3])

    def test_the_note_on_terms_is_the_same_for_every_provider(self):
        self.assertEqual(console.TERMS_NOTE, "Please note your provider's terms of use on multiple keys.")


if __name__ == "__main__":
    unittest.main()
