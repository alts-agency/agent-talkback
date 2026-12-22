"""The voice on the PC, played while it is made; refused keys that rest; code spoken without its backticks.

    python -m unittest discover -s tests -v

No test loads a model, opens a sound device or needs the ptts and sounddevice packages: both are fakes.
"""
import hashlib
import io
import json
import sys
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import talkback  # noqa: E402
from test_pacing import SHIPPED, SettingsScratch  # noqa: E402

REPLY = "**In short:** The build is green. **From you:** Nothing."
PHONON = SHIPPED["phonon"]


class Chunk(list):
    """Stands in for a numpy chunk: it has a length, slices, and takes a gain."""

    def __mul__(self, gain):
        return Chunk(sample * gain for sample in self)


class Device:
    """A fake sounddevice module: what was written, and whether the stream was cut."""

    def __init__(self, fail_at=None):
        self.written, self.rates, self.aborted, self.fail_at = [], [], False, fail_at
        device = self

        class Stream:
            def __init__(self, samplerate, channels, dtype):
                device.rates.append((samplerate, channels, dtype))

            def __enter__(self):
                return self

            def __exit__(self, *error):
                return False

            def write(self, block):
                if len(device.written) == device.fail_at:
                    raise OSError("device gone")
                device.written.append(list(block))

            def abort(self):
                device.aborted = True

        self.starts = 0
        self.module = types.SimpleNamespace(OutputStream=Stream, _terminate=lambda: None, _initialize=self.start)

    def start(self):
        self.starts += 1


class Tts:
    """A fake loaded model: two chunks of 100 samples at 1000 Hz, or an error after `fail_after` of them."""

    sample_rate = 1000

    def __init__(self, fail_after=None):
        self.asked, self.closed, self.fail_after = [], 0, fail_after

    def stream(self, text, voice):
        self.asked.append((text, voice))
        model = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *error):
                model.closed += 1
                return False

            def __iter__(self):
                for number in range(2):
                    if number == model.fail_after:
                        raise RuntimeError("decoder")
                    yield Chunk([1.0] * 100)

        return Stream()


class Local(SettingsScratch):
    def setUp(self):
        super().setUp()
        self.events, self.device = [], Device()
        for patch in (mock.patch.object(talkback, "_TTS", None),
                      mock.patch.object(talkback, "skip_asked", lambda stop: stop.is_set()),
                      mock.patch.object(talkback, "audio_sessions", lambda: []),
                      mock.patch.object(talkback, "_SPEAKERS", None),
                      mock.patch.object(talkback, "default_speakers", lambda: "desk"),
                      mock.patch.dict(sys.modules, {"sounddevice": self.device.module})):
            patch.start()
            self.addCleanup(patch.stop)

    def plug(self, device):
        self.device = device
        sys.modules["sounddevice"] = device.module

    def backup(self):
        """A source with a key, to stand after Phonon."""
        path = self.dir / "groq.local"
        path.write_text("made-up-key", encoding="utf-8")
        return dict(SHIPPED["groq"], key=f"file:{path}")

    def speak(self, tts, waiting=False, **parts):
        talkback._TTS = tts
        config = self.settings({"version": talkback.SETTINGS_VERSION, "sources": [PHONON, self.backup()], **parts})
        speaker = talkback.Speaker(config)
        with mock.patch.multiple(talkback,
                                 play=lambda path, *a: self.events.append("next") or "ended",
                                 play_chime=lambda *a: self.events.append("chime") or "ended",
                                 openai_to_file=lambda *a, **k: None):
            speaker.speak("" if waiting else REPLY, "agent", waiting=waiting)
        return talkback.LOG.read_text(encoding="utf-8")


class TheSource(Local):
    def test_it_ships_first_with_the_english_voices_and_no_key(self):
        sources, problems = talkback.clean_sources(talkback.SOURCES)
        self.assertEqual(problems, [])
        phonon = sources[0]
        self.assertEqual((phonon["id"], phonon["label"], phonon["engine"], phonon["enabled"]),
                         ("phonon", "Phonon (on your PC)", "local", True))
        voice_set = talkback.active_set(phonon)
        self.assertEqual((voice_set["voice"], len(set(voice_set["voices"]))), ("Zoey", 30))
        self.assertEqual((voice_set["voices"][0], voice_set["voices"][-1]), ("Zoey", "Tilly"))
        self.assertEqual((talkback.keys_of(phonon), talkback.can_speak(phonon), talkback.secret_state(phonon)),
                         ([], True, "ready"))

    def test_the_model_is_loaded_once_from_the_folder_beside_the_program(self):
        calls = []
        ptts = types.SimpleNamespace(set_num_threads=lambda number: calls.append(number),
                                     TTS=lambda model, **options: calls.append((model, options)) or Tts())
        with mock.patch.dict(sys.modules, {"ptts": ptts}), \
                mock.patch.object(talkback, "fetch_local_voice", lambda: calls.append("fetch")):
            self.assertIs(talkback.local_tts(), talkback.local_tts())
        self.assertEqual(calls, ["fetch", 4, (str(self.dir / "voice"), {"lang": "en", "quant": "q8"})])

    def test_nothing_is_downloaded_where_ptts_is_not_installed(self):
        with mock.patch.dict(sys.modules, {"ptts": None}), \
                mock.patch.object(talkback, "fetch_local_voice", lambda: self.fail("no use without ptts")):
            with self.assertRaises(ImportError):
                talkback.local_tts()

    def test_a_name_that_is_not_one_of_the_voices_goes_to_the_next_source_and_nothing_is_asked_for_it(self):
        tts = Tts()
        other = dict(PHONON, sets=[{"name": "Phonon 31M", "voice": "Grub the Ogre"}])
        log = self.speak(tts, sources=[other, self.backup()])
        self.assertEqual((tts.asked, self.events), ([], ["next"]))
        self.assertIn("phonon/Phonon 31M did not speak (Phonon has no voice of that name)", log)

    def test_it_loads_at_the_start_only_when_speaking_is_on_and_the_source_is_enabled(self):
        for enabled, source_on, loads in ((True, True, 1), (False, True, 0), (True, False, 0)):
            config = self.settings({"version": talkback.SETTINGS_VERSION, "enabled": enabled,
                                    "sources": [dict(PHONON, enabled=source_on), SHIPPED["gemini"]]})
            loaded = []
            with mock.patch.object(talkback, "local_tts", lambda: loaded.append(1)):
                thread = talkback.preload_local(config)
                if thread:
                    thread.join(5)
            self.assertEqual(len(loaded), loads, (enabled, source_on))


class Answer(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}


class Files(Local):
    """The download into voice/, with no network: every address answers with its own file name."""

    def setUp(self):
        super().setUp()
        self.asked, self.short, self.folder = [], "", self.dir / "voice"
        model = hashlib.sha256(b"model.q8.gguf").hexdigest()
        for patch in (mock.patch.object(talkback.urllib.request, "urlopen", self.answer),
                      mock.patch.dict(talkback.PHONON_SHA256, {"model.q8.gguf": model})):
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, request, timeout):
        self.asked.append(request.full_url)
        data = request.full_url.rsplit("/", 1)[1].encode()
        return Answer(data, len(data) + 1 if self.short and request.full_url.endswith(self.short) else None)

    def kept(self):
        return sorted(path.relative_to(self.folder).as_posix() for path in self.folder.rglob("*") if path.is_file())

    def test_the_model_and_the_thirty_voices_come_from_pinned_addresses_under_the_voices_names(self):
        talkback.fetch_local_voice()
        self.assertEqual(len(self.kept()), 33)
        self.assertEqual((self.folder / "voices" / "Zoey.safetensors").read_bytes(), b"NbpkqMVS3CJeq2j8.safetensors")
        for address in self.asked:
            self.assertRegex(address, r"^https://huggingface\.co/gradium/phonon-[\w-]+/resolve/[0-9a-f]{40}/")

    def test_only_what_is_missing_is_fetched(self):
        talkback.fetch_local_voice()
        self.asked.clear()
        (self.folder / "voices" / "Tilly.safetensors").unlink()
        talkback.fetch_local_voice()
        talkback.fetch_local_voice()
        self.assertEqual(self.asked, [talkback.PHONON_CATALOG + "voices/4rdlkbxRv4m3UQTW.safetensors"])

    def test_a_file_that_did_not_arrive_whole_is_not_kept_and_is_fetched_again(self):
        self.short = "tokenizer.json"
        with self.assertRaises(talkback.TalkbackError):
            talkback.fetch_local_voice()
        self.assertNotIn("tokenizer.json", self.kept())
        self.assertFalse([name for name in self.kept() if name.endswith(".tmp")])
        self.short = ""
        talkback.fetch_local_voice()
        self.assertEqual(len(self.kept()), 33)

    def test_a_model_with_other_bytes_is_refused(self):
        with mock.patch.dict(talkback.PHONON_SHA256, {"model.q8.gguf": "0" * 64}):
            with self.assertRaises(talkback.TalkbackError):
                talkback.fetch_local_voice()
        self.assertNotIn("model.q8.gguf", self.kept())

    def test_a_file_another_process_holds_open_is_left_to_it(self):
        path = self.folder / "config.json"

        def replace(source, target):
            Path(target).write_bytes(b"theirs")
            raise PermissionError(13, "in use")

        self.folder.mkdir()
        with mock.patch.object(talkback.os, "replace", replace):
            talkback._download(path, talkback.PHONON_MODEL + "config.json")
        self.assertEqual((path.read_bytes(), self.kept()), (b"theirs", ["config.json"]))

    def test_without_a_network_the_next_source_speaks_after_one_log_line(self):
        ptts = types.SimpleNamespace(set_num_threads=lambda number: None, TTS=lambda *a, **k: self.fail("no files"))
        with mock.patch.dict(sys.modules, {"ptts": ptts}), \
                mock.patch.object(talkback.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            log = self.speak(None)
        self.assertEqual(self.events, ["next"])
        self.assertEqual(log.count("did not speak (URLError"), 1)


class Player(Local):
    def play(self, chunks, stop=None, volume=100):
        heard = []
        why = talkback.play_stream(iter(chunks), 1000, stop or threading.Event(), volume, lambda: heard.append(1))
        return why, len(heard)

    def test_chunks_are_played_as_they_come_at_the_volume(self):
        self.assertEqual(self.play([Chunk([1.0] * 100), Chunk([1.0] * 20)], volume=50), ("ended", 1))
        self.assertEqual(self.device.rates, [(1000, 1, "float32")])
        self.assertEqual([len(block) for block in self.device.written], [50, 50, 20])
        self.assertEqual({sample for block in self.device.written for sample in block}, {0.5})

    def test_skip_current_cuts_the_sound(self):
        stop = threading.Event()

        def chunks():
            yield Chunk([1.0] * 50)
            stop.set()
            yield Chunk([1.0] * 50)

        self.assertEqual(self.play(chunks(), stop), ("stopped", 1))
        self.assertEqual((len(self.device.written), self.device.aborted), (1, True))

    def test_an_error_before_the_first_sound_is_raised_and_after_it_is_said(self):
        self.plug(Device(fail_at=0))
        with self.assertRaises(OSError):
            self.play([Chunk([1.0] * 100)])
        self.plug(Device(fail_at=1))
        self.assertEqual(self.play([Chunk([1.0] * 100)]), ("broke off (OSError)", 1))


    def test_the_sound_system_starts_again_only_for_other_speakers_or_after_an_error(self):
        one = [Chunk([1.0] * 100)]
        self.play(one)
        self.play(one)
        self.assertEqual(self.device.starts, 1)
        with mock.patch.object(talkback, "default_speakers", lambda: "headset"):
            self.play(one)
            self.assertEqual(self.device.starts, 2)
            self.device.fail_at = len(self.device.written) + 1
            self.play(one)
            self.device.fail_at = None
            self.play(one)
        self.assertEqual(self.device.starts, 3)


class Speaking(Local):
    def test_a_reply_is_streamed_and_the_log_says_when_the_first_sound_came(self):
        tts = Tts()
        log = self.speak(tts)
        self.assertEqual(tts.asked, [("The build is green. From you: Nothing.", "Zoey")])
        self.assertEqual((len(self.device.written), tts.closed, self.events), (4, 1, []))
        self.assertRegex(log, r"phonon/Phonon 31M Zoey, ended, first sound \d+\.\d s, 0 requests")

    def test_first_sound_is_counted_from_the_request_for_the_other_engines_too(self):
        config = self.settings({"version": talkback.SETTINGS_VERSION, "sources": [self.backup()]})
        with mock.patch.multiple(talkback, play=lambda *a: "ended", openai_to_file=lambda *a, **k: None), \
                mock.patch.object(talkback.time, "monotonic", return_value=10.0):
            talkback.Speaker(config).speak(REPLY, "agent", queued=9.6)
        self.assertIn("first sound 0.4 s", talkback.LOG.read_text(encoding="utf-8"))

    def test_an_error_before_the_first_sound_goes_to_the_next_source(self):
        log = self.speak(Tts(fail_after=0))
        self.assertEqual(self.events, ["next"])
        self.assertIn("phonon/Phonon 31M did not speak (RuntimeError)", log)
        self.assertIn("groq/Orpheus", log)

    def test_an_error_after_sound_began_does_not_start_again_with_another_voice(self):
        log = self.speak(Tts(fail_after=1))
        self.assertEqual(self.events, [])
        self.assertIn("broke off (RuntimeError), first sound", log)
        self.assertNotIn("groq", log)

    def test_the_waiting_chime_still_comes_first_and_other_sounds_are_lowered_around_both(self):
        @talkback.contextlib.contextmanager
        def lowered(level):
            self.events.append("down")
            yield
            self.events.append("up")

        with mock.patch.object(talkback, "other_sounds_lowered", lowered):
            self.speak(Tts(), waiting=True)
        self.assertEqual(self.events, ["down", "chime", "up"])
        self.assertTrue(self.device.written)


class RefusedKeys(Local):
    def error(self, code, headers=None):
        return urllib.error.HTTPError("https://example.test/", code, "no", headers or {}, io.BytesIO(b""))

    def test_a_refused_key_rests_its_set_for_an_hour_and_the_log_says_the_status(self):
        for code in (401, 402, 403):
            talkback._reset_pacing_state()
            talkback.rest_source("groq", self.error(code), "Orpheus")
            self.assertEqual(talkback.resting_seconds("groq", "Orpheus"), 3600)
            self.assertIn(f"groq/Orpheus rests 3600 s after a {code}\n", talkback.LOG.read_text(encoding="utf-8"))
        talkback._reset_pacing_state()
        talkback.rest_source("groq", self.error(500), "Orpheus")
        self.assertEqual(talkback.resting_seconds("groq", "Orpheus"), 0)

    def test_a_request_answered_401_rests_that_key(self):
        entry = {"engine": "openai", "base_url": "https://example.test/v1", "model": "m", "voice": "v"}
        with mock.patch.object(talkback, "_open_provider", side_effect=self.error(401)):
            with self.assertRaises(urllib.error.HTTPError):
                talkback.openai_to_file("Hello there.", entry, "k", str(self.dir / "a.wav"), "groq", "Orpheus")
        self.assertGreater(talkback.resting_seconds("groq", "Orpheus"), 3500)

    def test_reload_from_the_setup_window_makes_a_new_key_usable_at_once(self):
        config = self.settings()
        server = ThreadingHTTPServer(("127.0.0.1", 0), talkback.make_handler(config, None))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        talkback.rest_source("groq", self.error(401), "Orpheus")
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/reload", method="POST", data=json.dumps({}).encode(),
            headers={"Content-Type": "application/json"}), timeout=5).read()
        self.assertEqual(talkback.resting_seconds("groq", "Orpheus"), 0)


class Backticks(unittest.TestCase):
    def test_code_in_backticks_is_spoken_without_them(self):
        self.assertEqual(talkback._strip_for_speech("Run `send.py` with `--quiet`."), "Run send.py with --quiet.")

    def test_a_long_path_is_spoken_as_its_last_part(self):
        for path in ("C:/Users/someone/projects/talkback/talkback.py", r"C:\Program Files\A Very Long Name\talkback.py",
                     "tests/replies/deeply/nested/folder/talkback.py"):
            self.assertEqual(talkback._strip_for_speech(f"See `{path}` now."), "See talkback.py now.")
        self.assertEqual(talkback._strip_for_speech("See `tests/replies/a.md`."), "See tests/replies/a.md.")
        long_command = "python -m unittest discover -s tests --verbose"
        self.assertEqual(talkback._strip_for_speech(f"`{long_command}`"), long_command)

    def test_underscores_inside_a_word_are_kept(self):
        self.assertEqual(talkback._strip_for_speech("`snake_case_name` and other_name_here."),
                         "snake_case_name and other_name_here.")
        self.assertEqual(talkback._strip_for_speech("An _emphasised_ and __strong__ word, _a_snake_case_ too."),
                         "An emphasised and strong word, a_snake_case too.")

    def test_fenced_blocks_stay_unspoken(self):
        self.assertEqual(talkback._strip_for_speech("Done.\n```\nrm_all `x`\n```"), "Done.")


if __name__ == "__main__":
    unittest.main()
