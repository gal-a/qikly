"""Loaded by pytest for `--find-candidates`, from outside the project.

Writes the exact node id of every failed test, setup or teardown error, and
collection error, so the report never has to read ids out of text that a test
may have printed itself. One JSON object per line, next to this file.

While the tests run it also keeps two small files next to this one, so qikly
can say how far a long run has got and what failed before a time limit:
`.progress.json` (tests finished and tests failed so far, replaced whole after
each test) and `.failures.jsonl` (one row per failure, appended as it happens).
"""

import json
import os
from pathlib import Path

_rows = []
_here = Path(__file__)
_progress = {"finished": 0, "failed": 0}
_failed_ids = set()
# Under pytest-xdist the workers load this plugin too; only the main process
# sees every report, so only it writes.
_writer = [True]


def _first_line(report):
    try:
        crash = getattr(report.longrepr, "reprcrash", None)
        text = crash.message if crash is not None else str(report.longrepr)
    except Exception:
        text = ""
    lines = (text or "").strip().splitlines()
    return (lines[0] if lines else "")[:160]


def _note_failure(row):
    _rows.append(row)
    if not _writer[0]:
        return
    try:
        if row["id"] not in _failed_ids:
            _failed_ids.add(row["id"])
            _progress["failed"] += 1
        with open(_here.with_suffix(".failures.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        _write_progress()
    except Exception:
        pass


def _write_progress():
    # Written to a side file and moved into place, so a reader never sees half of it.
    # On Windows the move fails while the reader has the file open; the next test retries.
    try:
        part = _here.with_suffix(".progress.part")
        part.write_text(json.dumps(_progress), encoding="utf-8")
        os.replace(part, _here.with_suffix(".progress.json"))
    except Exception:
        pass


def pytest_configure(config):
    _writer[0] = not hasattr(config, "workerinput")


def pytest_runtest_logreport(report):
    if report.failed:
        _note_failure(
            {
                "id": report.nodeid,
                "kind": "FAILED" if report.when == "call" else "ERROR",
                "collection": False,
                "message": _first_line(report),
            }
        )


def pytest_runtest_logfinish(nodeid, location):
    if _writer[0]:
        _progress["finished"] += 1
        _write_progress()


def pytest_collectreport(report):
    if report.failed:
        _note_failure(
            {
                "id": report.nodeid,
                "kind": "ERROR",
                "collection": True,
                "message": _first_line(report),
            }
        )


def pytest_sessionfinish(session, exitstatus):
    if not _writer[0]:
        return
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
        _here.with_suffix(".jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        # Losing the ids must never change the outcome of the tests.
        pass
