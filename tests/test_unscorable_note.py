# -*- coding: utf-8 -*-
"""
A fault in code that runs when the package is imported stops pytest before it
collects a single test, so it has no verdict. It used to vanish: the run said it
planted 708 faults and the headline counted 616. The report, the console and the
pull request comment now say how many were left out of both counts.
"""

import json
import os
import subprocess
import sys

from qikly import mutation_score as ms
from qikly import score_output

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")

CODE = 'ONLY = ["a"][0]\n\n\ndef name():\n    return ONLY\n\n\ndef big(n):\n    return n > 3\n'
TESTS = (
    "from mod import big, name\n\n\n"
    "def test_name():\n    assert name() == 'a'\n\n\n"
    "def test_big():\n    assert big(4)\n    assert not big(3)\n"
)


def _project(tmp_path):
    (tmp_path / "mod.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_mod.py").write_text(TESTS, encoding="utf-8")
    return str(tmp_path)


def _run(where, *args):
    return subprocess.run(
        [sys.executable, "-m", "qikly", "--score", "mod.py", "--with-tests", "tests", *args],
        capture_output=True,
        text=True,
        cwd=where,
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )


def test_the_note_is_empty_when_every_fault_had_a_verdict():
    assert ms.unscorable_note(0, 12) == ""
    assert ms.unscorable_note(3, 0) == ""


def test_the_note_says_how_many_were_left_out_of_both_counts():
    note = ms.unscorable_note(92, 708)
    assert "92 of the 708 planted faults" in note
    assert "neither count" in note


def test_the_import_note_says_they_are_caught_but_no_assertion_noticed():
    assert ms.import_broken_note(0) == ""
    one, many = ms.import_broken_note(1), ms.import_broken_note(92)
    assert "1 of the caught fault broke the import" in one
    assert "92 of the caught faults broke the import" in many and "no test assertion" in many


def test_a_fault_that_breaks_the_import_is_named_in_the_console_and_the_report(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1")
    assert done.returncode in (0, 1), done.stderr
    assert "broke the import" in done.stdout
    reports = [f for f in os.listdir(os.path.join(where, "qikly-suite-score")) if f.endswith(".md")]
    text = open(os.path.join(where, "qikly-suite-score", reports[-1]), encoding="utf-8").read()
    assert "broke the import" in text


def test_the_json_and_the_comment_carry_it_too(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1", "--json")
    document = json.loads(done.stdout)
    assert document["import_broken"] >= 1 and document["unscorable"] == 0
    assert document["caught"] >= document["import_broken"]
    assert "broke the import" in document["comment"]


def test_a_run_with_no_such_fault_says_nothing_about_it():
    document = {"attempted": 5, "possible": 5, "unscorable": 0, "import_broken": 0}
    assert not [line for line in score_output._sample_lines(document) if "import" in line]


def test_the_json_and_the_comment_say_extra_kinds_were_planted(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1", "--score-kinds", "strings", "--json")
    document = json.loads(done.stdout)
    assert document["kinds"] == ["strings"]
    assert "Extra kinds of fault were planted (strings)" in document["comment"]
    plain = json.loads(_run(where, "--score-workers", "1", "--json").stdout)
    assert plain["kinds"] == []
    assert "Extra kinds" not in plain["comment"]


def test_the_repeat_command_keeps_score_exhaustive(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1", "--score-exhaustive", "--json")
    assert "--score-exhaustive" in json.loads(done.stdout)["command"]


def test_scoring_in_place_leaves_no_pycache_behind(tmp_path):
    """The report says nothing of yours was modified: the timing run must not write bytecode."""
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1")
    assert done.returncode in (0, 1), done.stderr
    left = [
        os.path.join(root, d)
        for root, dirs, _ in os.walk(where)
        for d in dirs
        if d == "__pycache__"
    ]
    assert left == []
