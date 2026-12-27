"""run.py, the runner of all tests: green only when each file loaded, ran a test and passed.

    python -m unittest discover -s tests -p test_run.py
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).with_name("run.py")
PASSES = "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"


class Runner(unittest.TestCase):
    def ran(self, most_seconds=60, **files):
        """(exit code, all that is printed) of a copy of the runner beside these files."""
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / "tests"
            tests.mkdir()
            code = RUNNER.read_text(encoding="utf-8")
            limited = re.sub(r"(?m)^MOST_SECONDS = \d+", f"MOST_SECONDS = {most_seconds}", code)
            self.assertNotEqual(limited, code)
            (tests / "run.py").write_text(limited, encoding="utf-8")
            for name, text in files.items():
                (tests / f"{name}.py").write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, str(tests / "run.py")], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        return done.returncode, done.stdout

    def test_files_that_pass_are_counted(self):
        code, printed = self.ran(test_one=PASSES, test_setup=PASSES + "    def test_two(self):\n        pass\n",
                                 test_skips=PASSES.replace("pass", "self.skipTest('not here')"), helper="1 / 0\n")
        self.assertEqual(code, 0, printed)
        self.assertRegex(printed, r"(?m)^ok +[\d.]+ s +2 tests  test_setup\.py$")
        self.assertRegex(printed, r"Ran 4 tests of 3 files in \d+ s, 1 skipped: OK\n$")
        self.assertNotIn("test_two", printed, "the output of a file that passes")

    def test_whatever_did_not_pass_fails_and_is_shown(self):
        for why, text, shown in (
                ("a failing test", PASSES.replace("pass", "self.fail('the reason')"), "the reason"),
                ("a syntax error", "def broken(:\n", "SyntaxError"),
                ("an import that fails", "import not_there\n", "not_there"),
                ("no test", "import unittest\n", "Ran 0 tests"),
                ("an end before the tests", "import os\nos._exit(0)\n", "FAILED")):
            with self.subTest(why):
                code, printed = self.ran(test_good=PASSES, test_bad=text)
                self.assertEqual(code, 1, printed)
                self.assertRegex(printed, r"(?m)^FAILED .* test_bad\.py$")
                self.assertRegex(printed, r"(?m)^ok .* test_good\.py$")
                self.assertIn(shown, printed)
                self.assertRegex(printed, r"1 files FAILED\n$")

    def test_the_skipped_tests_of_a_file_that_fails_are_counted(self):
        bad = PASSES.replace("pass", "self.fail()") + "    def test_two(self):\n        self.skipTest('not here')\n"
        code, printed = self.ran(test_good=PASSES, test_bad=bad)
        self.assertEqual(code, 1, printed)
        self.assertRegex(printed, r"Ran 3 tests of 2 files in \d+ s, 1 skipped: 1 files FAILED\n$")

    def test_a_file_that_hangs_is_ended_with_what_it_started(self):
        hangs = PASSES.replace("pass", "import subprocess, sys\n        subprocess.run("
                                       "[sys.executable, '-c', 'import time; time.sleep(50)'])")
        code, printed = self.ran(most_seconds=2, test_good=PASSES, test_hangs=hangs)
        self.assertEqual(code, 1, printed)
        self.assertIn("test_hangs.py was ended after 2 seconds", printed)
        self.assertIn("test_it (test_hangs.T.test_it)", printed)

    def test_no_files_is_no_pass(self):
        self.assertEqual(self.ran()[0], 1)


if __name__ == "__main__":
    unittest.main()
