"""The line printed under a passing run: what a pass shows, and no number it cannot back."""

import os
import re

import pytest

from qikly import pass_note
from qikly.orchestrator.reports import metrics_report, report

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def test_the_note_says_the_examples_are_chosen_and_the_count_bounds_nothing():
    text = pass_note.PASS_NOTE
    assert "chosen examples" in text
    assert "does not bound the failure rate on other inputs" in text
    assert "does not show the code is correct" in text


def test_the_note_prints_no_number_because_qikly_cannot_know_how_inputs_were_chosen():
    assert not re.search(r"\d", pass_note.PASS_NOTE)


@pytest.mark.parametrize("word", ["safe", "guarantee", "prove", "covered", "whole suite", "\u2014"])
def test_the_note_avoids_words_that_read_as_a_guarantee(word):
    assert word not in pass_note.PASS_NOTE.lower()


def _summary(passed):
    return report._summary_html("task", "20260101_000000", {"passed_overall": passed}, {})


def test_a_passing_run_report_carries_the_note_under_the_banner():
    html = _summary(True)
    assert "ALL STAGES PASSED" in html
    assert pass_note.PASS_NOTE in html
    assert html.index("ALL STAGES PASSED") < html.index(pass_note.PASS_NOTE)


def test_a_run_that_did_not_complete_carries_no_note():
    html = _summary(False)
    assert "DID NOT COMPLETE" in html
    assert pass_note.PASS_NOTE not in html


def test_the_console_prints_the_note_right_after_all_tests_passed():
    source = _read("src", "qikly", "cli.py")
    passed = source.index('print("All tests passed.")')
    note = source.index("print(PASS_NOTE)")
    where = source.index("_say_where_the_new_tests_are(task_id)", passed)
    assert passed < note < where
    failed = source.rindex("    if failed:\n", 0, passed)
    assert "\n        sys.exit(1)" in source[failed:passed]  # only a green run gets here


def test_the_faq_explains_what_a_pass_count_proves_and_when_a_bound_is_valid():
    faq = " ".join(_read("docs", "FAQ.md").split())
    assert "## 13. Does a pass count bound the failure rate?" in faq
    assert "rule of three" in faq
    assert "7.2% for 40 draws" in faq
    assert "does not know how the inputs of a generated test were chosen" in faq


def _metrics(passed):
    import datetime

    summary = {
        "passed_overall": passed,
        "total_fix_attempts": 8,
        "regression_fails": 0,
        "apply_failed": 0,
        "ineffective_patches": 0,
        "stage_iterations": {"integration": 2, "system": 1, "unit": 3},
        "patch_outcomes": {"applied": 6, "apply_failed": 0, "too_large": 0, "generation_failed": 0},
        "duration_seconds": 50,
    }
    stage = {
        "iterations": 1,
        "first_attempt_pass": True,
        "regression_checks": 0,
        "regression_failures": 0,
    }
    return metrics_report.render_metrics_html(
        "T",
        "20260101_000000",
        summary,
        summary["patch_outcomes"],
        {"integration": stage, "system": stage, "unit": stage},
        datetime.timedelta(seconds=50),
        {"task_name": "T"},
    )


def test_the_metrics_report_carries_the_note_on_a_pass_and_not_otherwise():
    assert pass_note.PASS_NOTE in _metrics(True)
    assert pass_note.PASS_NOTE not in _metrics(False)
