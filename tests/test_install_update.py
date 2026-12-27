"""install.ps1 over a Talkback that runs: which one it stops, and when.

    python -m unittest discover -s tests -p test_install_update.py

A file of its own beside test_install.py: these are the slowest tests of the script. Talkback is never started.
"""
import subprocess
import sys
import unittest
import zipfile

from test_install import Installing


class Update(Installing):
    def running(self, folder, python=sys.executable, script=None, cwd=None):
        """A stand-in Talkback that only sleeps, started from `folder`."""
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "talkback.py").write_text("import time\ntime.sleep(300)\n")
        process = subprocess.Popen([str(python), script or str(folder / "talkback.py")], cwd=cwd or self.tmp)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_an_update_stops_the_talkback_of_this_folder_and_no_other(self):
        mine = self.running(self.dir)
        nested = self.running(self.dir / "copy")
        other = self.running(self.tmp / "Agent Talkback 2")
        out = self.install()
        self.assertNotIn("Install stopped", out)
        self.assertIn("Stopping the Talkback", out)
        mine.wait(timeout=5)
        self.assertEqual((nested.poll(), other.poll()), (None, None))
        self.assertEqual((self.dir / "talkback.py").read_text(), "# one\n")

        # started by hand with the folder's own Python and a bare file name
        (self.dir / "talkback.py").write_text("import time\ntime.sleep(300)\n")
        by_hand = self.running(self.dir, self.dir / ".venv" / "Scripts" / "python.exe", "talkback.py", self.dir)
        self.assertNotIn("Install stopped", self.install())
        by_hand.wait(timeout=5)
        self.assertEqual((nested.poll(), other.poll()), (None, None))

    def test_a_release_that_cannot_be_fetched_leaves_talkback_running(self):
        mine = self.running(self.dir)
        self.assert_stopped(self.install(TALKBACK_ZIP=str(self.tmp / "none.zip")), "none.zip")
        self.assertIsNone(mine.poll())

    def test_an_update_that_fails_after_stopping_talkback_says_so(self):
        mine = self.running(self.dir)
        broken = self.tmp / "broken.zip"
        with zipfile.ZipFile(broken, "w") as z:
            z.writestr("talkback.py", "")
            z.writestr("requirements.txt", "-r not-there.txt\n")      # pip fails without asking the network
        self.assert_stopped(self.install(TALKBACK_ZIP=str(broken)), "Talkback was stopped")
        mine.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
