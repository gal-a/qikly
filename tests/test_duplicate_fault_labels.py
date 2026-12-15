"""
Two faults on one line must not read the same.

`return a % 12 + b % 12` holds the same literal twice, so the report used to
list "int 12 -> 13, line 2" under caught and again under missed, and reading
the tests was the only way to tell which one survived. Such twins add their
column; every other fault reads as before, and so do the questions.
"""

import pytest

from qikly import score_output, score_questions
from qikly.mutation_score import sites, sites_on
from qikly.score_questions import split_change, split_column

DOUBLE = "def f(a, b):\n    return a % 12 + b % 12\n"
SINGLE = "def g(a):\n    x = 5\n    return x + 1\n"
KINDS = ("arguments", "none", "strings", "loops")


def names(source, kinds=()):
    return [described for _, _, described in sites(source, kinds=kinds)]


def test_two_faults_on_one_line_say_their_column():
    assert names(DOUBLE) == [
        "int 12 -> 13, line 2, column 16",
        "int 12 -> 13, line 2, column 25",
    ]
    assert [split_change(n) for n in names(DOUBLE)] == [("int 12 -> 13", 2)] * 2


def test_a_fault_without_a_twin_is_left_alone():
    assert names(SINGLE) == ["int 5 -> 6, line 2", "int 1 -> 2, line 3"]


@pytest.mark.parametrize(
    "line",
    [
        "return a + b + c",
        "return a - (b - c) - d",
        "return (a < b) < c",
        "return a and b or c and d",
        "return a.strip().strip()",
        "return a.f(b).f(c)",
        "return g(g(a, 1), 1)",
        "return f(x=1).f(x=1)",
        "a += b; a += c",
    ],
)
def test_no_two_faults_share_a_name(line):
    source = "def f(a, b, c, d):\n    %s\n" % line
    # sites_on plants every kind, `behaviour` included; sites does not.
    found = [described for _, _, described in sites_on(source, None, kinds=KINDS)]
    assert found
    assert len(set(found)) == len(found)


def test_the_column_counts_characters_not_bytes():
    source = 'def f(a, b):\n    return "ééé" + str(a % 12 + b % 12)\n'
    line = source.splitlines()[1]
    columns = [split_column(n)[0] for n in names(source) if n.startswith("int 12")]
    assert len(columns) == 2
    assert all(line[column - 1 : column + 1] == "12" for column in columns)


def test_a_part_on_a_later_line_says_which_line():
    source = "def f(g, a, b):\n    return g(a,\n             b)\n"
    found = [n for n in names(source, KINDS) if n.startswith("argument replaced")]
    assert found == [
        "argument replaced by None, line 2, column 14",
        "argument replaced by None, line 2, column 14 of line 3",
    ]
    assert split_column(found[1]) == (14, 3)


def test_scoring_only_changed_lines_gives_the_same_name():
    source = "def f(g, a, b):\n    return g(a,\n             b)\n"
    everything = {described for _, _, described in sites_on(source, None, kinds=KINDS)}
    changed = {described for _, _, described in sites_on(source, {3}, kinds=KINDS)}
    assert changed and changed <= everything


def missed(path, described):
    return [{"file": "m.py", "family": "arithmetic", "change": d, "path": path} for d in described]


def test_the_questions_read_as_they_would_without_the_column(tmp_path):
    source = "def f(a, b, x, y):\n    if x < 0 or y < 0:\n        return a % 12 + b % 12\n"
    path = tmp_path / "m.py"
    path.write_text(source, encoding="utf-8")
    described = names(source)
    assert any(", column " in d for d in described)
    plain = [d.split(", column ")[0] for d in described]

    def asked(items):
        return [
            (q["line"], q["question"], q["edge"], q["number"])
            for q in score_questions.build(missed(str(path), items))
        ]

    assert asked(described) == asked(plain)


def test_the_json_and_the_comment_carry_the_column(tmp_path):
    record = {
        "result": {
            "task": "T",
            "baseline": True,
            "total": 2,
            "caught": [],
            "missed": missed(str(tmp_path / "m.py"), names(DOUBLE)),
        },
    }
    document = score_output.build(record, 1, None, None, str(tmp_path))
    assert [(m["line"], m["change"], m["column"]) for m in document["misses"]] == [
        (2, "int 12 -> 13", 16),
        (2, "int 12 -> 13", 25),
    ]
    assert all("column_line" not in m for m in document["misses"])
    text = score_output.comment(document)
    assert "line 2, column 16:" in text and "line 2, column 25:" in text
