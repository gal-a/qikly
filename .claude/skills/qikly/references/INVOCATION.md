# Choose how to run qikly

The marketplace supplies instructions. The CLI runs pytest with its own
Python, so an isolated tool can miss packages the project's tests import.
Use the project's working test environment when running tests.

Run from the target project. Replace the leading `qikly` in examples with
the chosen command and keep the arguments, environment variables and flags.
Check `--version` with that same command for the version, package path and
Python interpreter.

- If the user selected a qikly checkout, keep that source instead of fetching
  a release. In a prepared uv project, use
  `uv run --no-sync --with-editable /path/to/qikly qikly` with the actual
  checkout path. If the checkout lacks a required flag, tell the user.
- If the project already has a compatible qikly, use it. Check the project's
  virtual environment even if the shell finds a different copy on PATH.
- In a uv project with test dependencies already installed, use
  `uv run --no-sync --with qikly qikly`. This leaves the project environment
  and lockfile alone. It cannot supply missing test dependencies.
- For a self-contained command such as `uvx qikly --help`, use `uvx`
  (`uv tool run`) if no suitable CLI is installed. Like `uv tool install`,
  it runs outside the project's environment.

If no suitable command is available, offer `python -m pip install qikly`
in the project's test environment. Ask before installing or upgrading a
persistent tool or changing project dependencies.
