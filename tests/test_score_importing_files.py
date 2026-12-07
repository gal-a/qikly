# -*- coding: utf-8 -*-
"""
Without --with-tests, a module imported by two test files was scored against
the whole folder holding them, so every test file in it ran for every fault:
a 92-line module took 329 seconds instead of 18, for the same score, and
another stopped at a 48 minute estimate for a folder of 27 test files
(issue #112). The files that import it now go to pytest in one run, and
nothing else in the folder runs.
"""

import os
import subprocess
import sys

from qikly import mutation_score as ms
from qikly import start

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")

USES = "from mod import is_adult\n\n\ndef test_{name}():\n    assert is_adult({age})\n"


def _project(tmp_path, unrelated="def test_unrelated():\n    assert False\n"):
    (tmp_path / "mod.py").write_text("def is_adult(age):\n    return age >= 18\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_mod.py").write_text(
        "from mod import is_adult\n\n\ndef test_mod():\n"
        "    assert is_adult(18)\n    assert not is_adult(17)\n",
        encoding="utf-8",
    )
    (tests / "test_other.py").write_text(USES.format(name="other", age=40), encoding="utf-8")
    # Does not import mod. It fails, so a run that reaches it fails the
    # untouched code and nothing is scored.
    (tests / "test_unrelated.py").write_text(unrelated, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    return tmp_path


def _score(where, *args):
    return subprocess.run(
        [sys.executable, "-m", "qikly", "--score", "mod.py", "--score-workers", "1", *args],
        capture_output=True,
        text=True,
        cwd=str(where),
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )


def test_two_importing_files_are_run_and_not_the_folder(tmp_path):
    root = _project(tmp_path)
    tests = str(root / "tests")
    assert start.auto_tests(str(root / "mod.py"), str(root)) == tests
    files = start.auto_test_files(str(root / "mod.py"), tests, str(root))
    assert [os.path.basename(f) for f in files] == ["test_mod.py", "test_other.py"]


def test_the_module_s_own_test_file_runs_first(tmp_path):
    # pytest stops at the first failure (-x), and the module's own tests
    # catch most faults.
    root = _project(tmp_path)
    (root / "tests" / "test_a_first.py").write_text(USES.format(name="a", age=30), encoding="utf-8")
    files = start.auto_test_files(str(root / "mod.py"), str(root / "tests"), str(root))
    assert [os.path.basename(f) for f in files] == [
        "test_mod.py",
        "test_a_first.py",
        "test_other.py",
    ]


def test_a_single_file_or_a_package_is_left_as_it_was(tmp_path):
    root = _project(tmp_path)
    one = str(root / "tests" / "test_mod.py")
    assert start.auto_test_files(str(root / "mod.py"), one, str(root)) == [one]
    folder = str(root / "tests")
    assert start.auto_test_files(str(root), folder, str(root)) == [folder]
    # A folder holding only one file that imports the module narrows to that file.
    os.remove(root / "tests" / "test_other.py")
    assert start.auto_test_files(str(root / "mod.py"), folder, str(root)) == [one]


def test_any_number_of_importing_files_go_to_one_pytest_run(tmp_path):
    # One run takes them all, so there is no count past which the folder is cheaper.
    root = _project(tmp_path)
    for n in range(9):
        (root / "tests" / f"test_more_{n}.py").write_text(
            USES.format(name=n, age=20 + n), encoding="utf-8"
        )
    files = start.auto_test_files(str(root / "mod.py"), str(root / "tests"), str(root))
    assert len(files) == 11 and "test_unrelated.py" not in map(os.path.basename, files)
    target = ms.from_paths(str(root / "mod.py"), files)
    assert target.together and len(target.runs()) == 1
    assert sorted(target.runs()[0]) == sorted(os.path.relpath(f, str(root)) for f in files)
    # A path given with --with-tests is one run, as before.
    one = ms.from_paths(str(root / "mod.py"), str(root / "tests"))
    assert not one.together and one.runs() == [["tests"]]


def test_score_names_the_files_and_runs_nothing_else(tmp_path):
    done = _score(_project(tmp_path))
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert (
        "Scoring against the 2 test files that import it: tests/test_mod.py, "
        "tests/test_other.py." in out
    ), out
    assert "2 caught" in out, out


def test_a_file_that_collects_no_tests_does_not_fail_the_baseline(tmp_path):
    # A module-level importorskip makes pytest collect nothing from that file,
    # which exits 5 on its own. Run file by file, that failed the baseline of a
    # project its folder scored fine; in one run the other files' tests count.
    root = _project(tmp_path)
    (root / "tests" / "test_optional.py").write_text(
        "import pytest\n\nfancy = pytest.importorskip('not_installed_extra')\n"
        "from mod import is_adult\n\n\ndef test_fancy():\n    assert is_adult(40)\n",
        encoding="utf-8",
    )
    done = _score(root)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "the 3 test files that import it" in out and "2 caught" in out, out
