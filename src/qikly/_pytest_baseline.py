"""Loaded by pytest for the baseline and required extra faults."""

from collections import Counter
import json
from pathlib import Path

import pytest

_raised = set()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_makereport(item, call):
    # A strict XPASS also appears in "failed", but its test body did not raise.
    if call.when == "call" and call.excinfo is not None:
        _raised.add(item.nodeid)


def pytest_sessionfinish(session, exitstatus):
    try:
        # Use pytest's own categories, including skips during collection. An xfail
        # is also a skipped report underneath, but pytest counts it separately.
        reporter = session.config.pluginmanager.getplugin("terminalreporter")
        stats = getattr(reporter, "stats", None)
        if stats is None:
            return
        path = Path(__file__).with_suffix(".json")
        if exitstatus:
            if exitstatus == 1 and not stats.get("error"):
                failed = [r.nodeid for r in stats.get("failed", []) if r.nodeid in _raised]
                path.write_text(json.dumps({"failed_ids": failed}), encoding="utf-8")
            return
        skipped = stats.get("skipped", [])
        reasons = Counter()
        for report in skipped:
            detail = report.longrepr
            reason = str(detail[2] if isinstance(detail, tuple) and len(detail) == 3 else detail)
            reasons[reason.removeprefix("Skipped: ")] += 1
        counts = {
            "passed": len(stats.get("passed", [])),
            "passed_ids": [r.nodeid for r in stats.get("passed", [])],
            "skipped": len(skipped),
            "skip_reasons": [
                {"reason": reason, "count": count} for reason, count in sorted(reasons.items())
            ],
        }
        path.write_text(json.dumps(counts), encoding="utf-8")
    except Exception:
        # Losing the counts must never turn a passing suite into a failure.
        pass
