"""
The README's CI badge shows CI's live pass or fail status and carries no test count.

It used to read "3,600+ tests". A count in a badge drifts: it had to be raised by
hand after every batch of merges, and the guard that checked it turned the
whole suite red on a figure that was harmless. The badge links to CI, so the
status is the part that matters and the number is dropped.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _readme():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
        return handle.read()


def test_the_readme_has_a_ci_status_badge_that_links_to_ci():
    found = re.search(
        r"\[!\[tests\]\(https://img\.shields\.io/github/actions/workflow/status/gal-a/qikly/ci\.yml\?[^)]*\)\]"
        r"\(https://github\.com/gal-a/qikly/actions/workflows/ci\.yml\)",
        _readme(),
    )
    assert found, "the README's CI status badge is missing or no longer links to the CI workflow"


def test_the_ci_badge_carries_no_test_count():
    badge = re.search(r"workflow/status/gal-a/qikly/ci\.yml\?[^)\s]*label=([^&)\s]+)", _readme())
    assert badge, "the CI badge has no label"
    assert not re.search(r"\d", badge.group(1)), (
        "the CI badge label should not carry a number: it goes stale after every batch of "
        "merges. Got %r" % badge.group(1)
    )
