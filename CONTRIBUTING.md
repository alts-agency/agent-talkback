# Contributing

Bug reports, questions and changes are welcome. An answer usually comes within a week.

## Report a bug

Open an [issue](https://github.com/alts-agency/agent-talkback/issues/new/choose). Say what you did, what you heard and what you
expected, and paste the last lines of `talkback.log`. The log never holds your replies or keys. Report a security problem
[privately](SECURITY.md#reporting-a-vulnerability).

## Send a change

1. For anything larger than a small fix, open an issue first, so we can agree on it before you spend time.
2. Set up a copy as in [Install by hand](docs/settings.md#install-by-hand).
3. Make the change with a test that fails without it. [STYLE.md](STYLE.md) has the code and writing style.
4. Run the checks. No test makes a sound:

   ```bat
   .venv\Scripts\python tests\run.py
   .venv\Scripts\python tools\build_assets.py --check
   ```

   `tests\run.py` runs the test files side by side and ends with the number of tests. Windows open and close while it
   runs. One file alone: `.venv\Scripts\python -m unittest discover -s tests -p test_send.py`; without `-p` it runs all
   of them, one after another.

5. Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md) if a user would notice the change, then open the pull request.
