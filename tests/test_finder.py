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


PY = finder._quote(sys.executable)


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
    assert finder._command(scripts[0]).startswith(finder._quote(sys.executable) + " ")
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
    assert 'reproduce: %s -m pytest "test_it.py::test_broken"' % PY in text
    assert "python -m pytest" not in text.replace(PY, "")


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
    assert '%s -m pytest "test_it.py::TestK::test_m"' % PY in "\n".join(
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
    assert '%s -m pytest "test_it.py::test_p[a b]"' % PY in text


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
    assert 'pytest "test_it.py::test_q[plain]"' not in text  # it passes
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
    assert cmd.startswith(finder._quote(sys.executable) + " ") and "a b" in cmd
    if os.name == "nt":
        assert cmd.endswith('x.py"')
    else:
        import shlex

        assert shlex.split(cmd) == [sys.executable, "/tmp/a b/it's/x.py"]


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
    text = "\n".join(finder.format_pytest(info, "."))
    assert "rerun all of them: %s -m pytest @" % PY in text


def test_windows_paths_in_printed_commands_use_forward_slashes(monkeypatch):
    monkeypatch.setattr(finder.os, "name", "nt")
    monkeypatch.setattr(finder.sys, "executable", "C:\\Py\\python.exe")
    assert (
        finder._command("C:\\Users\\x\\finder\\repro_group_1.py")
        == "C:/Py/python.exe C:/Users/x/finder/repro_group_1.py"
    )
    assert finder._quote("@C:\\Users\\x\\rerun.txt") == "@C:/Users/x/rerun.txt"


# --------------------------------------------------------------------------
# Usability: the pytest keys, the heartbeat, a partial result on a time
# limit, the checks before pytest, seeds the checks reject, unexpected
# errors, the interpreter in commands and a PROJECT below the project root
# --------------------------------------------------------------------------


def _record_pytest(monkeypatch):
    """Replace the pytest run with one that records its arguments and runs nothing."""
    calls = []

    def fake(project, timeout=finder.DEFAULT_PYTEST_TIMEOUT, python=None, args=(), say=None):
        calls.append({"project": project, "timeout": timeout, "args": list(args)})
        return {"ran": True, "root": project, "counts": {}, "failures": [], "no_tests": True}

    monkeypatch.setattr(finder, "run_pytest", fake)
    return calls


def test_pytest_timeout_and_pytest_args_reach_the_pytest_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(
        monkeypatch,
        capsys,
        "--find-candidates",
        "pytest_timeout=3600",
        'pytest_args=tests/unit -k "parse and not slow"',
    )
    assert status == 0, out.err
    assert calls == [
        {
            "project": str(tmp_path),
            "timeout": 3600,
            "args": ["tests/unit", "-k", "parse and not slow"],
        }
    ]


def test_the_pytest_keys_are_read_from_a_config_file_too(tmp_path):
    _write(tmp_path / "check.yaml", "pytest_timeout: 60\npytest_args: [-m, not network]\n")
    runs, options = finder.parse_words(["check.yaml"], str(tmp_path))
    assert runs == [] and options == {"timeout": 60, "args": ["-m", "not network"]}


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "ten", ""])
def test_a_pytest_timeout_that_is_not_a_positive_whole_number_exits_two(
    tmp_path, monkeypatch, capsys, value
):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(monkeypatch, capsys, "--find-candidates", "pytest_timeout=" + value)
    assert status == 2 and not calls
    assert "pytest_timeout needs a whole number of seconds" in out.err
    assert "timeout= limits one edited input" in out.err


@pytest.mark.parametrize(
    "args",
    [
        "--junitxml=out.xml",
        "--junit-xml out.xml",
        "-p no:junitxml",
        "-pno:_qikly_finder",
        "-o cache_dir=.cache",
        "--override-ini=junit_family=xunit2",
    ],
)
def test_pytest_args_that_would_break_the_result_file_are_refused(
    tmp_path, monkeypatch, capsys, args
):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(monkeypatch, capsys, "--find-candidates", "pytest_args=" + args)
    assert status == 2 and not calls
    assert "pytest_args cannot include" in out.err and "--junitxml" in out.err


def test_ordinary_pytest_args_are_allowed():
    for args in (["-x"], ["-p", "no:cacheprovider"], ["-o", "addopts="], ["-k", "cache_dir"]):
        assert finder.pytest_args_problem(args) is None


def test_pytest_args_split_like_a_shell_and_keep_windows_backslashes():
    assert finder.split_pytest_args('tests/unit -m "not network"', windows=False) == [
        "tests/unit",
        "-m",
        "not network",
    ]
    assert finder.split_pytest_args(
        "tests\\unit -k 'a or b' --deselect=\"tests\\x y.py::t\"", windows=True
    ) == ["tests\\unit", "-k", "a or b", "--deselect=tests\\x y.py::t"]


def test_pytest_args_narrow_the_real_run_and_pytest_addopts_still_applies(tmp_path, monkeypatch):
    root = _project(
        tmp_path,
        "def test_parse():\n    assert False\n\ndef test_other():\n    assert False\n"
        "\ndef test_third():\n    assert False\n",
    )
    info = finder.run_pytest(root, timeout=120, args=["-k", "parse or other"], say=lambda _: None)
    assert sorted(f["id"] for f in info["failures"]) == [
        "test_it.py::test_other",
        "test_it.py::test_parse",
    ]
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k parse")
    info = finder.run_pytest(root, timeout=120, say=lambda _: None)
    assert [f["id"] for f in info["failures"]] == ["test_it.py::test_parse"]


def test_a_long_pytest_run_says_it_is_alive_on_a_short_interval(tmp_path, monkeypatch):
    monkeypatch.setattr(finder, "HEARTBEAT_SECONDS", 0.5)
    root = _project(
        tmp_path,
        """
        import time

        def test_fails():
            assert False

        def test_slow():
            time.sleep(2.5)
        """,
    )
    import time

    lines, times = [], []

    def say(line):
        lines.append(line)
        times.append(time.monotonic())

    info = finder.run_pytest(root, timeout=120, say=say)
    assert info["ran"]
    assert lines[0].startswith("pytest started in ")
    assert "pytest_timeout=SECONDS" in lines[0]
    beats = [line for line in lines if line.startswith("pytest still running: ")]
    assert len(beats) >= 2, lines
    # One line per interval, never a flood, however slowly pytest starts.
    assert all(b - a >= 0.45 for a, b in zip(times[1:], times[2:])), times
    assert any("1 failed so far" in line for line in beats), beats
    assert all("(limit 120 s, change with pytest_timeout=SECONDS)" in line for line in beats)


def test_a_pytest_run_past_its_limit_is_stopped_and_keeps_what_it_saw(tmp_path):
    import time

    root = _project(
        tmp_path,
        """
        import subprocess, sys, time

        def test_a_fails():
            assert False, "seen before the stop"

        def test_b_hangs():
            # A grandchild too, which a plain kill would leave running.
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            time.sleep(120)
        """,
    )
    started = time.monotonic()
    info = finder.run_pytest(root, timeout=4, say=lambda _: None)
    assert time.monotonic() - started < 60
    assert not info["ran"] and info["timed_out"]
    assert info["finished"] == 1 and info["failed"] == 1
    assert [f["id"] for f in info["failures"]] == ["test_it.py::test_a_fails"]
    text = "\n".join(finder.format_pytest(info, root))
    assert "pytest did not finish in 4 seconds: 1 tests had finished, 1 failed so far." in text
    assert "did not run" not in text
    assert "partial" in text and "FAILED test_it.py::test_a_fails" in text
    assert "pytest_timeout=SECONDS" in text and "pytest_args=" in text and "PROJECT" in text


def test_a_timed_out_pytest_exits_one_and_the_bad_inputs_part_still_runs(
    tmp_path, monkeypatch, capsys
):
    _check_project(tmp_path)
    _write(tmp_path / "test_it.py", "import time\n\ndef test_hangs():\n    time.sleep(120)\n")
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
        "pytest_timeout=3",
    )
    assert status == 1
    assert "pytest did not finish in 3 seconds" in out.out
    assert "candidate rows" in out.out


def test_a_missing_seeds_folder_is_reported_before_pytest_starts(tmp_path, monkeypatch, capsys):
    _check_project(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(
        monkeypatch, capsys, "--find-candidates", "target=lenient:parse", "seeds=no_seeds"
    )
    assert status == 1 and not calls
    assert "Seeds not found: %s" % os.path.join(str(tmp_path), "no_seeds") in out.err


def test_a_reference_that_will_not_load_is_named_as_the_reference(tmp_path, monkeypatch, capsys):
    _check_project(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(
        monkeypatch,
        capsys,
        "--find-candidates",
        "target=lenient:parse",
        "seeds=seeds",
        "reference=strict:no_such_function",
    )
    assert status == 1 and not calls
    assert "Could not load the reference strict:no_such_function" in out.err
    status, out = _run(
        monkeypatch, capsys, "--find-candidates", "target=missing_mod:parse", "seeds=seeds"
    )
    assert status == 1 and not calls
    assert "Could not load the target missing_mod:parse" in out.err


def test_a_first_word_that_is_not_a_folder_or_a_config_says_folder_not_found(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    status, out = _run(monkeypatch, capsys, "--find-candidates", "no_such_dir", "target=a:b")
    assert status == 2 and not calls
    assert "folder not found: %s" % os.path.join(str(tmp_path), "no_such_dir") in out.err
    assert "Expected key=value" not in out.err


def test_a_seed_the_reference_rejects_is_warned_about_and_its_groups_are_marked(
    tmp_path, monkeypatch, capsys
):
    _check_project(tmp_path)
    # Valid for the lenient target, but not JSON, so the strict reference rejects the seed itself.
    _write(tmp_path / "seeds" / "two.json", "{not json")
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
    assert status == 0, out.err
    seed = os.path.join(str(tmp_path), "seeds", "two.json")
    warning = (
        "Warning: the reference did not accept the seed %s before any edit (rejected). "
        "Candidates from this seed may be artifacts of the seed, not of the edit." % seed
    )
    assert warning in out.out
    assert out.out.index(warning) < out.out.index("pytest: ")
    assert "may be artifacts of the seed, not the edit" in out.out.split("pytest: ", 1)[1]


def test_a_group_is_marked_only_when_every_row_comes_from_a_flagged_seed():
    variants = [
        {"seed": 0, "text": SEED + "\x00", "entries": [0]},
        {"seed": 1, "text": SEED + "\x01", "entries": [0]},
    ]
    result = _result(variants, ["accepted"] * 2, ["rejected"] * 2, seeds=(SEED, SEED))
    groups = finder.group_candidates(result)
    mark = "artifacts of the seed"
    assert mark in "\n".join(finder.format_bad_inputs(result, groups, ["g.py"], flagged={0, 1}))
    assert mark not in "\n".join(finder.format_bad_inputs(result, groups, ["g.py"], flagged={0}))


def test_unexpected_target_errors_are_listed_by_exception_type():
    variants = [{"seed": 0, "text": SEED + chr(c), "entries": [0]} for c in range(7)]
    result = _result(
        variants,
        [
            "other_error",
            "other_error",
            "crashed",
            "timeout",
            "other_error",
            "other_error",
            "accepted",
        ],
        ["rejected"] * 7,
    )
    result["target_errors"] = ["KeyError", "KeyError", None, None, "IndexError", "TypeError", None]
    errors = finder.error_groups(result)
    assert [(g["key"], len(g["rows"])) for g in errors][0] == (("other_error", "KeyError"), 2)
    text = "\n".join(finder.format_bad_inputs(result, [], [], errors, ["e1.py", "e2.py", "e3.py"]))
    assert "neither accepted nor rejected 6 edited input(s), in 5 kind(s)" in text
    assert "E1. raised KeyError: 2 rows, 1 seed(s)" in text
    assert "run it on the example: %s" % finder._command("e1.py") in text
    assert "... and 2 more kinds, see the results file" in text
    assert "bug" not in text.lower()


def test_the_run_records_the_exception_type_of_an_unexpected_error(tmp_path):
    from qikly import bad_inputs as bi

    target = _write(
        tmp_path / "picky.py",
        "def parse(text):\n    if '\\x00' in text:\n        raise KeyError('k')\n",
    )
    result = bi.run_bad_inputs(
        target + ":parse", ['{"a": 1}'], bi.starter_catalog(), out_dir=str(tmp_path / "out")
    )
    assert "KeyError" in result["target_errors"]
    import json

    rows = [json.loads(line) for line in open(result["results_path"], encoding="utf-8")]
    passes = [r for r in rows if r.get("pass") == "target"]
    assert {r.get("error") for r in passes if r["status"] == "other_error"} == {"KeyError"}
    assert all("error" not in r for r in passes if r["status"] != "other_error")


def test_a_project_root_is_found_above_the_project_folder(tmp_path):
    sub = tmp_path / "pkg" / "tests"
    sub.mkdir(parents=True)
    assert finder.find_project_root(str(sub)) == str(sub)
    _write(tmp_path / "pyproject.toml", "[project]\nname = 'x'\n")
    assert finder.find_project_root(str(sub)) == str(sub)  # no pytest section
    _write(tmp_path / "setup.cfg", "[tool:pytest]\n")
    assert finder.find_project_root(str(sub)) == str(tmp_path)
    (tmp_path / "pkg" / ".git").mkdir()
    assert finder.find_project_root(str(sub)) == str(tmp_path / "pkg")
    _write(sub / "tox.ini", "[pytest]\n")
    assert finder.find_project_root(str(sub)) == str(sub)


def test_a_subfolder_project_runs_pytest_from_the_project_root(tmp_path, monkeypatch, capsys):
    _write(tmp_path / "pytest.ini", "[pytest]\n")
    os.makedirs(tmp_path / "data")
    _write(tmp_path / "data" / "x.txt", "x")
    sub = tmp_path / "tests"
    sub.mkdir()
    _write(
        sub / "test_sub.py",
        "def test_reads_a_root_relative_path():\n    assert open('data/x.txt').read() == 'x'\n"
        "\ndef test_fails():\n    assert False\n",
    )
    _write(tmp_path / "test_outside.py", "def test_outside():\n    assert False\n")
    info = finder.run_pytest(str(sub), timeout=120, say=lambda _: None)
    assert info["root"] == str(tmp_path)
    assert info["counts"]["tests"] == 2
    assert [f["id"] for f in info["failures"]] == ["tests/test_sub.py::test_fails"]
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    status, out = _run(monkeypatch, capsys, "--find-candidates", "tests")
    assert status == 0
    assert "pytest runs from the project root %s" % tmp_path in out.out
    assert "(run the commands from %s," % tmp_path in out.out


def test_printed_target_and_seed_paths_are_normalised(tmp_path, monkeypatch, capsys):
    _check_project(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    _record_pytest(monkeypatch)
    status, out = _run(
        monkeypatch, capsys, "--find-candidates", "target=./lenient.py:parse", "seeds=./x/../none"
    )
    assert status == 1
    assert "Seeds not found: %s" % os.path.join(str(tmp_path), "none") in out.err
    status, out = _run(
        monkeypatch, capsys, "--find-candidates", "target=./lenient.py:parse", "seeds=./seeds"
    )
    assert status == 0, out.err
    assert "--bad-inputs: %s:parse" % os.path.join(str(tmp_path), "lenient.py") in out.out


def test_a_pytest_timeout_with_unicode_digits_exits_two(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    calls = _record_pytest(monkeypatch)
    for value in ("\u00b2", "\u0661\u0662"):
        status, out = _run(monkeypatch, capsys, "--find-candidates", "pytest_timeout=" + value)
        assert status == 2 and not calls
        assert "pytest_timeout needs a whole number of seconds" in out.err


def test_the_project_root_search_stops_at_the_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    sub = home / "work" / "proj" / "tests"
    sub.mkdir(parents=True)
    real = os.path.expanduser

    def fake(path):
        return str(home) if path == "~" else real(path)

    monkeypatch.setattr(finder.os.path, "expanduser", fake)
    # A marker in the home folder or above it is nobody's project root.
    _write(home / "pytest.ini", "[pytest]\n")
    _write(tmp_path / "pytest.ini", "[pytest]\n")
    assert finder.find_project_root(str(sub)) == str(sub)
    # One below the home folder still counts.
    (home / "work" / ".git").mkdir()
    assert finder.find_project_root(str(sub)) == str(home / "work")


def test_a_timeout_under_xdist_does_not_report_the_killed_worker_as_a_failure(tmp_path):
    pytest.importorskip("xdist")
    root = _project(
        tmp_path,
        """
        import time

        def test_1_fails():
            assert False

        def test_9_slow():
            time.sleep(120)
        """,
    )
    info = finder.run_pytest(root, timeout=8, args=["-n", "2"], say=lambda _: None)
    assert info.get("timed_out"), info
    ids = [f["id"] for f in info["failures"]]
    assert "test_it.py::test_9_slow" not in ids, info["failures"]
    assert info["failed"] == len(set(ids)) <= 1


def test_rows_written_while_the_run_is_being_killed_are_not_counted(tmp_path, monkeypatch):
    # Under pytest-xdist the main process can record the test a killed worker was running
    # as an error before it dies itself. Here the kill writes such a row on purpose.
    import json

    from qikly import bad_inputs as bi

    real = bi._kill_tree

    def kill_that_records_a_crash(proc):
        xml = next(a for a in proc.args if a.startswith("--junitxml="))
        folder = os.path.dirname(xml.split("=", 1)[1])
        row = {"id": "test_it.py::test_slow", "kind": "ERROR", "collection": False, "message": ""}
        with open(os.path.join(folder, "_qikly_finder.failures.jsonl"), "a") as handle:
            handle.write(json.dumps(row) + "\n")
        with open(os.path.join(folder, "_qikly_finder.progress.json"), "w") as handle:
            json.dump({"finished": 2, "failed": 2}, handle)
        real(proc)

    monkeypatch.setattr(bi, "_kill_tree", kill_that_records_a_crash)
    root = _project(
        tmp_path,
        "import time\n\ndef test_fails():\n    assert False\n\n"
        "def test_slow():\n    time.sleep(120)\n",
    )
    info = finder.run_pytest(root, timeout=4, say=lambda _: None)
    assert info["timed_out"]
    assert [f["id"] for f in info["failures"]] == ["test_it.py::test_fails"]
    assert info["finished"] == 1 and info["failed"] == 1
