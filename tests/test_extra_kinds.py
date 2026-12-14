# -*- coding: utf-8 -*-
"""
The four opt-in kinds of fault (`--score-kinds`): arguments removed, values
replaced by None, string text changed, and break and continue swapped.

They are off by default because a default family would reorder the seeded sample
and move every score taken before it, so the first thing pinned here is that the
default faults are exactly what they were. The rest pin what each kind leaves
out: a blind judging of mutmut's survivors found removals of an argument equal
to its default, None in a message, and changes to a log text mostly noise.
"""

import ast
import os
import shutil
import subprocess
import sys

import pytest

from qikly import mutation as m
from qikly import mutation_score as ms
from qikly import score_questions

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
PRICING = os.path.join(os.path.dirname(HERE), "docs", "examples", "pricing")

CODE = '''\
"""A module docstring."""
import logging

LOG = logging.getLogger("pricing")


def build(x, tags=None, flag=False):
    return x


class Row:
    def __init__(self, row, tags=()):
        super().__init__()
        self.row = row
        self.tags = tags

    def __repr__(self):
        return "Row(%s)" % self.row


def fail(code):
    raise ValueError("bad code %s" % code)


def go(rows, offset=0):
    """Docstring."""
    LOG.info("starting", offset)
    print("rows", rows)
    r = Row(rows[0], tags=rows[1])
    out = build(r, tags=offset, flag=False)
    go(rows, offset)
    a, b = rows
    label = "name"
    message = f"row {a}"
    empty = {}
    return out
'''


def _described(family, source=CODE):
    return [m.make_mutant(source, i, family)[1] for i in range(m.count_sites(source, family))]


def _at(text):
    """The line of CODE holding this text."""
    return [n for n, line in enumerate(CODE.splitlines(), 1) if text in line][0]


def _lines(family):
    return sorted(score_questions.split_change(d)[1] for d in _described(family))


def test_the_default_faults_are_exactly_what_they_were():
    """A new family must never move the seeded sample of the old ones."""
    default = ms.sites(CODE)
    assert {family for family, _, _ in default} <= set(m.FAMILIES)
    assert default == ms.sites(CODE, None, ())
    assert default == ms.sites(CODE, None, ("strings", "none", "arguments"))[: len(default)]


def test_the_default_faults_for_a_small_module_are_pinned():
    source = "def f(x):\n    if x > 3:\n        return 1\n    return 2\n"
    assert ms.sites(source) == [
        ("arithmetic", 0, "int 3 -> 4, line 2"),
        ("arithmetic", 1, "> became >=, line 2"),
        ("arithmetic", 2, "int 1 -> 2, line 3"),
        ("arithmetic", 3, "int 2 -> 3, line 4"),
    ]


def test_every_extra_fault_is_valid_python():
    for family in m.EXTRA_FAMILIES:
        for i in range(m.count_sites(CODE, family)):
            mutated, _ = m.make_mutant(CODE, i, family)
            assert mutated and mutated != ast.unparse(ast.parse(CODE))
            ast.parse(mutated)


def test_arguments_drops_a_keyword_argument_that_matters():
    described = _described("arguments")
    assert f"argument `tags` removed from a call, line {_at('r = Row(')}" in described
    assert f"argument `tags` removed from a call, line {_at('out = build(')}" in described


def test_arguments_leaves_an_argument_equal_to_its_default():
    """`flag=False` is what `build` does anyway, so dropping it changes nothing."""
    assert not any("`flag`" in d for d in _described("arguments"))


def test_arguments_drops_a_last_positional_only_where_the_module_says_it_has_a_default():
    described = _described("arguments")
    assert f"last argument removed from a call, line {_at('    go(rows, offset)')}" in described
    unknown = "def f(x):\n    return other(x, 3)\n"
    assert _described("arguments", unknown) == []


def test_arguments_leaves_logging_print_and_super_init_alone():
    lines = _lines("arguments")
    assert _at("super().__init__") not in lines
    assert _at("LOG.info") not in lines
    assert _at('print("rows"') not in lines


def test_arguments_leaves_a_positional_that_has_no_default():
    source = "def g(a, b):\n    return a\n\n\ndef f(x):\n    return g(x, 1)\n"
    assert _described("arguments", source) == []


def test_none_replaces_a_call_argument_and_an_assigned_value():
    described = _described("none")
    assert any(d.startswith("argument replaced by None") for d in described)
    assert any(d.startswith("assigned value replaced by None") for d in described)


def test_none_leaves_messages_representations_and_empty_values_alone():
    lines = _lines("none")
    for text in (
        '"Row(%s)"',  # __repr__
        "raise ValueError",
        "LOG.info",
        'print("rows"',
        "super().__init__",
        'message = f"row',
        "empty = {}",
        'label = "name"',  # a constant
        "a, b = rows",  # tuple unpacking
    ):
        assert _at(text) not in lines, text


def test_strings_changes_a_data_string_only():
    described = _described("strings")
    assert described == [f"string text changed, line {_at('label = ')}"]


def test_strings_leaves_docstrings_messages_loggers_and_reprs_alone():
    lines = _lines("strings")
    for text in (
        '"""A module',
        'getLogger("pricing")',
        '"Row(%s)"',
        "raise ValueError",
        '"""Docstring',
        "LOG.info",
        'print("rows"',
        'message = f"row',
    ):
        assert _at(text) not in lines, text


def test_strings_leaves_a_sentence_and_an_assert_message_alone():
    source = (
        "def f(x):\n"
        '    assert x, "x must be set"\n'
        '    note = "Please open the file in binary mode"\n'
        '    key = "new_path"\n'
        '    pattern = "%s of %s"\n'
        "    return key\n"
    )
    assert _described("strings", source) == [
        "string text changed, line 4",
        "string text changed, line 5",
    ]


@pytest.mark.parametrize(
    "source",
    [
        'def f(x: "int") -> "str":\n    return x\n',
        'async def f(*a: "int", b: "int" = 1, **k: "int"):\n    return a\n',
        'x: "int" = 1\n',
        'def f(x: list["int"], y: "Row" | None):\n    return x\n',
    ],
)
def test_strings_leaves_string_type_annotations_alone(source):
    assert _described("strings", source) == []


def test_strings_changes_a_value_written_inside_an_annotation():
    """A `Literal` choice or `Annotated` note is data that code can read at run time."""
    source = 'x: Literal["on"]\ny: Annotated["int", "key"]\n'
    assert _described("strings", source) == [
        "string text changed, line 1",
        "string text changed, line 2",
    ]


@pytest.mark.parametrize(
    "source",
    [
        'if __name__ == "__main__":\n    f(1)\n',
        'if "__main__" == __name__:\n    f(1)\n',
    ],
)
def test_strings_leaves_the_main_guard_alone(source):
    assert _described("strings", source) == []


@pytest.mark.parametrize(
    "source",
    [
        '__all__ = ["f", "g"]\n',
        '__all__: "list[str]" = ("f",)\n',
        '__all__ = ["f"] + ["g"]\n__all__ += ["h"]\n',
        '__all__.append("f")\n__all__.extend(["g"])\n',
    ],
)
def test_strings_leaves_the_entries_of_all_alone(source):
    assert _described("strings", source) == []


def test_strings_still_changes_an_ordinary_string_beside_the_ones_left_out():
    source = (
        '__all__ = ["f"]\n\n\n'
        'def f(x: "int") -> "str":\n'
        '    return "__main__" if x == "f" else x\n\n\n'
        'if __name__ == "__main__":\n'
        "    f(1)\n"
    )
    # Two on one line, so each says its column.
    assert _described("strings", source) == [
        "string text changed, line 5, column 31",
        "string text changed, line 5, column 12",
    ]


def test_strings_wraps_the_text():
    mutated, _ = m.make_mutant(CODE, 0, "strings")
    assert "XXnameXX" in mutated


def test_extra_kinds_appear_in_the_site_list_only_when_asked():
    assert not [s for s in ms.sites(CODE) if s[0] in m.EXTRA_FAMILIES]
    asked = ms.sites(CODE, None, ("arguments",))
    assert {s[0] for s in asked} - set(m.FAMILIES) == {"arguments"}


def test_loops_swaps_a_break_for_a_continue_and_back():
    source = "def f(xs):\n    for x in xs:\n        if x:\n            break\n        continue\n"
    assert _described("loops", source) == [
        "break became continue, line 4",
        "continue became break, line 5",
    ]
    # The label alone passes even when the statement is not swapped.
    swapped = []
    for i in range(m.count_sites(source, "loops")):
        mutated, _ = m.make_mutant(source, i, "loops")
        tree = ast.parse(mutated)
        swapped.append(
            [type(n).__name__ for n in ast.walk(tree) if isinstance(n, (ast.Break, ast.Continue))]
        )
    assert swapped == [["Continue", "Continue"], ["Break", "Break"]]


def test_loops_questions_name_the_statement_not_an_inverted_condition():
    # "break became continue" also matches the generic "X became Y" swap, whose
    # question talks about an inverted condition; the loops questions come first.
    assert "`break` is a `continue`" in score_questions.ask("break became continue")
    assert "`continue` is a `break`" in score_questions.ask("continue became break")


def test_loops_is_planted_only_when_asked_for():
    # Through `sites`, which keeps only the kinds in EXTRA_FAMILIES: the swap
    # test above calls make_mutant directly and passes without that entry.
    source = "def f(xs):\n    for x in xs:\n        if x:\n            break\n"
    assert not [s for s in ms.sites(source) if s[0] == "loops"]
    assert [s[2] for s in ms.sites(source, None, ("loops",)) if s[0] == "loops"] == [
        "break became continue, line 4"
    ]


def test_loops_leaves_a_line_with_no_loop_control_alone():
    assert _described("loops", "def f(x):\n    return x + 1\n") == []


def test_a_fault_on_a_skip_line_is_left_out_for_the_new_kinds_too():
    source = "def g(a, b=1):\n    return a\n\n\ndef f(x):\n    return g(x, b=2)  # qikly: skip\n"
    dropped = []
    assert ms.sites(source, dropped, ("arguments",)) == [
        s for s in ms.sites(source, [], ()) if s[0] in m.FAMILIES
    ]
    assert any(d[0] == "arguments" for d in dropped)


@pytest.mark.parametrize(
    "kind",
    [
        "argument `tags` removed from a call, line 3",
        "last argument removed from a call, line 3",
        "argument replaced by None, line 3",
        "argument `tags` replaced by None, line 3",
        "assigned value replaced by None, line 3",
        "string text changed, line 3",
        "break became continue, line 3",
        "continue became break, line 3",
    ],
)
def test_each_new_kind_has_a_question(kind):
    asked = score_questions.ask(kind.rsplit(", line", 1)[0])
    assert asked and asked.startswith("Your tests pass")


def _run(*args, cwd=PRICING):
    return subprocess.run(
        [sys.executable, "-m", "qikly", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1"),
    )


def test_the_flag_needs_score():
    done = _run("--score-kinds", "none")
    assert done.returncode == 2 and "--score-kinds" in done.stderr


def test_an_unknown_kind_is_refused():
    done = _run("--score", "pricing.py", "--with-tests", "tests", "--score-kinds", "colours")
    assert done.returncode == 2
    assert "arguments, none, strings, loops or all" in done.stderr


def test_the_report_says_the_extra_kinds_were_planted(tmp_path):
    where = str(tmp_path / "p")
    shutil.copytree(
        PRICING, where, ignore=shutil.ignore_patterns("__pycache__", "qikly-suite-score")
    )
    plain = _run(
        "--score", "pricing.py", "--with-tests", "tests", "--score-workers", "2", cwd=where
    )
    more = _run(
        "--score", "pricing.py", "--with-tests", "tests", "--score-kinds", "all",
        "--score-workers", "2", cwd=where,
    )  # fmt: skip
    assert plain.returncode in (0, 1) and more.returncode in (0, 1), more.stderr
    assert "Extra kinds of fault" not in plain.stdout
    assert "Extra kinds of fault were planted" in more.stdout


def test_arguments_leaves_a_keyword_the_callee_requires():
    """Dropping a required keyword is a plain TypeError, as a missing positional is."""
    source = (
        "def k(a, *, d):\n    return a\n\n\ndef j(a, d):\n    return a\n\n\nk(1, d=2)\nj(1, d=2)\n"
    )
    assert _described("arguments", source) == []


def test_arguments_does_not_trust_a_function_defined_twice():
    source = "def p(a, b=1):\n    return a\n\n\ndef p(a, b):\n    return a\n\n\np(3, 4)\n"
    assert _described("arguments", source) == []


def test_extra_kinds_on_a_skipped_line_are_counted_when_nothing_else_is_left():
    source = 'def f():\n    return "abc"  # qikly: skip\n'
    dropped = []
    assert ms.sites(source, dropped, ("strings",)) == []
    assert dropped
    assert ms._skipped_everywhere is not None
