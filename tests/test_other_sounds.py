"""Other apps' audio drops while a reply plays, then comes back.

    python -m unittest discover -s tests -v

No test makes a sound or imports pycaw. The Windows call is audio_sessions, patched here.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import talkback  # noqa: E402
from test_pacing import local_voice  # noqa: E402

REPLY = "**In short:** The build is green again. **From you:** Nothing."


class FakeSession:
    """The shape audio_sessions returns: a remembered level, and the volume a setter moves."""

    def __init__(self, pid, session, level):
        self.pid, self.session, self.level, self.volume = pid, session, level, level

    def set_level(self, new):
        self.volume = new


class Isolated(unittest.TestCase):
    """Sleep, the log and the crash file stay inside a temporary folder."""

    def setUp(self):
        self.slept = []
        sleep = mock.patch("talkback.time.sleep", side_effect=self.slept.append)
        sleep.start()
        self.addCleanup(sleep.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.lowered = root / "lowered.json"
        self.saved = (talkback.LOWERED, talkback.LOG)
        talkback.LOWERED = self.lowered
        talkback.LOG = root / "talkback.log"
        self.addCleanup(self.restore_paths)

    def restore_paths(self):
        talkback.LOWERED, talkback.LOG = self.saved


class OtherSounds(Isolated):
    def sessions(self, *found):
        return mock.patch.object(talkback, "audio_sessions", lambda: list(found))

    def test_levels_drop_to_the_given_fraction_and_come_back(self):
        music, video = FakeSession(11, "music", 0.8), FakeSession(12, "video", 0.5)
        with self.sessions(music, video):
            with talkback.other_sounds_lowered(30):
                self.assertAlmostEqual(music.volume, 0.24)
                self.assertAlmostEqual(video.volume, 0.15)
                saved = json.loads(self.lowered.read_text(encoding="utf-8"))
                self.assertEqual(saved, [
                    {"pid": 11, "session": "music", "level": 0.8},
                    {"pid": 12, "session": "video", "level": 0.5}])
        self.assertAlmostEqual(music.volume, 0.8)
        self.assertAlmostEqual(video.volume, 0.5)
        self.assertFalse(self.lowered.exists())
        self.assertAlmostEqual(sum(self.slept), 0.6)  # about 300 ms down and the same back

    def test_this_process_is_left_as_it_is(self):
        own = FakeSession(os.getpid(), "talkback", 0.9)
        music = FakeSession(os.getpid() + 1, "music", 0.5)
        with self.sessions(own, music):
            with talkback.other_sounds_lowered(30):
                self.assertEqual(own.volume, 0.9)
                self.assertAlmostEqual(music.volume, 0.15)
                saved = json.loads(self.lowered.read_text(encoding="utf-8"))
        self.assertEqual([item["pid"] for item in saved], [music.pid])
        self.assertEqual(own.volume, 0.9)
        self.assertAlmostEqual(music.volume, 0.5)

    def test_level_100_does_nothing(self):
        music = FakeSession(4, "music", 0.8)

        def refuse():
            raise AssertionError("sessions were listed")

        for level in (100, 150):
            with self.subTest(level=level):
                with mock.patch.object(talkback, "audio_sessions", refuse):
                    with talkback.other_sounds_lowered(level):
                        pass
                self.assertEqual(music.volume, 0.8)
                self.assertFalse(self.lowered.exists())
                self.assertEqual(self.slept, [])

    def test_an_error_while_lowering_still_plays_and_restores_what_changed(self):
        good, bad = FakeSession(2, "good", 1.0), FakeSession(3, "bad", 0.6)

        def boom(new):
            raise OSError("device")

        bad.set_level = boom
        played = False
        with self.sessions(good, bad):
            with talkback.other_sounds_lowered(30):
                played = True
                self.assertAlmostEqual(good.volume, 0.3)
                self.assertEqual(bad.volume, 0.6)
        self.assertTrue(played)
        self.assertAlmostEqual(good.volume, 1.0)
        self.assertEqual(bad.volume, 0.6)
        log = talkback.LOG.read_text(encoding="utf-8")
        self.assertIn("session 3 not changed (OSError)", log)
        self.assertNotIn("Traceback", log)
        self.assertFalse(self.lowered.exists())

    def test_listing_sessions_failing_still_plays(self):
        def broken():
            raise OSError("no device")

        played = False
        with mock.patch.object(talkback, "audio_sessions", broken):
            with talkback.other_sounds_lowered(30):
                played = True
        self.assertTrue(played)
        self.assertIn("not lowered (OSError)", talkback.LOG.read_text(encoding="utf-8"))
        self.assertFalse(self.lowered.exists())

    def test_a_session_that_appears_during_the_reply_is_left_alone(self):
        music, late = FakeSession(7, "music", 0.8), FakeSession(8, "late", 0.7)
        extra = []

        def listing():
            return [music, *extra]

        with mock.patch.object(talkback, "audio_sessions", listing):
            with talkback.other_sounds_lowered(50):
                extra.append(late)
                self.assertAlmostEqual(music.volume, 0.4)
                self.assertEqual(late.volume, 0.7)
        self.assertEqual(late.volume, 0.7)
        self.assertAlmostEqual(music.volume, 0.8)

    def test_a_crash_file_is_restored_at_start(self):
        music, other = FakeSession(4, "spotify", 0.2), FakeSession(5, "quiet", 0.4)
        self.lowered.write_text(json.dumps([
            {"pid": 4, "session": "spotify", "level": 0.8},
            {"pid": 9, "session": "gone", "level": 0.5}]), encoding="utf-8")
        with self.sessions(music, other):
            talkback.restore_lowered_sounds()  # main() calls this once the port is held
        self.assertAlmostEqual(music.volume, 0.8)
        self.assertEqual(other.volume, 0.4)
        self.assertFalse(self.lowered.exists())
        self.assertEqual(self.slept, [])


class SpeakLowers(Isolated):
    """speak() wraps play. The audio and the network stay stubbed."""

    def setUp(self):
        super().setUp()
        root = self.lowered.parent
        self.paths = (talkback.SETTINGS, talkback.SECRETS, talkback.HERE)
        talkback.SETTINGS = root / "settings.json"
        talkback.SECRETS = root / "secrets"
        talkback.HERE = root
        self.addCleanup(self.restore_settings)

    def restore_settings(self):
        talkback.SETTINGS, talkback.SECRETS, talkback.HERE = self.paths

    def spoken(self, level=None):
        music = FakeSession(21, "music", 0.8)
        during = []
        settings = talkback.Settings()
        if level is not None:
            settings.data["lower_others"] = level

        def play(path, stop, volume=100):
            during.append(music.volume)
            return "ended"

        with mock.patch.multiple(talkback, audio_sessions=lambda: [music],
                                 **local_voice(played=lambda stop: play(None, stop))):
            talkback.Speaker(settings).speak(REPLY, "test", only="phonon")
        return music, during

    def test_speak_lowers_other_sounds_around_play_at_the_default(self):
        music, during = self.spoken()
        self.assertAlmostEqual(during[0], 0.24)  # 30 percent of 0.8, the default
        self.assertAlmostEqual(music.volume, 0.8)

    def test_speak_uses_lower_others_when_the_setting_is_there(self):
        music, during = self.spoken(50)
        self.assertAlmostEqual(during[0], 0.4)
        self.assertAlmostEqual(music.volume, 0.8)


if __name__ == "__main__":
    unittest.main()
