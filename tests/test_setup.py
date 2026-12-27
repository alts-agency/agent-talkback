"""The setup console without the screen: secrets/, the reload request, the login shortcut.

    python -m unittest discover -s tests -v

No test makes a sound, creates a real shortcut or leaves 127.0.0.1.
"""
import base64
import gc
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from serving import serve, start  # noqa: E402
import tailnet  # noqa: E402
import talkback  # noqa: E402
from helpers import _reset_pacing_state  # noqa: E402

try:
    import console
    HAVE_CONSOLE = True
except Exception:  # no tkinter on this Python: the data-level tests still run
    HAVE_CONSOLE = False

SET = {"name": "HeyGen", "model": "heygen/x", "voice": "weston"}


def openrouter(key):
    """A source whose key is the given reference."""
    return {"id": "openrouter", "engine": "openai", "base_url": "https://e.test/v1", "key": key, "sets": [SET]}


def looping():
    """The threads of the program that loop for good: each Speaker and DevicesServer that runs now."""
    return [thread for thread in threading.enumerate()
            if isinstance(thread, (talkback.Speaker, talkback.DevicesServer))]


def end(thread):
    """End one of looping() once it did what it is at: one that outlives its test writes into the real talkback.log
    and asks the real tailscale."""
    if isinstance(thread, talkback.Speaker):
        thread.items.put(SimpleNamespace(get=lambda *args: sys.exit()))
    else:
        follow = thread.follow
        thread.settings.data["tailscale_devices"] = False
        thread.follow = lambda: (follow(), sys.exit())       # once more, which closes its port
    thread.join(30)


class FolderSettings(unittest.TestCase):
    """Settings, log, secrets/ and the program folder all inside a temporary directory."""

    def setUp(self):
        self.original = (talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE)
        self.looped = looping()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        talkback.SETTINGS = self.dir / "settings.json"
        talkback.LOG = self.dir / "talkback.log"
        talkback.SECRETS = self.dir / "secrets"
        talkback.HERE = self.dir
        _reset_pacing_state()
        self.addCleanup(self.restore)
        without_tailscale = mock.patch.object(tailnet, "command", lambda: None)     # a window asks it as it opens
        without_tailscale.start()
        self.addCleanup(without_tailscale.stop)

    def restore(self):
        left = [thread for thread in looping() if thread not in self.looped]
        talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE = self.original
        self.assertEqual(left, [], "it outlives its test, and would write into the real talkback.log: end() it")

    def settings(self, data=None):
        if data is not None:
            talkback.SETTINGS.write_text(json.dumps(data), encoding="utf-8")
        return talkback.Settings()


class Secrets(FolderSettings):
    def test_a_key_is_written_into_secrets_and_read_back(self):
        path = talkback.save_secret("openrouter", "  sk-test-123\n")
        self.assertEqual(path, self.dir / "secrets" / "openrouter.local")
        self.assertEqual(path.read_text(encoding="utf-8"), "sk-test-123\n")
        source = openrouter("file:secrets/openrouter.local")
        self.assertEqual(talkback.key_for(source), "sk-test-123")
        self.assertEqual(talkback.secret_state(source), "ready")

    def test_a_shipped_source_looks_for_its_key_in_secrets(self):
        keys = {source["id"]: source.get("key") for source in talkback.SOURCES}
        self.assertEqual(keys["openrouter"], "file:secrets/openrouter.local")
        self.assertEqual(keys["groq"], "file:secrets/groq.local")

    def test_an_empty_or_multi_line_key_is_refused(self):
        for bad in ("", "   ", "first line\nsecond line"):
            with self.subTest(key=bad):
                with self.assertRaises(ValueError):
                    talkback.save_secret("openrouter", bad)
        self.assertFalse((self.dir / "secrets" / "openrouter.local").exists())

    def test_a_missing_key_is_reported_rather_than_failing(self):
        self.assertEqual(talkback.secret_state(openrouter("file:secrets/openrouter.local")), "missing")
        self.assertFalse(talkback.can_speak(openrouter("file:secrets/openrouter.local")))

    def test_a_key_kept_elsewhere_is_read_and_named_as_outside(self):
        outside = self.dir / "elsewhere.local"
        outside.write_text("sk-elsewhere\n", encoding="utf-8")
        source = openrouter(f"file:{outside}")
        self.assertEqual(talkback.secret_state(source), "outside")
        self.assertEqual(talkback.key_for(source), "sk-elsewhere")

    def test_phonon_needs_no_key(self):
        self.assertEqual(talkback.secret_state({"id": "phonon", "engine": "local"}), "ready")

    def test_a_source_id_that_is_not_a_name_is_refused(self):
        for bad in ("Bad Id", "../escape", ""):
            with self.subTest(source_id=bad):
                with self.assertRaises(ValueError):
                    talkback.secret_path(bad)


class PlayVolume(FolderSettings):
    def test_play_opens_mpegvideo_and_sets_mci_volume(self):
        import ctypes
        import threading
        sent = []

        class FakeWinmm:
            def mciSendStringW(self, cmd, buf=None, size=None, handle=None):
                sent.append(cmd)
                if buf is not None and cmd == "status talkback mode":
                    buf.value = "stopped"

        class FakeUser32:
            def GetAsyncKeyState(self, key):
                return 0

        def win_dll(name):
            if name == "user32":
                return FakeUser32()
            if name == "winmm":
                return FakeWinmm()
            return ctypes.LibraryLoader(ctypes.WinDLL)(name)

        path = self.dir / "line.wav"
        path.write_bytes(b"x")
        stop = threading.Event()
        with mock.patch.object(ctypes, "WinDLL", win_dll):
            self.assertEqual(talkback.play(str(path), stop, volume=50), "ended")
        opens = [line for line in sent if line.startswith("open ")]
        self.assertEqual(len(opens), 1)
        self.assertIn("type mpegvideo alias talkback", opens[0])
        self.assertIn("setaudio talkback volume to 500", sent)


class Reload(FolderSettings):
    def test_the_console_can_make_the_running_program_reread_settings(self):
        self.settings()
        settings = talkback.Settings()
        speaker = talkback.Speaker(settings)
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, speaker)
        serve(self, server)

        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(saved["volume"], 100)            # what the console is about to replace
        saved["volume"] = 40
        talkback.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")

        self.assertTrue(console.reload_running(server.server_address[1]))
        self.assertEqual(settings["volume"], 40)
        self.assertIn("reloaded on request", talkback.LOG.read_text(encoding="utf-8"))

    def test_a_program_that_is_not_running_answers_false(self):
        self.assertFalse(console.reload_running(1))
        self.assertIsNone(console.speaking(1))

    def test_a_test_line_carries_the_one_source_it_may_use(self):
        self.settings()
        settings = talkback.Settings()
        speaker = talkback.Speaker(settings)
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, speaker)
        serve(self, server)
        port = server.server_address[1]

        body = json.dumps({"text": "Testing Talkback in Guy's voice.", "source": "console",
                           "only": "phonon"}).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}/say", data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
        self.assertEqual(urllib.request.urlopen(request, timeout=2).status, 202)
        item = speaker.items.get(timeout=2)
        queued = item.pop("queued")
        self.assertIsInstance(queued, float)
        self.assertEqual(item, {"text": "Testing Talkback in Guy's voice.", "source": "console",
                                "only": "phonon", "set": "", "voice": "", "talker": None})

    def test_a_test_line_can_name_the_voice_as_well_as_the_source(self):
        """A test speaks one voice without choosing it, so the store arrives as data and never as a pick."""
        self.settings()
        settings = talkback.Settings()
        speaker = talkback.Speaker(settings)
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, speaker)
        serve(self, server)
        port = server.server_address[1]

        body = json.dumps({"text": "Testing Talkback in nadine's voice.", "source": "console", "only": "openrouter",
                           "set": "HeyGen", "voice": "nadine"}).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}/say", data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
        self.assertEqual(urllib.request.urlopen(request, timeout=2).status, 202)
        item = speaker.items.get(timeout=2)
        queued = item.pop("queued")
        self.assertIsInstance(queued, float)
        self.assertEqual(item, {"text": "Testing Talkback in nadine's voice.", "source": "console",
                                "only": "openrouter", "set": "HeyGen", "voice": "nadine", "talker": None})

    def test_the_console_can_see_whether_speaking_is_off(self):
        self.settings()
        settings = talkback.Settings()
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, talkback.Speaker(settings))
        serve(self, server)
        port = server.server_address[1]
        self.assertTrue(console.speaking(port))
        self.assertEqual(console.program_state(port), {"enabled": True, "hold": False})
        settings["enabled"] = False
        self.assertFalse(console.speaking(port))

    def test_the_console_can_switch_speaking_and_the_tray_hears_about_it(self):
        self.settings()
        settings = talkback.Settings()
        speaker = talkback.Speaker(settings)
        painted = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, speaker, lambda: painted.append(1))
        serve(self, server)

        self.assertTrue(console.set_speaking(server.server_address[1], False))
        self.assertFalse(settings["enabled"])
        self.assertTrue(speaker.stop.is_set())          # what is playing stops, nothing queued is spoken
        self.assertEqual(painted, [1])                  # the tray was told to repaint
        self.assertIn("speaking off", talkback.LOG.read_text(encoding="utf-8"))
        self.assertTrue(console.set_speaking(server.server_address[1], True))
        self.assertTrue(settings["enabled"])
        self.assertFalse(console.set_speaking(1, True))  # nothing is running on port 1


class SecondCopy(FolderSettings):
    """A copy started while one is already running: it says so, and never starts a second tray icon."""

    def settings_on(self, port):
        data = {"version": talkback.SETTINGS_VERSION, "enabled": True, "port": port,
                "sources": json.loads(json.dumps(talkback.SOURCES))}
        return self.settings(data)

    def listening(self):
        """A port that answers like a running copy does, which is how the second copy notices it."""

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        serve(self, server)
        return server.server_address[1]

    def test_two_copies_cannot_share_the_port(self):
        """Windows lets a second socket bind a port another one holds; LocalServer turns that off."""
        first = talkback.LocalServer(("127.0.0.1", 0), None)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            talkback.LocalServer(("127.0.0.1", first.server_address[1]), None)

    def answering(self, version, **body):
        """A running copy whose /status names this settings version. What it was asked is kept; stopping the
        server is what ending its process does."""
        asked = []
        said = dict({"version": version, "sources": [], "waiting": 0}, **body)

        class Answer(BaseHTTPRequestHandler):
            def answer(self):
                asked.append(f"{self.command} {self.path}")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(said).encode("utf-8"))

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        server = talkback.LocalServer(("127.0.0.1", 0), Answer)
        start(server)
        running = [True]

        def stop():
            if running:
                running.clear()
                server.shutdown()
                server.server_close()

        self.addCleanup(stop)
        stop.said = said                          # what /status answers: a test may change it
        return server.server_address[1], asked, stop

    def process(self, stop, obeys="terminate"):
        """A fake process holding the port: it ends on `obeys`, "terminate", "kill" or neither."""
        told = []

        def end(how):
            told.append(how)
            if how == obeys:
                stop()

        def wait(timeout):
            if obeys not in told:
                raise psutil.TimeoutExpired(timeout)

        return SimpleNamespace(terminate=lambda: end("terminate"), kill=lambda: end("kill"), wait=wait), told

    def holding(self, stop, *processes):
        """`listening()` while the fake server is up."""
        def listening(port):
            return [] if talkback.older_running(port) is None else list(processes)
        patch = mock.patch.multiple(talkback, listening=listening, CLOSE_WAIT=0.3)
        patch.start()
        self.addCleanup(patch.stop)

    def old_file(self, port):
        """A version 5 file, written as it is: loading it would upgrade it."""
        data = {"version": 5, "port": port, "primary": "openrouter", "sources": talkback.SOURCES}
        talkback.SETTINGS.write_text(json.dumps(data), encoding="utf-8")
        return talkback.SETTINGS.read_bytes()

    def test_an_older_copy_is_ended_and_this_one_serves(self):
        port, asked, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        fake, told = self.process(stop)
        self.holding(stop, fake)
        self.old_file(port)
        served = []

        def tray(settings, speaker, server, wake):
            served.append(settings["version"])
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            for thread in looping():
                self.addCleanup(end, thread)

        with mock.patch.multiple(talkback, tray=tray, restore_lowered_sounds=lambda: None, keep_pythonw=lambda s: None,
                                 preload_local=lambda s: None, notice=self.fail):
            talkback.main()
        self.assertEqual((told, served), (["terminate"], [talkback.SETTINGS_VERSION]))
        self.assertEqual(set(asked), {"GET /status"})                    # it is never told to reload
        self.assertIn(f"an older copy (version {talkback.SETTINGS_VERSION - 1}) was closed",
                      talkback.LOG.read_text(encoding="utf-8"))

    def test_a_copy_that_does_not_end_when_asked_is_killed(self):
        port, _, stop = self.answering(5)
        fake, told = self.process(stop, obeys="kill")
        self.holding(stop, fake)
        self.assertEqual(talkback.close_older(port), 5)
        self.assertEqual(told, ["terminate", "kill"])

    def test_a_copy_of_this_version_or_newer_is_never_touched(self):
        for version in (talkback.SETTINGS_VERSION, talkback.SETTINGS_VERSION + 1, None):
            port = self.answering(version)[0]
            with mock.patch.object(talkback, "listening", self.fail):
                self.assertIsNone(talkback.close_older(port), version)

    def test_a_copy_that_took_the_port_meanwhile_is_left_running(self):
        """The first /status is the older copy's; while the listeners are looked up, another start replaces it. The
        new one may take a moment to answer."""
        for silent_looks in (0, 2):
            port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
            fake, told = self.process(stop)
            looks = []

            def replaced(port):
                looks.append(port)
                stop.said.update({"version": talkback.SETTINGS_VERSION, "sources": []})
                if len(looks) <= silent_looks:
                    stop.said["sources"] = None
                return [fake]

            with mock.patch.object(talkback, "listening", replaced):
                self.assertIsNone(talkback.close_older(port), silent_looks)
            self.assertEqual(told, [], silent_looks)

    def test_a_copy_that_takes_the_port_after_the_close_is_left_running(self):
        port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        fake, told = self.process(lambda: stop.said.update(version=talkback.SETTINGS_VERSION))
        with mock.patch.object(talkback, "listening", lambda port: [fake]):
            self.assertIsNone(talkback.close_older(port))
        self.assertEqual(told, ["terminate"])

    def test_a_listener_that_stops_answering_is_not_taken_for_gone(self):
        """The older copy may only be slow: nothing is loaded or saved beside it."""
        port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        fake, told = self.process(stop)
        before = self.old_file(port)
        said = []

        def silent(port):
            stop.said["sources"] = None
            return [fake]

        with mock.patch.multiple(talkback, listening=silent, CLOSE_WAIT=0.3, notice=said.append,
                                 tray=lambda *args: self.fail("a second tray icon")):
            talkback.main()
        self.assertEqual((said, told), ([talkback.OLDER_RUNNING], []))
        self.assertEqual(talkback.SETTINGS.read_bytes(), before)

    def test_an_older_copy_that_misses_one_look_is_still_closed(self):
        port, _, stop = self.answering(5)
        fake, told = self.process(stop)
        looks = []

        def slow(port):
            looks.append(port)
            stop.said["sources"] = None if len(looks) <= 2 else []
            return [] if told else [fake]

        with mock.patch.object(talkback, "listening", slow):
            self.assertEqual(talkback.close_older(port), 5)
        self.assertEqual(told, ["terminate"])

    def test_a_copy_another_start_ended_first_counts_as_closed(self):
        port, _, stop = self.answering(5)

        def already_gone():
            stop()
            raise psutil.NoSuchProcess(1)

        fake = SimpleNamespace(terminate=already_gone, kill=already_gone, wait=lambda timeout: None)
        self.holding(stop, fake)
        self.assertEqual(talkback.close_older(port), 5)

    def test_a_copy_that_quits_meanwhile_still_counts_as_closed(self):
        port, _, stop = self.answering(5)
        fake, told = self.process(stop)
        looks = []

        def gone(port):
            looks.append(port)
            stop()
            return [fake] if len(looks) == 1 else []

        with mock.patch.object(talkback, "listening", gone):
            self.assertEqual(talkback.close_older(port), 5)              # so the window still starts Talkback
        self.assertEqual(told, [])

    def test_a_process_that_just_ended_is_not_a_listener(self):
        held = [SimpleNamespace(pid=pid, status=psutil.CONN_LISTEN, laddr=("127.0.0.1", 5)) for pid in (11, 12)]

        def process(pid):
            if pid == 11:
                raise psutil.NoSuchProcess(pid)
            return pid

        with mock.patch.multiple(psutil, net_connections=lambda kind: held, Process=process):
            self.assertEqual(talkback.listening(5), [12])

    def test_only_talkbacks_own_answer_counts(self):
        port, _, _ = self.answering(1)
        self.assertEqual(talkback.older_running(port), 1)
        stranger = self.answering(1, sources="no list")[0]
        self.assertIsNone(talkback.older_running(stranger))
        self.assertIsNone(talkback.older_running(1))                       # nothing is running on port 1

    def test_when_it_cannot_be_closed_the_settings_are_left_alone(self):
        for processes, obeys in ((0, "terminate"), (2, "terminate"), (1, "neither")):
            port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
            fakes = [self.process(stop, obeys) for _ in range(processes)]
            self.holding(stop, *(fake for fake, _ in fakes))
            before = self.old_file(port)
            said = []
            with mock.patch.object(talkback, "notice", said.append), \
                    mock.patch.object(talkback, "tray", lambda *args: self.fail("a second tray icon")):
                talkback.main()
            self.assertEqual(said, [talkback.OLDER_RUNNING], processes)
            self.assertEqual(talkback.SETTINGS.read_bytes(), before)
            if processes == 2:                                              # which one answered is not known
                self.assertEqual([told for _, told in fakes], [[], []])

    def test_a_copy_started_by_a_sender_says_it_in_the_log_only(self):
        port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        self.holding(stop)
        self.old_file(port)
        with mock.patch.object(talkback, "notice", self.fail), mock.patch.object(sys, "argv", ["t", "--quiet"]):
            talkback.main()
        self.assertIn("could not be closed", talkback.LOG.read_text(encoding="utf-8"))

    @unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
    def test_the_console_closes_the_older_copy_then_starts_this_one(self):
        self.addCleanup(gc.collect)
        port, asked, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        fake, told = self.process(stop)
        self.holding(stop, fake)
        self.old_file(port)
        started = threading.Event()
        seen = []

        def start():
            seen.append(json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))["version"])
            started.set()

        with mock.patch.object(console.send, "start_talkback", start):
            window = console.Console()
            self.assertTrue(started.wait(5))
        for after_id in window.tk.call("after", "info"):
            window.after_cancel(after_id)
        window.destroy()
        self.assertEqual((told, seen), (["terminate"], [talkback.SETTINGS_VERSION]))   # started on the new file
        self.assertEqual(set(asked), {"GET /status"})

    @unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
    def test_the_console_says_so_when_it_cannot_close_it(self):
        port, _, stop = self.answering(talkback.SETTINGS_VERSION - 1)
        self.holding(stop)
        before = self.old_file(port)
        said = []
        with mock.patch.object(talkback, "notice", said.append), \
                mock.patch.object(console.send, "start_talkback", self.fail):
            console.main()
        self.assertEqual(said, [talkback.OLDER_RUNNING])
        self.assertEqual(talkback.SETTINGS.read_bytes(), before)

    def test_the_port_is_read_without_touching_the_file(self):
        before = self.old_file(47999)
        self.assertEqual(talkback.saved_port(), 47999)
        self.assertEqual(talkback.SETTINGS.read_bytes(), before)
        for text in ("{", "[]", '{"port": "x"}', '{"port": 99999}'):
            talkback.SETTINGS.write_text(text, encoding="utf-8")
            self.assertEqual(talkback.saved_port(), talkback.DEFAULTS["port"])

    def test_the_second_copy_says_where_the_running_one_is(self):
        port = self.listening()
        self.settings_on(port)
        said, trays = [], []
        with mock.patch.object(talkback, "notice", said.append), \
                mock.patch.object(talkback, "tray", lambda *args: trays.append(args)):
            talkback.main()
        self.assertEqual(trays, [])                        # no second tray icon
        self.assertIn("already running", said[0])
        self.assertIn(str(port), said[0])
        self.assertIn("tray icon", said[0])
        self.assertIn("second copy stopped", talkback.LOG.read_text(encoding="utf-8"))

    def test_a_copy_started_by_a_sender_says_nothing(self):
        self.settings_on(self.listening())
        said = []
        with mock.patch.object(talkback, "notice", said.append), \
                mock.patch.object(talkback, "tray", lambda *args: self.fail("a second tray started")), \
                mock.patch.object(sys, "argv", ["talkback.py", "--quiet"]):
            talkback.main()
        self.assertEqual(said, [])                         # an agent's reply never waits on a dialog


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class ConsoleWords(FolderSettings):
    def test_the_key_column_says_where_the_key_is(self):
        self.assertEqual(console.key_words({"id": "phonon", "engine": "local"}), "Free")
        source = openrouter("file:secrets/openrouter.local")
        self.assertEqual(console.key_words(source), "")
        talkback.save_secret("openrouter", "sk-test-123")
        self.assertEqual(console.key_words(source), "Set")

    def test_a_voice_line_reads_as_one_sentence(self):
        self.settings()
        settings = talkback.Settings()
        self.assertEqual(console.voice_line(settings.source("openrouter")), "bram (HeyGen | OpenRouter)")
        self.assertEqual(console.voice_line(settings.source("phonon")), "Zoey (on your PC)")

    def test_the_provider_table_is_the_speaking_order(self):
        self.settings()
        rows = console.provider_rows(talkback.Settings())
        self.assertEqual([entry["label"] for entry in rows], ["Phonon (on your PC)", "OpenRouter", "Groq", "Gemini"])

    def test_a_new_provider_gets_a_clean_never_used_id(self):
        self.assertEqual(console.new_id("My Provider", set()), "my-provider")
        self.assertEqual(console.new_id("My Provider", {"my-provider"}), "my-provider-2")
        self.assertEqual(console.new_id("  ", set()), "source")
        self.assertRegex(console.new_id("x" * 80, set()), r"^[a-z0-9][a-z0-9-]{0,39}$")

    def test_the_test_line_names_the_voice(self):
        self.assertEqual(console.test_words("Tilly"), "Testing Talkback in Tilly's voice.")
        self.assertEqual(console.test_words("nadine"), "Testing Talkback in nadine's voice.")

    def test_both_palettes_have_every_colour(self):
        self.assertEqual(set(console.LIGHT), set(console.DARK))

    @staticmethod
    def _close_console(window):
        for after_id in window.tk.call("after", "info"):
            window.after_cancel(after_id)
        window.destroy()

    def test_the_console_window_builds_without_showing(self):
        # a program of its own, so FolderSettings' paths are patched again inside it: loading Settings writes the file
        build = ("import sys, pathlib, talkback; folder = pathlib.Path(sys.argv[1]); "
                 "talkback.SETTINGS, talkback.LOG = folder / 'settings.json', folder / 'talkback.log'; "
                 "talkback.SECRETS, talkback.HERE = folder / 'secrets', folder; "
                 "talkback.close_older = lambda port: None; "        # a test never asks the port of a real copy
                 "import tailnet; tailnet.command = lambda: None; "
                 "import console; w = console.Console(); w.update(); w.destroy()")
        done = subprocess.run([sys.executable, "-c", build, str(self.dir)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr or done.stdout)
        self.assertTrue(talkback.SETTINGS.is_file(), "the window wrote its settings outside the test's folder")

    def test_the_console_scrolls_when_the_screen_is_short(self):
        self.addCleanup(gc.collect)       # here, on Tk's thread: a later collection on a server's thread ends the run
        with mock.patch.object(talkback, "close_older", lambda port: None):      # never the port of a real copy
            window = console.Console()
        window.maxsize(5000, 5000)        # the height is what fit() asks for, not what the real screen allows
        with mock.patch.object(window, "winfo_screenheight", return_value=600):
            window.fit()
        window.open_tab("Playback")
        window.update_idletasks()
        self.assertLessEqual(window.winfo_height(), 480)
        region = window.scroller.canvas.cget("scrollregion")
        _, _, _, scroll_height = (float(part) for part in region.split())
        canvas_height = window.scroller.canvas.winfo_height()
        self.assertGreater(scroll_height, canvas_height)
        self._close_console(window)


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class ModelsUnderOneProvider(FolderSettings):
    """Add model: one provider, one endpoint and key, several voice models chosen under Change."""

    FISH = "fish-audio/s2.1-pro-free:free"

    def setUp(self):
        super().setUp()
        self.settings()
        self.saved = talkback.Settings()
        self.source = self.saved.source("openrouter")
        talkback.active_set(self.source)["format"] = "pcm"
        self.before = json.loads(json.dumps(self.source))

    def test_a_model_is_added_as_a_set_and_nothing_else_moves(self):
        clean, problem = console.with_model(self.source, self.FISH, "alloy", "300")
        self.assertEqual(problem, "")
        added = clean["sets"][-1]
        self.assertEqual(added, {"name": "s2.1-pro-free", "model": self.FISH, "voice": "alloy", "voices": ["alloy"],
                                 "request_limit": 300, "format": "pcm"})
        self.assertEqual(clean["sets"][:-1], self.before["sets"])
        self.assertEqual(clean["set"], self.before["set"])                  # the set in use stays
        self.assertEqual(self.source, self.before)                          # a copy: the original is untouched
        sources = self.saved["sources"]
        sources[[entry["id"] for entry in sources].index("openrouter")] = clean
        self.saved.save()
        reloaded = talkback.Settings()
        self.assertEqual([e["id"] for e in reloaded["sources"]], [e["id"] for e in self.saved["sources"]])
        self.assertEqual(len(reloaded.source("openrouter")["sets"]), len(self.before["sets"]) + 1)

    def test_a_taken_set_name_gets_a_number(self):
        self.assertEqual(console.set_name_for(self.FISH), "s2.1-pro-free")
        self.assertEqual(console.set_name_for(self.FISH, {"s2.1-pro-free"}), "s2.1-pro-free 2")
        self.assertEqual(console.set_name_for(self.FISH, {"s2.1-pro-free", "s2.1-pro-free 2"}), "s2.1-pro-free 3")

    def test_without_a_format_none_is_copied(self):
        talkback.active_set(self.source).pop("format")
        clean, _ = console.with_model(self.source, self.FISH, "alloy")
        self.assertNotIn("format", clean["sets"][-1])

    def test_the_refusals(self):
        self.assertEqual(console.with_model(self.source, " ", "alloy")[1], "Enter the model id.")
        self.assertEqual(console.with_model(self.source, self.FISH, "")[1], "Enter a voice id.")
        model = talkback.active_set(self.source)["model"]
        self.assertEqual(console.with_model(self.source, model, "alloy")[1], f"OpenRouter already has {model}.")
        full = self.source
        while len(full["sets"]) < talkback.MAX_SETS:
            full, _ = console.with_model(full, f"m/{len(full['sets'])}", "alloy")
        clean, problem = console.with_model(full, self.FISH, "alloy")
        self.assertIsNone(clean)
        self.assertIn(str(talkback.MAX_SETS), problem)
        self.assertIn("MAX_SETS in talkback.py", problem)

    def test_the_model_column_counts_the_other_models(self):
        model = talkback.active_set(self.source)["model"]
        self.assertEqual(console.model_words(self.source), model)
        clean, _ = console.with_model(self.source, self.FISH, "alloy")
        self.assertEqual(console.model_words(clean), f"{model} +1")

    def test_one_model_holds_its_voices_in_settings_order_each_once(self):
        voice_set = {"voice": "alloy", "voices": ["nova", "alloy", "nova"]}
        self.assertEqual(console.saved_voices(voice_set), ["nova", "alloy"])
        self.assertEqual(console.saved_voices({"voice": "echo", "voices": []}), ["echo"])
        self.assertEqual(console.saved_voices({"voice": "", "voices": []}), [])
        self.assertEqual(len(console.model_tabs(self.source)), 1)           # one model: no tabs are drawn

    def test_the_first_tab_is_the_model_in_use(self):
        source, _ = talkback.clean_source({"id": "p", "label": "P", "engine": "openai", "base_url": "https://p.test/v1",
                                           "key": "file:p.local", "set": "b", "sets": [
                                               {"name": "a", "model": "x/a", "voice": "alloy"},
                                               {"name": "b", "model": "y/b:free", "voice": "nova"}]})
        tabs = console.model_tabs(source)
        self.assertEqual([(tab["label"], tab["model"]) for tab in tabs], [("Model 1", "y/b:free"), ("Model 2", "x/a")])
        self.assertEqual(tabs[0]["set"], talkback.active_set(source)["name"])

    def two_models(self):
        clean, _ = console.with_model(self.source, self.FISH, "alloy", "300")
        return clean

    def test_a_model_is_edited_in_the_working_copy(self):
        work = self.two_models()
        before = json.loads(json.dumps(work))
        fish = work["sets"][1]["name"]
        clean, problem = console.edited_model(work, fish, "fish-audio/s2-pro:free", "nova", "")
        self.assertEqual(problem, "")
        edited = clean["sets"][1]
        self.assertEqual((edited["name"], edited["model"], edited["voice"], edited["voices"]),
                         ("s2-pro", "fish-audio/s2-pro:free", "nova", ["nova", "alloy"]))   # renamed with its model
        self.assertNotIn("request_limit", edited)                           # blank limit: none
        self.assertEqual(edited["format"], "pcm")
        self.assertEqual(clean["sets"][0], before["sets"][0])
        self.assertEqual(clean["set"], before["set"])
        self.assertEqual(work, before)                                      # a copy: the working copy is untouched
        again, _ = console.edited_model(clean, "s2-pro", "fish-audio/s2-pro:free", "alloy", "200")
        self.assertEqual(again["sets"][1]["name"], "s2-pro")                # the same model: the name stays
        self.assertEqual(again["sets"][1]["voices"], ["nova", "alloy"])     # a known voice keeps its place
        self.assertEqual(again["sets"][1]["request_limit"], 200)
        in_use = before["set"]                                              # renaming the model in use moves `set`
        moved, _ = console.edited_model(work, in_use, "x/other-model", "nova")
        self.assertEqual((moved["set"], moved["sets"][0]["name"]), ("other-model", "other-model"))

    def test_an_edit_refuses_a_model_another_set_has(self):
        work = self.two_models()
        first, fish = work["sets"][0], work["sets"][1]["name"]
        self.assertEqual(console.edited_model(work, fish, first["model"], "alloy")[1],
                         f"OpenRouter already has {first['model']}.")
        self.assertEqual(console.edited_model(work, fish, self.FISH, "alloy")[1], "")   # its own model is fine
        self.assertEqual(console.edited_model(work, fish, "", "alloy")[1], "Enter the model id.")

    def test_remove_keeps_the_last_and_moves_the_model_in_use(self):
        work = self.two_models()
        first, fish = work["sets"][0]["name"], work["sets"][1]["name"]
        kept = console.without_model(work, fish)
        self.assertEqual([item["name"] for item in kept["sets"]], [first])
        self.assertEqual(kept["set"], first)
        work["set"] = fish
        moved = console.without_model(work, fish)
        self.assertEqual(moved["set"], first)                               # the one in use went: the first is in use
        work["set"] = first
        moved = console.without_model(work, first)
        self.assertEqual(moved["set"], fish)
        self.assertEqual(console.without_model(moved, fish)["sets"], moved["sets"])     # the last model stays
        self.assertEqual(len(work["sets"]), 2)                              # a copy each time

    def test_cancel_leaves_settings_untouched(self):
        """Edit provider changes a working copy; nothing reaches settings.json until Save."""
        written = talkback.SETTINGS.read_bytes() if talkback.SETTINGS.exists() else None
        work = json.loads(json.dumps(self.source))
        work, _ = console.with_model(work, self.FISH, "alloy")
        work, _ = console.edited_model(work, work["sets"][0]["name"], "x/y", "nova")
        work = console.without_model(work, work["sets"][1]["name"])
        self.assertEqual(self.source, self.before)
        self.assertEqual(talkback.Settings().source("openrouter"), self.saved.source("openrouter"))
        self.assertEqual(talkback.SETTINGS.read_bytes() if talkback.SETTINGS.exists() else None, written)


@unittest.skipUnless(HAVE_CONSOLE, "the console needs tkinter")
class LoginShortcut(unittest.TestCase):
    def test_the_shortcut_is_in_the_startup_folder(self):
        with tempfile.TemporaryDirectory() as appdata, mock.patch.dict(os.environ, {"APPDATA": appdata}):
            link = console.startup_link()
            self.assertEqual(link.parent.name, "Startup")
            self.assertIn("Microsoft/Windows/Start Menu/Programs", link.as_posix())
            self.assertFalse(console.startup_enabled())
            link.parent.mkdir(parents=True)
            link.write_text("", encoding="utf-8")
            self.assertTrue(console.startup_enabled())

    def test_the_desktop_shortcut_is_named_after_the_app(self):
        link = console.desktop_link()
        self.assertEqual(link.name, "Agent Talkback.lnk")
        self.assertTrue(link.parent.is_dir(), f"{link.parent} is not a folder")

    def test_switching_the_desktop_shortcut_off_deletes_it(self):
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder) / "Agent Talkback.lnk"
            link.write_text("", encoding="utf-8")
            with mock.patch.object(console, "desktop_link", return_value=link):
                self.assertTrue(console.desktop_enabled())
                self.assertTrue(console.set_desktop(False))
                self.assertFalse(link.exists())

    def test_a_powershell_string_escapes_only_quotes(self):
        self.assertEqual(console._quoted(r"C:\it's here"), r"'C:\it''s here'")

    def test_the_script_is_passed_encoded_not_through_a_shell(self):
        self.assertEqual(base64.b64decode(console._encoded("Get-Date")).decode("utf-16-le"), "Get-Date")


class Hardening(FolderSettings):
    """What the release promises: a page cannot post here, a body is capped, the status page describes nothing."""

    def serving(self):
        self.settings()
        settings = talkback.Settings()
        speaker = talkback.Speaker(settings)
        self.items = speaker.items
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        server.RequestHandlerClass = talkback.make_handler(settings, speaker)
        serve(self, server)
        return server.server_address[1]

    def raw(self, port, request):
        """A request written by hand, so a header urllib would not let us lie about is still tested."""
        with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
            sock.sendall(request)
            return sock.recv(200)

    def post(self, port, body, host=None, origin=None, content_type="application/json"):
        head = [f"POST /say HTTP/1.1", f"Host: {host or f'127.0.0.1:{port}'}",
                f"Content-Type: {content_type}", f"Content-Length: {len(body)}"]
        if origin:
            head.append(f"Origin: {origin}")
        return self.raw(port, ("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body)

    def status_of(self, reply):
        return int(reply.split(b"\r\n", 1)[0].split(b" ")[1])

    def test_a_page_cannot_make_the_program_speak(self):
        port = self.serving()
        body = b'{"text": "This should never be spoken aloud."}'
        self.assertEqual(self.status_of(self.post(port, body, origin="https://evil.example")), 403)
        self.assertEqual(self.status_of(self.post(port, body, content_type="text/plain")), 400)
        self.assertEqual(self.items.qsize(), 0)

    def test_a_foreign_host_is_refused(self):
        """DNS rebinding gives a page a name that resolves here; the Host header still says so."""
        port = self.serving()
        reply = self.post(port, b'{"text": "not spoken"}', host=f"rebind.example:{port}")
        self.assertEqual(self.status_of(reply), 403)
        self.assertEqual(self.items.qsize(), 0)

    def test_a_foreign_host_cannot_read_the_status_page(self):
        port = self.serving()
        reply = self.raw(port, f"GET /status HTTP/1.1\r\nHost: rebind.example:{port}\r\n\r\n".encode("ascii"))
        self.assertEqual(self.status_of(reply), 403)

    def test_a_body_over_the_cap_is_refused(self):
        port = self.serving()
        head = (f"POST /say HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {talkback.MAX_BODY + 1}\r\n\r\n")
        self.assertEqual(self.status_of(self.raw(port, head.encode("ascii"))), 400)

    def test_a_full_queue_drops_rather_than_growing(self):
        port = self.serving()
        for _ in range(talkback.MAX_QUEUE):
            self.items.put({"text": "waiting"})
        self.assertEqual(self.status_of(self.post(port, b'{"text": "one reply too many"}')), 429)
        self.assertEqual(self.items.qsize(), talkback.MAX_QUEUE)

    def test_a_local_client_is_still_welcome(self):
        port = self.serving()
        body = b'{"text": "A reply that is allowed to speak."}'
        self.assertEqual(self.status_of(self.post(port, body, origin=f"http://127.0.0.1:{port}")), 202)
        self.assertEqual(self.items.get(timeout=2)["text"], "A reply that is allowed to speak.")

    def test_the_status_page_holds_no_key_paths(self):
        port = self.serving()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=2) as response:
            text = response.read().decode("utf-8")
        self.assertNotIn("file:", text)
        self.assertNotIn("secrets", text)
        self.assertEqual({entry["key"] for entry in json.loads(text)["sources"]}, {"missing"})

    def test_a_broken_settings_file_is_set_aside(self):
        talkback.SETTINGS.write_text("{not json", encoding="utf-8")
        settings = talkback.Settings()
        self.assertTrue((self.dir / "settings.bad.json").exists())
        self.assertTrue(settings["sources"])
        self.assertIn("built-in settings", talkback.LOG.read_text(encoding="utf-8"))

    def test_a_settings_file_that_holds_no_object_is_set_aside_too(self):
        """Left in place it would stop every start, and each reply would wait for a Talkback that never comes."""
        for content in ("[]", "null", "5", '"http://my-pc:47810"', '[{"port": 5000}]'):
            with self.subTest(content):
                talkback.SETTINGS.write_text(content, encoding="utf-8")
                self.assertTrue(talkback.Settings()["sources"])
                self.assertEqual((self.dir / "settings.bad.json").read_text(encoding="utf-8"), content)
                self.assertIsInstance(json.loads(talkback.SETTINGS.read_text(encoding="utf-8")), dict)

    def test_settings_are_written_whole(self):
        self.settings()
        settings = talkback.Settings()
        settings["volume"] = 35
        self.assertFalse((self.dir / "settings.json.tmp").exists())
        self.assertEqual(json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))["volume"], 35)


if __name__ == "__main__":
    unittest.main()
