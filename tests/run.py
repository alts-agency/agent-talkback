"""Every test, a few files side by side: each in a process of its own, the longest first.

    python tests/run.py

One line for each file, all that a file printed when it fails, and the number of tests at the end. The exit code is 0
only when each file loaded, ran at least one test and passed. The tests are those of `unittest discover -s tests`.
"""
import collections
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
LANES = 4                # files side by side
MOST_SECONDS = 300       # a file that takes longer hangs: it is ended and has failed
# These open a real window. They share the desktop, the focus and the clipboard, so they run one after another.
DESKTOP = ("test_add_computer.py", "test_agents_tab.py", "test_devices_window.py", "test_hold_window.py",
           "test_setup.py", "test_tabs.py", "test_window_place.py")
# Then the rest.
LONGEST = ("test_install.py", "test_ahead.py", "test_devices_entry.py", "test_install_update.py", "test_devices.py",
           "test_send.py", "test_hold.py", "test_tray.py")


def run(name):
    """(whether it passed, the number of tests, how many of them were skipped, all it printed) of one file."""
    with tempfile.TemporaryFile() as printed:      # a pipe would stay open as long as a program the test left behind
        test = subprocess.Popen([sys.executable, "-m", "unittest", "discover", "-v", "-s", str(TESTS), "-p", name],
                                cwd=TESTS.parent, stdin=subprocess.DEVNULL, stdout=printed, stderr=subprocess.STDOUT)
        hangs = b""
        try:
            test.wait(MOST_SECONDS)
        except subprocess.TimeoutExpired:
            end(test)
            hangs = f"\n{name} was ended after {MOST_SECONDS} seconds: the last test above hangs\n".encode()
        printed.seek(0)
        words = (printed.read() + hangs).decode("utf-8", "replace")
    ran = re.findall(r"^Ran (\d+) tests? in ", words, re.M)
    skipped = re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", words, re.M)
    tests = int(ran[-1]) if ran else 0
    return test.returncode == 0 and not hangs and tests > 0, tests, int(skipped[-1]) if skipped else 0, words


def end(process):
    """End it with the programs it started."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    process.kill()
    process.wait()


def main():
    sys.stdout.reconfigure(errors="replace")       # a test can print what this console cannot show
    began = time.monotonic()
    names = sorted(path.name for path in TESTS.glob("test*.py"))
    desktop = collections.deque(name for name in DESKTOP if name in names)
    others = collections.deque(sorted((name for name in names if name not in DESKTOP),
                                      key=lambda name: LONGEST.index(name) if name in LONGEST else len(LONGEST)))
    done, printing = [], threading.Lock()

    def lane(*queues):
        for queue in queues:
            while True:
                try:
                    name = queue.popleft()
                except IndexError:
                    break
                started = time.monotonic()
                passed, tests, skipped, words = run(name)
                took = time.monotonic() - started
                with printing:
                    done.append((passed, tests, skipped))
                    print(f"{'ok' if passed else 'FAILED':6} {took:6.1f} s {tests:4} tests  {name}", flush=True)
                    if not passed:
                        print(words, flush=True)

    lanes = [threading.Thread(target=lane, args=(desktop, others) if number == 0 else (others,), daemon=True)
             for number in range(LANES)]
    for thread in lanes:
        thread.start()
    for thread in lanes:
        thread.join()

    failed = len(names) - sum(passed for passed, _, _ in done)       # one that could not be started counts too
    print(f"\nRan {sum(tests for _, tests, _ in done)} tests of {len(names)} files in {time.monotonic() - began:.0f} s, "
          f"{sum(skipped for _, _, skipped in done)} skipped: {f'{failed} files FAILED' if failed else 'OK'}")
    return 1 if failed or not names else 0


if __name__ == "__main__":
    sys.exit(main())
