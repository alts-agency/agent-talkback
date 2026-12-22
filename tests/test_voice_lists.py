"""Where a model's voices come from, what is kept of them, and what Test says when a provider refuses.

No test makes a sound or touches the network: every answer is made up.
"""
import io
import json
import threading
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

from test_sources import SettingsFile, talkback
from test_pacing import local_voice
import console

A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
REFUSED = "The voice reference could not be found."
SILENT = "This voice did not speak."


def provider(source_id="openrouter", base="https://openrouter.ai/api/v1", engine="openai", **parts):
    return dict({"id": source_id, "label": source_id.title(), "engine": engine, "base_url": base,
                 "key": f"file:secrets/{source_id}.local", "set": "One",
                 "sets": [{"name": "One", "model": "m/one", "voice": "ann", "voices": ["ann"]}]}, **parts)


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(8000)
        clip.writeframes(bytes(16))
    return out.getvalue()


class Answer(io.BytesIO):
    headers = {"Content-Type": "audio/wav"}


class Network(SettingsFile):
    """Settings in a temporary folder, with the one door to the network standing in."""

    def setUp(self):
        super().setUp()
        self.asked = []
        self.answers = []
        gap = mock.patch.object(talkback, "REQUEST_GAP", 0)
        gap.start()
        self.addCleanup(gap.stop)
        door = mock.patch.object(talkback, "_open_provider", self.open)
        door.start()
        self.addCleanup(door.stop)

    def open(self, request):
        self.asked.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Answer(answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8"))


class Kinds(unittest.TestCase):
    def test_where_a_list_comes_from_follows_the_engine_and_the_address(self):
        kind = console.voice_kind
        self.assertEqual(kind(provider("mine"), "any/model"), "openrouter")
        self.assertEqual(kind(provider(base="https://openrouter.ai.example.test/v1"), "any/model"), "typed")
        self.assertEqual(kind(provider(engine="cartesia", base="https://api.cartesia.ai"), "sonic"), "cartesia")
        self.assertEqual(kind(provider(engine="gemini", base="https://g.test/v1"), "gemini-x"), "fixed")
        groq = provider("groq", "https://api.groq.com/openai/v1")
        self.assertEqual(kind(groq, "canopylabs/orpheus-v1-english"), "fixed")
        self.assertEqual(kind(groq, "playai-tts"), "typed")
        self.assertEqual(kind(provider(base="https://three.test/v1"), "m/z"), "typed")

    def test_the_fixed_lists_are_the_ones_that_ship(self):
        self.assertEqual(console.shipped_voices(provider(engine="gemini"), "gemini-x"), talkback.GEMINI_VOICES)
        groq = provider("groq", "https://api.groq.com/openai/v1")
        shipped = next(entry for entry in talkback.SOURCES if entry["id"] == "groq")["sets"][0]["voices"]
        self.assertEqual(console.shipped_voices(groq, "canopylabs/orpheus-v1-english"), shipped)


class Fetched(Network):
    MODELS = {"data": [{"id": "m/one", "supported_voices": ["ann", "bo", "ann"]},
                       {"id": "fish/s3", "supported_voices": None}]}

    def test_openrouter_is_read_each_time_without_a_key(self):
        self.answers = [self.MODELS, {"data": [{"id": "m/one", "supported_voices": ["new"]}]}]
        self.assertEqual(console.fetch_voices(provider(), "m/one", "sk-made-up"), ["ann", "bo"])
        self.assertEqual(console.fetch_voices(provider(), "m/one", "sk-made-up"), ["new"])
        for request in self.asked:
            self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/models?output_modalities=speech")
            self.assertNotIn("Authorization", request.headers)

    def test_a_model_that_lists_no_voices_has_none_to_pick_from(self):
        self.answers = [self.MODELS, self.MODELS]
        self.assertIsNone(console.fetch_voices(provider(), "fish/s3", ""))
        self.assertIsNone(console.fetch_voices(provider(), "no/such-model", ""))

    def test_a_fetch_that_fails_says_so_by_raising(self):
        for answer in (urllib.error.URLError("offline"), b"<html>", {"nothing": 1}):
            self.answers = [answer]
            with self.assertRaises(Exception):
                console.fetch_voices(provider(), "m/one", "")

    def test_cartesia_is_asked_page_by_page_with_the_key(self):
        entry = provider("cartesia", "https://api.cartesia.ai/tts/sse", "cartesia")
        self.answers = [{"data": [{"id": "1", "name": "Daniel", "status": "active"},
                                  {"id": "2", "name": "Old", "status": "archived"}], "has_more": True,
                         "next_page": "2"},
                        {"data": [{"id": "3", "name": "Katie"}, {"id": "4", "name": "Daniel"}], "has_more": False}]
        self.assertEqual(console.fetch_voices(entry, "sonic", "sk-car-made-up"), ["Daniel", "Katie"])
        first, second = (request.full_url for request in self.asked)
        self.assertEqual(first, "https://api.cartesia.ai/voices?limit=100&language=en")
        self.assertEqual(second, "https://api.cartesia.ai/voices?limit=100&language=en&starting_after=2")
        self.assertEqual(self.asked[0].headers["Authorization"], "Bearer sk-car-made-up")

    def test_cartesia_without_a_key_is_not_asked(self):
        with self.assertRaises(talkback.TalkbackError):
            console.fetch_voices(provider(engine="cartesia"), "sonic", "")
        self.assertEqual(self.asked, [])


class Kept(unittest.TestCase):
    def test_a_live_list_replaces_what_was_saved(self):
        self.assertEqual(console.kept_voices("openrouter", ["old", "bo"], ["ann", "bo"], "bo"), ["ann", "bo"])

    def test_a_very_long_list_is_not_written_into_the_settings(self):
        listed = [f"v{n}" for n in range(console.MAX_LISTED + 1)]
        self.assertEqual(console.kept_voices("openrouter", ["v1", "gone"], listed, "v7"), ["v7", "v1"])

    def test_without_a_list_the_saved_voices_stay(self):
        self.assertEqual(console.kept_voices("openrouter", ["ann", "bo"], None, "bo"), ["ann", "bo"])

    def test_a_fixed_list_leaves_a_trimmed_set_alone_and_fills_a_new_one(self):
        self.assertEqual(console.kept_voices("fixed", ["Kore", "Puck"], ["Zephyr", "Puck", "Kore"], "Puck"),
                         ["Kore", "Puck"])
        self.assertEqual(console.kept_voices("fixed", [], ["Zephyr", "Puck"], "Puck"), ["Zephyr", "Puck"])

    def test_a_model_takes_the_voices_it_is_given(self):
        entry = talkback.clean_source(provider())[0]
        added, problem = console.with_model(entry, "m/two", "bo", None, ["ann", "bo"])
        self.assertEqual((problem, added["sets"][-1]["voices"]), ("", ["ann", "bo"]))
        typed, problem = console.edited_model(added, "two", "fish/s3", "ref-1", None, ["ref-1"])
        self.assertEqual((problem, typed["sets"][-1]["voices"], typed["sets"][-1]["voice"]), ("", ["ref-1"], "ref-1"))


class OneVoice(SettingsFile):
    """A model that lists no voices holds one, and every folder on it speaks in that one."""

    def setUp(self):
        super().setUp()
        talkback.SECRETS.mkdir()
        (talkback.SECRETS / "openrouter.local").write_text("made-up\n", encoding="utf-8")
        row = {"name": "shop", "folder": "w/shop", "voice": {"source": "openrouter", "set": "One", "voice": "ann"},
               "first": "2026-12-01 10:00:00", "last": "2026-12-01 10:00:00", "edited": True}
        self.config = self.settings({"version": talkback.SETTINGS_VERSION, "sources": [provider()],
                                     "talkers": {A: row}})

    def spoken(self, talker_id):
        used = []
        with mock.patch.multiple(talkback, play=lambda *a: "ended", audio_sessions=lambda: [],
                                 openai_to_file=lambda text, entry, *a, **k: used.append(entry["voice"])):
            talkback.Speaker(self.config).speak("**In short:** The build is green again. **From you:** Nothing.", "t",
                                                talker={"id": talker_id, "name": "docs", "folder": "w/docs"})
        return used

    def test_the_handout_passes_it_by(self):
        self.assertEqual(self.spoken(B), ["ann"])
        self.assertNotIn("given", talkback.Settings()["talkers"][B])

    def test_a_long_list_comes_back_whole_from_the_file(self):
        listed = [f"English_voice-{number:03}-with-a-long-descriptive-name" for number in range(console.MAX_LISTED)]
        self.config.set_voice("openrouter", "One", listed[-1], listed)
        saved = talkback.active_set(talkback.Settings().source("openrouter"))
        self.assertEqual((saved["voice"], saved["voices"]), (listed[-1], listed))

    def test_a_folder_with_a_custom_voice_on_that_model_follows_a_new_id(self):
        self.config.set_voice("openrouter", "One", "ref-2", ["ref-2"])
        self.assertIsNotNone(talkback.custom_voice(self.config, self.config["talkers"][A]))   # not "gone"
        self.assertEqual(self.spoken(A), ["ref-2"])
        self.assertEqual(talkback.active_set(talkback.Settings().source("openrouter"))["voices"], ["ref-2"])


class Tried(Network):
    def setUp(self):
        super().setUp()
        self.entry = talkback.clean_source(provider())[0]
        self.unsaved = {"name": "s3", "model": "fish/s3", "voice": "anna", "voices": ["anna"], "format": "pcm"}
        self.played = []

    def refusal(self, code, body):
        return urllib.error.HTTPError("https://openrouter.ai", code, "no", {}, io.BytesIO(body.encode("utf-8")))

    def attempt(self):
        with mock.patch.object(talkback, "play",
                               lambda path, stop, volume=100: self.played.append((Path(path), volume)) or "ended"):
            return console.try_voice(self.entry, self.unsaved, "anna", [(1, "sk-made-up")], 60, threading.Event())

    def test_a_model_not_saved_yet_speaks_the_test_line_in_that_voice(self):
        self.answers = [wav_bytes()]
        self.assertEqual(self.attempt(), "")
        sent = json.loads(self.asked[0].data)
        self.assertEqual((sent["model"], sent["voice"], sent["input"]),
                         ("fish/s3", "anna", "Testing Talkback in anna's voice."))
        (path, volume), = self.played
        self.assertEqual((path.suffix, volume, path.parent.exists()), (".wav", 60, False))     # nothing is left

    def test_phonons_tiles_open_though_its_set_names_no_model(self):
        entry = next(item for item in talkback.DEFAULTS["sources"] if item["engine"] == "local")
        panel = mock.Mock(token=0)
        console.VoicePanel.load(panel, entry, talkback.active_set(entry), lambda: [])
        panel.show.assert_called_once_with("list", list(talkback.PHONON_VOICES), "")

    def test_a_phonon_voice_is_tried_on_this_pc_without_a_key(self):
        entry = next(item for item in talkback.DEFAULTS["sources"] if item["engine"] == "local")
        asked = []
        with mock.patch.multiple(talkback, **local_voice(made=lambda _, voice: asked.append(voice))):
            said = console.try_voice(entry, talkback.active_set(entry), "Tilly", [], 100, threading.Event())
        self.assertEqual((said, asked, self.asked), ("", ["Tilly"], []))

    def test_reference_not_found_is_said_in_our_words(self):
        self.answers = [self.refusal(400, '{"error":{"message":"Provider: Reference not found (id 99)"}}')]
        self.assertEqual(self.attempt(), REFUSED)
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("console: test openrouter/s3 did not speak (HTTPError 400)", log)
        self.assertNotIn("Reference", log)
        self.assertEqual(self.played, [])

    def test_any_other_refusal_says_only_that_it_did_not_speak(self):
        for answer in (self.refusal(400, "bad voice"), self.refusal(401, "Reference not found"),
                       urllib.error.URLError("offline")):
            self.answers = [answer]
            self.assertEqual(self.attempt(), SILENT)


if __name__ == "__main__":
    unittest.main()
