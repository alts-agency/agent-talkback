"""send.py reads the reply from each agent's hook. No test starts Talkback or leaves 127.0.0.1.

    python -m unittest discover -s tests -v
"""
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import send  # noqa: E402
from serving import serve  # noqa: E402


class Hooks(unittest.TestCase):
    def sent(self, argv, stdin=""):
        """The text and source main() hands to deliver()."""
        stream = mock.Mock(buffer=io.BytesIO(stdin.encode("utf-8")))
        with mock.patch.object(sys, "argv", ["send.py", *argv]), mock.patch.object(sys, "stdin", stream), \
                mock.patch.object(send, "talker_for", return_value=None), mock.patch.object(send, "deliver") as deliver:
            send.main()
        return deliver.call_args.args if deliver.called else None

    def test_claude_code_sends_its_reply_on_stdin(self):
        payload = json.dumps({"hook_event_name": "Stop", "last_assistant_message": "Done."})
        self.assertEqual(self.sent(["--source", "claude"], payload), ("Done.", "claude"))

    def test_codex_notify_passes_its_reply_as_an_argument(self):
        payload = json.dumps({"type": "agent-turn-complete", "turn-id": "1",
                              "input-messages": ["fix it"], "last-assistant-message": "Fixed."})
        self.assertEqual(self.sent(["--source", "codex", payload]), ("Fixed.", "codex"))

    def test_hermes_post_llm_call_sends_its_reply_in_extra(self):
        payload = json.dumps({"hook_event_name": "post_llm_call", "tool_name": None, "session_id": "s1",
                              "extra": {"user_message": "hi", "assistant_response": "Hello."}})
        self.assertEqual(self.sent(["--source", "hermes"], payload), ("Hello.", "hermes"))

    def test_text_by_hand(self):
        self.assertEqual(self.sent(["--text", "Build passed."]), ("Build passed.", "agent"))

    def test_an_empty_reply_sends_nothing(self):
        self.assertIsNone(self.sent([], ""))


class IdFile(unittest.TestCase):
    """<folder>/.talkback.json: made by the first send, never changed after."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve() / "my-project"
        self.folder.mkdir()
        self.file = self.folder / ".talkback.json"

    def test_the_first_send_writes_it_with_a_new_id_and_the_folders_name(self):
        talker = send.talker_for(self.folder)
        saved = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(saved, {"id": str(uuid.UUID(saved["id"])), "name": "my-project"})
        self.assertEqual(talker, dict(saved, folder=f"{self.folder.parent.name}/my-project"))

    def test_the_id_survives_a_rename_of_the_folder(self):
        first = send.talker_for(self.folder)
        moved = self.folder.rename(self.folder.with_name("renamed"))
        second = send.talker_for(moved)
        self.assertEqual((second["id"], second["name"]), (first["id"], "my-project"))

    def test_a_file_that_cannot_be_read_is_left_alone(self):
        for content in ("<<<<<<< merge", '{"name": "x"}', '{"id": "not-a-uuid"}', "[]"):
            self.file.write_text(content, encoding="utf-8")
            self.assertIsNone(send.talker_for(self.folder), content)
            self.assertEqual(self.file.read_text(encoding="utf-8"), content)

    def test_a_file_saved_with_a_byte_order_mark_is_read(self):
        self.file.write_text(json.dumps({"id": str(uuid.uuid4()), "name": "x"}), encoding="utf-8-sig")
        self.assertEqual(send.talker_for(self.folder)["name"], "x")

    def test_a_folder_that_cannot_be_written_is_no_talker(self):
        self.assertIsNone(send.talker_for(self.folder / "not-there"))
        self.assertFalse((self.folder / "not-there").exists())

    def sent_from(self, argv, stdin="", env=None):
        stream = mock.Mock(buffer=io.BytesIO(stdin.encode("utf-8")))
        with mock.patch.object(sys, "argv", ["send.py", *argv]), mock.patch.object(sys, "stdin", stream), \
                mock.patch.dict(os.environ, env or {}, clear=False), mock.patch.object(send, "deliver") as deliver:
            if not env:
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
            send.main()
        return deliver.call_args.kwargs["talker"]

    def test_a_hook_uses_the_folder_in_its_json(self):
        payload = json.dumps({"cwd": str(self.folder), "last_assistant_message": "Done."})
        self.assertEqual(self.sent_from([], payload)["name"], "my-project")

    def test_claude_codes_project_folder_wins_over_where_a_cd_left_it(self):
        below = self.folder / "sub"
        below.mkdir()
        payload = json.dumps({"cwd": str(below), "last_assistant_message": "Done."})
        talker = self.sent_from([], payload, {"CLAUDE_PROJECT_DIR": str(self.folder)})
        self.assertEqual(talker["name"], "my-project")
        self.assertFalse((below / ".talkback.json").exists())

    def test_text_by_hand_uses_the_current_folder(self):
        with mock.patch.object(os, "getcwd", return_value=str(self.folder)):
            talker = self.sent_from(["--text", "Done."], env={"CLAUDE_PROJECT_DIR": str(self.folder.parent)})
        self.assertEqual(talker["name"], "my-project")

    def test_the_talker_goes_in_the_request_and_a_console_test_has_none(self):
        here = os.getcwd()
        with tempfile.TemporaryDirectory() as folder, mock.patch("urllib.request.urlopen") as opened:
            os.chdir(folder)              # a send from this checkout has its own id file
            try:
                send.deliver("Done.", "claude", 1, talker={"id": "i", "name": "n", "folder": "f"})
                send.deliver("Testing.", "console", 1, only="openrouter")
                self.assertFalse(Path(".talkback.json").exists())
            finally:
                os.chdir(here)
        bodies = [json.loads(call.args[0].data) for call in opened.call_args_list]
        self.assertEqual(bodies[0]["talker"], {"id": "i", "name": "n", "folder": "f"})
        self.assertNotIn("talker", bodies[1])


class StartedWith(unittest.TestCase):
    """Whatever Python runs send.py, Talkback is started with the one it runs on."""

    def command(self, settings):
        with tempfile.TemporaryDirectory() as folder:
            if settings is not None:
                (Path(folder) / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
            with mock.patch.object(send, "HERE", Path(folder)), mock.patch.object(send.subprocess, "run") as run, \
                    mock.patch.object(send.sys, "executable", r"C:\Kernel\python.exe"):
                send.start_talkback()
        return base64.b64decode(run.call_args.args[0][-1]).decode("utf-16-le")

    def test_the_stored_pythonw_is_used(self):
        stored = str(Path(sys.executable))         # any file that exists
        self.assertIn(stored, self.command({"pythonw": stored}))

    def test_without_one_or_with_one_that_is_gone_the_callers_is_used(self):
        for settings in (None, {}, {"pythonw": r"C:\gone\pythonw.exe"}):
            self.assertIn(r"C:\Kernel\pythonw.exe", self.command(settings), settings)


class Quiet(unittest.TestCase):
    """A helper of another agent says nothing, whatever agent it is: TALKBACK_QUIET=1 or a marker named after its
    session."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / ".talkback" / "quiet").mkdir(parents=True)

    def mark(self, session):
        (self.home / ".talkback" / "quiet" / session).write_text("")

    def sends(self, argv, stdin="", env=None):
        stream = mock.Mock(buffer=io.BytesIO(stdin.encode("utf-8")))
        with mock.patch.object(sys, "argv", ["send.py", *argv]), mock.patch.object(sys, "stdin", stream),                 mock.patch.dict(os.environ, env or {}), mock.patch.object(send.Path, "home", return_value=self.home),                 mock.patch.object(send, "talker_for", return_value=None) as talker_for,                 mock.patch.object(send, "deliver") as deliver:
            if not env:
                os.environ.pop("TALKBACK_QUIET", None)
            send.main()
        self.assertEqual(talker_for.called, deliver.called)          # a quiet helper writes no .talkback.json
        return deliver.called

    def test_the_variable_quiets_a_hook_a_payload_argument_and_text_by_hand(self):
        payload = json.dumps({"last_assistant_message": "Done."})
        for argv, stdin in (([], payload), ([payload], ""), (["--text", "Done."], "")):
            self.assertFalse(self.sends(argv, stdin, {"TALKBACK_QUIET": "1"}), argv)

    def test_only_1_is_quiet(self):
        for value in ("0", ""):
            self.assertTrue(self.sends(["--text", "Done."], env={"TALKBACK_QUIET": value}), value)

    def test_a_marked_session_is_quiet_in_any_spelling_of_its_id(self):
        self.mark("0f8e1c2a-1111-4222-8333-444455556666")
        for name in ("session_id", "sessionId", "session-id"):
            payload = json.dumps({name: "0f8e1c2a-1111-4222-8333-444455556666", "last_assistant_message": "Done."})
            self.assertFalse(self.sends([], payload), name)
            self.assertFalse(self.sends([payload]), name)

    def test_a_marked_session_with_a_short_id_or_one_under_extra_is_quiet(self):
        self.mark("s1")
        for payload in ({"session_id": "s1", "text": "Done."}, {"extra": {"session_id": "s1"}, "text": "Done."}):
            self.assertFalse(self.sends([], json.dumps(payload)), payload)

    def test_another_session_speaks(self):
        self.mark("s1")
        self.assertTrue(self.sends([], json.dumps({"session_id": "s2", "text": "Done."})))
        self.assertTrue(self.sends([], json.dumps({"text": "Done."})))
        self.assertTrue(self.sends([], "Done."))

    def test_an_id_that_is_a_path_names_no_marker(self):
        (self.home / ".talkback" / "outside").write_text("")
        for session in ("../outside", "..", ".", r"C:\Windows","a\x00b", ""):
            self.assertTrue(self.sends([], json.dumps({"session_id": session, "text": "Done."})), repr(session))


if __name__ == "__main__":
    unittest.main()


class AnyAgent(unittest.TestCase):
    """Any agent can hand over its reply: plain text, or JSON under any spelling of the usual names, or a named field."""

    def test_the_usual_names_in_any_spelling(self):
        for raw in ('{"last_assistant_message": "Done."}', '{"last-assistant-message": "Done."}',
                    '{"lastAssistantMessage": "Done."}', '{"text": "Done."}', '{"response": "Done."}',
                    '{"extra": {"assistant_response": "Done."}}'):
            self.assertEqual(send.reply_text(raw), "Done.", raw)

    def test_plain_text_on_stdin_is_the_reply(self):
        self.assertEqual(send.reply_text("Build finished.\n"), "Build finished.")
        self.assertEqual(send.agent_folder("Build finished."), os.getcwd())
        self.assertFalse(send.is_quiet("Build finished."))

    def test_a_named_field_wins(self):
        raw = '{"message": "status", "result": {"final": "The real reply."}}'
        self.assertEqual(send.reply_text(raw, "result.final"), "The real reply.")
        self.assertEqual(send.reply_text(raw, "result.missing"), "")

    def test_nothing_usable_is_nothing(self):
        self.assertEqual(send.reply_text('{"session_id": "abc", "cwd": "C:/x"}'), "")
        self.assertEqual(send.reply_text("[1, 2]"), "")


# Runs the copy of send.py named first as a hook would, except that a program it starts is noted and refused.
HOOK = """
import runpy, sys, argparse, base64, http.client, subprocess, urllib.request, uuid, pathlib
def refused(*args, **kwargs):
    open("started", "w").close()
    raise OSError("nothing may be started")
subprocess.run = subprocess.Popen = refused
sys.argv = sys.argv[1:]
sys.platform = sys.argv.pop(1)
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Address(unittest.TestCase):
    """With an `address` beside it, send.py posts there, once, and starts nothing whatever comes back. `port` is a dead
    one, so a send.py that missed the address would not reach a Talkback in use."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.program, self.project = Path(folder.name) / "program", Path(folder.name) / "shop"
        self.program.mkdir()
        self.project.mkdir()
        shutil.copy(send.__file__, self.program / "send.py")

    def server(self, status=202, headers=()):
        """(port, the requests it got as (method, path, content type, body))."""
        got = []

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                got.append((self.command, self.path, self.headers["Content-Type"], body))
                self.send_response(status)
                for header in headers:
                    self.send_header(*header)
                self.end_headers()

            do_GET = do_POST = do_CONNECT = answer

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        serve(self, server)
        return server.server_address[1], got

    def raw_port(self, listening=True, drip=b""):
        """A port that takes a connection and says nothing, or `drip` a byte at a time; or one nobody listens on."""
        sock, over = socket.socket(), threading.Event()
        sock.bind(("127.0.0.1", 0))
        self.addCleanup(sock.close)
        self.addCleanup(over.set)

        def talk():
            try:
                with sock.accept()[0] as client:
                    for byte in drip:
                        client.sendall(bytes([byte]))
                        if over.wait(0.5):
                            return
                    over.wait(30)
            except OSError:                       # the sender gave up, or the test is over
                pass

        if listening:
            sock.listen()
            threading.Thread(target=talk, daemon=True).start()
        return sock.getsockname()[1]

    def hook(self, address, *argv, encoding="utf-8", env=None, platform=sys.platform):
        """Run send.py as a hook does: silent, exit code 0, nothing started. Returns the seconds it took."""
        (self.program / "settings.json").write_text(json.dumps({"address": address, "port": 9}), encoding=encoding)
        took, started = self.turn(*argv, env=env, platform=platform)
        self.assertFalse(started, address)
        return took

    def turn(self, *argv, env=None, platform=sys.platform):
        """Run send.py as a hook does, with the settings.json that is there: (the seconds it took, if it started one)."""
        clean = {key: value for key, value in os.environ.items() if key not in ("TALKBACK_QUIET", "CLAUDE_PROJECT_DIR")}
        began = time.monotonic()
        ran = subprocess.run([sys.executable, "-c", HOOK, str(self.program / "send.py"), platform, *argv],
                             input=b"{}", capture_output=True, cwd=self.project, env={**clean, **(env or {})}, timeout=30)
        took = time.monotonic() - began
        self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, b"", b""))
        return took, (self.project / "started").exists()

    def usual_port(self):
        """What reaches the usual port: a spare one in this copy, never that of a Talkback in use."""
        port, got = self.server()
        code = (self.program / "send.py").read_text(encoding="utf-8")
        self.assertIn("\nPORT = 47800\n", code)
        (self.program / "send.py").write_text(code.replace("\nPORT = 47800\n", f"\nPORT = {port}\n"), encoding="utf-8")
        return got

    def unreadable(self):
        """Each kind of settings.json that cannot be read, put in place one after the other."""
        path, good = self.program / "settings.json", '{"address": "http://127.0.0.1:9"}'
        for content in (good.replace("}", ",}").encode(), good.replace("}", ",}").encode("utf-16"), b"",
                        good.encode("utf-16")[:-1], '{"address": "http://caf\u00e9:9"}'.encode("cp1252"), b"[]",
                        good.replace('"', "'").encode()):
            path.write_bytes(content)
            yield content
        path.unlink()
        path.mkdir()                              # there, and not to be opened
        yield "a folder"

    def assert_reply(self, got, text="The build is green."):
        [(method, path, kind, body)] = got
        body = json.loads(body)
        self.assertEqual((method, path, kind), ("POST", "/say", "application/json"))
        self.assertEqual((body["text"], body["source"], body["talker"]["name"]), (text, "claude", "shop"))
        return body

    def test_a_reply_arrives_with_its_talker(self):
        port, got = self.server()
        self.hook(f"http://127.0.0.1:{port}", "--source", "claude", "--text", "The build is green.")
        self.assertNotIn("waiting", self.assert_reply(got))

    def test_a_waiting_notice_arrives_with_no_text(self):
        port, got = self.server()
        self.hook(f"http://127.0.0.1:{port}", "--source", "claude", "--waiting")
        self.assertIs(self.assert_reply(got, "")["waiting"], True)

    def test_a_trailing_slash_and_a_byte_order_mark_change_nothing(self):
        port, got = self.server()
        self.hook(f"http://127.0.0.1:{port}/", "--source", "claude", "--text", "The build is green.",
                  encoding="utf-8-sig")
        self.assert_reply(got)

    def test_a_file_written_by_powershell_is_read(self):
        self.usual_port()
        for mark, encoding in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
            port, got = self.server()
            (self.program / "settings.json").write_bytes(
                mark + f'{{"address": "http://127.0.0.1:{port}"}}\r\n'.encode(encoding))
            _, started = self.turn("--source", "claude", "--text", "The build is green.")
            self.assertFalse(started, encoding)
            self.assert_reply(got)

    def test_an_unreadable_file_on_another_computer_starts_and_sends_nothing(self):
        got = self.usual_port()
        for content in self.unreadable():
            took, started = self.turn("--text", "Done.")
            self.assertFalse(started, content)
            self.assertLess(took, 4, content)
            self.assertEqual(got, [], content)

    def test_an_unreadable_file_on_the_pc_that_speaks_uses_the_usual_port(self):
        (self.program / "talkback.py").write_text("")
        got = self.usual_port()
        for content in self.unreadable():
            _, started = self.turn("--source", "claude", "--text", "The build is green.")
            self.assertFalse(started, content)
            self.assert_reply(got)
            got.clear()

    def test_talkback_is_still_started_on_the_pc_that_speaks_and_with_no_or_a_good_file(self):
        dead = self.raw_port(listening=False)
        for name, content, beside in (("broken", "{,}", True), ("none", None, False), ("good", '{"volume": 50}', False)):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                if content:
                    (Path(folder) / "settings.json").write_text(content)
                if beside:
                    (Path(folder) / "talkback.py").write_text("")
                with mock.patch.object(send, "HERE", Path(folder)), mock.patch.object(send, "PORT", dead), \
                        mock.patch.object(send, "start_talkback", side_effect=InterruptedError) as start, \
                        self.assertRaises(InterruptedError):
                    send.deliver("Done.")
                start.assert_called_once()

    def test_the_reply_follows_talkback_to_the_port_it_starts_on(self):
        """Talkback cannot read UTF-16: it puts the file aside and starts on its usual port."""
        port, got = self.server()
        path = self.program / "settings.json"
        path.write_text(json.dumps({"port": self.raw_port(listening=False)}), encoding="utf-16")
        with mock.patch.object(send, "HERE", self.program), mock.patch.object(send, "PORT", port), \
                mock.patch.object(send, "start_talkback", side_effect=path.unlink):
            self.assertTrue(send.deliver("Done."))
        self.assertEqual(len(got), 1)

    def test_nobody_who_answers_holds_the_agent_up(self):
        for name, port in (("silent", self.raw_port()), ("slow", self.raw_port(drip=b"HTTP/1.1 202 Accepted")),
                           ("nobody", self.raw_port(listening=False))):
            with self.subTest(name):
                self.assertTrue(any(self.hook(f"http://127.0.0.1:{port}", "--text", "Done.") < 4       # a busy PC can
                                    for _ in range(3)))                         # hold up one try, not each

    def test_a_slow_name_lookup_does_not_hold_the_agent_up(self):
        over = threading.Event()
        self.addCleanup(over.set)
        with mock.patch.object(send, "ADDRESS_SECONDS", 0.2), \
                mock.patch.object(socket, "getaddrinfo", side_effect=lambda *args, **kwargs: over.wait(10) and []):
            began = time.monotonic()
            self.assertFalse(send.post_to_address("http://asleep.example:1", b"{}"))
            self.assertLess(time.monotonic() - began, 2)

    def test_a_refusal_or_a_broken_address_is_silent(self):
        for status in (403, 502):
            port, got = self.server(status)
            self.hook(f"http://127.0.0.1:{port}", "--text", "Done.")
            self.assertEqual(len(got), 1, status)
        for address in ("nonsense", "file:///x", "http://", "http://x:port", 5):
            self.hook(address, "--text", "Done.")

    def test_deliver_is_true_only_when_the_reply_was_taken_and_never_starts_talkback(self):
        elsewhere, followed = self.server()
        redirect = self.server(302, [("Location", f"http://127.0.0.1:{elsewhere}/")])[0]
        ports = {202: self.server()[0], 403: self.server(403)[0], 502: self.server(502)[0], 302: redirect,
                 None: self.raw_port(listening=False)}
        for status, port in ports.items():
            (self.program / "settings.json").write_text(json.dumps({"address": f"http://127.0.0.1:{port}", "port": 9}))
            with mock.patch.object(send, "HERE", self.program), mock.patch.object(send, "start_talkback") as start:
                self.assertIs(send.deliver("Done."), status == 202, status)
            start.assert_not_called()
        self.assertEqual(followed, [])

    def test_a_proxy_never_sees_the_reply(self):
        port, got = self.server()
        proxy, seen = self.server()
        proxies = {name: f"http://127.0.0.1:{proxy}" for name in ("HTTP_PROXY", "ALL_PROXY")}
        self.hook(f"http://127.0.0.1:{port}", "--source", "claude", "--text", "The build is green.",
                  env={**proxies, "NO_PROXY": ""})
        self.assert_reply(got)
        self.assertEqual(seen, [])

    def test_it_works_where_there_is_no_windows(self):
        port, got = self.server()
        self.hook(f"http://127.0.0.1:{port}", "--source", "claude", "--text", "The build is green.", platform="darwin")
        self.assert_reply(got)
