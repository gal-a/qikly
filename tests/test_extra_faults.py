# -*- coding: utf-8 -*-
"""
`--extra-faults FILE`: faults a person or their agent wrote, scored apart.

What matters here: a fault can change only a scored file, a line that cannot be
planted is named rather than dropped, and the built-in score is the same with
the file or without it.
"""

import json
import os
import subprocess
import sys

import pytest

from qikly import extra_faults

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")

CODE = """def price(days, rate):
    # the first thirty days are charged in full
    if days > 30:
        return 30 * rate
    return days * rate


def label(days):
    return "long" if days > 30 else "short"


def fee(rate):
    return rate  # qikly: skip
"""

TESTS = """from pricing import label, price


def test_price():
    assert price(10, 2) == 20
    assert price(40, 2) == 60


def test_label():
    assert label(40) == "long"
"""


def fault(original, replacement, why="because", file="pricing.py"):
    return {"file": file, "original": original, "replacement": replacement, "why": why}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pricing.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "test_pricing.py").write_text(TESTS, encoding="utf-8")
    return tmp_path


def write(folder, lines):
    path = folder / "faults.jsonl"
    text = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def planned(folder, lines):
    files = [(str(folder / "pricing.py"), "pricing.py")]
    return extra_faults.candidates(extra_faults.load(write(folder, lines)), files, str(folder))


@pytest.mark.parametrize(
    "line, reason",
    [
        ("not json", "is not one JSON object"),
        ("[1, 2]", "is not a JSON object"),
        ({"file": "pricing.py", "original": "days"}, "needs text for: replacement, why"),
        (fault("", "x"), "empty original"),
        (fault("days > 31", "days > 1"), "not in the file"),
        (fault("days > 30", "days >= 30"), "found 2 times"),
        (fault("return days * rate", "return days *"), "does not compile"),
        (fault("in full", "in part"), "only comments or layout"),
        (fault("return days * rate", "return days  *  rate"), "only comments or layout"),
        (fault("return rate  # qikly", "return 0  # qikly"), "marked to skip"),
        (fault("def test_price", "def other", file="test_pricing.py"), "not a file being scored"),
        (fault("x", "y", file="../outside.py"), "not a file being scored"),
    ],
)
def test_a_line_that_cannot_be_planted_says_why(project, line, reason):
    planted, refused = planned(project, [line])
    assert planted == []
    assert len(refused) == 1 and refused[0][0] == 1 and reason in refused[0][1]


def test_a_repeated_fault_is_refused_once_and_the_first_is_kept(project):
    same = fault("return days * rate", "return days + rate")
    planted, refused = planned(project, [same, "", same])
    assert len(planted) == 1
    assert refused == [(3, "repeats an earlier fault")]


def test_the_original_may_span_lines_and_windows_line_ends(project):
    planted, refused = planned(
        project,
        [
            fault(
                "if days > 30:\r\n        return 30 * rate", "if days > 30:\r\n        return rate"
            )
        ],
    )
    assert refused == [] and len(planted) == 1
    assert "return rate\n    return days * rate" in planted[0][4]
    assert planted[0][5]["line"] == 3


def test_overlapping_matches_are_not_one_match(project):
    (project / "pricing.py").write_text('NAME = "aaa"\n', encoding="utf-8")
    planted, refused = planned(project, [fault("aa", "xa")])
    assert planted == [] and "found 2 times" in refused[0][1]


def test_a_leading_newline_does_not_move_the_line_number(project):
    planted, refused = planned(project, [fault("\n    return days * rate", "\n    return rate")])
    assert refused == [] and planted[0][5]["line"] == 5


def test_nothing_past_the_limit_is_planted(project, monkeypatch):
    monkeypatch.setattr(extra_faults, "LIMIT", 1)
    planted, refused = planned(
        project,
        [fault("return days * rate", "return rate"), fault("return 30 * rate", "return rate")],
    )
    assert len(planted) == 1 and "past the limit" in refused[0][1]


def test_the_reason_given_cannot_break_the_report(project):
    planted, _ = planned(
        project,
        [fault("return days * rate", "return rate", why="a`b\n\n## <!-- x --> c" + "z" * 400)],
    )
    why = planted[0][5]["why"]
    assert "\n" not in why and "`" not in why and "<" not in why and len(why) <= 200


@pytest.mark.parametrize("content", [None, "", "\n  \n"])
def test_a_missing_or_empty_file_stops_before_anything(tmp_path, content):
    path = tmp_path / "faults.jsonl"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(extra_faults.ExtraFaultsError):
        extra_faults.load(path)


def qikly(folder, *args):
    env = dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, "-m", "qikly.cli", *args],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )


def report(folder):
    found = sorted((folder / "qikly-suite-score").glob("*.md"), key=os.path.getmtime)
    return found[-1].read_text(encoding="utf-8")


SCORE = ("--score", "pricing.py", "--with-tests", "test_pricing.py", "--score-workers", "2")


def test_scored_apart_and_the_built_in_score_does_not_move(project):
    plain = qikly(project, *SCORE)
    assert plain.returncode == 0, plain.stdout + plain.stderr
    before = next(line for line in plain.stdout.splitlines() if "planted fault" in line)

    write(
        project,
        [
            fault("return days * rate", "return rate", why="forgets the days"),
            fault(
                "return 30 * rate", "return 30 * rate if rate else 1", why="a zero rate costs one"
            ),
            fault("def label(days):", "def label(days, extra):", why="needs a second argument"),
            fault(
                "def price(days, rate):", "def price(days, rate=missing):", why="breaks the import"
            ),
            "nonsense",
        ],
    )
    done = qikly(project, *SCORE, "--extra-faults", "faults.jsonl")
    assert done.returncode == 0, done.stdout + done.stderr
    assert before in done.stdout
    assert "Your extra faults: 3 of 4 caught, 1 missed." in done.stdout
    assert "1 of the caught stopped the tests from loading" in done.stdout
    assert "line 5 of the faults file is not one JSON object" in done.stdout
    text = report(project)
    assert "## Your extra faults" in text and "a zero rate costs one" in text
    assert (project / "pricing.py").read_text(encoding="utf-8") == CODE


def test_it_still_runs_when_there_is_nothing_built_in_to_change(tmp_path):
    (tmp_path / "pricing.py").write_text("def name(a, b):\n    return a\n", encoding="utf-8")
    (tmp_path / "test_pricing.py").write_text(
        "from pricing import name\n\n\ndef test_name():\n    assert name('x', 'y') == 'x'\n",
        encoding="utf-8",
    )
    write(tmp_path, [fault("return a", "return b", why="the wrong variable")])
    done = qikly(tmp_path, *SCORE, "--extra-faults", "faults.jsonl")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Your extra faults: 1 of 1 caught, 0 missed." in done.stdout


def test_a_file_with_nothing_plantable_fails_the_command(project):
    write(project, ["nonsense"])
    done = qikly(project, *SCORE, "--extra-faults", "faults.jsonl")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "None of the faults in --extra-faults could be planted." in done.stderr
    assert "line 1 of the faults file is not one JSON object" in done.stdout
    # Said before anything runs, so a typo does not cost a whole run.
    assert not (project / "qikly-suite-score").exists()


def test_json_lists_refusals_even_when_none_can_be_planted(project):
    write(project, ["nonsense"])
    done = qikly(project, *SCORE, "--extra-faults", "faults.jsonl", "--json")
    assert done.returncode == 1
    out = json.loads(done.stdout)
    assert out["status"] == "not_scored"
    assert out["extra"]["refused"] == [[1, "is not one JSON object on one line"]]


def test_json_keeps_extra_misses_out_of_the_gate(tmp_path):
    (tmp_path / "pricing.py").write_text(
        "def price(days):\n    return days + 1\n", encoding="utf-8"
    )
    (tmp_path / "test_pricing.py").write_text(
        "from pricing import price\n\ndef test_price():\n    assert price(2) == 3\n",
        encoding="utf-8",
    )
    write(tmp_path, [fault("days + 1", "3", why="constant price"), "nonsense"])
    done = qikly(tmp_path, *SCORE, "--extra-faults", "faults.jsonl", "--json", "--max-missed", "0")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "scored" and out["missed"] == 0
    assert out["caught"] == out["planted"] > 0
    assert "built-in fault" in out["comment"]
    assert "## Built-in faults" in report(tmp_path)
    assert out["extra"]["missed"][0]["why"] == "constant price"
    assert out["extra"]["refused"][0][0] == 2
    assert "--extra-faults faults.jsonl" in out["command"]
    assert "Your extra faults: 0 of 1 caught, 1 missed." in out["comment"]


@pytest.mark.parametrize(
    "args, said",
    [
        (("--extra-faults", "faults.jsonl"), "--score"),
        ((*SCORE, "--extra-faults", "absent.jsonl"), "could not read"),
    ],
)
def test_uses_that_are_refused_before_anything_runs(project, args, said):
    write(project, [fault("return days * rate", "return rate")])
    done = qikly(project, *args)
    assert done.returncode == 2, done.stdout + done.stderr
    assert said in done.stderr
    assert not (project / "qikly-suite-score").exists()
