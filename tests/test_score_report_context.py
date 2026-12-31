# -*- coding: utf-8 -*-
"""
What sits beside a score: how many tests ran, the caught count without timeouts,
and the line that sends a reader to the neighbours of a missed line.

A score is about the tests that ran, and a timeout is counted as caught, so a
reader should not have to work either out. Nothing here needs a model.
"""

from qikly import mutation_score as ms
from qikly import score_output, score_questions


def _result(caught, missed, **over):
    one = {
        "file": "mod.py",
        "path": "/p/mod.py",
        "family": "x",
        "change": "a > 1 -> a >= 1, line 2",
    }
    result = {
        "task": "mod.py",
        "baseline": True,
        "caught": [dict(one) for _ in range(caught)],
        "missed": [dict(one) for _ in range(missed)],
        "total": caught + missed,
        "timed_out": 0,
        "baseline_tests": {"passed": 152, "skipped": 3, "skip_reasons": []},
    }
    result.update(over)
    return result


def test_the_tests_that_ran_are_counted_beside_the_score():
    assert ms.tests_ran_note(_result(5, 1)) == (
        "Your tests before any fault was planted: 152 passed, 3 skipped."
    )
    quiet = _result(5, 1, baseline_tests={"passed": 40, "skipped": 0})
    assert ms.tests_ran_note(quiet) == "Your tests before any fault was planted: 40 passed."


def test_no_count_is_claimed_when_none_was_taken():
    assert ms.tests_ran_note(_result(5, 1, baseline_tests=None)) == ""
    assert ms.tests_ran_note(_result(5, 1, baseline_tests={})) == ""


def test_the_caught_count_without_timeouts_is_given_only_when_there_were_some():
    assert ms.without_timeouts_note(_result(8, 2)) == ""
    assert ms.without_timeouts_note(_result(8, 2, timed_out=2)) == (
        "Without the 2 timeouts: 6 of 10 caught (60%)."
    )
    assert ms.without_timeouts_note(_result(8, 2, timed_out=1)).startswith("Without the 1 timeout:")


def test_the_json_carries_the_count_without_timeouts_and_the_schema_does_not_change():
    document = score_output.build({"result": _result(8, 2, timed_out=3)}, 0, None, None, "/p")
    assert document["schema"] == 1
    assert document["timed_out"] == 3
    assert document["caught_without_timeouts"] == 5
    assert document["baseline_tests"]["passed"] == 152


def test_the_questions_section_sends_the_reader_to_the_neighbours_too():
    q = {
        "file": "mod.py",
        "line": 2,
        "function": "f",
        "code": "if a > 1:",
        "question": "What should f(1) do?",
        "path": "/p/mod.py",
    }
    text = "\n".join(score_questions.report_lines([q], 1, []))
    assert "Look beside each miss as well as at it" in text
    assert "the field the next caller actually reads" in text
    # said once, and never as a claim that qikly found a bug
    assert text.count("Look beside each miss") == 1
    assert "found a bug" not in text
