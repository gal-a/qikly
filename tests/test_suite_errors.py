"""
A pytest error that the planted change did not cause is not a caught fault.

Each case builds a small project in tmp_path and runs the real scoring path, with
a conftest that behaves differently only when `calc.py` is not the original.
Nothing here replaces the verdict logic.
"""

import os
import sys

import pytest

from qikly import mutation_score as ms

ORIGINAL = "def add(a, b):\n    return a + b\n\n\ndef twice(x):\n    return x * 2\n"

STRONG_TESTS = (
    "from calc import add, twice\n\n\n"
    "def test_add():\n    assert add(2, 3) == 5\n    assert add(5, 1) == 6\n\n\n"
    "def test_twice():\n    assert twice(4) == 8\n"
)
WEAK_TESTS = "from calc import add\n\n\ndef test_add():\n    assert add(0, 0) == 0\n"

# Runs a trip when calc.py differs from the original. `mode` picks how.
TRIPWIRE = """
import os
import signal

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, "..", "calc.py"), encoding="utf-8").read()
ORIGINAL = %(original)r
FLAG = os.environ.get("QIKLY_TEST_FLAG")


def _tripped():
    if SOURCE != ORIGINAL:
        return True
    return bool(FLAG) and os.path.exists(FLAG)


def pytest_sessionstart(session):
    if not _tripped():
        return
    if FLAG:
        open(FLAG, "w").close()
    mode = os.environ["TRIP"]
    if mode == "exit3":
        os._exit(3)
    if mode == "exit2":
        pytest.exit("tripwire", returncode=2)
    if mode == "exit4":
        pytest.exit("tripwire", returncode=4)
    if mode == "kill":
        os.kill(os.getpid(), signal.SIGKILL)


def pytest_collection_modifyitems(items):
    if _tripped() and os.environ["TRIP"] == "exit5":
        items[:] = []
"""


def _project(tmp_path, calc=ORIGINAL, tests=WEAK_TESTS, conftest=None):
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / "calc.py").write_text(calc, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(tests, encoding="utf-8")
    if conftest:
        (tmp_path / "tests" / "conftest.py").write_text(conftest, encoding="utf-8")
    return ms.from_paths(str(tmp_path / "calc.py"), str(tmp_path / "tests"))


def _score(target, **kw):
    return ms.score(target, mutants=6, seed=1, workers=1, **kw)


def _trip(tmp_path, monkeypatch, mode, flag=False):
    monkeypatch.setenv("TRIP", mode)
    if flag:
        monkeypatch.setenv("QIKLY_TEST_FLAG", str(tmp_path.parent / (tmp_path.name + "_flag")))
    else:
        monkeypatch.delenv("QIKLY_TEST_FLAG", raising=False)
    return _project(tmp_path, conftest=TRIPWIRE % {"original": ORIGINAL})


def test_a_failing_test_is_caught_and_not_an_import_break(tmp_path):
    result = _score(_project(tmp_path, tests=STRONG_TESTS))
    assert result["caught"] and not result["missed"]
    assert result["import_broken"] == 0
    assert result["unrelated"] == []


def test_a_weak_suite_still_misses(tmp_path):
    result = _score(_project(tmp_path))
    assert result["missed"]
    assert result["unrelated"] == []


def test_a_real_import_error_in_the_planted_module_is_caught_and_import_broken(tmp_path):
    # Only changing the expression raises, and it raises as the module loads.
    calc = ORIGINAL + "\n\nTABLE = {1: 'one'}\nNAME = TABLE[0 + 1]\n"
    result = _score(_project(tmp_path, calc=calc))
    assert result["import_broken"] >= 1
    assert result["unrelated"] == []
    assert len(result["caught"]) >= result["import_broken"]


def _all_broken(result):
    """Every planted fault counted as caught, said apart as an import break."""
    assert result["unrelated"] == [] and result["missed"] == []
    assert len(result["caught"]) == result["attempted"] > 0
    assert result["import_broken"] == result["attempted"]
    assert result["unscorable"] == 0


def test_exit_5_only_in_the_planted_run_is_caught(tmp_path, monkeypatch):
    # The untouched rerun collects and passes, so the planted change is the cause.
    _all_broken(_score(_trip(tmp_path, monkeypatch, "exit5")))


def test_exit_3_only_in_the_planted_run_is_caught(tmp_path, monkeypatch):
    _all_broken(_score(_trip(tmp_path, monkeypatch, "exit3")))


def test_exit_2_only_in_the_planted_run_is_caught(tmp_path, monkeypatch):
    _all_broken(_score(_trip(tmp_path, monkeypatch, "exit2")))


def test_exit_4_from_a_conftest_import_the_fault_broke_is_confirmed(tmp_path):
    # The conftest imports calc, and a changed constant fails an assert as it loads.
    calc = ORIGINAL + "\n\nSIZE = 2 + 3\nassert SIZE == 5\n"
    conftest = "import calc\n"
    result = _score(_project(tmp_path, calc=calc, conftest=conftest))
    assert result["unrelated"] == []
    assert result["import_broken"] >= 1
    # Every fault that raised at import is counted as broken, none as left out.
    assert len(result["caught"]) + len(result["missed"]) == result["attempted"]


def test_exit_4_only_in_the_planted_run_is_caught(tmp_path, monkeypatch):
    _all_broken(_score(_trip(tmp_path, monkeypatch, "exit4")))


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL does not exist on Windows")
def test_a_signal_kill_only_in_the_planted_run_is_caught(tmp_path, monkeypatch):
    _all_broken(_score(_trip(tmp_path, monkeypatch, "kill")))


@pytest.mark.parametrize("mode", ["exit2", "exit3", "exit4", "exit5"])
def test_an_error_the_untouched_run_repeats_is_left_out(tmp_path, monkeypatch, mode):
    # After the first trip a flag file stays, so the untouched run trips as well.
    result = _score(_trip(tmp_path, monkeypatch, mode, flag=True))
    assert result["caught"] == [] and result["missed"] == []
    assert len(result["unrelated"]) == result["attempted"] > 0
    assert {u["exit_code"] for u in result["unrelated"]} == {int(mode[-1])}
    assert result["import_broken"] == 0


def test_a_relative_traceback_from_a_conftest_import_is_confirmed_by_the_output(tmp_path):
    # The conftest imports the package, never calc by name; pytest prints the
    # traceback with a path relative to the folder it ran in.
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("from .calc import add\n", encoding="utf-8")
    (pkg / "calc.py").write_text(
        "SIZE = 2 + 3\nassert SIZE == 5\n\n\ndef add(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "conftest.py").write_text("import pkg\n", encoding="utf-8")
    (tmp_path / "tests" / "test_calc.py").write_text(
        "from pkg import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    target = ms.from_paths(str(pkg / "calc.py"), str(tmp_path / "tests"))
    seen = []
    real = ms._caused_by

    def spy(planted, relative, code, output):
        found = real(planted, relative, code, output)
        seen.append((code, found))
        return found

    ms._caused_by, original = spy, ms._caused_by
    try:
        result = ms.score(target, mutants=6, seed=1, workers=1)
    finally:
        ms._caused_by = original
    assert result["unrelated"] == []
    assert result["import_broken"] >= 1
    assert seen and all(found for code, found in seen if code == 4)
    assert any(code == 4 for code, _ in seen)


def test_a_relative_path_in_the_output_is_evidence_with_either_slash():
    planted = os.path.join(os.path.abspath("ws"), "pkg", "calc.py")
    for out in (
        "pkg\\calc.py:6: in <module>\n    assert SIZE == 5\nE   AssertionError",
        "PKG/Calc.py:6: in <module>",
        "ImportError while loading conftest\n  pkg\\calc.py:6: in <module>",
    ):
        assert ms._caused_by(planted, "pkg/calc.py", 4, out) is True, out
    assert ms._caused_by(planted, "pkg\\calc.py", 4, "pkg/calc.py:6: in <module>") is True


def test_a_relative_path_must_be_the_whole_path_to_count():
    planted = os.path.join(os.path.abspath("ws"), "calc.py")
    for out in (
        "tests/test_calc.py:3: in <module>",
        "other/calc.py:3: in <module>",
        "calc.pyc:3",
    ):
        assert ms._caused_by(planted, "calc.py", 4, out) is False, out
    assert ms._caused_by(planted, "calc.py", 4, "calc.py:3: in <module>") is True


def test_a_negative_code_with_no_output_is_not_confirmed():
    planted = os.path.join("ws", "calc.py")
    assert ms._caused_by(planted, "calc.py", -9, "") is False
    assert ms._caused_by(planted, "calc.py", 5, "no tests ran in 0.01s") is False
    assert ms._caused_by(planted, "calc.py", 3, "INTERNALERROR> boom") is False


def test_a_test_file_named_like_the_module_is_not_evidence():
    planted = os.path.join("ws", "calc.py")
    out = "ERROR: file or directory not found: tests/test_calc.py"
    assert ms._caused_by(planted, "calc.py", 4, out) is False


def test_the_planted_path_in_a_traceback_is_evidence_for_any_code():
    planted = os.path.join(os.path.abspath("ws"), "pkg", "calc.py")
    out = 'ImportError while loading conftest.\n  File "%s", line 3, in <module>\n' % planted
    assert ms._caused_by(planted, "pkg/calc.py", 4, out) is True


def test_an_error_in_the_machine_during_collection_is_not_evidence():
    planted = os.path.join("ws", "calc.py")
    out = (
        "ERROR tests/test_calc.py - PermissionError: denied\n"
        "!!! Interrupted: 1 error during collection !!!\n"
    )
    assert ms._caused_by(planted, "calc.py", 2, out) is False


def test_the_reason_says_the_untouched_run_failed_too(tmp_path, monkeypatch):
    result = _score(_trip(tmp_path, monkeypatch, "exit3", flag=True))
    reasons = [u["reason"] for u in result["unrelated"]]
    assert reasons and all("untouched code did not pass either" in r for r in reasons)
    assert not any("cause was not" in r for r in reasons)


def test_the_report_and_json_name_the_left_out_faults(tmp_path, monkeypatch):
    result = _score(_trip(tmp_path, monkeypatch, "exit5", flag=True))
    note = ms.unrelated_note(*ms._unrelated_summary(result))
    assert "left out because pytest failed for a reason unrelated to the change" in note
    assert ms.unrelated_note(3, [5, 5, 4]).startswith("3 faults were left out")
    assert "exit codes 5" in note
    assert ms.unrelated_note(0, []) == ""


def test_json_reports_the_left_out_faults_and_does_not_score_them(tmp_path, monkeypatch):
    from qikly import score_output

    result = _score(_trip(tmp_path, monkeypatch, "exit5", flag=True))
    assert result["unrelated"] and not result["caught"]
    document = score_output.build({"result": result}, 0, None, None, str(tmp_path))
    assert document["schema"] == 1
    assert document["status"] == "not_scored" and document["reason"]
    assert document["caught"] == 0
    assert document["unrelated_failures"] == len(result["unrelated"])
    assert document["unrelated_exit_codes"] == [5]
