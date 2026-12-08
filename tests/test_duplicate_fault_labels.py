"""
Two faults on one line must not read the same.

`return a % 12 + b % 12` holds the same literal twice, so the report used to
list "int 12 -> 13, line 2" under caught and again under missed, and reading
the tests was the only way to tell which one survived. A row gains its column
only when it would otherwise collide with another row.
"""

from qikly import score_output
from qikly.mutation_score import sites
from qikly.score_questions import split_change

DOUBLE = "def f(a, b):\n    return a % 12 + b % 12\n"
SINGLE = "def g(a):\n    x = 5\n    return x + 1\n"


def test_two_faults_on_one_line_are_told_apart():
    described = [row[2] for row in sites(DOUBLE)]
    assert len(described) == 2
    assert len(set(described)) == 2
    assert all(split_change(text)[1] == 2 for text in described)


def test_each_column_points_at_its_own_literal():
    line = DOUBLE.splitlines()[1]
    columns = [int(split_change(row[2])[0].rsplit("col ", 1)[1]) for row in sites(DOUBLE)]
    assert sorted(columns) == [16, 25]
    assert all(line[column - 1 : column + 1] == "12" for column in columns)


def test_a_row_that_does_not_collide_is_left_alone():
    assert [row[2] for row in sites(SINGLE)] == ["int 5 -> 6, line 2", "int 1 -> 2, line 3"]


def test_the_report_and_the_json_carry_the_column(tmp_path):
    described = [row[2] for row in sites(DOUBLE)]
    record = {
        "result": {
            "task": "T",
            "baseline": True,
            "total": len(described),
            "caught": [],
            "missed": [
                {
                    "file": "m.py",
                    "family": "arithmetic",
                    "change": text,
                    "path": str(tmp_path / "m.py"),
                }
                for text in described
            ],
        },
    }
    document = score_output.build(record, 1, None, None, str(tmp_path))
    assert [(miss["line"], miss["change"]) for miss in document["misses"]] == [
        (2, "int 12 -> 13, col 16"),
        (2, "int 12 -> 13, col 25"),
    ]
    text = score_output.comment(document)
    assert "col 16" in text and "col 25" in text
