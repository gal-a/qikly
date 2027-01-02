"""Pending decisions keep their file positions, never a repair vote."""

from qikly.criteria import items


def test_numbers_follow_expanded_yaml_and_each_note_belongs_to_one_item():
    text = """acceptance_criteria:
  #?   1 = f(1) returns 1
  - 1
  #? Drafted from your documentation: wrong example
  #? CHECK: wrong function
  - >
    f(2) returns
    a different value
  #? CHECK: guessed
  - doesn't matter
  #?   1 = f(3) returns 3
  - 8
  - "TODO: decide later"
  #? Drafted from your documentation: example
  - "f(5) returns 5"
  #?   1 = f(6) returns 6
  - "f(6) returns zero"
"""
    rows = items(text)
    assert [(r.position, r.status, r.number) for r in rows] == [
        (1, "unmarked", 1),
        (2, "flagged_docs", None),
        (3, "unconstrained", None),
        (4, "invalid", None),
        (5, "todo", None),
        (6, "docs", 2),
        (7, "unmarked", 3),
    ]
    assert [r.value for r in rows if r.number] == [
        "f(1) returns 1",
        "f(5) returns 5",
        "f(6) returns zero",
    ]
