"""Check the exact cases pytest collects from one reviewed test module."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

TIMEOUT = 30


def _record(filename, report):
    import pytest

    result: dict[str, object] = {}
    path = Path(filename)

    class Recorder:
        def pytest_collection_finish(self, session):
            if any(item.path != path for item in session.items):
                result["error"] = "unexpected_test_file"
            result["collected"] = [item.nodeid.partition("::")[2] for item in session.items]

        def pytest_collectreport(self, report):
            if not report.passed:
                result["error"] = "collection_skipped" if report.skipped else "collection_failed"

        def pytest_exception_interact(self, call):
            result["exception"] = call.excinfo.typename

    cache = Path(report).parent / "cache"
    code = pytest.main(
        ["--collect-only", "-o", "addopts=", "-o", f"cache_dir={cache}", filename],
        plugins=[Recorder()],
    )
    empty = code == pytest.ExitCode.NO_TESTS_COLLECTED and result.get("collected") == []
    if "collected" not in result or (code and not empty):
        result["error"] = "collection_failed"
    result["pytest_exit_code"] = int(code)
    Path(report).write_text(json.dumps(result), encoding="utf-8")


def _collect(path, folder):
    from qikly.bad_inputs import _kill_tree

    with TemporaryDirectory() as tmp:
        report = Path(tmp) / "collection.json"
        try:
            proc = subprocess.Popen(
                [sys.executable, "-B", __file__, path, report],
                cwd=folder,
                env=dict(os.environ, PYTEST_ADDOPTS="", PYTHONPYCACHEPREFIX=tmp),
                start_new_session=os.name != "nt",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            return {"error": "could_not_start_pytest"}
        try:
            proc.wait(timeout=TIMEOUT)
            if proc.returncode:
                return {"error": "pytest_process_failed"}
            return json.loads(report.read_text(encoding="utf-8"))
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            return {"error": "timeout"}
        except KeyboardInterrupt:
            _kill_tree(proc)
            raise
        except (OSError, ValueError):
            return {"error": "pytest_report_unavailable"}


def check(filename, expected, folder):
    path = Path(folder, filename)
    if path.suffix != ".py" or "::" in str(path) or not path.is_file():
        print("Give --check-collection one existing .py file.", file=sys.stderr)
        return 2
    cases = set()
    for case in expected:
        if not case.strip() or case in cases:
            print(f"Empty or duplicate --expect-case ID: {case!r}", file=sys.stderr)
            return 2
        cases.add(case)
    result = _collect(path.parent.resolve() / path.name, folder)
    if "error" in result:
        print(json.dumps(result, indent=2))
        return 1
    counts = Counter(result["collected"])
    result["missing"] = sorted(cases - counts.keys())
    result["extra"] = sorted(counts.keys() - cases)
    result["duplicates"] = sorted(case for case, count in counts.items() if count > 1)
    print(json.dumps(result, indent=2))
    return int(bool(result["missing"] or result["extra"] or result["duplicates"]))


if __name__ == "__main__":
    # Match python -m pytest's import path and keep qikly/jira.py out of it.
    if sys.path[0] == str(Path(__file__).parent):
        sys.path[0] = os.getcwd()
    _record(*sys.argv[1:])
