"""install.ps1, the one-line install. Run offline against a stand-in release zip; Talkback is never started.

    python -m unittest discover -s tests -v
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import talkback  # noqa: E402

SCRIPT = ROOT / "install.ps1"
ONE_LINE = "irm https://raw.githubusercontent.com/alts-agency/agent-talkback/main/install.ps1 | iex"
POWERSHELL = shutil.which("powershell")
DOWNLOADING = "Downloading the voice (about 72 MB, once)..."


def script():
    return SCRIPT.read_text(encoding="ascii")


def spoken(name):
    """One of the replies the script speaks."""
    return re.search(r"\$" + name + r" = '([^'\r\n]*)'", script()).group(1)


class Words(unittest.TestCase):
    def test_the_readme_shows_the_scripts_own_line_first_under_install(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        install = readme.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
        first_block = re.search(r"```\w*\n(.*?)\n```", install, re.S).group(1)
        self.assertEqual(first_block, ONE_LINE)
        self.assertIn("#   " + ONE_LINE, script())

    def test_the_script_is_plain_ascii_without_a_byte_order_mark(self):
        # irm | iex in Windows PowerShell: anything else can arrive garbled
        SCRIPT.read_bytes().decode("ascii")

    def test_the_script_never_exits_the_window_it_was_pasted_into(self):
        self.assertIsNone(re.search(r"(?im)^[^#'\n]*\bexit\b(?!code)", script()))

    def test_the_first_reply_goes_to_anyone_who_never_had_talkback_running(self):
        # by settings.json, which a first start writes: a rerun after a failed first install still gets the first reply
        self.assertIn('$heard = Test-Path -LiteralPath "$dir\\settings.json"', script())
        self.assertIn("$(if ($heard) { $updateReply } else { $firstReply })", script())

    def test_the_setup_window_opens_on_a_new_install_only(self):
        # a text check: the start never runs in a test
        self.assertIn("Start-Talkback $dir $(if ($heard) { $updateReply } else { $firstReply }) (-not $heard)", script())
        self.assertRegex(script(), r"if \(\$newInstall\) \{\s+Say 'Opening the setup window\.\.\.'\s+"
                                   r"Start-Process [^\n]*console\.py")

    def test_the_voice_is_downloaded_before_the_first_reply(self):
        # a text check: the start never runs in a test
        self.assertRegex(script(), r"(?s)if \(\$env:TALKBACK_NO_START -ne '1'\) \{.*Downloading the voice \(about 72 MB.*"
                                   r"talkback\.fetch_local_voice\(\).*Start-Talkback \$dir")
        self.assertTrue(callable(talkback.fetch_local_voice))

    def test_the_replies_are_spoken_whole(self):
        for name in ("firstReply", "updateReply"):
            reply = spoken(name)
            self.assertNotIn('"', reply)      # Windows PowerShell drops double quotes from a program's argument
            self.assertEqual(talkback.what_to_say(reply), (reply, "whole"))


@unittest.skipUnless(POWERSHELL, "no Windows PowerShell here")
class Installing(unittest.TestCase):
    """The script run as `irm | iex` runs it, with a stand-in zip and TALKBACK_NO_START=1."""

    def setUp(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=ROOT / "tmp", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.dir = self.tmp / "Agent Talkback"          # a space, as in many user names
        self.zip = self.release("one")

    def release(self, version, wrapper="alts-agency-agent-talkback-abc123/"):
        """A zip shaped like GitHub's source zip: everything under one folder. No packages, so pip stays offline."""
        path = self.tmp / f"{version}.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, text in (("talkback.py", f"# {version}\n"), ("send.py", ""), ("console.py", ""),
                               ("requirements.txt", ""), ("secrets/README.md", version), (".gitignore", "")):
                z.writestr(wrapper + name, text)
        return path

    def install(self, **env):
        values = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}   # PowerShell 7's breaks 5.1
        values.update(TEMP=str(self.tmp), TMP=str(self.tmp))                # where the script unpacks
        values.update(TALKBACK_NO_START="1", TALKBACK_QUIET="1", TALKBACK_DIR=str(self.dir),
                      TALKBACK_ZIP=str(self.zip), T_SCRIPT=str(SCRIPT))
        values.update(env)
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                               "iex (Get-Content -Raw -LiteralPath $env:T_SCRIPT); 'the window is still open'"],
                              capture_output=True, text=True, errors="replace", env=values, cwd=self.tmp, timeout=300)
        self.assertIn("the window is still open", done.stdout, done.stdout + done.stderr)
        return done.stdout

    def assert_stopped(self, out, words):
        stopped = [line for line in out.splitlines() if line.startswith("Install stopped: ")]
        self.assertEqual(len(stopped), 1, out)
        self.assertIn(words, stopped[0])


class Run(Installing):
    def test_the_script_parses(self):
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                               "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                               "$env:T_SCRIPT, [ref]$null, [ref]$e); $e | ForEach-Object { $_.ToString() }; $e.Count"],
                              capture_output=True, text=True, env={**os.environ, "T_SCRIPT": str(SCRIPT)}, timeout=60)
        self.assertEqual(done.stdout.strip(), "0", done.stdout + done.stderr)

    def test_a_fresh_install_then_an_update_keeps_the_users_files(self):
        out = self.install()
        self.assertNotIn("Install stopped", out)
        self.assertEqual((self.dir / "talkback.py").read_text(), "# one\n")
        self.assertTrue((self.dir / ".venv" / "Scripts" / "python.exe").is_file(), out)
        self.assertEqual(out.strip().splitlines()[-2], str(self.dir))     # the last line before the test's own

        (self.dir / "settings.json").write_text('{"mine": 1}')
        (self.dir / "secrets" / "x.local").write_text("dummy")
        (self.dir / ".venv" / "marker").write_text("kept")
        self.zip = self.release("two")
        out = self.install()
        self.assertNotIn("Install stopped", out)
        self.assertEqual((self.dir / "talkback.py").read_text(), "# two\n")
        self.assertEqual((self.dir / "secrets" / "README.md").read_text(), "two")
        self.assertFalse((self.dir / "secrets" / "secrets").exists())
        self.assertEqual((self.dir / "settings.json").read_text(), '{"mine": 1}')
        self.assertEqual((self.dir / "secrets" / "x.local").read_text(), "dummy")
        self.assertEqual((self.dir / ".venv" / "marker").read_text(), "kept")

    def voice_step(self, download="path.write_bytes(b'x')"):
        """What is printed by the script's own voice step, with the real talkback.py, a stand-in for each download and
        a stand-in start: the real one never runs in a test."""
        self.dir.mkdir(exist_ok=True)
        (self.dir / "talkback.py").write_text(
            (ROOT / "talkback.py").read_text(encoding="utf-8") +
            f"\n\ndef _download(path, url):\n    print('fetched ' + path.name + '\\n', end='')\n    {download}\n",
            encoding="utf-8")
        step = re.search(r"(?ms)^        if \(\$env:TALKBACK_NO_START -ne '1'\) \{$.*?^        }$", script()).group(0)
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PSMODULEPATH", "TALKBACK_NO_START")}
        done = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference = 'Stop'; function Say($line) { Write-Host $line }; "
             "function Start-Talkback { Say 'first reply' }; $dir = $env:T_DIR; $venvPython = $env:T_PYTHON\n" + step],
            capture_output=True, text=True, errors="replace", cwd=self.tmp, timeout=120,
            env={**env, "T_DIR": str(self.dir), "T_PYTHON": sys.executable})
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-1:], ["first reply"], done.stdout + done.stderr)
        return lines[:-1]

    def test_a_first_install_says_it_downloads_the_voice_before_it_does(self):
        lines = self.voice_step()
        self.assertEqual(lines[0], DOWNLOADING)
        self.assertEqual(len(lines), 1 + len(talkback._local_files()))
        self.assertTrue(all(line.startswith("fetched ") for line in lines[1:]), lines)

    def test_an_update_with_the_voice_there_says_nothing_of_a_download(self):
        self.voice_step()
        self.assertEqual(self.voice_step(), [])

    def test_a_download_broken_off_is_said_and_finished(self):
        self.voice_step()
        for name in ("model.q8.gguf", "voices/Tilly.safetensors"):
            (self.dir / "voice" / name).unlink()
        lines = self.voice_step()
        self.assertEqual(lines[0], DOWNLOADING)
        self.assertEqual(sorted(lines[1:]), ["fetched Tilly.safetensors", "fetched model.q8.gguf"])
        self.assertEqual(self.voice_step(), [])

    def test_a_voice_that_does_not_download_is_said_and_the_start_goes_on(self):
        lines = self.voice_step("raise OSError('no network')")
        self.assertEqual((lines[0], lines[-1]), (DOWNLOADING, "The voice did not download (the message is above). "
                                                              "Talkback tries again at your first reply."))

    def test_a_zip_that_cannot_be_read_stops_with_one_line(self):
        self.assert_stopped(self.install(TALKBACK_ZIP=str(self.tmp / "none.zip")), "none.zip")
        self.assertFalse(self.dir.exists())

    def test_a_folder_that_holds_something_else_is_left_alone(self):
        self.dir.mkdir()
        (self.dir / "requirements.txt").write_text("theirs")
        self.assert_stopped(self.install(), "not a Talkback folder")
        self.assertEqual((self.dir / "requirements.txt").read_text(), "theirs")

    def test_only_a_talkback_of_this_folder_counts_as_its_own(self):
        here, venv, base = r"C:\A (x)\Talkback", r"C:\A (x)\Talkback\.venv\Scripts\pythonw.exe", r"C:\Py\pythonw.exe"
        cases = [
            (True, venv, f'"{venv}" "{here}\\talkback.py" --quiet'),
            (True, base, f'"{base}" "{here}\\console.py"'),
            (True, base, f'pythonw -u "{here.lower()}\\talkback.py"'),
            (True, base, 'python "C:/A (x)/Talkback/talkback.py"'),
            (True, venv, f'"{venv}" talkback.py'),
            (True, venv, r".venv\Scripts\pythonw .\console.py"),
            (False, base, "pythonw talkback.py"),                          # which folder it is cannot be told
            (False, base, f'"{base}" "C:\\tools\\talkback\\talkback.py"'),
            (False, base, f'"{base}" "{here} 2\\talkback.py"'),
            (False, base, f'"{base}" "{here}\\opensource\\talkback.py"'),
            (False, venv, f'"{venv}" "C:\\tools\\talkback\\talkback.py"'),
            (False, venv, f'"{venv}" "{here}\\send.py" --source claude'),
            (False, base, f'"{base}" -m pylint "{here}\\talkback.py"'),
            (False, "", ""),
        ]
        function = re.search(r"(?ms)^    function Test-FromFolder\(.*?^    }", script()).group(0)
        asked = self.tmp / "cases.json"
        asked.write_text(json.dumps([{"exe": exe, "line": line} for _, exe, line in cases]))
        done = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
             function + "; foreach ($c in (Get-Content -Raw -LiteralPath $env:T_CASES | ConvertFrom-Json)) "
             "{ [string](Test-FromFolder $c.exe $c.line $env:T_HERE) }"],
            capture_output=True, text=True, timeout=60,
            env={**os.environ, "T_CASES": str(asked), "T_HERE": here, "PSModulePath": ""})
        self.assertEqual(done.stdout.split(), [str(expected) for expected, _, _ in cases], done.stderr)

    def without_python(self):
        """An environment where no Python and no winget can be found, and a folder first on PATH to put fakes in."""
        fakes = self.tmp / "fakes"
        fakes.mkdir()
        system = Path(os.environ["SystemRoot"]) / "System32"
        return fakes, {"PATH": os.pathsep.join([str(fakes), str(system), str(system / "WindowsPowerShell" / "v1.0")]),
                       "LOCALAPPDATA": str(self.tmp / "local")}

    def test_no_python_and_no_winget_says_where_to_get_python(self):
        _, env = self.without_python()
        self.assert_stopped(self.install(**env), "python.org")

    def test_no_python_installs_it_with_winget_and_finds_it_again(self):
        fakes, env = self.without_python()
        # a python.exe that works from any folder: a venv's own launcher with its pyvenv.cfg beside it
        made, download = self.tmp / "made", self.tmp / "download"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(made)], check=True, timeout=120)
        download.mkdir()
        shutil.copy(made / "Scripts" / "python.exe", download)
        shutil.copy(made / "pyvenv.cfg", download)
        # a stand-in winget that notes how it was called, then "installs" Python where a per-user install lands. PATH
        # stays as it was, as it does in the window the line was pasted into
        place = Path(env["LOCALAPPDATA"]) / "Programs" / "Python" / "Python312"
        (fakes / "winget.cmd").write_text(f'@echo %*> "{fakes}\\called"\n'
                                          f'@mkdir "{place}"\n'
                                          f'@copy "{download}\\*" "{place}" >nul\n')
        out = self.install(**env)
        self.assertTrue((place / "python.exe").is_file(), out)
        self.assertEqual(sorted(path.name for path in fakes.iterdir()), ["called", "winget.cmd"])
        self.assertNotIn("Install stopped", out)
        self.assertIn("install -e --id Python.Python.3.12 --scope user", (fakes / "called").read_text())
        self.assertTrue((self.dir / ".venv" / "Scripts" / "python.exe").is_file(), out)


if __name__ == "__main__":
    unittest.main()
