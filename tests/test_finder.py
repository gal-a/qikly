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


def test_a_repeated_character_that_reaches_both_edges_is_an_edge_not_the_whole_input():
    assert finder.classify_edit("aa", "aaa") == ("insert", "edge", "letter")
    assert finder.classify_edit("aa", "a") == ("delete", "edge", "letter")
    assert finder.classify_edit("ab", "zz")[1] == "whole"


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
        "aborted": False,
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


def test_the_catalog_marker_counts_the_families_it_marks_reject():
    variants = [
        {"seed": 0, "text": SEED + "\x00", "entries": [0]},
        {"seed": 0, "text": SEED + "\x01", "entries": [1]},
    ]
    groups = finder.group_candidates(_result(variants, ["accepted"] * 2, ["rejected"] * 2))
    assert len(groups) == 1 and groups[0]["reject_families"] == 1
    text = "\n".join(
        finder.format_bad_inputs(
            _result(variants, ["accepted"] * 2, ["rejected"] * 2), groups, ["g.py"]
        )
    )
    assert "the catalog says 1 of these 2 families should be rejected" in text


def test_the_report_warns_when_the_reference_rejects_nothing():
    variants = [{"seed": 0, "text": SEED + "\x00", "entries": [0]}]
    result = _result(variants, ["accepted"], ["accepted"])
    result["aborted"] = False
    text = "\n".join(finder.format_bad_inputs(result, [], []))
    assert "the reference rejected nothing" in text


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            r"raise ValueError('bad token\r\nline 2\u2028here')",
            "rejected (ValueError: bad token line 2 here)",
        ),
        (
            "atexit.register(print, 'accepted')\n    raise ValueError('no')",
            "rejected (ValueError: no)",
        ),
        ("os.write(1, b'rejected')\n    return False", "accepted"),
        ("os.write(1, b'accepted')\n    os._exit(7)", "replay failed (exit 7)"),
        ("os._exit(0)", "no output"),
    ],
    ids=["multiline", "shutdown", "changed-outcome", "process-exit", "empty-result"],
)
def test_replay_reports_the_live_outcome_even_with_noisy_parsers(tmp_path, body, expected):
    import subprocess

    path = _write(tmp_path / "reader.py", f"import atexit, os\n\ndef parse(text):\n    {body}\n")
    variants = [{"seed": 0, "text": "x", "entries": [0]}]
    result = _result(variants, ["accepted"], ["rejected"])
    result.update(target="builtins:str", reference=path + ":parse")
    [script] = finder.write_examples(result, finder.group_candidates(result), str(tmp_path), {})
    done = subprocess.run(
        [sys.executable, "-I", script], capture_output=True, text=True, check=True
    )
    assert done.stdout.splitlines() == [
        "your code:  accepted (recorded in the run: accepted)",
        f"reference:  {expected} (recorded in the run: rejected)",
    ]
    if "exit" in expected or expected == "no output":
        assert done.stderr.strip() == (
            "For diagnostics, run this script by hand with reference as its only argument."
        )
    else:
        assert not done.stderr


def test_the_repro_script_finds_sibling_imports_next_to_the_target_file(tmp_path):
    sub = tmp_path / "pkg dir"
    sub.mkdir()
    _write(sub / "helper.py", "def ok(text):\n    return True\n")
    _write(
        sub / "mine.py",
        "import helper\n\ndef parse(text):\n    return helper.ok(text)\n\n"
        "def check(text):\n    raise ValueError('no')\n",
    )
    variants = [{"seed": 0, "text": "x", "entries": [0]}]
    result = _result(variants, ["accepted"], ["rejected"])
    result["target"] = str(sub / "mine.py") + ":parse"
    result["reference"] = str(sub / "mine.py") + ":check"
    groups = finder.group_candidates(result)
    scripts = finder.write_examples(
        result,
        groups,
        str(tmp_path / "out"),
        {"after": None, "reject": ["ValueError"], "sys_path": []},
    )
    import subprocess

    done = subprocess.run(
        [sys.executable, "-I", scripts[0]], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    assert "your code:  accepted" in done.stdout
    assert "reference:  rejected" in done.stdout


def test_the_repro_script_runs_both_checks_on_the_exact_example_in_any_path(tmp_path):
    # A folder with a space and an apostrophe, a lone surrogate and a carriage return in the input:
    # the printed command must not depend on shell quoting inside it, and the bytes must survive.
    folder = tmp_path / "it's a folder"
    folder.mkdir()
    _write(
        folder / "mine.py",
        "def parse(text):\n    if '\\r' in text or '\\ud800' in text:\n        return text\n    raise ValueError('no')\n",
    )
    _write(folder / "ref.py", "def check(text):\n    raise ValueError('always')\n")
    text = "a\r\n\ud800b"
    variants = [{"seed": 0, "text": text, "entries": [0]}]
    result = _result(variants, ["accepted"], ["rejected"])
    result["target"], result["reference"] = "mine:parse", "ref:check"
    groups = finder.group_candidates(result)
    out_dir = tmp_path / "out"
    scripts = finder.write_examples(
        result,
        groups,
        str(out_dir),
        {"after": None, "reject": ["ValueError"], "sys_path": [str(folder)]},
    )
    import subprocess

    done = subprocess.run(
        [sys.executable, "-I", scripts[0]], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    assert "your code:  accepted" in done.stdout
    assert "reference:  rejected (ValueError: always)" in done.stdout
    assert finder._command(scripts[0]).startswith("python ")
    assert scripts[0].replace("\\", "/") in finder._command(scripts[0]).replace('"', "")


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
    text = "\n".join(finder.format_pytest(info, root))
    assert "1 passed, 1 failed" in text
    assert "FAILED test_it.py::test_broken" in text
    assert 'reproduce: python -m pytest "test_it.py::test_broken"' in text


def test_a_failing_test_in_a_class_keeps_its_class_in_the_reproduce_command(tmp_path):
    root = _project(
        tmp_path,
        """
        class TestK:
            def test_m(self):
                assert False
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    assert [f["id"] for f in info["failures"]] == ["test_it.py::TestK::test_m"]
    assert 'python -m pytest "test_it.py::TestK::test_m"' in "\n".join(
        finder.format_pytest(info, root)
    )


def test_a_test_id_with_spaces_and_unicode_is_listed_and_quoted(tmp_path):
    root = _project(
        tmp_path,
        """
        import pytest

        @pytest.mark.parametrize("value", ["a b", "\u00e9 \u00fc", "ok"])
        def test_p(value):
            assert value == "ok"
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    assert info["counts"]["failures"] == 2 and len(info["failures"]) == 2
    assert info["unlisted"] == 0
    text = "\n".join(finder.format_pytest(info, root))
    assert 'python -m pytest "test_it.py::test_p[a b]"' in text


def test_a_failing_fixture_is_labelled_as_an_error_not_a_failure(tmp_path):
    root = _project(
        tmp_path,
        """
        import pytest

        @pytest.fixture
        def broken():
            raise RuntimeError("setup failed")

        def test_x(broken):
            pass
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    text = "\n".join(finder.format_pytest(info, root))
    assert "ERROR (in setup or teardown) test_it.py::test_x" in text


def test_a_collection_error_is_labelled_and_points_at_the_environment(tmp_path):
    root = _project(tmp_path, "import a_package_that_is_not_installed\n\ndef test_x():\n    pass\n")
    info = finder.run_pytest(root, timeout=120)
    text = "\n".join(finder.format_pytest(info, root))
    assert "ERROR (while collecting) test_it.py" in text
    assert "run qikly from the environment your tests use" in text


def test_running_it_leaves_no_cache_or_bytecode_in_the_project(tmp_path):
    root = _project(tmp_path, "def test_ok():\n    assert True\n")
    finder.run_pytest(root, timeout=120)
    assert not (tmp_path / "__pycache__").exists()
    assert not (tmp_path / ".pytest_cache").exists()


def test_a_project_with_no_tests_says_so(tmp_path):
    info = finder.run_pytest(str(tmp_path), timeout=120)
    assert info["ran"] and info.get("no_tests")
    assert "no tests were collected" in "\n".join(finder.format_pytest(info, str(tmp_path)))


def test_pytest_that_cannot_run_is_reported_and_is_not_a_finding(tmp_path):
    info = finder.run_pytest(str(tmp_path / "missing"), timeout=120)
    assert not info["ran"]
    assert "pytest did not run" in "\n".join(finder.format_pytest(info, str(tmp_path)))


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


def test_the_exit_code_is_zero_on_a_clean_run_too(tmp_path, monkeypatch, capsys):
    _write(tmp_path / "test_ok.py", "def test_ok():\n    assert True\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    status, out = _run(monkeypatch, capsys, "--find-candidates")
    assert status == 0 and "1 passed, 0 failed" in out.out


def test_relative_words_are_read_from_the_project_folder(tmp_path, monkeypatch, capsys):
    project = tmp_path / "proj"
    project.mkdir()
    _check_project(project)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(elsewhere))
    monkeypatch.syspath_prepend(str(project))
    status, out = _run(
        monkeypatch,
        capsys,
        "--find-candidates",
        str(project),
        "target=lenient:parse",
        "seeds=seeds",
        "reference=strict:check",
    )
    assert status == 0, out.err
    assert "candidate rows" in out.out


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


# --------------------------------------------------------------------------
# Review findings: what pytest did, which ids, quoting, replay, no reference
# --------------------------------------------------------------------------


def test_pytest_that_stops_early_is_a_run_that_did_not_work(tmp_path):
    root = _project(tmp_path, "import pytest\n\ndef test_a():\n    pytest.exit('stop')\n")
    info = finder.run_pytest(root, timeout=120)
    assert not info["ran"] and "interrupted" in info["reason"]
    sub = tmp_path / "internal"
    sub.mkdir()
    _write(
        sub / "conftest.py",
        "def pytest_collection_modifyitems(items):\n    raise RuntimeError('x')\n",
    )
    _write(sub / "test_x.py", "def test_x():\n    pass\n")
    info = finder.run_pytest(str(sub), timeout=120)
    assert not info["ran"] and "internal error" in info["reason"]


def test_the_cache_fixture_works_and_the_project_gets_no_cache_folder(tmp_path):
    root = _project(
        tmp_path,
        "def test_cache(cache):\n    cache.set('a/b', 3)\n    assert cache.get('a/b', 0) == 3\n",
    )
    info = finder.run_pytest(root, timeout=120)
    assert info["ran"] and info["counts"]["failures"] == 0 and info["counts"]["errors"] == 0
    assert not (tmp_path / ".pytest_cache").exists()


def test_ids_come_from_pytest_not_from_text_a_test_printed(tmp_path):
    root = _project(
        tmp_path,
        """
        import pytest

        def test_noisy():
            print("FAILED not_a_test.py::test_dummy - assert 0")
            assert False

        @pytest.mark.parametrize("value", ["x - y"])
        def test_p(value):
            assert False
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    assert sorted(f["id"] for f in info["failures"]) == [
        "test_it.py::test_noisy",
        "test_it.py::test_p[x - y]",
    ]


def test_an_id_a_shell_would_change_is_not_printed_as_a_command_but_reruns_from_a_file(tmp_path):
    root = _project(
        tmp_path,
        """
        import pytest

        @pytest.mark.parametrize("value", ['a"b', "c$HOME", "plain"])
        def test_q(value):
            assert value == "plain"
        """,
    )
    info = finder.run_pytest(root, timeout=120)
    text = "\n".join(finder.format_pytest(info, root))
    assert "use the rerun file" in text
    assert 'python -m pytest "test_it.py::test_q[plain]"' not in text  # it passes
    import subprocess

    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "@" + info["rerun_file"]],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert "2 failed" in done.stdout and "passed" not in done.stdout


def test_the_replay_loads_each_side_in_its_own_process(tmp_path):
    for name in ("ours", "theirs"):
        folder = tmp_path / name
        folder.mkdir()
        _write(folder / "helper.py", "def run(text):\n    return %r\n" % name)
        _write(
            folder / "api.py",
            "from helper import run\n\ndef parse(text):\n    if run(text) == 'theirs':\n"
            "        raise ValueError('no')\n",
        )
    variants = [{"seed": 0, "text": "x", "entries": [0]}]
    result = _result(variants, ["accepted"], ["rejected"])
    result["target"] = str(tmp_path / "ours" / "api.py") + ":parse"
    result["reference"] = str(tmp_path / "theirs" / "api.py") + ":parse"
    groups = finder.group_candidates(result)
    scripts = finder.write_examples(
        result,
        groups,
        str(tmp_path / "out"),
        {"after": None, "reject": ["ValueError"], "sys_path": []},
    )
    import subprocess

    done = subprocess.run(
        [sys.executable, "-I", scripts[0]], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    assert "your code:  accepted (recorded in the run: accepted)" in done.stdout
    assert (
        "reference:  rejected" in done.stdout and "(recorded in the run: rejected)" in done.stdout
    )


def test_without_a_reference_a_broken_target_looks_different_and_the_path_is_shown():
    variants = [{"seed": 0, "text": SEED + "\x00", "entries": [0]}] * 3
    quiet = _result(variants, ["rejected"] * 3, None)
    broken = _result(variants, ["other_error"] * 3, None)
    a = "\n".join(finder.format_bad_inputs(quiet, [], []))
    b = "\n".join(finder.format_bad_inputs(broken, [], []))
    assert "rejected 3" in a and "other error 3" in b and a != b
    assert "results.jsonl" in a and "results.jsonl" in b
    # and with a reference but no candidates, the path is still there
    c = "\n".join(
        finder.format_bad_inputs(_result(variants, ["rejected"] * 3, ["rejected"] * 3), [], [])
    )
    assert "none" in c and "results.jsonl" in c


def test_a_script_path_with_spaces_is_quoted_for_the_shell_in_use():
    cmd = finder._command("C:\\a b\\it's\\x.py" if os.name == "nt" else "/tmp/a b/it's/x.py")
    assert cmd.startswith("python ") and "a b" in cmd
    if os.name == "nt":
        assert cmd.endswith('x.py"')
    else:
        import shlex

        assert shlex.split(cmd)[1] == "/tmp/a b/it's/x.py"


def test_a_stopped_pytest_exits_one_and_names_the_reason(tmp_path, monkeypatch, capsys):
    _write(tmp_path / "test_it.py", "import pytest\n\ndef test_a():\n    pytest.exit('stop')\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    status, out = _run(monkeypatch, capsys, "--find-candidates")
    assert status == 1 and "pytest did not run: pytest stopped early" in out.out


def test_a_project_that_stops_at_the_first_failure_says_so(tmp_path):
    _write(tmp_path / "pytest.ini", "[pytest]\naddopts = -x\n")
    root = _project(
        tmp_path,
        "def test_a():\n    assert False\n\ndef test_b():\n    pass\n\ndef test_c():\n    pass\n",
    )
    info = finder.run_pytest(root, timeout=120)
    text = "\n".join(finder.format_pytest(info, root))
    assert "pytest stopped early" in text and "2 of 3 collected tests did not run" in text


def test_the_rerun_file_line_is_left_out_for_non_ascii_ids_before_python_3_12(
    tmp_path, monkeypatch
):
    info = {
        "ran": True,
        "counts": {"tests": 1, "failures": 1, "errors": 0, "skipped": 0},
        "failures": [
            {
                "id": "test_caf\u00e9.py::test_x",
                "kind": "FAILED",
                "collection": False,
                "message": "",
            }
        ],
        "rerun_file": str(tmp_path / "rerun.txt"),
        "pytest": (9, 0),
    }
    monkeypatch.setattr(finder.sys, "version_info", (3, 11, 0))
    text = "\n".join(finder.format_pytest(info, "."))
    assert "rerun all of them" not in text and "one per line" in text
    monkeypatch.setattr(finder.sys, "version_info", (3, 12, 0))
    assert "rerun all of them" in "\n".join(finder.format_pytest(info, "."))


def test_windows_paths_in_printed_commands_use_forward_slashes(monkeypatch):
    monkeypatch.setattr(finder.os, "name", "nt")
    assert (
        finder._command("C:\\Users\\x\\finder\\repro_group_1.py")
        == "python C:/Users/x/finder/repro_group_1.py"
    )
    assert finder._quote("@C:\\Users\\x\\rerun.txt") == "@C:/Users/x/rerun.txt"
