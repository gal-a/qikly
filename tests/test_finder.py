# -*- coding: utf-8 -*-
"""
`--find-candidates`: one report from pytest and --bad-inputs, candidates grouped by edit.

These pin what a reader relies on: an edit is described by what was done, where
in the input and what kind of characters (so thirty control characters added at
the end are one group), the exit code says whether the run worked and never what
it found, nothing is called a bug, and the flag runs on its own. No model, no network.
"""

import os
import sys
import textwrap

import pytest

from qikly import cli, finder


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return str(path)


# --------------------------------------------------------------------------
# What kind of edit was it
# --------------------------------------------------------------------------

SEED = '{"answer": "Paris", "confidence": 0.9}'


@pytest.mark.parametrize(
    "edited, expected",
    [
        (SEED + "\x00", ("insert", "end", "control")),
        (SEED + "\x1f", ("insert", "end", "control")),
        (SEED + "}", ("insert", "end", "punctuation")),  # a doubled closing brace
        ("{" + SEED, ("insert", "start", "punctuation")),  # a doubled opening brace
        (SEED + "7", ("insert", "end", "digit")),
        (SEED + " ", ("insert", "end", "whitespace")),
        (SEED + "\u00e9", ("insert", "end", "non-ASCII")),
        (SEED.replace("Paris", "Pa\x00ris"), ("insert", "inside", "control")),
        (SEED[:-1], ("delete", "end", "punctuation")),
        (SEED[1:], ("delete", "start", "punctuation")),
        (SEED.replace("0.9", "0.x"), ("replace", "inside", "letter")),
        ("x" + SEED[1:], ("replace", "start", "letter")),
        ("not the seed", ("replace", "whole", "mixed")),
    ],
)
def test_classify_edit_names_the_operation_the_position_and_the_characters(edited, expected):
    assert finder.classify_edit(SEED, edited) == expected


def test_a_repeated_character_is_grouped_by_the_edge_it_can_be_read_as():
    # `}}` at the end could be read as a brace inserted before or after the last
    # one: both give the same text, and the edge is what a reader sees.
    assert finder.classify_edit("a}", "a}}")[1] == "end"
    assert finder.classify_edit("{a", "{{a")[1] == "start"


def test_every_control_character_at_the_end_is_one_group():
    keys = {
        finder.classify_edit(SEED, SEED + chr(c))
        for c in list(range(0, 9)) + [11, 12] + list(range(14, 32))
    }
    assert keys == {("insert", "end", "control")}


# --------------------------------------------------------------------------
# Grouping
# --------------------------------------------------------------------------


def _result(variants, target, reference, seeds=(SEED,)):
    return {
        "items": [{"name": "control at end"}, {"name": "duplicate }", "expected": "reject"}],
        "variants": variants,
        "target_status": target,
        "reference_status": reference,
        "seed_texts": list(seeds),
        "seeds": len(seeds),
        "target": "bwrap:parse",
        "reference": "ref:strict",
        "results_path": "results.jsonl",
    }


def test_candidates_are_the_rows_the_reference_rejects_and_the_target_accepts():
    variants = [
        {"seed": 0, "text": SEED + "\x00", "entries": [0]},
        {"seed": 0, "text": SEED + "\x01", "entries": [0]},
        {"seed": 0, "text": SEED + "}", "entries": [1]},
        {"seed": 0, "text": SEED.replace("Paris", "Pa\x00ris"), "entries": [0]},
        {"seed": 0, "text": SEED[:-1], "entries": [0]},
    ]
    target = ["accepted", "accepted", "accepted", "rejected", "accepted"]
    reference = ["rejected", "rejected", "rejected", "rejected", "accepted"]
    groups = finder.group_candidates(_result(variants, target, reference))
    assert [(g["key"], len(g["rows"])) for g in groups] == [
        (("insert", "end", "control"), 2),
        (("insert", "end", "punctuation"), 1),
    ]
    assert groups[0]["families"] == ["control at end"]


def test_there_are_no_candidates_without_a_reference():
    variants = [{"seed": 0, "text": SEED + "\x00", "entries": [0]}]
    assert finder.group_candidates(_result(variants, ["accepted"], None)) == []
    lines = finder.format_bad_inputs(_result(variants, ["accepted"], None), [], [])
    assert any("No reference was given" in line for line in lines)
    assert not any("candidate rows" in line for line in lines)


def test_the_report_says_candidates_and_never_a_bug_or_a_cause():
    variants = [{"seed": 0, "text": SEED + "\x00", "entries": [0]}]
    result = _result(variants, ["accepted"], ["rejected"])
    groups = finder.group_candidates(result)
    lines = finder.format_bad_inputs(result, groups, ["/tmp/group_1_example.txt"])
    text = "\n".join(lines) + "\n" + finder.NOTE
    assert "insert at the end, control characters: 1 candidate rows" in text
    assert "candidates, not bugs" in text
    assert "you found a bug" not in text.lower()


def test_the_reproduce_commands_call_the_target_and_the_reference_on_the_example():
    cmd = finder._call_snippet("pkg.mod:parse", "C:\\tmp\\one.txt")
    assert cmd.startswith('python -c "') and "import_module('pkg.mod')" in cmd and "'parse'" in cmd
    assert "one.txt" in cmd
    cmd = finder._call_snippet("my_file.py:check", "/tmp/one.txt")
    assert "run_path('my_file.py')['check']" in cmd


# --------------------------------------------------------------------------
# pytest
# --------------------------------------------------------------------------


def _project(tmp_path, tests):
    (tmp_path / "test_it.py").write_text(textwrap.dedent(tests), encoding="utf-8")
    return str(tmp_path)


def test_pytest_failures_are_listed_with_a_command_to_run_each(tmp_path):
    root = _project(
        tmp_path,
        """
        def test_ok():
            assert True

        def test_broken():
            assert 1 == 2, "one is not two"
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    assert info["ran"] and info["counts"]["failures"] == 1
    text = "\n".join(finder.format_pytest(info))
    assert "1 passed, 1 failed" in text
    assert "FAILED" in text and "test_broken" in text
    assert "python -m pytest test_it.py::test_broken" in text


def test_a_project_with_no_tests_says_so(tmp_path):
    info = finder.run_pytest(str(tmp_path), timeout=120)
    assert info["ran"] and info.get("no_tests")
    assert "no tests were collected" in "\n".join(finder.format_pytest(info))


def test_pytest_that_cannot_run_is_reported_and_is_not_a_finding(tmp_path):
    info = finder.run_pytest(str(tmp_path / "missing"), timeout=120)
    assert not info["ran"]
    assert "pytest did not run" in "\n".join(finder.format_pytest(info))


# --------------------------------------------------------------------------
# The command: exit codes and what it refuses
# --------------------------------------------------------------------------


def _run(monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["qikly", *argv])
    status = cli.main()
    return status, capsys.readouterr()


def _check_project(tmp_path):
    _write(
        tmp_path / "lenient.py",
        "def parse(text):\n    if not text.strip().startswith('{'):\n        raise ValueError('no')\n",
    )
    _write(
        tmp_path / "strict.py",
        "import json\n\ndef check(text):\n    json.loads(text)\n",
    )
    os.makedirs(tmp_path / "seeds", exist_ok=True)
    _write(tmp_path / "seeds" / "one.json", '{"a": 1}')
    _write(tmp_path / "test_it.py", "def test_broken():\n    assert False\n")


def test_the_exit_code_is_zero_whether_or_not_tests_fail_and_candidates_exist(
    tmp_path, monkeypatch, capsys
):
    _check_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.syspath_prepend(str(tmp_path))
    status, out = _run(
        monkeypatch,
        capsys,
        "--find-candidates",
        ".",
        "target=lenient:parse",
        "seeds=seeds",
        "reference=strict:check",
    )
    text = out.out
    assert status == 0, out.err
    assert "pytest: 0 passed, 1 failed" in text
    assert "candidate rows" in text and "groups" in text
    assert "candidates, not bugs" in text


def test_a_run_that_cannot_be_checked_exits_one(tmp_path, monkeypatch, capsys):
    _check_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    status, out = _run(
        monkeypatch,
        capsys,
        "--find-candidates",
        ".",
        "target=lenient:parse",
        "seeds=not_a_folder",
    )
    assert status == 1


def test_wrong_words_exit_two_and_it_cannot_be_combined(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    status, out = _run(monkeypatch, capsys, "--find-candidates", "target=only")
    assert status == 2
    status, out = _run(monkeypatch, capsys, "--find-candidates", "--score", "x.py")
    assert status == 2 and "cannot be combined with" in out.err
