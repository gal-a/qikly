# -*- coding: utf-8 -*-
"""
`--score-exhaustive` and the note for a run that planted every possible fault.

A reader once ran a small file with a second seed and took the same result for a
second check. With about nine possible faults and a limit of 60, every fault is
planted whatever the seed, so the report has to say so.
"""

import os
import subprocess
import sys

from qikly import mutation_score as ms
from qikly import start

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
EXAMPLES = os.path.join(os.path.dirname(HERE), "docs", "examples", "pricing")


def test_every_fault_planted_is_said_so():
    note = ms.planted_all(9, 9)
    assert "Every possible fault" in note and "9 of 9" in note
    assert "not a second check" in note


def test_a_sample_does_not_get_the_every_fault_note():
    assert ms.planted_all(5, 9) == ""
    assert ms.planted_all(0, 0) == ""
    assert ms.planted_all(None, None) == ""


def test_the_note_names_the_changed_lines_when_there_are_some():
    assert "since origin/main" in ms.planted_all(3, 3, "origin/main")


def test_a_sample_and_every_fault_never_both_apply():
    for planted, possible in ((9, 9), (5, 9), (12, 12), (1, 40)):
        assert not (ms.sampled(planted, possible) and ms.planted_all(planted, possible))


def test_exhaustive_lifts_the_cap(monkeypatch):
    sites = [("m.py", 1, "x")] * (start.SCORE_CAP_ONE + 25)
    monkeypatch.setattr(start, "_read", lambda path: "")
    monkeypatch.setattr(ms, "sites", lambda source, dropped=None, kinds=(): sites)
    seen = {}

    def fit(console, tests, cwd, planted, workers=1, exhaustive=False):
        seen["exhaustive"] = exhaustive
        return planted

    monkeypatch.setattr(start, "_fit_to_time", fit)
    target = ms.Target("a.py", [("a.py", "a.py")], ["tests"], "root")
    capped = start.how_many(None, target, "tests", ".", False)
    every = start.how_many(None, target, "tests", ".", False, exhaustive=True)
    assert capped == (len(sites), start.SCORE_CAP_ONE)
    assert every == (len(sites), len(sites)) and seen["exhaustive"] is True


class _Console:
    interactive = False

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def test_exhaustive_says_how_long_it_will_take_and_does_not_shrink(monkeypatch):
    clock = iter([0.0, 40.0, 40.0, 40.0])
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    monkeypatch.setattr(start.subprocess, "run", lambda *a, **k: None)
    console = _Console()
    assert start._fit_to_time(console, "tests", ".", 200, 4, exhaustive=True) == 200
    assert any("all 200 will take" in line for line in console.said)


def _run(*args):
    return subprocess.run(
        [sys.executable, "-m", "qikly", *args],
        capture_output=True,
        text=True,
        cwd=EXAMPLES,
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )


def test_the_flag_needs_score(tmp_path):
    done = _run("--score-exhaustive")
    assert done.returncode == 2
    assert "--score-exhaustive" in done.stderr and "--score" in done.stderr


def test_the_flag_and_a_number_of_faults_contradict_each_other():
    done = _run(
        "--score",
        "pricing.py",
        "--with-tests",
        "tests",
        "--score-exhaustive",
        "--score-mutants",
        "5",
    )
    assert done.returncode == 2
    assert "--score-exhaustive" in done.stderr and "--score-mutants" in done.stderr


def test_a_small_module_scored_exhaustively_says_every_fault_was_planted(tmp_path):
    import shutil

    where = str(tmp_path / "p")
    shutil.copytree(EXAMPLES, where, ignore=shutil.ignore_patterns("__pycache__"))
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "qikly",
            "--score",
            "pricing.py",
            "--with-tests",
            "tests",
            "--score-exhaustive",
            "--score-workers",
            "2",
        ],
        capture_output=True,
        text=True,
        cwd=where,
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )
    assert done.returncode in (0, 1), done.stderr
    assert "Every possible fault was planted" in done.stdout
