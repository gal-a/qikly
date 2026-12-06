"""
The closing link per stage: where it shows, where it stays quiet, and what it says.

It exists to tell how far people go (score, then the steps that use a model) without any
telemetry, so the checks that matter are the quiet ones: a pipe, CI, --json and a child process
must never get the line.
"""

import io
from types import SimpleNamespace

import pytest

from qikly import stage_link as sl


class Tty(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(sl, "_SHOWN", False)


def _args(**kw):
    base = dict(
        criteria_from_docs=None,
        json=False,
        bad_inputs=None,
        scaffold=None,
        score_code=None,
        score_suite=None,
        tasks=None,
        validate=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(
    "kw,stage",
    [
        (dict(score_code="pricing.py"), "score"),
        (dict(score_suite=True), "score"),
        (dict(scaffold="pricing.py"), "scaffold"),
        (dict(tasks="CALC_TAX"), "tasks"),
        (dict(bad_inputs=["target=m:f"]), "bad-inputs"),
    ],
)
def test_each_stage_gets_its_own_ref(kw, stage):
    assert sl.stage_for(_args(**kw)) == stage
    assert sl.link(stage) == "https://qikly.com/?ref=cli-" + stage


@pytest.mark.parametrize(
    "kw",
    [
        dict(),
        dict(tasks="CALC_TAX", validate=True),
        dict(score_code="a.py", json=True),
        dict(criteria_from_docs="README.md"),
    ],
)
def test_other_commands_and_machine_output_get_no_link(kw):
    assert sl.stage_for(_args(**kw)) is None


def test_the_line_asks_one_question_and_says_nothing_is_sent():
    line = sl.message("score")
    assert line == (
        "Was this useful? https://qikly.com/?ref=cli-score (just a link; qikly sends nothing)"
    )


def test_it_prints_once_to_a_terminal():
    out = Tty()
    assert "ref=cli-score" in sl.announce("score", stream=out, environ={})
    assert sl.announce("score", stream=out, environ={}) is None
    assert out.getvalue().count("ref=cli-score") == 1


@pytest.mark.parametrize(
    "environ",
    [
        {"QIKLY_NO_LINKS": "1"},
        {"QIKLY_NO_VERSION_CHECK": "1"},
        {"CI": "true"},
        {"GITHUB_ACTIONS": "true"},
    ],
)
def test_it_stays_quiet_when_switched_off_or_in_ci_or_a_child(environ):
    out = Tty()
    assert sl.announce("score", stream=out, environ=environ) is None
    assert out.getvalue() == ""


def test_it_stays_quiet_when_stderr_is_not_a_terminal():
    out = io.StringIO()
    assert sl.announce("score", stream=out, environ={}) is None
    assert out.getvalue() == ""


def test_a_stream_that_cannot_say_is_treated_as_not_a_terminal():
    class Broken:
        def isatty(self):
            raise ValueError("closed file")

    assert sl.should_show(stream=Broken(), environ={}) is False


@pytest.mark.parametrize(
    "extra, tag",
    [
        ({}, "score"),
        ({"score_kinds": "all"}, "score-kinds"),
        ({"score_exhaustive": True}, "score-exhaustive"),
        ({"changed_since": "origin/main"}, "score-changed"),
        ({"score_kinds": "none", "score_exhaustive": True}, "score-kinds-exhaustive"),
        ({"score_kinds": "all", "changed_since": "main"}, "score-kinds-changed"),
    ],
)
def test_the_score_tag_says_which_options_were_used(extra, tag):
    args = _args(score_code="pricing.py", **extra)
    assert sl.stage_for(args) == tag
    assert sl.link(tag) == f"https://qikly.com/?ref=cli-{tag}"


def test_the_other_stages_take_no_score_options():
    assert sl.stage_for(_args(bad_inputs="x.csv", score_kinds="all")) == "bad-inputs"
