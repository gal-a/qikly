"""The bound on the missed share, where a reader meets it: JSON, comment, report, MCP."""

import re

from qikly import mutation_score, runs, score_output


def _result(caught, missed, possible, **over):
    result = {
        "task": "mod.py",
        "baseline": True,
        "caught": [
            {
                "file": "mod.py",
                "path": "/p/mod.py",
                "family": "x",
                "change": "a > 1 -> a >= 1, line 2",
            }
        ]
        * caught,
        "missed": [
            {
                "file": "mod.py",
                "path": "/p/mod.py",
                "family": "x",
                "change": "a > 1 -> a >= 1, line 2",
            }
        ]
        * missed,
        "total": caught + missed,
        "attempted": caught + missed,
        "sites": possible,
        "site_files": 1,
        "unscorable": 0,
        "unrelated": [],
        "unverified": False,
    }
    result.update(over)
    return result


def _document(result, limit=None):
    return score_output.build({"result": result}, 0, None, limit, "/p")


def test_the_json_carries_the_bound_and_the_schema_does_not_change():
    document = _document(_result(16, 14, 90))
    bound = document["missed_bound"]
    assert document["schema"] == 1
    assert bound["planted"] == 30 and bound["missed"] == 14 and bound["possible"] == 90
    assert 0.46 < bound["upper"] < 1
    assert bound["confidence"] == 0.95 and bound["sided"] == "one"
    assert "miss at most" in bound["statement"]


def test_the_comment_carries_the_same_sentence():
    document = _document(_result(16, 14, 90))
    assert document["missed_bound"]["statement"] in document["comment"]


def test_the_comment_escapes_a_file_name_from_the_pull_request():
    result = _result(16, 14, 90)
    for item in result["caught"] + result["missed"]:
        item["path"] = "/p/@octo<b>.py"
    comment = _document(result)["comment"]
    line = next(x for x in comment.splitlines() if "possible faults of these kinds" in x)
    assert "@octo" not in line and "<b>" not in line
    assert "`--score-seed`" in line


def test_no_bound_when_every_possible_fault_was_planted():
    document = _document(_result(16, 14, 30))
    assert document["missed_bound"] is None
    assert "miss at most" not in document["comment"]


def test_the_bound_never_changes_the_counts_or_the_limit_check():
    with_bound = _document(_result(16, 14, 90), limit=3)
    without = _document(_result(16, 14, 30), limit=3)
    for key in ("planted", "caught", "missed", "exit_code", "max_missed"):
        assert with_bound[key] == without[key]
    record = {"result": _result(16, 14, 90)}
    assert score_output.over_limit(record, 3) is True
    assert score_output.over_limit(record, 14) is False


def test_the_report_says_it_after_the_counts():
    text = mutation_score.render(_result(16, 14, 90), [])
    assert text.index("14 of 30 planted faults missed") < text.index("miss at most")


def test_the_headline_pattern_the_mcp_reads_ignores_the_bound_line():
    sentence = mutation_score.bound_sentence(_result(16, 14, 90))
    headline = "[mod.py] 14 of 30 planted faults missed (47%), 16 caught."
    assert runs._HEADLINE_RE.search(headline)
    assert not runs._HEADLINE_RE.search(f"[mod.py] {sentence}")
    assert not re.search(r"planted faults\s+missed", sentence)


def test_the_json_carries_the_escape_rate_beside_the_bound_and_the_bound_is_one_sentence():
    document = _document(_result(16, 14, 90))
    rate = document["escape_rate"]
    assert rate["planted"] == 30 and rate["missed"] == 14 and rate["possible"] == 90
    assert rate["rate"] == 14 / 30
    assert rate["low"] < rate["rate"] < rate["high"]
    assert rate["sided"] == "two" and rate["method"] == "exact (hypergeometric)"
    assert document["missed_bound"]["method"] == "exact (hypergeometric)"
    assert document["schema"] == 1
    # The console, report and comment still carry one sentence, never the two-sided numbers.
    assert "two-sided" not in document["comment"] and "escape_rate" not in document["comment"]


def test_no_escape_rate_when_there_is_no_bound():
    assert _document(_result(16, 14, 30))["escape_rate"] is None
