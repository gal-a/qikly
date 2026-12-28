# -*- coding: utf-8 -*-
"""
`--score-recheck`: a catch that does not repeat is not counted as caught.

Each case builds a small project in tmp_path and runs the real scoring path. A
flake is made by a test that fails only the first time it sees a given version
of calc.py: a flag file named after the source's hash records that it has.
"""

import os
import subprocess
import sys

from qikly import mutation_score as ms
from qikly import score_output
from qikly.score_questions import split_change

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
EXAMPLES = os.path.join(os.path.dirname(HERE), "docs", "examples", "pricing")

ORIGINAL = "def bump(x):\n    return x + 1\n\n\ndef twice(x):\n    return x * 2\n"

# bump() faults fail once and then pass; twice() faults fail every time.
MIXED = """
import hashlib
import os

from calc import bump, twice

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, "..", "calc.py"), encoding="utf-8").read()


def _first_time():
    flag = os.path.join(os.environ["QIKLY_FLAKE_DIR"], hashlib.md5(SOURCE.encode()).hexdigest())
    if os.path.exists(flag):
        return False
    open(flag, "w").close()
    return True


def test_bump():
    if bump(1) != 2 and _first_time():
        assert False, "fails once"


def test_twice():
    assert twice(4) == 8
"""

# Every fault fails once and then passes.
ALL_FLAKY = """
import hashlib
import os

from calc import bump, twice

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, "..", "calc.py"), encoding="utf-8").read()
ORIGINAL = %(original)r


def test_everything():
    if SOURCE == ORIGINAL:
        return
    flag = os.path.join(os.environ["QIKLY_FLAKE_DIR"], hashlib.md5(SOURCE.encode()).hexdigest())
    if not os.path.exists(flag):
        open(flag, "w").close()
        assert False, "fails once"
"""

# Fails on a fault only when an earlier test has run, so alone it passes.
ORDER_DEPENDENT = """
from calc import bump

STATE = {}


def test_first():
    STATE["ran"] = True


def test_second():
    if STATE.get("ran"):
        assert bump(1) == 2
"""

STRONG = (
    "from calc import bump, twice\n\n\n"
    "def test_bump():\n    assert bump(1) == 2\n    assert bump(5) == 6\n\n\n"
    "def test_twice():\n    assert twice(4) == 8\n"
)


def _score(target, **kw):
    return ms.score(target, mutants=20, seed=1, workers=1, **kw)


def _fresh(tmp_path, monkeypatch, tests, name):
    """A project in its own folder, with its own folder of flake flags."""
    root = tmp_path / name
    root.mkdir()
    flags = root / "flags"
    flags.mkdir()
    monkeypatch.setenv("QIKLY_FLAKE_DIR", str(flags))
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    (root / "calc.py").write_text(ORIGINAL, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(tests, encoding="utf-8")
    return ms.from_paths(str(root / "calc.py"), str(root / "tests"))


def test_without_the_flag_a_flaky_catch_counts_as_caught(tmp_path, monkeypatch):
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "plain"))
    assert result["unstable"] == [] and result["recheck"] is False
    assert len(result["caught"]) + len(result["missed"]) == result["attempted"]


def test_with_the_flag_a_catch_that_does_not_repeat_is_unstable(tmp_path, monkeypatch):
    without = _score(_fresh(tmp_path, monkeypatch, MIXED, "plain"))
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "rechecked"), recheck=True)
    assert result["recheck"] is True
    assert result["unstable"], "the bump() faults failed once and then passed"
    # The twice() faults fail every time, so they stay caught.
    assert result["caught"]
    # Nothing moves into the missed list, and nothing is lost.
    assert len(result["missed"]) == len(without["missed"])
    assert (
        len(result["caught"]) + len(result["missed"]) + len(result["unstable"])
        == result["attempted"]
        == without["attempted"]
    )
    assert len(result["caught"]) == len(without["caught"]) - len(result["unstable"])
    assert result["total"] == len(result["caught"]) + len(result["missed"])


def test_a_deterministic_catch_stays_caught_and_nothing_is_dropped(tmp_path):
    plain = _score(_strong(tmp_path, "a"))
    again = _score(_strong(tmp_path, "b"), recheck=True)
    assert again["unstable"] == []
    assert len(again["caught"]) == len(plain["caught"])
    assert len(again["missed"]) == len(plain["missed"])


def _strong(tmp_path, name):
    root = tmp_path / name
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    (root / "calc.py").write_text(ORIGINAL, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(STRONG, encoding="utf-8")
    return ms.from_paths(str(root / "calc.py"), str(root / "tests"))


def test_a_catch_that_needs_the_tests_before_it_stays_caught(tmp_path):
    # Alone, test_second passes on the broken code. In order it fails every time.
    root = tmp_path / "ordered"
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    (root / "calc.py").write_text(ORIGINAL, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(ORDER_DEPENDENT, encoding="utf-8")
    target = ms.from_paths(str(root / "calc.py"), str(root / "tests"))
    plain = _score(target)
    again = _score(target, recheck=True)
    assert plain["caught"], "the bump() faults fail test_second in order"
    assert again["unstable"] == []
    assert len(again["caught"]) == len(plain["caught"])


def test_when_every_catch_is_unstable_nothing_is_scored(tmp_path, monkeypatch):
    tests = ALL_FLAKY % {"original": ORIGINAL}
    result = _score(_fresh(tmp_path, monkeypatch, tests, "all"), recheck=True)
    assert result["total"] == 0 and result["missed"] == []
    assert len(result["unstable"]) == result["attempted"] > 0
    record = {"result": result, "command": "qikly --score calc.py --score-recheck"}
    assert score_output.measured(record) is False
    document = score_output.build(record, 0, None, None, str(tmp_path))
    assert document["status"] == "not_scored"
    assert "repeat" in document["reason"]
    assert document["exit_code"] == 0
    # The bound has nothing to say: every planted fault is counted as missed.
    assert ms.missed_share(result) is None and ms.escape_rate(result) is None


def test_the_numbers_in_the_json_add_up(tmp_path, monkeypatch):
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "json"), recheck=True)
    document = score_output.build({"result": result}, 0, None, None, str(tmp_path))
    assert document["status"] == "scored"
    assert document["unstable"] == len(result["unstable"]) > 0
    assert document["recheck"] is True
    assert document["planted"] == document["caught"] + document["missed"] + document["unstable"]
    assert "did not repeat" in document["comment"]
    # The comment headline counts the faults that have a verdict.
    verdicts = document["planted"] - document["unstable"]
    if document["missed"]:
        assert f"missed {document['missed']} of {verdicts} planted fault" in document["comment"]
    else:
        assert f"noticed {verdicts} of {document['planted']} planted faults" in document["comment"]


def test_an_unstable_catch_names_its_fault_and_the_test_that_failed_once(tmp_path, monkeypatch):
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "named"), recheck=True)
    assert result["unstable"]
    for item in result["unstable"]:
        assert item["file"] == "calc.py" and item["change"] and item["family"]
        assert item["test"].endswith("test_calc.py::test_bump")


def test_the_json_lists_each_unstable_catch(tmp_path, monkeypatch):
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "listed"), recheck=True)
    document = score_output.build({"result": result}, 0, None, None, str(tmp_path))
    listed = document["unstable_catches"]
    assert len(listed) == document["unstable"] > 0
    for entry in listed:
        assert set(entry) == {"file", "line", "change", "family", "test"}
        assert entry["file"].endswith("calc.py") and isinstance(entry["line"], int)
        assert entry["test"].endswith("test_calc.py::test_bump")
    # The count and the list are the same catches.
    assert [e["change"] for e in listed] == [
        split_change(item["change"])[0] for item in result["unstable"]
    ]


def test_the_json_list_is_empty_without_the_flag_and_when_every_catch_repeats(
    tmp_path, monkeypatch
):
    plain = _score(_fresh(tmp_path, monkeypatch, MIXED, "plain"))
    assert (
        score_output.build({"result": plain}, 0, None, None, str(tmp_path))["unstable_catches"]
        == []
    )
    again = _score(_strong(tmp_path, "steady"), recheck=True)
    document = score_output.build({"result": again}, 0, None, None, str(tmp_path))
    assert document["unstable"] == 0 and document["unstable_catches"] == []


def test_the_list_is_there_when_every_catch_was_unstable(tmp_path, monkeypatch):
    tests = ALL_FLAKY % {"original": ORIGINAL}
    result = _score(_fresh(tmp_path, monkeypatch, tests, "all-listed"), recheck=True)
    document = score_output.build(
        {"result": result, "command": "qikly --score calc.py --score-recheck"},
        0,
        None,
        None,
        str(tmp_path),
    )
    assert document["status"] == "not_scored"
    assert len(document["unstable_catches"]) == document["unstable"] > 0
    assert all(e["test"].endswith("::test_everything") for e in document["unstable_catches"])


def test_the_report_names_each_catch_that_did_not_repeat(tmp_path, monkeypatch):
    result = _score(_fresh(tmp_path, monkeypatch, MIXED, "report"), recheck=True)
    text = ms.render(result, [])
    assert "## Catches that did not repeat" in text
    assert text.count("failed once in `") == len(result["unstable"]) > 0
    assert all(item["change"] in text for item in result["unstable"])
    plain = _score(_fresh(tmp_path, monkeypatch, MIXED, "report-plain"))
    assert "Catches that did not repeat" not in ms.render(plain, [])


def test_a_catch_with_no_known_test_is_still_listed(tmp_path):
    item = {"file": "calc.py", "change": "+ became -, line 2", "family": "operator"}
    assert ms.unstable_line(item) == "`calc.py`: + became -, line 2 (operator)"
    assert "failed once in" in ms.unstable_line({**item, "test": "tests/t.py::test_a"})
    result = {
        "task": "calc.py",
        "total": 0,
        "attempted": 1,
        "caught": [],
        "missed": [],
        "unstable": [item],
        "recheck": True,
        "baseline": True,
    }
    document = score_output.build({"result": result}, 0, None, None, str(tmp_path))
    assert document["unstable_catches"][0]["test"] is None
    assert document["unstable_catches"][0]["line"] == 2
    assert "failed once in" not in ms.render(result, [])


def _synthetic(missed, unstable, total, attempted, sites):
    return {
        "baseline": True,
        "total": total,
        "attempted": attempted,
        "sites": sites,
        "caught": [{}] * (total - missed),
        "missed": [{}] * missed,
        "unstable": [{}] * unstable,
    }


def test_an_unstable_catch_counts_as_missed_in_the_bound():
    from qikly.bounds import hypergeom_upper

    result = _synthetic(missed=3, unstable=2, total=8, attempted=10, sites=50)
    share = ms.missed_share(result)
    assert share["missed"] == 5 and share["planted"] == 10 and share["unstable"] == 2
    assert share["upper"] == hypergeom_upper(5, 10, 50)
    # Never lower than the same run with the unstable catches left as caught.
    plain = ms.missed_share(_synthetic(missed=3, unstable=0, total=10, attempted=10, sites=50))
    assert share["upper"] >= plain["upper"]


def test_escape_rate_says_what_it_counts(tmp_path):
    result = _synthetic(missed=3, unstable=2, total=8, attempted=10, sites=50)
    rate = ms.escape_rate(result)
    assert rate["basis"] == "missed_or_unstable" and rate["unstable"] == 2
    assert rate["rate"] == 0.5
    plain = ms.escape_rate(_synthetic(missed=3, unstable=0, total=10, attempted=10, sites=50))
    assert plain["basis"] == "missed" and plain["rate"] == 0.3


def test_the_bound_is_off_when_faults_are_unaccounted_for():
    # Two faults are in none of the counts and none of the unstable: not the draw.
    result = _synthetic(missed=3, unstable=0, total=8, attempted=10, sites=50)
    assert ms.missed_share(result) is None
    # Every planted fault missed or unstable: the bound would say nothing.
    every = _synthetic(missed=0, unstable=10, total=0, attempted=10, sites=50)
    assert ms.missed_share(every) is None


def test_the_failed_test_is_read_from_the_summary():
    out = "x\nFAILED tests/test_a.py::test_x - AssertionError: no\n1 failed\n"
    assert ms._failed_test_id(out) == "tests/test_a.py::test_x"
    assert ms._failed_test_id("ERROR tests/test_a.py::test_y\n") == "tests/test_a.py::test_y"
    assert ms._failed_test_id("1 passed\n") is None
    assert ms._failed_test_id(None) is None


def test_a_test_id_is_found_from_the_suite_folder_upwards(tmp_path):
    (tmp_path / "pkg" / "tests").mkdir(parents=True)
    (tmp_path / "pkg" / "tests" / "test_a.py").write_text("", encoding="utf-8")
    target = ms.Target("a.py", [], ["pkg/tests"], str(tmp_path))
    found = ms._resolve_test_id(str(tmp_path), target, "test_a.py::test_x[1]")
    assert (
        found
        == os.path.join(os.path.realpath(tmp_path), "pkg", "tests", "test_a.py") + "::test_x[1]"
    )
    assert ms._resolve_test_id(str(tmp_path), target, "nowhere.py::t") is None


def test_the_note_names_the_count_and_the_rule():
    one, two = ms.unstable_note(1), ms.unstable_note(2)
    assert "1 catch did not repeat" in one and "2 catches did not repeat" in two
    assert "counted as missed in any limit" in one
    assert ms.unstable_note(0) == ""
    for text in (one, two):
        assert "—" not in text and "safe" not in text.lower()


def test_the_flag_needs_score():
    done = subprocess.run(
        [sys.executable, "-m", "qikly", "--score-recheck"],
        capture_output=True,
        text=True,
        cwd=EXAMPLES,
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )
    assert done.returncode == 2
    assert "--score-recheck" in done.stderr and "--score" in done.stderr


# Eight fault sites, five planted: a real sample, so the bound is reached.
EIGHT = "".join(f"def f{i}(x):\n    return x + {i}\n\n\n" for i in range(1, 9)).rstrip() + "\n"

SAMPLED = """
import hashlib
import os

from calc import f1, f2

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, "..", "calc.py"), encoding="utf-8").read()


def _first_time():
    flag = os.path.join(os.environ["QIKLY_FLAKE_DIR"], hashlib.md5(SOURCE.encode()).hexdigest())
    if os.path.exists(flag):
        return False
    open(flag, "w").close()
    return True


def test_f1():
    if f1(0) != 1 and _first_time():
        assert False, "fails once"


def test_f2():
    assert f2(0) == 2
"""


def _sampled(tmp_path, monkeypatch, name):
    root = tmp_path / name
    root.mkdir()
    (root / "flags").mkdir()
    monkeypatch.setenv("QIKLY_FLAKE_DIR", str(root / "flags"))
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    (root / "calc.py").write_text(EIGHT, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(SAMPLED, encoding="utf-8")
    return ms.from_paths(str(root / "calc.py"), str(root / "tests"))


def _five(target, workers=1):
    # Seed 0 plants 5 of the 8 sites: f2 caught for good, f1 caught once, three
    # not tested. If the sampler changes, this fails here, not somewhere vague.
    return ms.score(target, mutants=5, seed=0, workers=workers, recheck=True)


def test_a_sample_with_misses_and_an_unstable_catch_still_has_a_bound(tmp_path, monkeypatch):
    result = _five(_sampled(tmp_path, monkeypatch, "sample"))
    assert (len(result["caught"]), len(result["missed"]), len(result["unstable"])) == (1, 3, 1)
    assert result["attempted"] == 5 and result["sites"] == 8
    share = ms.missed_share(result)
    assert share["planted"] == 5 and share["possible"] == 8
    assert share["missed"] == 4 and share["unstable"] == 1
    rate = ms.escape_rate(result)
    assert rate["basis"] == "missed_or_unstable" and rate["rate"] == 0.8
    document = score_output.build({"result": result}, 0, None, None, str(tmp_path))
    assert document["planted"] == 5 and document["missed"] == 3 and document["unstable"] == 1
    assert document["missed_bound"]["unstable"] == 1
    # The missed heading counts the faults that have a verdict, and says the rest.
    assert "missed 3 of 4 planted faults" in document["comment"]
    assert "1 catch that did not repeat is counted as missed here" in document["comment"]
    assert document["comment"].count("did not repeat on a second run") == 1


def test_the_failing_test_is_rerun_alone_and_two_workers_agree(tmp_path, monkeypatch):
    runs = []
    real = ms.subprocess.run

    def spy(command, *args, **kwargs):
        runs.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(ms.subprocess, "run", spy)
    one = _five(_sampled(tmp_path, monkeypatch, "one"))
    alone = [c for c in runs if any("::" in str(a) for a in c)]
    # f2 and f1 each failed a test, so each had that one test rerun by its id.
    assert len(alone) == 2 and all("test_calc.py::" in str(c) for c in alone)
    two = _five(_sampled(tmp_path, monkeypatch, "two"), workers=2)
    for key in ("caught", "missed", "unstable"):
        assert len(one[key]) == len(two[key])
