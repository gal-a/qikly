"""Loaded from a private directory by an optional, unmutated pytest run."""

import json
from pathlib import Path

import coverage
import pytest

_folder = Path(__file__).parent
_trace = None


# Run after pytest-cov's tryfirst hook, before pytest loads the conftests.
def pytest_load_initial_conftests():
    global _trace
    if coverage.Coverage.current() is not None:
        (_folder / "already_tracing").touch()
        return
    _trace = coverage.Coverage(config_file=False, data_file=None, source=[str(Path.cwd())])
    _trace.start()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item):
    if _trace is None:
        yield
        return
    # Parameter IDs can contain user data. Group the cases by test function.
    # pytest roots can differ by stage. Name the file from the workspace
    # that launched pytest so identical node IDs do not collapse together.
    _, sep, name = item.nodeid.partition("::")
    try:
        path = item.path.resolve().relative_to(item.config.invocation_params.dir.resolve())
    except ValueError:
        context = ""  # Leave files outside the workspace unattributed.
    else:
        context = path.as_posix() + sep + name.partition("[")[0]
    _trace.switch_context(context)
    try:
        yield
    finally:
        _trace.switch_context("")


def pytest_sessionfinish(session, exitstatus):
    if _trace is None:
        return
    _trace.stop()
    if exitstatus or hasattr(session.config, "workerinput"):
        return
    if getattr(session.config.option, "numprocesses", None):
        # Do not treat an empty controller trace as the workers' execution.
        (_folder / "xdist").touch()
        return
    data = _trace.get_data()
    files = json.loads((_folder / "files.json").read_text(encoding="utf-8"))
    observed = {f: data.contexts_by_lineno(str(Path(f).resolve())) for f in files}
    with (_folder / "observations.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(observed) + "\n")
