"""A column reaches the report only when two faults would otherwise read alike (#118)."""

from qikly import score_output


def _record(change):
    return {
        "result": {
            "baseline": True,
            "total": 1,
            "caught": [],
            "missed": [
                {"file": "m.py", "path": "/tmp/m.py", "change": change, "family": "arithmetic"}
            ],
            "kinds": ["arithmetic"],
            "sites": 1,
            "attempted": 1,
        }
    }


def test_a_column_reaches_the_json_and_the_comment():
    document = score_output.build(
        _record("int 12 -> 13, line 2, column 16"), 0, None, None, "/tmp"
    )
    assert document["misses"][0]["column"] == 16
    assert "- `m.py`, line 2, column 16: `int 12 -> 13`" in score_output.comment(document)


def test_an_entry_without_a_column_is_unchanged():
    document = score_output.build(_record("int 12 -> 13, line 2"), 0, None, None, "/tmp")
    assert "column" not in document["misses"][0]
    assert "- `m.py`, line 2: `int 12 -> 13`" in score_output.comment(document)
