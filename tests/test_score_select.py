# -*- coding: utf-8 -*-
"""
`--score-select` must give the verdicts a normal score gives, only sooner.

It runs the suite once with a recorder, then tries each fault against the
tests that called the function it sits in. The risk is a wrong "missed" for a
fault only an unselected test would have caught, so these pin: the choice made
from a recorded trace, that the verdicts match a normal score on the repository's
own examples, and that the flag is refused where it means nothing.
"""

import os
import shutil
import subprocess
import sys

import pytest

from qikly import mutation_score as ms

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(os.path.dirname(HERE), "docs", "examples")

SOURCE = '''\
"""A module."""

import functools

LIMIT = 10


@functools.lru_cache(maxsize=None)
def cached(x):
    return x + 1


def used(x):
    if x > LIMIT:
        return 1
    return 2


def unused(x):
    return x * 3


def shared_helper(x):
    return x - 1
'''


def _selector(trace):
    return ms.Selector(trace, [("m.py", "m.py")])


def _line_of(text):
    return [n for n, line in enumerate(SOURCE.splitlines(), 1) if text in line][0]


def _pick(trace, text):
    """The node ids picked, or None when every test would run."""
    line = _line_of(text)
    picked = _selector(trace).pick("m.py", SOURCE, (line, line))
    return None if picked is None else picked[0]


def _recorded(line):
    """Where the watching run sees a line: the marker's lines come first."""
    at = ms._marker_line(SOURCE)
    return line if line <= at else line + len(ms.MARKER.splitlines())


TRACE = {
    "order": ["t::a", "t::b", "t::c"],
    "per_test": {
        "t::a": [["m.py", _recorded(_line_of("def used"))]],
        "t::b": [["m.py", _recorded(_line_of("def used"))]],
    },
    "shared": [["m.py", _recorded(_line_of("def shared_helper"))]],
    "opaque": [],
    "where": {"t::a": "t.py", "t::b": "t.py", "t::c": "t.py"},
}


def test_a_fault_is_tried_against_the_tests_that_called_its_function():
    assert _pick(TRACE, "return 1") == ["t::a", "t::b"]


def test_a_function_no_test_called_is_still_tried_against_every_test():
    """No false 'missed': a miss always comes from a real run."""
    assert _pick(TRACE, "return x * 3") is None


def test_a_test_that_cannot_be_seen_is_always_run():
    trace = dict(TRACE, opaque=["t::c"])
    assert _pick(trace, "return 1") == ["t::a", "t::b", "t::c"]


def test_code_that_ran_for_every_test_is_tried_against_every_test():
    assert _pick(TRACE, "return x - 1") is None


def test_module_level_code_is_tried_against_every_test():
    assert _pick(TRACE, "LIMIT = 10") is None


def test_a_cached_function_is_tried_against_every_test():
    """An earlier test's call may have filled the cache a later test reads."""
    trace = dict(TRACE, per_test={"t::b": [["m.py", _recorded(_line_of("@functools.lru_cache"))]]})
    assert _pick(trace, "return x + 1") is None


DECORATED = """def traced(f):
    return f


@traced
@traced
def used(x):
    return x + 1
"""


def test_a_decorated_function_is_found_by_its_first_decorator_line():
    at = ms._marker_line(DECORATED)
    first = 5 if 5 <= at else 5 + len(ms.MARKER.splitlines())
    trace = dict(TRACE, per_test={"t::b": [["m.py", first]]})
    line = 8
    picked = ms.Selector(trace, [("m.py", "m.py")]).pick("m.py", DECORATED, (line, line))
    assert picked is not None and picked[0] == ["t::b"]


def test_a_lambda_sharing_the_line_is_not_decided_here():
    source = (
        "def f(x, cb=None):"
        + chr(10)
        + "    return (x * 2) if cb is None else cb(lambda y: y)"
        + chr(10)
    )
    trace = dict(TRACE, per_test={"t::a": [["m.py", 1]]})
    assert ms.Selector(trace, [("m.py", "m.py")]).pick("m.py", source, (2, 2)) is None


def test_nothing_is_picked_without_a_trace():
    assert _selector({}).pick("m.py", SOURCE, (1, 1)) is None


def _example(tmp_path, name):
    where = str(tmp_path / name)
    shutil.copytree(
        os.path.join(EXAMPLES, name), where, ignore=shutil.ignore_patterns("__pycache__")
    )
    return where


def _verdicts(result):
    def rows(items):
        return sorted((i["file"], i["family"], i["change"]) for i in items)

    return (rows(result["caught"]), rows(result["missed"]), result["unscorable"])


@pytest.mark.parametrize("name,code", [("pricing", "pricing.py"), ("shop_folder", "shop")])
@pytest.mark.parametrize("workers", [1, 2])
def test_the_verdicts_match_a_normal_score(tmp_path, name, code, workers):
    where = _example(tmp_path, name)
    target = ms.from_paths(os.path.join(where, code), os.path.join(where, "tests"))
    normal = ms.score(target, mutants=12, seed=1, workers=workers)
    picked = ms.score(target, mutants=12, seed=1, workers=workers, select=True)
    assert normal["total"] >= 5
    assert _verdicts(picked) == _verdicts(normal)
    assert picked["selected"] is True and picked["ran_fewer_tests"] > 0


def test_a_normal_score_says_it_did_not_select(tmp_path):
    where = _example(tmp_path, "pricing")
    target = ms.from_paths(os.path.join(where, "pricing.py"), os.path.join(where, "tests"))
    result = ms.score(target, mutants=4, seed=1, workers=1)
    assert result["selected"] is False and result["ran_fewer_tests"] == 0


def test_a_fault_a_test_in_another_file_can_see_is_still_caught(tmp_path):
    """A subprocess runs the code out of sight of the recorder, so that test is always run."""
    root = str(tmp_path)
    os.makedirs(os.path.join(root, "tests"))
    with open(os.path.join(root, "calc.py"), "w", encoding="utf-8") as handle:
        handle.write("def double(x):\n    return x * 2\n")
    with open(os.path.join(root, "tests", "test_cli.py"), "w", encoding="utf-8") as handle:
        handle.write(
            "import subprocess, sys"
            + chr(10) * 3
            + "def test_it_imports():"
            + chr(10)
            + "    import calc"
            + chr(10) * 3
            + "def test_double():"
            + chr(10)
            + "    code = 'from calc import double; print(double(4))'"
            + chr(10)
            + "    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)"
            + chr(10)
            + "    assert out.stdout.strip() == '8'"
            + chr(10)
        )
    target = ms.from_paths(os.path.join(root, "calc.py"), os.path.join(root, "tests"))
    normal = ms.score(target, mutants=4, seed=0, workers=1)
    picked = ms.score(target, mutants=4, seed=0, workers=1, select=True)
    assert normal["caught"], "the subprocess test catches the fault"
    assert _verdicts(picked) == _verdicts(normal)


def test_the_flag_needs_score(tmp_path):
    done = subprocess.run(
        [sys.executable, "-m", "qikly", "--score-select"],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
        env=dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(HERE), "src")),
    )
    assert done.returncode == 2
    assert "--score-select" in done.stderr and "--score" in done.stderr


def test_a_function_with_no_recorded_caller_runs_every_test_not_just_the_opaque_ones():
    trace = dict(TRACE, opaque=["t::c"])
    assert _pick(trace, "return x * 3") is None


def test_the_recorder_sees_a_file_in_a_sub_folder(tmp_path):
    """Windows turns / into a backslash when it normalises a path: the key must still match."""

    root = str(tmp_path)
    os.makedirs(os.path.join(root, "pkg"))
    os.makedirs(os.path.join(root, "tests"))
    with open(os.path.join(root, "pkg", "calc.py"), "w", encoding="utf-8") as handle:
        handle.write("def double(x):\n    return x * 2\n")
    with open(os.path.join(root, "pkg", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write("")
    with open(os.path.join(root, "tests", "test_calc.py"), "w", encoding="utf-8") as handle:
        handle.write("from pkg.calc import double\n\n\ndef test_it():\n    assert double(4) == 8\n")
    target = ms.from_paths(os.path.join(root, "pkg", "calc.py"), os.path.join(root, "tests"))
    work = os.path.join(root, "_ws")
    shutil.copytree(root, work, ignore=shutil.ignore_patterns("_ws"))
    trace = {}
    assert ms._unreached(work, target, ms._suite_env(work, target), trace) == []
    assert trace["per_test"], "nothing was recorded for a file in a sub-folder"


def test_a_pass_among_the_chosen_tests_is_checked_against_the_whole_suite(monkeypatch):
    """A miss is never decided from a subset: the chosen tests may not be the ones that notice."""
    calls = []

    def verdict(workspace, target, env=None, **kwargs):
        calls.append("subset" if kwargs.get("only_files") else "whole")
        return "pass" if kwargs.get("only_files") else "fail"

    monkeypatch.setattr(ms, "_suite_verdict", verdict)
    result = ms._selected_verdict(".", None, {}, 5, (["t::a"], ["t.py"]))
    assert calls == ["subset", "whole"] and result == "fail"


def test_a_failure_among_the_chosen_tests_is_a_caught_fault_without_a_full_run(monkeypatch):
    calls = []

    def verdict(workspace, target, env=None, **kwargs):
        calls.append("subset" if kwargs.get("only_files") else "whole")
        return "fail"

    monkeypatch.setattr(ms, "_suite_verdict", verdict)
    assert ms._selected_verdict(".", None, {}, 5, (["t::a"], ["t.py"])) == "fail"
    assert calls == ["subset"]


def test_a_chosen_set_that_fails_on_untouched_code_is_not_trusted(monkeypatch):
    """Tests that only pass after others would read as a caught fault for every fault."""
    ms._SUBSET_PASSES.clear()
    asked = []

    def run(workspace, target, env, fault_timeout, picked):
        asked.append(picked[0])
        return "fail"

    monkeypatch.setattr(ms, "_selected_run", run)
    target = ms.Target("a.py", [("a.py", "a.py")], ["tests"], "root")
    assert ms._subset_passes(".", target, {}, 5, (["t::a"], ["t.py"])) is False
    assert ms._subset_passes(".", target, {}, 5, (["t::a"], ["t.py"])) is False
    assert asked == [["t::a"]], "asked once per chosen set"
    ms._SUBSET_PASSES.clear()
