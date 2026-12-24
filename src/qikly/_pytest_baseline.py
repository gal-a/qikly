"""Loaded by pytest in one untouched scoring copy, from outside the project."""

from collections import Counter
import json
from pathlib import Path


def pytest_sessionfinish(session, exitstatus):
    try:
        # Use pytest's own categories, including skips during collection. An xfail
        # is also a skipped report underneath, but pytest counts it separately.
        reporter = session.config.pluginmanager.getplugin("terminalreporter")
        stats = getattr(reporter, "stats", None)
        if exitstatus or stats is None:
            return
        skipped = stats.get("skipped", [])
        reasons = Counter()
        for report in skipped:
            detail = report.longrepr
            reason = str(detail[2] if isinstance(detail, tuple) and len(detail) == 3 else detail)
            reasons[reason.removeprefix("Skipped: ")] += 1
        counts = {
            "passed": len(stats.get("passed", [])),
            "skipped": len(skipped),
            "skip_reasons": [
                {"reason": reason, "count": count} for reason, count in sorted(reasons.items())
            ],
        }
        Path(__file__).with_suffix(".json").write_text(json.dumps(counts), encoding="utf-8")
    except Exception:
        # Losing the counts must never turn a passing suite into a failure.
        pass
