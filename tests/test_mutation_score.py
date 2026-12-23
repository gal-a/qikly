"""
Scoring a suite by breaking the code it judges.

The thing worth testing here is not that pytest runs. It is that the number
means what the report says it means: a control that refuses to score a suite
already failing, a caveat when the fixtures cannot reach the criteria, and a
miss reported as a question rather than a verdict.
"""

import io
import os

import pytest

from qikly import mutation_score as ms
from qikly.mutation import count_sites, make_mutant


SOURCE = (
    "def transform(rows):\n"
    "    out = []\n"
    "    for row in rows:\n"
    "        if float(row['gap_m']) < 0:\n"
    "            raise ValueError('negative')\n"
    "        out.append(row['gap_m'].strip())\n"
    "    return out\n"
)


def test_both_families_find_sites():
    """
    Arithmetic perturbs the logic, validation perturbs the strictness.

    They answer different questions and a score built on one alone would miss
    the fault class the other covers, which is why the shipped operators keep
    both rather than the classic set only.
    """
    assert count_sites(SOURCE, "arithmetic") >= 1
    assert count_sites(SOURCE, "validation") >= 2


def test_a_planted_fault_changes_the_source():
    mutant, described = make_mutant(SOURCE, 0, "validation")
    assert mutant is not None and mutant != SOURCE
    assert described


def test_sites_reports_family_and_description():
    found = ms.sites(SOURCE)
    assert found, "no mutation sites in a function with a guard and a compare"
    families = {family for family, _index, _described in found}
    # Both families have to be productive on this source, not merely allowed:
    # asserting the set is a subset of FAMILIES cannot fail, because `sites`
    # only ever iterates FAMILIES.
    assert families == {"arithmetic", "validation"}
    assert all(described for _f, _i, described in found)


def test_nothing_to_score_without_an_implementation(tmp_path):
    assert ms.score("NOPE", code_root=str(tmp_path)) is None


def test_a_suite_that_already_fails_is_not_scored(monkeypatch, tmp_path):
    """
    The control, and the reason the report has a `baseline` field.

    If the suite fails on the untouched code, every mutant "fails" too, for
    the reason the original does. Reporting 100% caught there would be the
    most flattering possible lie.
    """
    code = tmp_path / "T"
    code.mkdir()
    io.open(str(code / "impl.py"), "w", encoding="utf-8").write(SOURCE)

    monkeypatch.setattr(ms, "suite_dirs", lambda task_id, root=None: ["tests"])
    monkeypatch.setattr(ms, "_workspace", lambda *a, **k: str(tmp_path / "ws"))
    monkeypatch.setattr(ms, "_suite_passes", lambda *a, **k: False)
    monkeypatch.setattr(ms.shutil, "copy2", lambda *a, **k: None)

    result = ms.score("T", code_root=str(tmp_path))
    assert result["baseline"] is False
    assert result["caught"] == [] and result["missed"] == []
    assert "Not scored" in ms.render(result, [])


def test_a_suite_that_notices_everything_scores_full(monkeypatch, tmp_path):
    code = tmp_path / "T"
    code.mkdir()
    io.open(str(code / "impl.py"), "w", encoding="utf-8").write(SOURCE)

    calls = {"n": 0}

    def passes(*_a, **_k):
        # The first call is the control on untouched code; every later call is
        # a mutant, and a suite doing its job fails on those.
        calls["n"] += 1
        return calls["n"] == 1

    # A real workspace directory: mutants are written into it by a path
    # relative to the project, which is what stops them reaching the original.
    (tmp_path / "ws" / ms.CODE_ROOT / "T").mkdir(parents=True)

    monkeypatch.setattr(ms, "suite_dirs", lambda task_id, root=None: ["tests"])
    monkeypatch.setattr(ms, "_workspace", lambda *a, **k: str(tmp_path / "ws"))
    monkeypatch.setattr(ms, "_suite_passes", passes)
    monkeypatch.setattr(ms, "_suite_verdict", lambda *a, **k: "pass" if passes() else "fail")
    monkeypatch.setattr(ms.shutil, "copy2", lambda *a, **k: None)
    monkeypatch.setattr(ms, "open", io.open, raising=False)

    result = ms.score("T", mutants=3, seed=1, code_root=str(tmp_path))
    assert result["baseline"] is True
    assert result["missed"] == []
    assert len(result["caught"]) == result["total"] >= 1
    total = result["total"]
    text = ms.render(result, [])
    assert f"**{total} of {total} planted faults caught (100%).**" in text
    assert f"**0 of {total} planted faults missed (0%).**" in text


def test_a_miss_is_named_in_the_report():
    result = {
        "task": "T",
        "baseline": True,
        "unscorable": 0,
        "total": 2,
        "caught": [{"file": "impl.py", "family": "arithmetic", "change": "Lt -> LtE"}],
        "missed": [{"file": "impl.py", "family": "validation", "change": "guard disabled"}],
    }
    text = ms.render(result, [])
    assert "**1 of 2 planted faults caught (50%).**" in text
    assert "**1 of 2 planted faults missed (50%).**" in text
    assert "1. `impl.py`: guard disabled (validation)" in text
    # The caveat follows the lists it qualifies, so the counts are read first.
    assert text.index("What it caught") < text.index("What the score cannot tell you")
    assert "guard disabled" in text
    assert "cannot be caught by any test" in text, "the equivalent-mutant caveat"


def test_unreachable_criteria_are_stated_above_the_score():
    """
    The dependency this feature was held behind, enforced in the report.

    Run this on fixtures that never exercise half the criteria and it returns
    roughly the two thirds missed that six experiments already returned. A
    reader would blame their suite for what belongs to their data, so the
    caveat goes above the number, not in a footnote.
    """
    result = {
        "task": "ADAS",
        "baseline": True,
        "unscorable": 0,
        "total": 4,
        "caught": [],
        "missed": [],
    }
    gaps = [(2, "A gap_m of exactly 0 is rejected", ["0"], ["gap_m"])]
    text = ms.render(result, gaps)

    # Above the sections, not in a footnote: a reader who stops after the
    # number has still been told what the number does not mean.
    assert "## " not in text or text.index("never holds") < text.index("## ")
    assert "propose-fixtures --tasks ADAS" in text
    assert "about your fixtures, not your tests" in text


def test_an_unknown_reachability_is_said_rather_than_assumed():
    result = {
        "task": "T",
        "baseline": True,
        "unscorable": 0,
        "total": 1,
        "caught": [],
        "missed": [],
    }
    text = ms.render(result, None)
    assert "could not be checked" in text


def test_the_report_says_nothing_of_yours_was_modified():
    result = {
        "task": "T",
        "baseline": True,
        "unscorable": 0,
        "total": 1,
        "caught": [],
        "missed": [],
    }
    assert "nothing of yours was modified" in ms.render(result, [])


@pytest.mark.parametrize("stage", ["integration", "system"])
def test_suite_dirs_finds_each_stage(tmp_path, stage):
    root = tmp_path / "T" / stage
    root.mkdir(parents=True)
    found = ms.suite_dirs("T", root=str(tmp_path))
    assert any(stage in path for path in found)


def test_implementation_skips_dunder_files(tmp_path):
    code = tmp_path / "T"
    code.mkdir()
    for name in ("impl.py", "__init__.py", "notes.txt"):
        io.open(str(code / name), "w", encoding="utf-8").write("x = 1\n")
    found = ms.implementation("T", root=str(tmp_path))
    assert [os.path.basename(real) for real, _relative in found] == ["impl.py"]


# -------------------- what the audit found, kept from returning -------------


def _read(path):
    with io.open(path, encoding="utf-8") as handle:
        return handle.read()


def test_a_mutant_never_reaches_the_real_file(tmp_path, monkeypatch):
    """
    The one that would have destroyed somebody's work.

    `implementation` used to return one path, and `score` wrote the mutant to
    `os.path.join(workspace, path)`. `os.path.join` discards everything before
    an absolute path, so with an absolute code root the mutant, and then its
    own restore, both landed on the user's real implementation. The module
    promises in two places that nothing of yours is modified.
    """
    code = tmp_path / "T"
    code.mkdir()
    real = code / "impl.py"
    io.open(str(real), "w", encoding="utf-8", newline="\n").write(SOURCE)

    workspace = tmp_path / "ws"
    (workspace / ms.CODE_ROOT / "T").mkdir(parents=True)

    monkeypatch.setattr(ms, "suite_dirs", lambda task_id, root=None: ["tests"])
    monkeypatch.setattr(ms, "_workspace", lambda *a, **k: str(workspace))
    monkeypatch.setattr(ms, "_suite_verdict", lambda *a, **k: "fail")
    monkeypatch.setattr(ms, "_suite_passes", lambda *a, **k: True)

    ms.score("T", mutants=4, seed=3, code_root=str(tmp_path))

    assert _read(str(real)) == SOURCE, "the user's own file was rewritten"
    assert (workspace / ms.CODE_ROOT / "T" / "impl.py").exists(), (
        "the mutant went somewhere other than the workspace"
    )


def test_a_suite_that_cannot_run_is_not_credited_with_catching_anything(tmp_path):
    """
    pytest returns 2 when it cannot collect: with a fault in, the tests cannot pass.

    When the output shows a collection error, the suite passed untouched, so it is
    the fault's doing: counted as caught, as a timeout is, and said apart because
    no assertion ran. An error with no such evidence is left out of both counts
    instead (see tests/test_suite_errors.py). Before this it was counted as
    neither, so a run could plant 708 faults and report 616.
    """
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / "impl.py").write_text(
        "TABLE = {1: 'one'}\nNAME = TABLE[0 + 1]\n\n\ndef f(x):\n    return x\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_impl.py").write_text(
        "from impl import f\n\n\ndef test_f():\n    assert f(1) == 1\n", encoding="utf-8"
    )
    target = ms.from_paths(str(tmp_path / "impl.py"), str(tmp_path / "tests"))

    result = ms.score(target, mutants=3, seed=5)

    assert result["missed"] == [] and result["caught"]
    assert result["import_broken"] == len(result["caught"])
    assert result["unscorable"] == 0
    assert result["unrelated"] == []


def test_the_real_suite_runner_reads_pytest_s_three_outcomes(tmp_path, monkeypatch):
    """
    The subprocess path itself, which nothing else here exercises.

    Every other test replaces `_suite_verdict`, so without this the part that
    actually decides every score is never run.
    """
    workspace = tmp_path / "ws"
    stage = workspace / ms.TEST_ROOT / "T" / "integration"
    stage.mkdir(parents=True)
    relative = os.path.join(ms.TEST_ROOT, "T", "integration")
    # A Target rather than a task id: the module now carries what to run in
    # the object, so that one suite of checks serves both a qikly task and a
    # suite qikly never wrote.
    target = ms.Target(label="T", files=[], suites=[relative], root=str(tmp_path), task_id="T")

    io.open(str(stage / "test_ok.py"), "w", encoding="utf-8").write(
        "def test_ok():\n    assert True\n"
    )
    assert ms._suite_verdict(str(workspace), target) == "pass"

    io.open(str(stage / "test_ok.py"), "w", encoding="utf-8").write(
        "def test_ok():\n    assert False\n"
    )
    assert ms._suite_verdict(str(workspace), target) == "fail"

    io.open(str(stage / "test_ok.py"), "w", encoding="utf-8").write(
        "import a_module_that_does_not_exist_anywhere\n"
    )
    assert ms._suite_verdict(str(workspace), target) == "error"


def test_the_console_says_when_reachability_is_unknown(monkeypatch, capsys):
    """
    The caveat that vanished exactly when it mattered.

    The report explains an unknown reachability; the console printed nothing,
    so a user reading only the summary saw a clean percentage with no hint
    that the caveat could not be checked. The same silence follows any
    exception inside the reachability check, which swallows them by design.
    """
    monkeypatch.setattr(
        ms,
        "score",
        lambda *a, **k: {
            "task": "T",
            "baseline": True,
            "unscorable": 0,
            "total": 1,
            "caught": [{"file": "i.py", "family": "arithmetic", "change": "x"}],
            "missed": [],
        },
    )
    monkeypatch.setattr(ms, "unreachable_criteria", lambda task_id: None)
    monkeypatch.setattr(ms, "write", lambda *a, **k: "report.md")

    ms.run("T")

    assert "reachability could not be checked" in capsys.readouterr().out


def test_every_flag_the_score_handler_reads_exists_on_the_parser():
    """
    The bug two audits missed and one run found in a second.

    The dispatch read `args.seed`, no `--seed` flag existed, and
    `qikly --score-suite` died with AttributeError on its first line. Nothing
    caught it because every test called `score()` and `run()` directly and
    never the CLI path. This reads the dispatch with `ast`, collects every
    attribute it takes off `args`, and checks the parser defines each one.
    """
    import argparse
    import ast

    from qikly import cli

    tree = ast.parse(io.open(cli.__file__, encoding="utf-8").read())
    wanted = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_do_score_suite"
        ):
            for argument in node.args:
                if (
                    isinstance(argument, ast.Attribute)
                    and isinstance(argument.value, ast.Name)
                    and argument.value.id == "args"
                ):
                    wanted.add(argument.attr)
    assert wanted, "found no call to _do_score_suite passing args attributes"

    captured = {}

    def grab(self, *a, **k):
        captured["parser"] = self
        raise SystemExit(0)

    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(argparse.ArgumentParser, "parse_args", grab)
        with pytest.raises(SystemExit):
            cli._parse_args()
    finally:
        monkey.undo()

    defined = {action.dest for action in captured["parser"]._actions}
    missing = sorted(name for name in wanted if name not in defined)
    assert not missing, (
        "--score-suite reads %s off args and the parser defines no such flag" % ", ".join(missing)
    )


def test_an_anchor_that_match_already_gives_is_not_stripped():
    # validators' card patterns are used with .match(), which anchors at the
    # start: stripping their "^" planted five faults no test could catch.
    from qikly.mutation import count_sites, make_mutant

    source = (
        "import re\n"
        "_P = re.compile(r'^4[0-9]+')\n"
        "Q = re.compile(r'^(a|b)$')\n"
        "_R = re.compile(r'^x[0-9]$')\n"
        "def visa(v):\n    return _P.match(v)\n"
        "def other(v):\n    return Q.search(v)\n"
        "def full(v):\n    return re.fullmatch(r'^[a-z]+$', v)\n"
        "def r(v):\n    return _R.match(v)\n"
    )
    mutants = [
        make_mutant(source, i, "validation")[0] for i in range(count_sites(source, "validation"))
    ]
    assert len(mutants) == 2
    assert any("re.compile('(a|b)')" in m for m in mutants), "search keeps both faults"
    assert any("re.compile('^x[0-9]')" in m for m in mutants), "match keeps only the $"


def test_anchors_kept_where_match_has_a_start_position_or_the_name_is_public():
    # Found by the audit: `.match(s, 2)` does not anchor at the start, and a
    # public module-level pattern may be given to `.search` by another module.
    from qikly.mutation import count_sites

    pos = "import re\ndef f(s):\n    P = re.compile(r'^[0-9]+')\n    return P.match(s, 2)\n"
    public = "import re\nCARD = re.compile(r'^4[0-9]+')\ndef f(s):\n    return CARD.match(s)\n"
    private = "import re\n_CARD = re.compile(r'^4[0-9]+')\ndef f(s):\n    return _CARD.match(s)\n"
    assert count_sites(pos, "validation") == 1
    assert count_sites(public, "validation") == 1
    assert count_sites(private, "validation") == 0


def test_an_escaped_dollar_is_not_stripped():
    from qikly.mutation import count_sites, make_mutant

    source = "import re\ndef f(s):\n    return re.search(r'^[0-9]+\\$', s)\n"
    mutants = [
        make_mutant(source, i, "validation")[0] for i in range(count_sites(source, "validation"))
    ]
    assert mutants and all("\\\\$'" in m for m in mutants), mutants


# ------------------------------------------------------------------ behaviour --
# Planted only on the lines a pull request changes, so a whole-module score keeps the
# two families it had and stays comparable with earlier releases.

ALL_LINES = set(range(1, 1000))


def _behaviour(source, lines=None):
    return [(i, d) for f, i, d in ms.sites_on(source, lines or ALL_LINES) if f == "behaviour"]


def test_a_whole_module_score_does_not_plant_the_behaviour_family():
    source = "def r(a):\n    if not a.ok:\n        return a.name()\n    return a.value + 1\n"
    assert {f for f, _i, _d in ms.sites(source)} <= {"arithmetic", "validation"}
    # A file git does not track yet counts in full, so it gets the behaviour family too.
    assert [s for s in ms.sites_on(source, None) if s[0] != "behaviour"] == ms.sites(source)
    assert _behaviour(source, None) and _behaviour(source), "the changed-lines path should plant it"


def test_the_family_order_and_the_first_two_families_are_unchanged():
    from qikly.mutation import FAMILIES, PR_FAMILIES

    assert FAMILIES == ("arithmetic", "validation")
    assert PR_FAMILIES == ("arithmetic", "validation", "behaviour")
    source = "def f(a, b):\n    if a > 1 and b:\n        raise ValueError('x')\n    return a\n"
    assert [d for f, _i, d in ms.sites(source)] == [
        "int 1 -> 2, line 2",
        "> became >=, line 2",
        "and became or, line 2",
        "raise swallowed, line 3",
        "guard disabled, line 2",
    ]


def test_a_negation_on_a_changed_line_is_found_where_nothing_was_before():
    source = (
        "def r(attempts):\n    last_ok = next(a for a in reversed(attempts) if a.parse_ok)\n"
        "    if not last_ok.passed_validation:\n        return 'validation'\n    return 'confidence'\n"
    )
    assert ms.sites_on(source, {2, 3}) == [("behaviour", 0, "not removed, line 3")]
    mutant, described = make_mutant(source, 0, "behaviour")
    assert "if last_ok.passed_validation:" in mutant and described.startswith("not removed")


def test_not_not_x_has_one_site_not_two_that_read_the_same():
    found = [d for _i, d in _behaviour("def f(x):\n    return not not x\n")]
    assert [d for d in found if d.startswith("not removed")] == ["not removed, line 2"]


def test_arithmetic_operators_swap_in_expressions_and_augmented_assignments():
    source = "def f(a, b):\n    x = a + b\n    x -= 1\n    y = x * 2 / 4\n    return y\n"
    kinds = {d.split(",")[0] for _i, d in _behaviour(source)}
    assert {"+ became -", "-= became +=", "* became /", "/ became *"} <= kinds


def test_a_returned_value_is_dropped_only_when_it_is_computed():
    source = (
        "def f(x, self):\n    if x:\n        return\n    if x is None:\n        return None\n"
        "    if x == 1:\n        return 7\n    if x == 2:\n        return x\n"
        "    if x == 3:\n        return self\n    return x.strip()\n"
    )
    assert [d for _i, d in _behaviour(source) if d.startswith("return value")] == [
        "return value replaced by None, line 12"
    ]


def test_every_behaviour_fault_compiles_and_changes_the_source():
    source = (
        "import os\n\n\nclass C:\n    def m(self, a, b):\n        if not a and not b:\n"
        "            return os.path.join(a, b)\n        total = 0\n        for i in range(a):\n"
        "            total += i * b\n        return total / 2 - self.k\n\n\n"
        "def g(xs):\n    return (yield) if not xs else [x + 1 for x in xs if not x]\n"
    )
    found = _behaviour(source)
    assert len(found) >= 6
    for index, _described in found:
        mutant, _ = make_mutant(source, index, "behaviour")
        assert mutant and mutant != source
        compile(mutant, "<mutant>", "exec")


def test_a_swap_on_a_string_or_list_operand_is_not_planted():
    # `"a" - x` always raises, so any test that runs the line would "catch" it.
    source = (
        "def f(a, items):\n    s = 'x' + a\n    t = [1] + items\n    u = f'{a}' + a\n"
        "    v = 'ab' * 3\n    s += 'y'\n    t += (1,)\n    return a + 1\n"
    )
    found = [d for _i, d in _behaviour(source) if "became" in d]
    assert found == ["+ became -, line 8"]


def test_the_behaviour_family_never_plants_on_a_regex_constant():
    source = 'import re\nP = re.compile(r"^\\d+$")\n'
    assert _behaviour(source) == []
    assert [d for f, _i, d in ms.sites(source) if f == "validation"] == [
        "regex anchors stripped, line 2"
    ]


def test_a_file_git_does_not_track_yet_counts_in_full_with_the_behaviour_family():
    source = "def f(x):\n    if not x:\n        return x.name()\n    return 0\n"
    assert {"not removed, line 2"} <= {d for _i, d in _behaviour(source, None)}


# ----------------------------------------- the report says it planted a sample --


def _two_fault_result(**extra):
    result = {
        "task": "T",
        "baseline": True,
        "unscorable": 0,
        "total": 2,
        "caught": [{"file": "impl.py", "family": "arithmetic", "change": "Lt -> LtE"}],
        "missed": [{"file": "impl.py", "family": "validation", "change": "guard disabled"}],
    }
    result.update(extra)
    return result


def test_the_report_says_when_it_planted_a_sample():
    text = ms.render(_two_fault_result(sites=40, attempted=2), [])
    assert "This is a sample: 2 of 40 possible faults were planted." in text
    assert "`--score-mutants 40` plants them all" in text


def test_the_report_says_nothing_when_every_fault_was_planted():
    for sites in (None, 0, 2):
        assert "sample" not in ms.render(_two_fault_result(sites=sites, attempted=2), [])


def test_a_single_file_score_says_it_planted_a_sample(tmp_path, monkeypatch, capsys):
    target = ms.Target("a.py", [("a.py", "a.py")], ["tests"], str(tmp_path))
    result = _two_fault_result(task="a.py", generated=False, site_files=1, sites=40, attempted=2)
    monkeypatch.setattr(ms, "score", lambda *a, **k: result)
    monkeypatch.setattr(ms, "unreachable_criteria", lambda task_id: [])
    ms.run(target, invoked_from=str(tmp_path))
    out = capsys.readouterr().out
    assert "This is a sample: 2 of 40 possible faults were planted." in out
    assert "spread at random" not in out


def test_a_fault_that_could_not_be_scored_does_not_make_a_full_run_look_like_a_sample():
    # 10 possible, 10 planted, one of them unscorable: 9 scored, but nothing was left out.
    result = _two_fault_result(sites=10, attempted=10, total=9)
    assert "sample" not in ms.render(result, [])
    # 40 possible, 20 planted, 3 unscorable: the sample is 20, not 17.
    assert "20 of 40 possible" in ms.render(_two_fault_result(sites=40, attempted=20, total=17), [])


def test_the_console_says_nothing_about_a_sample_when_all_were_planted(
    tmp_path, monkeypatch, capsys
):
    target = ms.Target("a.py", [("a.py", "a.py")], ["tests"], str(tmp_path))
    result = _two_fault_result(task="a.py", generated=False, site_files=1, sites=2, attempted=2)
    monkeypatch.setattr(ms, "score", lambda *a, **k: result)
    monkeypatch.setattr(ms, "unreachable_criteria", lambda task_id: [])
    ms.run(target, invoked_from=str(tmp_path))
    assert "sample" not in capsys.readouterr().out


# ------------------------------------------------ marked lines are not planted --

SKIPPABLE = """\
from typing import overload


def limit(x):
    if x > 10:  # qikly: skip
        return 1
    return x + 1


def other(x):  # pragma: no mutate
    if x > 5 and x < 9:
        return 2
    return 3


@overload
def pick(flag: bool = False) -> int: ...


def pick(flag=False):
    return 7 if flag else 8
"""


def _planted_lines(source):
    dropped = []
    found = ms.sites(source, dropped)
    return {int(d.rsplit("line ", 1)[1]) for _, _, d in found if "line " in d}, dropped


def test_a_marked_line_is_left_alone():
    lines, dropped = _planted_lines(SKIPPABLE)
    assert dropped, "something was skipped"
    assert 5 not in lines, "the `if x > 10` line is marked"
    assert {6, 7} <= lines, "the lines around it still get faults"


def test_a_marked_def_line_skips_the_whole_function():
    lines, _ = _planted_lines(SKIPPABLE)
    assert not lines & {10, 11, 12, 13}


def test_an_overload_signature_is_not_planted_in():
    lines, _ = _planted_lines(SKIPPABLE)
    assert 17 not in lines, "the overload line"
    assert 21 in lines, "the real function still gets faults"


def test_the_pragma_mutmut_users_write_works_too():
    lines, dropped = _planted_lines("def f(x):\n    return x + 1  # pragma: no mutate\n")
    assert not lines and dropped


def test_a_file_without_marks_is_unchanged():
    source = "def f(x):\n    return x + 1\n"
    lines, dropped = _planted_lines(source)
    assert lines and not dropped
    assert ms.skipped_lines(source) == set()


def test_a_skip_comment_inside_a_string_does_nothing():
    source = 'def f(x):\n    s = "qikly: skip"\n    return x + 1\n'
    assert ms.skipped_lines(source) == set()


def test_the_changed_lines_path_skips_marked_lines_too():
    dropped = []
    found = ms.sites_on("def f(x):\n    return x + 1  # qikly: skip\n", None, dropped)
    assert not found and dropped


def test_the_report_counts_the_faults_it_skipped():
    result = _two_fault_result(skipped=3)
    assert "3 faults were left out" in ms.render(result, [])
    assert "left out" not in ms.render(_two_fault_result(skipped=0), [])


def test_a_marker_on_the_last_line_of_a_wrapped_statement_covers_the_statement():
    source = "x = max(\n    1,\n    2,\n)  # qikly: skip\ny = 5\n"
    lines, dropped = _planted_lines(source)
    assert not lines & {1, 2, 3, 4} and dropped
    assert 5 in lines


def test_a_marker_on_a_wrapped_signature_skips_the_function():
    source = (
        "def f(\n    a=1,\n):  # qikly: skip\n    return a > 2\n\n\ndef g(a=3):\n    return a > 4\n"
    )
    lines, _ = _planted_lines(source)
    assert not lines & {1, 2, 3, 4}
    assert 7 in lines or 8 in lines


def test_a_marker_on_an_if_header_skips_only_the_header():
    source = "def f(x):\n    if x > 1:  # qikly: skip\n        return x + 2\n    return 0\n"
    lines, _ = _planted_lines(source)
    assert 2 not in lines and 3 in lines


def test_the_marker_must_be_the_whole_phrase():
    assert ms.skipped_lines("x = 1  # qikly: skipped? no\n") == set()
    assert ms.skipped_lines("x = 1  #qikly:skip\n") == {1}
    assert ms.skipped_lines("x = 1  # not a marker\n") == set()


def test_the_changes_note_names_the_families_it_was_given():
    """#117: the "nothing to score" messages say what qikly does change."""
    note = ms.changes_note(ms.FAMILIES)
    assert "comparisons" in note and "numbers" in note and "guards" in note
    assert "return values" not in note
    both = ms.changes_note(ms.PR_FAMILIES)
    assert "guards" in both and "return values" in both
    assert "changed strings" in ms.changes_note(ms.FAMILIES, ("strings",))
    assert "changed strings" not in ms.changes_note(ms.FAMILIES)
    assert ms.changes_note(()) == ""


def test_a_run_where_every_fault_is_marked_says_so(tmp_path, monkeypatch, capsys):
    (tmp_path / "a.py").write_text("x = 1 + 2  # qikly: skip\n", encoding="utf-8")
    target = ms.Target("a.py", [(str(tmp_path / "a.py"), "a.py")], ["tests"], str(tmp_path))
    monkeypatch.setattr(ms, "score", lambda *a, **k: None)
    ms.run(target, invoked_from=str(tmp_path))
    out = capsys.readouterr().out
    assert "nothing to score" in out and "left out" in out and "no Python files" not in out


# ------------------------------------------------------- the per-file counts --


def _in(path, family="arithmetic"):
    return {"file": os.path.basename(path), "path": path, "family": family, "change": "x"}


def test_a_folder_report_counts_each_file_separately():
    base = os.path.abspath(os.path.join(os.sep, "proj", "pkg"))
    result = _two_fault_result(
        caught=[_in(os.path.join(base, "a.py")), _in(os.path.join(base, "b.py"))] * 2,
        missed=[_in(os.path.join(base, "b.py")), _in(os.path.join(base, "sub", "c.py"))],
        total=6,
    )
    rows = ms.per_file(result)
    assert [r[0] for r in rows] == ["b.py", "sub/c.py", "a.py"], "most missed first, then by name"
    assert sum(r[1] for r in rows) == 6 and sum(r[3] for r in rows) == 2
    assert {r[0] for r in rows} == {"a.py", "b.py", "sub/c.py"}
    text = ms.render(result, [])
    assert "## By file" in text and "| `b.py` | 3 | 2 | 1 |" in text


def test_a_single_file_report_has_no_per_file_table():
    path = os.path.abspath(os.path.join(os.sep, "proj", "a.py"))
    result = _two_fault_result(caught=[_in(path)], missed=[_in(path)], total=2)
    assert ms.per_file(result) == []
    assert "By file" not in ms.render(result, [])


def test_two_files_with_one_name_get_two_rows():
    a, b = (
        os.path.abspath(os.path.join(os.sep, "p", "a", "util.py")),
        os.path.abspath(os.path.join(os.sep, "p", "b", "util.py")),
    )
    rows = ms.per_file(_two_fault_result(caught=[_in(a)], missed=[_in(b)]))
    assert sorted(r[0] for r in rows) == ["a/util.py", "b/util.py"]


def test_a_pipe_in_a_file_name_cannot_break_the_table():
    a, b = (
        os.path.abspath(os.path.join(os.sep, "p", "a|b.py")),
        os.path.abspath(os.path.join(os.sep, "p", "c.py")),
    )
    text = ms.render(_two_fault_result(caught=[_in(a)], missed=[_in(b)]), [])
    assert r"`a\|b.py`" in text


def test_a_long_per_file_table_is_cut_and_says_so():
    base = os.path.abspath(os.path.join(os.sep, "p"))
    missed = [_in(os.path.join(base, f"f{n:03d}.py")) for n in range(40)]
    text = ms.render(_two_fault_result(caught=[], missed=missed, total=40), [])
    assert text.count("| `f") == ms.BY_FILE_ROWS
    assert "10 more files" in text


SCORE_DISCLAIMER = (
    "This score covers only the kinds of change qikly plants. "
    "It does not show that the code is correct or that error paths are tested."
)


def test_the_plain_text_report_and_console_state_what_the_score_does_not_show(
    tmp_path, monkeypatch, capsys
):
    clean = _two_fault_result(
        missed=[],
        caught=[{"file": "impl.py", "family": "arithmetic", "change": "Lt -> LtE"}],
        total=1,
    )
    clean_report = ms.render(clean, [])
    assert SCORE_DISCLAIMER in clean_report
    assert clean_report.index("What the score cannot tell you") < clean_report.index(
        SCORE_DISCLAIMER
    )
    assert clean_report.rstrip().endswith(SCORE_DISCLAIMER)

    with_miss = _two_fault_result(task="a.py", generated=False)
    miss_report = ms.render(with_miss, [])
    assert SCORE_DISCLAIMER in miss_report
    assert miss_report.index("What the score cannot tell you") < miss_report.index(SCORE_DISCLAIMER)

    target = ms.Target("a.py", [("a.py", "a.py")], ["tests"], str(tmp_path))
    monkeypatch.setattr(ms, "score", lambda *a, **k: dict(with_miss))
    monkeypatch.setattr(ms, "unreachable_criteria", lambda task_id: [])
    ms.run(target, invoked_from=str(tmp_path))
    out_lines = capsys.readouterr().out.rstrip().splitlines()
    assert out_lines and out_lines[-1].endswith(SCORE_DISCLAIMER)


def test_the_json_output_is_unchanged_and_omits_the_report_disclaimer(tmp_path):
    import json

    from qikly import score_output

    result = _two_fault_result(
        task="mod.py",
        caught=[{"file": "mod.py", "path": str(tmp_path / "mod.py"), "family": "x", "change": "a"}],
        missed=[
            {
                "file": "mod.py",
                "path": str(tmp_path / "mod.py"),
                "family": "validation",
                "change": "guard disabled, line 2",
            }
        ],
        total=2,
        attempted=2,
        sites=2,
    )
    record = {"result": result, "command": "qikly --score mod.py", "report": "r.md"}
    raw = score_output.dumps(record, 0, None, None, str(tmp_path))
    assert SCORE_DISCLAIMER not in raw
    document = json.loads(raw)
    assert document["schema"] == 1
    assert document["status"] == "scored"
    assert document["planted"] == 2
    assert document["caught"] == 1
    assert document["missed"] == 1
    assert len(document["misses"]) == 1
    assert document["misses"][0]["change"] == "guard disabled"
    assert SCORE_DISCLAIMER not in document["comment"]


def test_the_docs_state_what_the_score_does_not_show():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("README.md", os.path.join("docs", "GUIDE.md")):
        text = _read(os.path.join(root, rel))
        assert SCORE_DISCLAIMER in " ".join(text.split()), f"{rel} is missing the score disclaimer"


def test_cli_score_plain_text_and_json_preserve_contract(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from qikly import cli

    (tmp_path / "mod.py").write_text("def f(x):\n    return x > 1\n", encoding="utf-8")
    result = _two_fault_result(
        task="mod.py",
        caught=[{"file": "mod.py", "path": str(tmp_path / "mod.py"), "family": "x", "change": "a"}],
        missed=[],
        total=1,
        attempted=1,
        sites=1,
    )
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ms, "score", lambda *a, **k: dict(result))
    monkeypatch.setattr(ms, "unreachable_criteria", lambda task_id: [])

    monkeypatch.setattr(sys, "argv", ["qikly", "--score", "mod.py", "--with-tests", str(tmp_path)])
    assert cli.main() == 0
    plain = capsys.readouterr()
    assert plain.out.count(SCORE_DISCLAIMER) == 1
    assert plain.out.rstrip().splitlines()[-1].endswith(SCORE_DISCLAIMER)
    assert plain.err == ""

    monkeypatch.setattr(
        sys, "argv", ["qikly", "--score", "mod.py", "--with-tests", str(tmp_path), "--json"]
    )
    assert cli.main() == 0
    as_json = capsys.readouterr()
    assert SCORE_DISCLAIMER not in as_json.out
    payload = json.loads(as_json.out)
    assert payload["schema"] == 1
    assert payload["status"] == "scored"
    assert payload["exit_code"] == 0
    assert payload["planted"] == 1 and payload["caught"] == 1 and payload["missed"] == 0
    assert SCORE_DISCLAIMER not in payload["comment"]
    assert SCORE_DISCLAIMER in (tmp_path / payload["report"]).read_text(encoding="utf-8")
    assert SCORE_DISCLAIMER in as_json.err


def test_workspace_omits_its_own_scratch_directory(tmp_path):
    source = tmp_path / "shipping.py"
    source.write_text("def free(total): return total >= 50")
    tests = tmp_path / "tests"
    tests.mkdir()
    scratch = tmp_path / "temp"
    scratch.mkdir()
    target = ms.from_paths(str(source), str(tests))
    copy = ms._workspace(target, str(scratch))
    assert os.path.isfile(os.path.join(copy, "shipping.py"))
    assert not os.path.exists(os.path.join(copy, "temp"))


def test_a_marker_on_the_first_methods_decorator_skips_only_that_method():
    source = (
        "class Cart:\n"
        "    @property  # qikly: skip\n"
        "    def label(self):\n"
        '        return "cart"\n'
        "\n"
        "    def discount(self, n):\n"
        "        return 5 if n > 10 else 0\n"
    )
    assert ms.skipped_lines(source) == {2, 3, 4}
    lines, _ = _planted_lines(source)
    assert 7 in lines, "the unmarked method still gets faults"


def test_a_marker_inside_a_case_does_not_skip_the_whole_match():
    source = (
        "def fee(kind, n):\n"
        "    match kind:\n"
        '        case "bulk":\n'
        "            if n > 10:\n"
        '                raise ValueError("too many")\n'
        "            return n * 2\n"
        "        case _:\n"
        '            print("unknown")  # qikly: skip\n'
        "            return 0\n"
    )
    assert ms.skipped_lines(source) == {8}
    lines, _ = _planted_lines(source)
    assert {4, 6} <= lines, "the other case still gets faults"


def test_a_marker_on_a_match_header_skips_only_the_header():
    source = (
        "def fee(kind, n):\n"
        "    match kind:  # qikly: skip\n"
        '        case "bulk":\n'
        "            return n * 2\n"
    )
    assert ms.skipped_lines(source) == {2}
