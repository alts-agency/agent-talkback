"""The security review: guarantee 3 of SECURITY.md, then one class per finding.

    python -m unittest discover -s tests -v

No test makes a sound, calls a provider or leaves 127.0.0.1. Every key here is made up.
"""
import base64
import contextlib
import io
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
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import send  # noqa: E402
import talkback  # noqa: E402
import test_setup  # noqa: E402
from test_setup import FolderSettings  # noqa: E402

REPLY = "This is a reply that is long enough to be split. It has a second sentence. And a third one here."


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(8000)
        clip.writeframes(b"\0\0" * 8)
    return out.getvalue()


class Answer(io.BytesIO):
    """What urlopen gives back, as much of it as openai_to_file reads."""
    headers = {"Content-Type": "audio/wav"}


class Speaking(FolderSettings):
    """A speaker over temporary settings, with made-up keys in the temporary secrets/."""

    def speaker(self):
        self.settings()
        settings = talkback.Settings()
        talkback.SECRETS.mkdir(exist_ok=True)
        return talkback.Speaker(settings)

    def source(self, speaker, source_id):
        entry = speaker.settings.source(source_id)
        entry["key"] = f"file:{talkback.SECRETS / (source_id + '.local')}"
        (talkback.SECRETS / f"{source_id}.local").write_text("made-up-key\n", encoding="utf-8")
        return entry

    def logged(self):
        return talkback.LOG.read_text(encoding="utf-8")


class Guarantee3PrivateAudio(Speaking):
    """Audio goes to a private temporary folder with a name nothing can predict, never straight into %TEMP%."""

    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()                 # stands in for %TEMP%
        for patch in (mock.patch.object(tempfile, "tempdir", str(self.temp)),
                      mock.patch.object(talkback, "AUDIO", None)):
            patch.start()
            self.addCleanup(patch.stop)

    def played(self, speaker, source_id):
        """The path one reply was played from, through the real writer; only the provider and the player are stubs."""
        paths = []

        def play(path, stop, volume=100):
            self.assertTrue(Path(path).is_file())
            self.assertGreater(Path(path).stat().st_size, 0)
            paths.append(Path(path).resolve())
            return "ended"

        with mock.patch.object(talkback, "play", play), \
                mock.patch.object(talkback, "audio_sessions", lambda: []), \
                mock.patch("urllib.request.OpenerDirector.open", lambda *a, **k: Answer(wav_bytes())):
            speaker.speak(REPLY, "test", only=source_id)
        self.assertEqual(len(paths), 1, self.logged())
        self.assertFalse(paths[0].exists(), "the audio is deleted once it has been played")
        return paths[0]

    def test_every_engine_writes_into_a_private_folder_under_unpredictable_names(self):
        speaker = self.speaker()
        self.source(speaker, "openrouter")
        split = self.source(speaker, "groq")                   # several requests in parallel, one file
        talkback.active_set(split)["request_limit"] = 40
        paths = [self.played(speaker, source_id)
                 for source_id in ("openrouter", "openrouter", "groq", "groq")]
        folders = {path.parent for path in paths}
        self.assertEqual(len(folders), 1)
        folder = folders.pop()
        self.assertEqual(folder.parent, self.temp)
        self.assertNotEqual(folder.name, "talkback-audio-", "the folder name has a random part")
        self.assertEqual(len({path.name for path in paths}), len(paths), "no file name is used twice")
        self.assertEqual([p for p in self.temp.iterdir() if p.is_file()], [])

    def test_the_next_run_gets_another_folder(self):
        first = Path(talkback._audio_file(".wav")).parent
        talkback.AUDIO = None                                  # what a new process starts with
        self.assertNotEqual(Path(talkback._audio_file(".wav")).parent, first)

    def test_a_folder_someone_else_made_first_is_not_used(self):
        claimed = self.temp / "talkback-audio-"
        claimed.mkdir()
        self.assertNotEqual(Path(talkback._audio_file(".wav")).parent.resolve(), claimed)


class F1KeyInTheLog(Speaking):
    """Finding F1: a key that cannot go into an HTTP header is quoted whole by the error, and the error is logged."""

    def spoken_with(self, file_bytes):
        speaker = self.speaker()
        entry = self.source(speaker, "openrouter")
        entry["base_url"] = "http://127.0.0.1:9/v1"            # the header is refused before anything is sent
        (talkback.SECRETS / "openrouter.local").write_bytes(file_bytes)
        with mock.patch.object(talkback, "play", lambda path, stop, volume=100: "ended"):
            speaker.speak(REPLY, "test", only="openrouter")
        return self.logged()

    def test_f1_a_key_file_saved_with_a_byte_order_mark_stays_out_of_the_log(self):
        self.assertNotIn("MADEUPKEY123", self.spoken_with(b"\xef\xbb\xbfMADEUPKEY123\r\n"))

    def test_f1_a_key_file_with_a_second_line_stays_out_of_the_log(self):
        self.assertNotIn("MADEUPKEY123", self.spoken_with(b"MADEUPKEY123\nmy key\n"))

    def test_f1_a_key_with_a_character_a_header_cannot_hold_stays_out_of_the_log(self):
        """An en dash is printable, but an HTTP header is latin-1."""
        self.assertNotIn("MADEUPKEY123", self.spoken_with("MADEUPKEY123–x\n".encode("utf-8")))

    def test_f1_a_key_file_with_a_byte_order_mark_is_sent_without_it(self):
        self.speaker()
        entry = self.source(talkback.Speaker(talkback.Settings()), "openrouter")
        (talkback.SECRETS / "openrouter.local").write_bytes(b"\xef\xbb\xbfMADEUPKEY123\r\n")
        sent = []

        def provider(opener, request, *args, **options):
            sent.append(request.get_header("Authorization"))
            return Answer(wav_bytes())

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch("urllib.request.OpenerDirector.open", provider):
            talkback.openai_to_file("hello", talkback.request_entry(entry, talkback.active_set(entry)),
                                    talkback.key_for(entry), str(Path(folder) / "a.wav"))
        self.assertEqual(sent, ["Bearer MADEUPKEY123"])

    def test_f1_a_key_that_cannot_be_sent_counts_as_no_key(self):
        self.speaker()
        entry = self.source(talkback.Speaker(talkback.Settings()), "openrouter")
        for bad in ("MADEUPKEY123–x".encode("utf-8"), b"one\ntwo", "MADEUPKEY123".encode("utf-16")):
            with self.subTest(file=bad):
                (talkback.SECRETS / "openrouter.local").write_bytes(bad)
                self.assertEqual(talkback.key_for(entry), "")
                with mock.patch.dict(os.environ, {"MADE_UP": "one\ntwo"}):
                    self.assertEqual(talkback.key_for({"key": "env:MADE_UP"}), "")

    def test_f1_a_key_that_cannot_be_sent_is_not_saved(self):
        self.speaker()
        for bad in ("﻿MADEUPKEY123", "MADEUPKEY123–x", "MADE\tUP"):
            with self.subTest(key=ascii(bad)), self.assertRaises(ValueError) as refused:
                talkback.save_secret("openrouter", bad)
            self.assertNotIn("MADEUPKEY123", str(refused.exception))

class F2NegativeLength(FolderSettings):
    """Finding F2: `Content-Length: -1` passes the cap and reads until the client stops sending (guarantee 2)."""

    # borrowed one by one: subclassing Hardening would run its tests a second time
    serving, status_of = test_setup.Hardening.serving, test_setup.Hardening.status_of

    def test_f2_a_negative_length_does_not_lift_the_body_cap(self):
        port = self.serving()
        body = b'{"text": "' + b"a" * (talkback.MAX_BODY + 1) + b'"}'
        head = (f"POST /say HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
                "Content-Length: -1\r\n\r\n").encode("ascii")
        reply = b""
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            with contextlib.suppress(ConnectionError):         # refused before the body was read: also fine
                sock.sendall(head + body)
                sock.shutdown(socket.SHUT_WR)
                reply = sock.recv(200)
        self.assertEqual(self.items.qsize(), 0, "a body over the cap was queued")
        if reply:
            self.assertEqual(self.status_of(reply), 400)

class LocalServers(unittest.TestCase):
    def local_server(self, handler_class):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_class)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]


class F3KeyFollowsARedirect(LocalServers):
    """Finding F3: urllib follows a provider's redirect to another host and sends the Authorization header along."""

    def answering(self, answer):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                answer(self)

            do_POST = do_GET

            def log_message(self, *args):
                pass

        return self.local_server(Handler)

    def setUp(self):
        self.seen = []                                         # what the other host was sent

        def other(handler):
            self.seen.append(handler.headers.get("Authorization") or handler.headers.get("x-goog-api-key"))
            handler.send_response(404)
            handler.end_headers()

        elsewhere = self.answering(other)

        self.code = 302

        def provider(handler):
            handler.send_response(self.code)
            handler.send_header("Location", f"http://localhost:{elsewhere}/taken")
            handler.end_headers()

        self.base = f"http://127.0.0.1:{self.answering(provider)}/v1"
        patch = mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,localhost"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_f3_a_redirected_speech_request_keeps_the_key_at_its_provider(self):
        entry = {"engine": "openai", "base_url": self.base, "model": "m", "voice": "v"}
        with tempfile.TemporaryDirectory() as folder, contextlib.suppress(OSError):
            talkback.openai_to_file(REPLY, entry, "made-up-key", str(Path(folder) / "a.wav"))
        self.assertNotIn("Bearer made-up-key", self.seen)

    def test_f3_a_redirected_gemini_request_keeps_the_key_at_its_provider(self):
        entry = {"engine": "gemini", "base_url": self.base, "model": "m", "voice": "v"}
        with tempfile.TemporaryDirectory() as folder, contextlib.suppress(OSError):
            talkback.openai_to_file(REPLY, entry, "made-up-key", str(Path(folder) / "a.wav"))
        self.assertEqual(self.seen, [])

    def test_f3_no_kind_of_redirect_is_followed(self):
        for self.code in (301, 302, 303, 307, 308):
            for request in (urllib.request.Request(self.base, headers={"Authorization": "Bearer made-up-key"}),
                            urllib.request.Request(self.base, b"{}", {"Authorization": "Bearer made-up-key"})):
                with self.subTest(code=self.code, method=request.get_method()):
                    with self.assertRaises(urllib.error.HTTPError) as refused:
                        talkback._open_provider(request)
                    refused.exception.close()
                    self.assertEqual((refused.exception.code, self.seen), (self.code, []))

    def test_f3_a_redirected_voice_lookup_keeps_the_key_at_its_provider(self):
        entry = {"engine": "cartesia", "base_url": self.base, "voice": "a made-up voice name"}
        with contextlib.suppress(OSError, ValueError):
            talkback.cartesia_voice_id(entry, "made-up-key")
        self.assertNotIn("Bearer made-up-key", self.seen)

def unicode_error(text):
    """The error encoding this text really raises."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as error:
        return error
    raise AssertionError("this text encodes")


class F4ReplyTextInTheLog(Speaking):
    """Finding F4: only an exact copy of the spoken text is taken out of a logged error (guarantee 6)."""

    def failing_with(self, reply, error_for):
        speaker = self.speaker()
        self.source(speaker, "openrouter")

        def fail(text, entry, key, path, **kwargs):
            raise error_for(text)

        with mock.patch.object(talkback, "openai_to_file", fail):
            speaker.speak(reply, "test", only="openrouter")
        return self.logged()

    def test_f4_text_the_error_escapes_stays_out_of_the_log(self):
        """JSON can carry a lone surrogate; encoding it (a voice does) raises an error that quotes the whole reply
        with its line breaks escaped, so the exact copy is not found."""
        log = self.failing_with("The first line has a canary-word.\nThe second line has \ud800 in it.", unicode_error)
        self.assertNotIn("canary-word", log)

    def test_f4_a_failed_request_is_logged_by_its_kind_and_status(self):
        log = self.failing_with("A sentence that is long enough to say.",
                                lambda text: urllib.error.HTTPError("http://e.test", 401, text, {}, None))
        self.assertIn("openrouter/HeyGen did not speak (HTTPError 401)", log)

    def test_f4_only_talkbacks_own_error_keeps_its_message(self):
        """The user must see why a voice failed. Talkback words its own errors; anyone else's can quote the reply."""
        speaker = self.speaker()
        self.source(speaker, "openrouter").update(engine="cartesia", base_url="http://127.0.0.1:9")
        talkback._CARTESIA_VOICES.clear()
        with mock.patch("urllib.request.OpenerDirector.open", lambda *a, **k: Answer(b'{"data": []}')):
            speaker.speak(REPLY, "test", only="openrouter", set_name="HeyGen", voice="Nobody")
        self.assertIn("did not speak (Cartesia has no voice named 'Nobody'; use a voice id)", self.logged())
        log = self.failing_with("A reply with a canary-word in it.", ValueError)
        self.assertNotIn("canary-word", log)

    def test_f4_a_gemini_answer_with_no_audio_logs_neither_key_nor_text(self):
        speaker = self.speaker()
        self.source(speaker, "openrouter").update(engine="gemini", base_url="http://127.0.0.1:9")
        answer = b'{"steps": [{"type": "model_output", "content": [{"type": "text", "text": "canary-word"}]}]}'
        with mock.patch("urllib.request.OpenerDirector.open", lambda *a, **k: Answer(answer)):
            speaker.speak("A reply with a canary-word in it.", "test", only="openrouter")
        self.assertIn("did not speak (Gemini answered with no audio)", self.logged())
        self.assertNotIn("canary-word", self.logged())
        self.assertNotIn("made-up-key", self.logged())

    def test_f4_a_part_of_the_text_in_an_error_stays_out_of_the_log(self):
        """A long reply is sent in pieces; an error that quotes one piece does not hold the whole text."""
        log = self.failing_with("The first sentence has a canary-word. The second sentence is another one.",
                                lambda text: ValueError(f"cannot say {text[:37]!r}"))
        self.assertNotIn("canary-word", log)

class F5CurlyQuoteInAPath(unittest.TestCase):
    """Finding F5: PowerShell also ends a single-quoted string at a curly quote; only `'` is doubled (guarantee 7)."""

    QUOTES = "'\u2018\u2019\u201a\u201b"

    def assert_stays_one_string(self, script, part):
        """`part` is in the script with every character PowerShell reads as a single quote doubled."""
        self.assertIn("".join(c * 2 if c in self.QUOTES else c for c in part), script)

    def test_f5_the_senders_start_command_keeps_a_curly_quote_inside_the_string(self):
        for quote in self.QUOTES:
            name = f"a folder{quote}s name"
            with self.subTest(quote=ascii(quote)), mock.patch.object(send, "HERE", Path("C:/") / name), \
                    mock.patch.object(send, "pythonw", lambda: "pythonw.exe"), \
                    mock.patch.object(send.subprocess, "run") as run:    # nothing is started
                send.start_talkback()
                script = base64.b64decode(run.call_args.args[0][-1]).decode("utf-16-le")
                self.assert_stays_one_string(script, name)

    @unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell")
    def test_f5_powershell_itself_reads_each_quoted_path_as_one_value(self):
        """The real parser, running nothing but this: each text must come back whole, as data."""
        texts = [f"a{quote}; Write-Output INJECTED; {quote}b" for quote in self.QUOTES]
        script = ";".join("[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(" + send.quoted(text) + "))"
                          for text in texts)
        ran = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", send._encoded(script)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual([base64.b64decode(line).decode("utf-8") for line in ran.stdout.split()], texts)

    @unittest.skipUnless(test_setup.HAVE_CONSOLE, "no tkinter on this Python")
    def test_f5_the_consoles_strings_keep_a_curly_quote_inside_the_string(self):
        for quote in self.QUOTES:
            with self.subTest(quote=ascii(quote)):
                self.assert_stays_one_string(test_setup.console._quoted(f"a{quote}b"), f"a{quote}b")

class F6ForgedLogLines(Speaking, LocalServers):
    """Finding F6: the request's `source` goes into the log as sent, line breaks and any length included."""

    def test_f6_a_source_cannot_write_its_own_log_lines(self):
        speaker = self.speaker()
        speaker.settings.data["enabled"] = False               # one log line per reply, and no sound
        before = len(self.logged().splitlines()) if talkback.LOG.exists() else 0
        port = self.local_server(talkback.make_handler(speaker.settings, speaker))
        body = json.dumps({"text": REPLY, "source": "a\n2026-01-01 00:00:00 forged: line\n" + "x" * 5000})
        request = urllib.request.Request(f"http://127.0.0.1:{port}/say", data=body.encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=2) as response:
            self.assertEqual(response.status, 202)
        item = speaker.items.get(timeout=2)
        speaker.speak(item["text"], item["source"])
        added = self.logged().splitlines()[before:]
        self.assertEqual(len(added), 1, "one reply wrote more than one line")
        self.assertLess(len(added[0]), 400)

    def test_f6_a_full_queue_logs_the_source_the_same_way(self):
        speaker = self.speaker()
        for _ in range(talkback.MAX_QUEUE):
            speaker.items.put({})
        port = self.local_server(talkback.make_handler(speaker.settings, speaker))
        body = json.dumps({"text": REPLY, "source": "a\nforged: line\n" + "x" * 5000})
        request = urllib.request.Request(f"http://127.0.0.1:{port}/say", data=body.encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        before = len(self.logged().splitlines()) if talkback.LOG.exists() else 0
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=2)
        refused.exception.close()
        added = self.logged().splitlines()[before:]
        self.assertEqual((refused.exception.code, len(added)), (429, 1))
        self.assertLess(len(added[0]), 400)

    def test_f6_a_character_the_log_cannot_hold_does_not_stop_the_line(self):
        """A lone surrogate is legal JSON, and writing it as UTF-8 raises: in the speaker's own error handler too."""
        self.speaker()
        talkback.log("a\ud800b\x1b[2Jc: spoke")
        self.assertTrue(self.logged().endswith(" a b [2Jc: spoke\n"), ascii(self.logged()))

    def test_f6_a_test_voice_cannot_write_its_own_log_lines(self):
        speaker = self.speaker()
        self.source(speaker, "openrouter")
        before = len(self.logged().splitlines()) if talkback.LOG.exists() else 0
        with mock.patch.object(talkback, "openai_to_file", lambda *args, **kwargs: None), \
                mock.patch.object(talkback, "play", lambda path, stop, volume=100: "ended"), \
                mock.patch.object(talkback, "audio_sessions", lambda: []):
            speaker.speak(REPLY, "test", only="openrouter", set_name="HeyGen",
                          voice="v\n2026-01-01 00:00:00 forged: line\n" + "x" * 5000)
        added = self.logged().splitlines()[before:]
        self.assertEqual(len(added), 1, added)
        self.assertLess(len(added[0]), 400)

if __name__ == "__main__":
    unittest.main()
