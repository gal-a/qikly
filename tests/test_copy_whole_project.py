# -*- coding: utf-8 -*-
"""
Tests that read a folder beside the package fail in a copy of the package alone.

Found 2026-12-09 on jsonschema, whose tests read `json/` next to `jsonschema/`.
"""

import os
import subprocess
import sys

import pytest

from qikly import mutation_score

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")

TESTS = """import os

from pkg.mod import big

DATA = os.path.join(os.path.dirname(__file__), "..", "..", "data", "limit.txt")


def test_big():
    with open(DATA) as handle:
        assert big(int(handle.read()) + 1)
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pkg" / "tests").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "limit.txt").write_text("10", encoding="utf-8")
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "mod.py").write_text("def big(n):\n    return n > 10\n", encoding="utf-8")
    (tmp_path / "pkg" / "tests" / "test_mod.py").write_text(TESTS, encoding="utf-8")
    return tmp_path


def qikly(folder):
    env = dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1")
    command = [sys.executable, "-m", "qikly.cli", "--score", "pkg/mod.py"]
    return subprocess.run(
        command + ["--with-tests", "pkg/tests"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )


def test_a_project_root_run_is_scored_from_a_copy_of_the_project(project):
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    done = qikly(project)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "planted faults missed" in done.stdout
    assert "scored a copy of the whole project" in done.stdout


def test_a_project_with_large_files_is_not_copied_whole(project, monkeypatch):
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    target = mutation_score.from_paths(
        str(project / "pkg" / "mod.py"), str(project / "pkg" / "tests")
    )
    assert mutation_score._project_copy(target, str(project)) is not None
    monkeypatch.setattr(mutation_score, "_PROJECT_BYTES", 5)
    assert mutation_score._project_copy(target, str(project)) is None


def test_a_suite_that_is_red_at_home_is_not_retried(project):
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (project / "data" / "limit.txt").write_text("not a number", encoding="utf-8")
    done = qikly(project)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "whole project" not in done.stdout


def test_a_folder_that_is_not_a_project_is_never_copied_whole(project):
    done = qikly(project)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "scored a copy of the whole project" not in done.stdout
