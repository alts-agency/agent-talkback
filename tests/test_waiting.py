"""An agent waiting for you: its hook runs `send.py --waiting`, and Talkback plays a chime and says who waits.

    python -m unittest discover -s tests -v

No test makes a sound, calls a provider or leaves 127.0.0.1.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import wave
from array import array
from pathlib import Path
from unittest import mock

from serving import serve
from test_setup import end
from test_sources import ROOT, SettingsFile, talkback
from test_voices_by_agent import A, B, row, talker, two_providers
import send

# The payloads of the "waiting" hooks, as each agent's documentation shows them. Each carries words that must never
# leave the hook: a command, a question or the agent's own notice.
HOOKS = {
    "claude": {"session_id": "s1", "hook_event_name": "Notification", "notification_type": "permission_prompt",
               "message": "Claude needs your permission"},
    "codex": {"session_id": "s1", "hook_event_name": "PermissionRequest", "tool_name": "Bash",
              "tool_input": {"command": "curl -H 'token: private' example.test"}},
    "grok": {"sessionId": "s1", "hookEventName": "notification", "notificationType": "permission_prompt",
             "message": "Grok needs your permission"},
    "hermes": {"session_id": "s1", "hook_event_name": "on_human_input_request",
               "extra": {"kind": "approval", "prompt": "rm -rf build"}},
}


class Hook(unittest.TestCase):
    def run_send(self, argv, stdin="", env=None, terminal=False):
        """(what main() handed to deliver(), or None; the folder it looked up)."""
        stream = mock.Mock(buffer=io.BytesIO(stdin.encode("utf-8")), **{"isatty.return_value": terminal})
        with mock.patch.object(sys, "argv", ["send.py", *argv]), mock.patch.object(sys, "stdin", stream), \
                mock.patch.dict(os.environ, env or {}), mock.patch.object(send, "deliver") as deliver, \
                mock.patch.object(send, "talker_for", return_value={"id": A}) as talker_for:
            for name in ("TALKBACK_QUIET", "CLAUDE_PROJECT_DIR"):
                if name not in (env or {}):
                    os.environ.pop(name, None)
            send.main()
        return (deliver.call_args, talker_for.call_args.args[0]) if deliver.called else None

    def test_every_hooks_payload_sends_a_waiting_event_with_none_of_its_words(self):
        for source, payload in HOOKS.items():
            call, _ = self.run_send(["--source", source, "--waiting"], json.dumps(payload))
            self.assertEqual(call.args, ("", source), source)
            self.assertEqual(call.kwargs, {"talker": {"id": A}, "waiting": True}, source)

    def test_the_talker_is_looked_up_as_for_a_reply(self):
        _, folder = self.run_send(["--waiting"], json.dumps({"cwd": "C:/work/shop"}))
        self.assertEqual(folder, "C:/work/shop")
        _, folder = self.run_send(["--waiting"], json.dumps({"cwd": "C:/work/shop/sub"}),
                                  {"CLAUDE_PROJECT_DIR": "C:/work/shop"})
        self.assertEqual(folder, "C:/work/shop")

    def test_a_quiet_helper_that_waits_says_nothing(self):
        self.assertIsNone(self.run_send(["--waiting"], "{}", {"TALKBACK_QUIET": "1"}))

    def test_by_hand_in_a_terminal_it_does_not_wait_for_input(self):
        call, folder = self.run_send(["--waiting"], "never read", terminal=True)
        self.assertEqual((call.kwargs["waiting"], folder), (True, os.getcwd()))

    def test_a_reply_is_not_a_waiting_event(self):
        call, _ = self.run_send(["--text", "Done."])
        self.assertFalse(call.kwargs["waiting"])

    def test_the_request_says_waiting_and_carries_no_text(self):
        with mock.patch("urllib.request.urlopen") as opened:
            send.deliver("", "claude", 1, waiting=True)
            send.deliver("Done.", "claude", 1)
        waiting, reply = (json.loads(call.args[0].data) for call in opened.call_args_list)
        self.assertEqual(waiting, {"text": "", "source": "claude", "waiting": True})
        self.assertNotIn("waiting", reply)


class Setting(SettingsFile):
    def test_the_waiting_sound_is_on_unless_the_file_says_false(self):
        self.assertTrue(talkback.DEFAULTS["waiting_sound"])
        self.assertTrue(self.settings()["waiting_sound"])
        self.assertTrue(self.settings({"version": talkback.SETTINGS_VERSION})["waiting_sound"])

    def test_off_stays_off_through_a_save(self):
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "waiting_sound": False})
        settings["volume"] = 50
        self.assertFalse(talkback.Settings()["waiting_sound"])


class Speakers(SettingsFile):
    """A speaker over temporary settings, with the synthesis and the player standing in."""

    def setUp(self):
        super().setUp()
        self.config = self.settings({
            "version": talkback.SETTINGS_VERSION, "sources": two_providers(self.dir),
            "talkers": {B: row(name="Ren", folder="alts/margincheck")}})
        self.heard = []                          # what was asked for and played, in order

    def patched(self, chime_ends="ended"):
        def synth(text, entry, key, path, **kwargs):
            self.heard.append(("asked", text))
            Path(path).write_bytes(b"speech")

        def play(path, stop, volume=100):
            chime = Path(path) == talkback.CHIME
            self.heard.append(("played", "chime" if chime else "line"))
            return chime_ends if chime else "ended"

        return mock.patch.multiple(talkback, play=play, openai_to_file=synth, audio_sessions=lambda: [])


class Waiting(Speakers):
    def wait(self, who, chime_ends="ended"):
        with self.patched(chime_ends):
            talkback.Speaker(self.config).speak("", "test", talker=who, waiting=True)
        return self.heard

    def logged(self):
        return talkback.LOG.read_text(encoding="utf-8")

    def test_the_chime_plays_and_then_the_line_names_the_agent(self):
        self.assertEqual(self.wait(talker()),
                         [("asked", "shop is waiting for you."), ("played", "chime"), ("played", "line")])
        self.assertIn("test: spoke waiting", self.logged())
        self.assertNotIn("is waiting for you", self.logged())

    def test_the_name_is_the_one_in_voices_by_agent(self):
        self.assertEqual(self.wait(talker(B, name="Ren"))[0], ("asked", "margincheck is waiting for you."))

    def test_the_name_is_said_once_while_agent_names_are_on(self):
        self.assertTrue(self.config["say_names"])
        self.assertEqual(self.wait(talker())[0], ("asked", "shop is waiting for you."))

    def test_without_a_talker_it_is_an_agent(self):
        self.assertEqual(self.wait(None)[0], ("asked", "An agent is waiting for you."))

    def test_speaking_off_is_silent(self):
        self.config.data["enabled"] = False
        self.assertEqual(self.wait(talker()), [])
        self.assertIn("not spoken (speaking is off), waiting notice", self.logged())

    def test_a_talker_that_is_not_active_is_silent(self):
        self.config.set_talker(B, speaks=False)
        self.assertEqual(self.wait(talker(B)), [])
        self.assertIn("not spoken (Ren is off)", self.logged())

    def test_the_setting_off_is_silent_and_replies_still_speak(self):
        self.config["waiting_sound"] = False
        self.assertEqual(self.wait(talker()), [])
        self.assertIn("not spoken (the waiting sound is off)", self.logged())
        with self.patched():
            talkback.Speaker(self.config).speak("The build is green again.", "test")
        self.assertEqual(self.heard, [("asked", "The build is green again."), ("played", "line")])

    def test_skipping_during_the_chime_skips_the_line(self):
        self.assertEqual(self.wait(talker(), chime_ends="stopped")[1:], [("played", "chime")])

    def test_a_missing_chime_is_logged_and_the_line_still_speaks(self):
        with mock.patch.object(talkback, "CHIME", self.dir / "gone.wav"):
            self.assertEqual(self.wait(talker())[1:], [("played", "line")])
        self.assertIn("waiting chime: the file is missing", self.logged())


class FromTheHookToTheSpeaker(Speakers):
    """The real input path: send.py as a hook runs it, the real server and its queue; only synthesis and the player
    are stubs. send.py is a copy in the temporary folder, so it reads that port and never that of a Talkback in use."""

    def test_a_hook_prints_nothing_exits_0_and_is_heard_before_the_reply_that_waits(self):
        speaker = talkback.Speaker(self.config)
        server = talkback.LocalServer(("127.0.0.1", 0), talkback.make_handler(self.config, speaker))
        serve(self, server)
        port = server.server_address[1]
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "program"
            project = Path(folder) / "shop"
            program.mkdir()
            project.mkdir()
            shutil.copy(ROOT / "send.py", program)
            (program / "settings.json").write_text(json.dumps({"port": port}), encoding="utf-8")
            send.post(port, "The build is green again.", "test")
            env = {key: value for key, value in os.environ.items() if key != "TALKBACK_QUIET"}
            env["CLAUDE_PROJECT_DIR"] = str(project)
            for source, payload in HOOKS.items():
                ran = subprocess.run([sys.executable, str(program / "send.py"), "--source", source, "--waiting"],
                                     input=json.dumps(payload).encode("utf-8"), capture_output=True, env=env,
                                     timeout=30)
                self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, b"", b""), source)
        self.assertEqual(speaker.items.qsize(), 2)         # four notices of one folder have one place
        items = [speaker.items.get(timeout=2) for _ in range(2)]
        self.assertEqual([(item["source"], item.get("waiting", False)) for item in items],
                         [(list(HOOKS)[-1], True), ("test", False)])
        with self.patched():
            for item in items:
                speaker.speak(item["text"], item["source"], talker=item["talker"], waiting=item.get("waiting", False))
        self.assertEqual(self.heard, [("asked", "shop is waiting for you."), ("played", "chime"), ("played", "line"),
                                      ("asked", "The build is green again."), ("played", "line")])

    def test_the_speaker_thread_takes_a_waiting_item_from_the_queue(self):
        speaker, done = talkback.Speaker(self.config), threading.Event()
        with mock.patch.object(speaker, "speak", side_effect=lambda *args: done.set()) as speak, \
                mock.patch.object(talkback, "_com_init"):
            speaker.items.put({"text": "", "source": "test", "talker": None, "waiting": True})
            speaker.start()
            self.addCleanup(end, speaker)
            self.assertTrue(done.wait(2))
        self.assertIs(speak.call_args.args[-1], True)


class Chime(unittest.TestCase):
    def test_it_is_a_short_quiet_wav_in_assets(self):
        with wave.open(str(talkback.CHIME)) as clip:
            seconds = clip.getnframes() / clip.getframerate()
            self.assertEqual((clip.getnchannels(), clip.getsampwidth()), (1, 2))
            samples = array("h", clip.readframes(clip.getnframes()))
        self.assertTrue(0.3 <= seconds <= 0.8, seconds)
        self.assertTrue(0.05 <= max(map(abs, samples)) / 32767 <= 0.3)
        self.assertEqual((samples[0], samples[-1]), (0, 0))      # no click at either end


if __name__ == "__main__":
    unittest.main()
