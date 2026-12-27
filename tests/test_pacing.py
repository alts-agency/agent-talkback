"""Pacing, resting after 429, and queue wait in the log — no network.

    python -m unittest discover -s tests -v
"""
import datetime
import contextlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import talkback  # noqa: E402
from helpers import _reset_pacing_state  # noqa: E402

SHIPPED = {source["id"]: source for source in talkback.SOURCES}


def local_voice(made=None, played=lambda stop: "ended"):
    """Patches for the voice on the PC, with no model and no sound device: made(text, voice) sees what was asked for
    and played(stop) is how the sound ended."""
    class Tts:
        sample_rate = 1000

        @contextlib.contextmanager
        def stream(self, text, voice):
            if made:
                made(text, voice)
            yield [[0.0]]

    def play_stream(chunks, rate, stop, volume=100, heard=lambda: None):
        heard()
        return played(stop)

    return {"local_tts": Tts, "play_stream": play_stream}


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(8000)
        clip.writeframes(b"\0\0" * 8)
    return out.getvalue()


class SettingsScratch(unittest.TestCase):
    def setUp(self):
        self.original = (talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE,
                         talkback._SPEAK_REQUESTS)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        talkback.SETTINGS = self.dir / "settings.json"
        talkback.LOG = self.dir / "talkback.log"
        talkback.SECRETS = self.dir / "secrets"
        talkback.HERE = self.dir
        _reset_pacing_state()
        self.addCleanup(self.restore)

    def restore(self):
        talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE = self.original[:4]
        talkback._SPEAK_REQUESTS = self.original[4]
        _reset_pacing_state()

    def settings(self, data=None):
        if data is None:
            data = {"version": talkback.SETTINGS_VERSION, "sources": [
                dict(SHIPPED["openrouter"], key="file:nowhere"),
                SHIPPED["phonon"]]}
        talkback.SETTINGS.write_text(json.dumps(data), encoding="utf-8")
        return talkback.Settings()


class WaitTurn(unittest.TestCase):
    def setUp(self):
        _reset_pacing_state()
        self.addCleanup(_reset_pacing_state)

    def test_two_requests_to_one_source_are_15_seconds_apart(self):
        times = [0.0, 0.2, 2.0]
        sleeps = []
        with mock.patch.object(talkback.time, "monotonic", side_effect=times), \
                mock.patch.object(talkback.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            talkback.wait_turn("groq")
            talkback.wait_turn("groq")
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 1.3, places=5)

    def test_two_sources_do_not_wait_for_each_other(self):
        sleeps = []
        with mock.patch.object(talkback.time, "monotonic", side_effect=[0.0, 0.0, 0.0, 0.0]), \
                mock.patch.object(talkback.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            talkback.wait_turn("groq")
            talkback.wait_turn("gemini")
        self.assertEqual(sleeps, [])


class RestAfter429(unittest.TestCase):
    def setUp(self):
        _reset_pacing_state()
        self.addCleanup(_reset_pacing_state)
        self.logged = []
        log_patch = mock.patch.object(talkback, "log", side_effect=self.logged.append)
        log_patch.start()
        self.addCleanup(log_patch.stop)

    def _error(self, code, headers=None, body=b""):
        return urllib.error.HTTPError("https://example.test/", code, "err", headers or {}, io.BytesIO(body))

    def test_retry_after_30_rests_30_seconds(self):
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0):
            talkback.rest_source("gemini", self._error(429, {"Retry-After": "30"}), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 30)

    def test_retry_after_to_the_daily_reset_is_honoured(self):
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0):
            talkback.rest_source("gemini", self._error(429, {"Retry-After": "71841"}), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 71841)
            talkback.rest_source("gemini", self._error(429, {"Retry-After": "999999"}), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 86400)

    def test_gemini_retry_delay_rests_12_seconds(self):
        body = b'{"error": {"retryDelay": "12s"}}'
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0):
            talkback.rest_source("gemini", self._error(429, body=body), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 12)

    def test_without_either_rests_60_seconds(self):
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0):
            talkback.rest_source("gemini", self._error(429), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 60)

    def test_gemini_per_day_quota_rests_until_0800_utc_not_retry_delay(self):
        body = json.dumps({
            "error": {
                "retryDelay": "12s",
                "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                               "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}).encode()
        # 15:30 UTC -> next 08:00 UTC is 16 h 30 min later
        fixed = datetime.datetime(2026, 12, 1, 15, 30, 0, tzinfo=datetime.timezone.utc)
        expected = 16 * 3600 + 30 * 60
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0), \
                mock.patch.object(talkback, "_utc_now", return_value=fixed):
            talkback.rest_source("gemini", self._error(429, body=body), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), expected)
        self.assertEqual(self.logged, [f"gemini/Flash rests {expected} s after a 429 "
                                       "(quotaId GenerateRequestsPerDayPerProjectPerModel-FreeTier, until the daily reset)"])

    def test_resting_one_set_does_not_rest_another(self):
        with mock.patch.object(talkback.time, "monotonic", return_value=100.0):
            talkback.rest_source("gemini", self._error(429, {"Retry-After": "30"}), "Flash")
            self.assertEqual(talkback.resting_seconds("gemini", "Flash"), 30)
            self.assertEqual(talkback.resting_seconds("gemini", "Flash-Lite"), 0)


class PiecesInOrder(SettingsScratch):
    def test_pieces_are_fetched_one_at_a_time_in_order(self):
        order = []
        long_text = " ".join(["Word " * 45] * 4)
        entry = talkback.request_entry(
            {"id": "groq", "engine": "openai", "base_url": "https://example.test/v1",
             "request_limit": 200, "model": "m", "voice": "v"},
            {"model": "m", "voice": "v", "request_limit": 200})

        def opened(request, **options):
            order.append(json.loads(request.data)["input"][:20])
            body = wav_bytes()
            return mock.Mock(__enter__=lambda s: mock.Mock(read=lambda: body,
                                                            headers={"Content-Type": "audio/wav"}),
                            __exit__=lambda *a: False)

        path = self.dir / "out.wav"
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=opened), \
                mock.patch.object(talkback, "REQUEST_GAP", 0):         # WaitTurn proves the gap
            talkback.openai_to_file(long_text, entry, "k", str(path), "groq")
        self.assertGreater(len(order), 1)
        self.assertEqual(order, sorted(order, key=order.index))


class SpeakingLog(SettingsScratch):
    REPLY = "**In short:** Hi. **From you:** None."

    def test_a_resting_source_is_skipped_and_named_in_the_log(self):
        key = self.dir / "secrets"
        key.mkdir(exist_ok=True)
        path = key / "openrouter.local"
        path.write_text("k", encoding="utf-8")
        data = {"version": talkback.SETTINGS_VERSION, "sources": [
            dict(SHIPPED["openrouter"], key=f"file:{path}"),
            SHIPPED["phonon"]]}
        talkback._REST_UNTIL["openrouter/HeyGen"] = 1e12
        with mock.patch.object(talkback.time, "monotonic", return_value=500.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    openai_to_file=lambda *a, **k: self.fail("should not ask"),
                                    **local_voice()):
            talkback.Speaker(self.settings(data)).speak(self.REPLY, "test")
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("openrouter/HeyGen (resting", log)
        self.assertIn("requests", log)

    def test_skip_current_ends_this_reply_and_the_next_one_plays(self):
        stops = []

        def played(stop):
            stops.append(stop.is_set())
            stop.set()                                   # Skip current pressed while this reply plays
            return "stopped"

        speaker = talkback.Speaker(self.settings())
        with mock.patch.multiple(talkback, **local_voice(played=played)):
            speaker.speak(self.REPLY, "first")
            speaker.speak(self.REPLY, "second")
        self.assertEqual(stops, [False, False])          # the skip did not carry over to the next reply
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("first: spoke", log)
        self.assertIn("second: spoke", log)

    def test_a_test_line_still_asks_a_resting_source(self):
        talkback._REST_UNTIL["phonon/Phonon 31M"] = 1e12
        called = []
        with mock.patch.object(talkback.time, "monotonic", return_value=500.0), \
                mock.patch.multiple(talkback, openai_to_file=lambda *a, **k: None,
                                    **local_voice(made=lambda *a: called.append(1))):
            talkback.Speaker(self.settings()).speak(self.REPLY, "test", only="phonon")
        self.assertEqual(called, [1])

    def test_wait_and_request_count_appear_in_the_spoke_line(self):
        with mock.patch.multiple(talkback, **local_voice()), \
                mock.patch.object(talkback.time, "monotonic", return_value=3.5):   # the reply waited 3.5 s in the queue
            talkback.Speaker(self.settings()).speak(self.REPLY, "agent", queued=0.0)
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("waited 3 s", log)
        self.assertRegex(log, r", \d+ requests")

    def _gemini_settings(self):
        key = self.dir / "secrets"
        key.mkdir(exist_ok=True)
        path = key / "gemini.local"
        path.write_text("k", encoding="utf-8")
        gemini = dict(SHIPPED["gemini"], key=f"file:{path}")
        return self.settings({"version": talkback.SETTINGS_VERSION,
                              "sources": [gemini, SHIPPED["phonon"]]})

    def test_429_in_a_request_rests_and_skips_on_the_next_reply(self):
        settings = self._gemini_settings()
        body = b'{"error": {"retryDelay": "30s"}}'
        with mock.patch.object(talkback.time, "monotonic", return_value=1000.0):
            talkback.rest_source("gemini", urllib.error.HTTPError(
                "https://example.test/", 429, "rate", {}, io.BytesIO(body)), "Flash")
        with mock.patch.object(talkback.time, "monotonic", return_value=1010.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    openai_to_file=lambda *a, **k: (
                                        None if k.get("set_name") == "Flash-Lite" else self.fail("flash only"))):
            talkback.Speaker(settings).speak(self.REPLY, "t2")
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("gemini/Flash (resting", log)
        self.assertIn("gemini/Flash-Lite", log)

    def test_flash_resting_flash_lite_speaks(self):
        settings = self._gemini_settings()
        talkback._REST_UNTIL["gemini/Flash"] = 1e12
        asked = []
        with mock.patch.object(talkback.time, "monotonic", return_value=500.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    local_tts=lambda: self.fail("Gemini had a set left"),
                                    openai_to_file=lambda *a, **k: asked.append(k.get("set_name"))):
            talkback.Speaker(settings).speak(self.REPLY, "t")
        self.assertEqual(asked, ["Flash-Lite"])
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("gemini/Flash-Lite", log)
        self.assertIn("gemini/Flash (resting", log)

    def test_flash_429_then_flash_lite_same_reply(self):
        settings = self._gemini_settings()
        calls = []

        def openai(*_a, **_k):
            set_name = _k.get("set_name")
            calls.append(set_name)
            if set_name == "Flash":
                talkback.rest_source("gemini", urllib.error.HTTPError(
                    "https://example.test/", 429, "rate", {}, io.BytesIO(b'{"retryDelay": "30s"}')), "Flash")
                raise RuntimeError("429")
            return None

        with mock.patch.object(talkback.time, "monotonic", return_value=1000.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    openai_to_file=openai,
                                    local_tts=lambda: self.fail("Gemini had a set left")):
            talkback.Speaker(settings).speak(self.REPLY, "t")
        self.assertEqual(calls, ["Flash", "Flash-Lite"])
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("gemini/Flash-Lite", log)

    def test_both_gemini_sets_resting_phonon_speaks(self):
        settings = self._gemini_settings()
        talkback._REST_UNTIL["gemini/Flash"] = 1e12
        talkback._REST_UNTIL["gemini/Flash-Lite"] = 1e12
        spoken = []
        with mock.patch.object(talkback.time, "monotonic", return_value=500.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    openai_to_file=lambda *a, **k: self.fail("no gemini"),
                                    **local_voice(made=lambda *a: spoken.append(1))):
            talkback.Speaker(settings).speak(self.REPLY, "t")
        self.assertEqual(spoken, [1])
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("gemini/Flash (resting", log)
        self.assertIn("gemini/Flash-Lite (resting", log)

    def test_a_test_voice_tries_only_its_set(self):
        settings = self._gemini_settings()
        talkback._REST_UNTIL["gemini/Flash-Lite"] = 1e12
        asked = []
        with mock.patch.object(talkback.time, "monotonic", return_value=500.0), \
                mock.patch.multiple(talkback, play=lambda *a: "ended",
                                    openai_to_file=lambda *a, **k: asked.append(k.get("set_name"))):
            talkback.Speaker(settings).speak(self.REPLY, "test", set_name="Flash", voice="Kore")
        self.assertEqual(asked, ["Flash"])


if __name__ == "__main__":
    unittest.main()