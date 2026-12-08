# -*- coding: utf-8 -*-
"""
Without --with-tests, a module imported by two test files was scored against
the whole folder holding them, so every test file in it ran for every fault:
a 92-line module took 329 seconds instead of 18, for the same score, and
another stopped at a 48 minute estimate for a folder of 27 test files
(issue #112). The folder still goes to pytest, with the test files that do
not import the module left out.
"""

import os
import subprocess
import sys

from qikly import start
from qikly.only_tests import pytest_options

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


def _out(where, *args):
    done = _score(where, *args)
    return done.returncode, done.stdout + done.stderr


def test_the_folder_s_other_test_files_are_left_out(tmp_path):
    root = _project(tmp_path)
    importing, others = start.narrowed_to(str(root / "mod.py"), str(root / "tests"), str(root))
    assert [os.path.basename(f) for f in importing] == ["test_mod.py", "test_other.py"]
    assert [os.path.basename(f) for f in others] == ["test_unrelated.py"]


def test_nothing_is_narrowed_for_a_file_a_package_or_a_folder_of_importers(tmp_path):
    root = _project(tmp_path)
    one = str(root / "tests" / "test_mod.py")
    folder = str(root / "tests")
    assert start.narrowed_to(str(root / "mod.py"), one, str(root)) == ([], [])
    assert start.narrowed_to(str(root), folder, str(root)) == ([], [])
    os.remove(root / "tests" / "test_unrelated.py")
    assert start.narrowed_to(str(root / "mod.py"), folder, str(root)) == ([], [])


def test_score_says_what_it_left_out(tmp_path):
    code, out = _out(_project(tmp_path))
    assert code == 0, out
    assert "Scoring against 2 of the 3 test files in tests" in out, out
    assert "even if they use it indirectly" in out and "--with-tests tests" in out, out
    assert "2 caught" in out, out


def test_a_file_the_project_tells_pytest_to_ignore_stays_ignored(tmp_path):
    # Named on the command line, pytest runs a file whatever collect_ignore
    # says. The folder is passed instead, so the setting still applies.
    root = _project(tmp_path)
    (root / "tests" / "conftest.py").write_text(
        'collect_ignore = ["test_broken.py"]\n', encoding="utf-8"
    )
    (root / "tests" / "test_broken.py").write_text(
        "import not_installed_extra\nfrom mod import is_adult\n", encoding="utf-8"
    )
    code, out = _out(root)
    assert code == 0, out
    assert "2 caught" in out, out


def test_a_file_that_collects_no_tests_does_not_fail_the_baseline(tmp_path):
    root = _project(tmp_path)
    (root / "tests" / "test_optional.py").write_text(
        "import pytest\n\nfancy = pytest.importorskip('not_installed_extra')\n"
        "from mod import is_adult\n\n\ndef test_fancy():\n    assert is_adult(40)\n",
        encoding="utf-8",
    )
    code, out = _out(root)
    assert code == 0, out
    assert "3 of the 4 test files" in out and "2 caught" in out, out


def test_many_importing_files_are_listed_briefly_and_scored(tmp_path):
    root = _project(tmp_path)
    for n in range(8):
        (root / "tests" / f"test_more_{n}.py").write_text(
            USES.format(name=n, age=20), encoding="utf-8"
        )
    code, out = _out(root, "--score-mutants", "1")
    assert code == 0, out
    assert "10 of the 11 test files" in out, out
    assert " and 5 more" in out and "1 caught" in out, out


def test_files_that_import_it_without_def_test_or_a_usual_name_still_run(tmp_path):
    # Only these two check the boundary: one builds its test with a factory,
    # the other is collected because the project's python_files says so.
    for name, extra in (("test_made.py", ""), ("check_edge.py", "check_*.py")):
        root = tmp_path / name[:-3]
        root.mkdir()
        _project(root)
        (root / "tests" / "test_mod.py").write_text(
            USES.format(name="mod", age=40), encoding="utf-8"
        )
        (root / "pyproject.toml").write_text(
            f'[tool.pytest.ini_options]\npython_files = ["test_*.py", "{extra or "x_*.py"}"]\n',
            encoding="utf-8",
        )
        (root / "tests" / name).write_text(
            "from mod import is_adult\n\n\ndef _check():\n    def run():\n"
            "        assert is_adult(18)\n        assert not is_adult(17)\n\n"
            "    return run\n\n\ntest_edge = _check()\n",
            encoding="utf-8",
        )
        code, out = _out(root)
        assert code == 0, out
        assert "2 caught" in out, out


def test_when_the_importing_files_are_all_ignored_the_way_out_is_said(tmp_path):
    root = _project(tmp_path, unrelated="def test_unrelated():\n    assert True\n")
    (root / "tests" / "conftest.py").write_text(
        'collect_ignore = ["test_mod.py", "test_other.py"]\n', encoding="utf-8"
    )
    _, out = _out(root, "--score-mutants", "2")
    assert "To run the whole folder, add --with-tests tests" in out, out


def test_the_plugin_path_leaves_no_empty_entry():
    env, args = pytest_options({}, ["tests/test_mod.py"])
    assert args == ["-p", "_qikly_only"]
    assert env["PYTHONPATH"] and not env["PYTHONPATH"].endswith(os.pathsep)
    assert pytest_options(None, []) == (None, [])
