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


def test_nothing_is_registered_when_an_off_variable_is_already_set(monkeypatch):
    for name in (sl.OFF_ENV, sl.CHILD_ENV):
        monkeypatch.setattr(sl, "_PENDING", None)
        sl.register("score", {name: "1"})
        assert sl._PENDING is None
    sl.register("score", {})
    assert sl._PENDING == "score"


@pytest.mark.parametrize(
    "code, shown", [(None, True), (0, True), (1, False), (2, False), (130, False), ("boom", False)]
)
def test_the_line_prints_only_after_a_run_that_ends_well(monkeypatch, code, shown):
    seen = []
    monkeypatch.setattr(sl, "announce", lambda stage, *a, **k: seen.append(stage))
    monkeypatch.setattr(sl, "_PENDING", "score")
    sl.finish(code)
    assert bool(seen) is shown
    assert sl._PENDING is None  # one chance per run, whatever happened


def test_main_announces_on_success_and_not_on_a_failure_or_an_exception(monkeypatch):
    from qikly import cli

    seen = []
    monkeypatch.setattr(sl, "announce", lambda stage, *a, **k: seen.append(stage))

    def run(outcome):
        monkeypatch.setattr(sl, "_PENDING", "score")
        monkeypatch.setattr(cli, "_main", outcome)
        return cli.main()

    assert run(lambda: 0) == 0 and seen == ["score"]
    seen.clear()
    assert run(lambda: 1) == 1 and seen == []

    def exits():
        raise SystemExit(3)

    with pytest.raises(SystemExit):
        run(exits)
    assert seen == []

    def breaks():
        raise RuntimeError("traceback")

    with pytest.raises(RuntimeError):
        run(breaks)
    assert seen == []

    def exits_clean():
        raise SystemExit(0)

    with pytest.raises(SystemExit):
        run(exits_clean)
    assert seen == ["score"]


@pytest.mark.parametrize(
    "other",
    ["trends", "pr_comment", "check_criteria", "propose_fixtures", "demo", "compare_prompts"],
)
def test_commands_that_borrow_tasks_get_no_link(other):
    assert sl.stage_for(_args(tasks="X", **{other: True})) is None


def test_every_reachable_tag_is_a_fixed_plain_word(monkeypatch):
    import itertools
    import re

    tags = set()
    for kinds, exhaustive, changed in itertools.product(
        [None, "all", "none"], [False, True], [None, "main"]
    ):
        tags.add(
            sl.stage_for(
                _args(
                    score_code="x.py",
                    score_kinds=kinds,
                    score_exhaustive=exhaustive,
                    changed_since=changed,
                )
            )
        )
    tags |= {
        sl.stage_for(_args(bad_inputs="x.csv")),
        sl.stage_for(_args(scaffold="x.py")),
        sl.stage_for(_args(tasks="X")),
    }
    assert tags and all(re.fullmatch(r"[a-z]+(-[a-z]+)*", tag) for tag in tags), tags


@pytest.mark.parametrize(
    "name", ["CI", "GITHUB_ACTIONS", "BUILD_NUMBER", "TF_BUILD", sl.OFF_ENV, sl.CHILD_ENV]
)
def test_each_quiet_variable_silences_the_line(name):
    assert sl.announce("score", Tty(), {name: "1"}) is None


def test_the_line_goes_to_the_stream_it_is_given_and_never_to_stdout(capsys):
    stream = Tty()
    assert sl.announce("score", stream, {}) is not None
    assert "Was this useful?" in stream.getvalue()
    assert capsys.readouterr().out == ""


def test_a_stream_that_cannot_be_written_to_does_not_raise():
    class Broken(Tty):
        def write(self, text):
            raise BrokenPipeError

    assert sl.announce("score", Broken(), {}) is None


def test_qikly_s_own_child_processes_are_told_to_stay_quiet(monkeypatch):
    from qikly.orchestrator import compare_prompts, run_all

    assert run_all._subprocess_env()["QIKLY_NO_LINKS"] == "1"
    captured = {}
    monkeypatch.setattr(
        compare_prompts.subprocess, "run", lambda cmd, env=None, **k: captured.update(env=env)
    )
    compare_prompts._spawn("TASK", "on")
    assert captured["env"]["QIKLY_NO_LINKS"] == "1"
