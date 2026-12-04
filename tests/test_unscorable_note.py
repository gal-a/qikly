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


def test_a_fault_that_breaks_the_import_is_named_in_the_console_and_the_report(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1")
    assert done.returncode in (0, 1), done.stderr
    assert "stopped pytest from running your tests at all" in done.stdout
    reports = [f for f in os.listdir(os.path.join(where, "qikly-suite-score")) if f.endswith(".md")]
    text = open(os.path.join(where, "qikly-suite-score", reports[-1]), encoding="utf-8").read()
    assert "stopped pytest from running your tests at all" in text


def test_the_json_and_the_comment_carry_it_too(tmp_path):
    where = _project(tmp_path)
    done = _run(where, "--score-workers", "1", "--json")
    document = json.loads(done.stdout)
    assert document["unscorable"] >= 1
    assert "stopped pytest from running the tests at all" in document["comment"]


def test_a_run_with_no_such_fault_says_nothing_about_it():
    document = {"attempted": 5, "possible": 5, "unscorable": 0}
    assert not [line for line in score_output._sample_lines(document) if "stopped pytest" in line]
