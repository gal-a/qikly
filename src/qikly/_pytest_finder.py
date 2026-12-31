"""Loaded by pytest for `--find-candidates`, from outside the project.

Writes the exact node id of every failed test, setup or teardown error, and
collection error, so the report never has to read ids out of text that a test
may have printed itself. One JSON object per line, next to this file."""

import json
from pathlib import Path

_rows = []


def _first_line(report):
    try:
        crash = getattr(report.longrepr, "reprcrash", None)
        text = crash.message if crash is not None else str(report.longrepr)
    except Exception:
        text = ""
    lines = (text or "").strip().splitlines()
    return (lines[0] if lines else "")[:160]


def pytest_runtest_logreport(report):
    if report.failed:
        _rows.append(
            {
                "id": report.nodeid,
                "kind": "FAILED" if report.when == "call" else "ERROR",
                "collection": False,
                "message": _first_line(report),
            }
        )


def pytest_collectreport(report):
    if report.failed:
        _rows.append(
            {
                "id": report.nodeid,
                "kind": "ERROR",
                "collection": True,
                "message": _first_line(report),
            }
        )


def pytest_sessionfinish(session, exitstatus):
    try:
        import pytest

        seen = set()
        stopped = str(session.shouldfail or session.shouldstop or "")
        lines = [
            json.dumps(
                {
                    "pytest": pytest.__version__,
                    "collected": session.testscollected,
                    "stopped": stopped,
                }
            )
        ]
        for row in _rows:
            key = (row["id"], row["kind"])
            if key in seen:
                continue
            seen.add(key)
            lines.append(json.dumps(row))
        Path(__file__).with_suffix(".jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        # Losing the ids must never change the outcome of the tests.
        pass
