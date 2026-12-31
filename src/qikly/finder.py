# -*- coding: utf-8 -*-
"""
`--find-candidates`: one report from a project's own pytest run and from
`--bad-inputs`, with the candidates grouped by the kind of edit.

It calls no model and changes nothing of the project's. It reports candidates,
never bugs, and its exit code says whether the run worked, never what it found.

The grouping is by edit: what was done (insert, delete or replace), where it
sits in the input (start, end or inside) and what kind of characters it
touched (control, whitespace, digit, letter, punctuation, non-ASCII, mixed).
A parser that ignores trailing text would otherwise fill the report with one
line per control character; here those are one line. The groups say what was
edited, not why the code accepted it, so a reader still decides the cause.
"""

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

DEFAULT_PYTEST_TIMEOUT = 900
MAX_FAILURES_SHOWN = 20
EXAMPLE_RADIUS = 30


def _char_class(ch):
    if ord(ch) < 32 or ord(ch) == 127:
        return "whitespace" if ch in " \t\r\n" else "control"
    if ch == " ":
        return "whitespace"
    if ord(ch) > 127:
        return "non-ASCII"
    if ch.isdigit():
        return "digit"
    if ch.isalpha():
        return "letter"
    return "punctuation"


def char_class(piece):
    """One word for the characters in `piece`, or "mixed" when there is more than one kind."""
    kinds = {_char_class(c) for c in piece}
    if not kinds:
        return "none"
    return kinds.pop() if len(kinds) == 1 else "mixed"


def classify_edit(seed, edited):
    """
    (operation, position, character class) of the edit that turned `seed` into `edited`.

    operation is insert, delete or replace; position is start, end, inside or
    whole. An insert or delete of a repeated character can sit in several
    places that give the same text (a doubled `}` after a `}`), so for those
    the leftmost and rightmost places are both tried and the edge wins.
    """
    limit = min(len(seed), len(edited))
    prefix = 0
    while prefix < limit and seed[prefix] == edited[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < limit - prefix and seed[len(seed) - 1 - suffix] == edited[len(edited) - 1 - suffix]
    ):
        suffix += 1
    old = seed[prefix : len(seed) - suffix]
    new = edited[prefix : len(edited) - suffix]
    if not old and not new:
        return ("none", "inside", "none")
    if not old:
        op, piece, lo, hi = "insert", new, prefix, prefix
        # Slide the insertion left, then right, over text that gives the same result.
        while lo > 0 and seed[lo - 1] == piece[-1]:
            piece = piece[-1] + piece[:-1]
            lo -= 1
        piece = new
        while hi < len(seed) and seed[hi] == piece[0]:
            piece = piece[1:] + piece[0]
            hi += 1
        at_start, at_end = lo == 0, hi == len(seed)
    elif not new:
        op, piece = "delete", old
        lo = hi = prefix
        span = len(old)
        while lo > 0 and seed[lo - 1] == seed[lo - 1 + span]:
            lo -= 1
        while hi + span < len(seed) and seed[hi] == seed[hi + span]:
            hi += 1
        at_start, at_end = lo == 0, hi + span == len(seed)
    else:
        op, piece = "replace", new
        at_start, at_end = prefix == 0, suffix == 0
    if at_start and at_end:
        position = "whole"
    elif at_start:
        position = "start"
    elif at_end:
        position = "end"
    else:
        position = "inside"
    return (op, position, char_class(piece))


def describe_group(key):
    op, position, kind = key
    where = {
        "start": "at the start",
        "end": "at the end",
        "inside": "inside",
        "whole": "over the whole input",
    }[position]
    what = {
        "insert": "insert",
        "delete": "delete",
        "replace": "replace",
        "none": "no change",
    }[op]
    return "%s %s, %s" % (what, where, "no characters" if kind == "none" else kind + " characters")


def group_candidates(result):
    """
    Candidate rows (the reference rejects, the target accepts) grouped by edit.

    Returns a list of groups, largest first, each with: key, rows (variant
    indices), seeds (how many different seeds), families (names of the edit
    families that produced them) and the first row as the example.
    """
    items, variants = result["items"], result["variants"]
    t, r = result["target_status"], result["reference_status"]
    if r is None:
        return []
    groups = {}
    for k, (target, reference) in enumerate(zip(t, r, strict=True)):
        if reference != "rejected" or target != "accepted":
            continue
        v = variants[k]
        key = classify_edit(result["seed_texts"][v["seed"]], v["text"])
        g = groups.setdefault(key, {"key": key, "rows": [], "seeds": set(), "families": []})
        g["rows"].append(k)
        g["seeds"].add(v["seed"])
        for e in v["entries"]:
            name = items[e]["name"]
            if name not in g["families"]:
                g["families"].append(name)
        g.setdefault("expected", set()).update(
            items[e].get("expected") or "-" for e in v["entries"]
        )
    out = sorted(groups.values(), key=lambda g: (-len(g["rows"]), g["key"]))
    for g in out:
        g["seeds"] = len(g["seeds"])
        g["example"] = g["rows"][0]
    return out


def _show_edit(seed, edited, radius=EXAMPLE_RADIUS):
    at = 0
    limit = min(len(seed), len(edited))
    while at < limit and seed[at] == edited[at]:
        at += 1
    start, end = max(0, at - radius), min(len(edited), at + radius)
    return (
        ("..." if start > 0 else "")
        + repr(edited[start:end])
        + ("..." if end < len(edited) else "")
    )


def _call_snippet(target, path):
    """A one-line python command that calls `target` (MODULE:FUNCTION or FILE.py:FUNCTION) on a file."""
    where, _, func = target.rpartition(":")
    read = "open(%r, encoding='utf-8-sig').read()" % path
    if where.lower().endswith(".py"):
        call = "import runpy; print(runpy.run_path(%r)[%r](%s))" % (where, func, read)
    else:
        call = "import importlib; print(getattr(importlib.import_module(%r), %r)(%s))" % (
            where,
            func,
            read,
        )
    return 'python -c "%s"' % call.replace('"', '\\"')


def write_examples(result, groups, out_dir):
    """Save each group's example input as a file, so a reader can run it by hand. Returns the paths."""
    folder = os.path.join(out_dir, "finder")
    os.makedirs(folder, exist_ok=True)
    paths = []
    for n, g in enumerate(groups, 1):
        path = os.path.join(folder, "group_%d_example.txt" % n)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(result["variants"][g["example"]]["text"])
        paths.append(path)
    return paths


def format_bad_inputs(result, groups, example_paths):
    t, r = result["target_status"], result["reference_status"]
    out = []
    out.append("--bad-inputs: %s on %d seed(s)" % (result["target"], result["seeds"]))
    if r is None:
        accepted = sum(1 for s in t if s == "accepted")
        out.append(
            "  No reference was given, so nothing is listed as a candidate "
            "(the target accepted %d of %d edited inputs). Add reference=MODULE:FUNCTION, "
            "a trusted check that must reject bad input." % (accepted, len(t))
        )
        return out
    rows = sum(len(g["rows"]) for g in groups)
    distinct = len({result["variants"][k]["text"] for g in groups for k in g["rows"]})
    complete = ("accepted", "rejected")
    incomplete = sum(a not in complete or b not in complete for a, b in zip(t, r, strict=True))
    out.append(
        "  candidate rows %d | distinct candidate inputs %d | groups %d | incomplete comparisons %d of %d"
        % (rows, distinct, len(groups), incomplete, len(t))
    )
    if not groups:
        out.append("  none")
        return out
    for n, g in enumerate(groups, 1):
        expected = g.get("expected", set()) - {"-"}
        out.append(
            "  %d. %s: %d candidate rows, %d seed(s), %d edit families"
            % (n, describe_group(g["key"]), len(g["rows"]), g["seeds"], len(g["families"]))
        )
        v = result["variants"][g["example"]]
        out.append("     example: %s" % _show_edit(result["seed_texts"][v["seed"]], v["text"]))
        out.append(
            "     families: %s" % ", ".join(g["families"][:3])
            + (" ..." if len(g["families"]) > 3 else "")
        )
        if expected == {"reject"}:
            out.append("     the catalog says these edits should be rejected")
        out.append("     your code:  %s" % _call_snippet(result["target"], example_paths[n - 1]))
        out.append("     reference:  %s" % _call_snippet(result["reference"], example_paths[n - 1]))
    out.append("  Every edited input and its result: %s" % result["results_path"])
    return out


# --------------------------------------------------------------------------
# pytest
# --------------------------------------------------------------------------


def run_pytest(root, timeout=DEFAULT_PYTEST_TIMEOUT, python=None):
    """
    Run the project's own tests once with the current interpreter and read the
    JUnit file. Nothing is changed in the project beyond what its tests do.

    Returns a dict: ran (False when pytest could not run at all), reason,
    command, counts, failures (a list of {name, file, message}).
    """
    python = python or sys.executable
    folder = tempfile.mkdtemp(prefix="qikly-finder-")
    xml_path = os.path.join(folder, "pytest.xml")
    command = [
        python,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-o",
        "junit_family=xunit1",
        "--junitxml=" + xml_path,
    ]
    shown = "python -m pytest"
    try:
        done = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {
            "ran": False,
            "reason": "pytest did not finish in %d seconds" % timeout,
            "command": shown,
        }
    except OSError as exc:
        return {"ran": False, "reason": "pytest could not start: %s" % exc, "command": shown}
    if done.returncode == 5:
        return {"ran": True, "command": shown, "counts": {}, "failures": [], "no_tests": True}
    if not os.path.isfile(xml_path):
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        return {
            "ran": False,
            "reason": "pytest wrote no result file (exit code %d): %s"
            % (done.returncode, " | ".join(tail)),
            "command": shown,
        }
    try:
        tree = ET.parse(xml_path)
    except ET.ParseError as exc:
        return {
            "ran": False,
            "reason": "pytest's result file could not be read: %s" % exc,
            "command": shown,
        }
    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    failures = []
    for suite in tree.getroot().iter("testsuite"):
        for key in counts:
            counts[key] += int(suite.get(key) or 0)
        for case in suite.iter("testcase"):
            bad = case.find("failure")
            if bad is None:
                bad = case.find("error")
            if bad is None:
                continue
            message = (bad.get("message") or (bad.text or "")).strip().splitlines()
            failures.append(
                {
                    "name": "%s::%s" % (case.get("classname") or "", case.get("name") or ""),
                    "file": case.get("file"),
                    "test": case.get("name") or "",
                    "message": (message[0] if message else "")[:160],
                }
            )
    return {"ran": True, "command": shown, "counts": counts, "failures": failures}


def format_pytest(info):
    out = []
    if not info["ran"]:
        out.append("pytest did not run: %s" % info["reason"])
        return out
    if info.get("no_tests"):
        out.append("pytest: no tests were collected.")
        return out
    c = info["counts"]
    passed = c["tests"] - c["failures"] - c["errors"] - c["skipped"]
    out.append(
        "pytest: %d passed, %d failed, %d errors, %d skipped"
        % (passed, c["failures"], c["errors"], c["skipped"])
    )
    for f in info["failures"][:MAX_FAILURES_SHOWN]:
        reproduce = "python -m pytest %s" % (
            (f["file"] + "::" + f["test"].split("[")[0]) if f.get("file") else '-k "%s"' % f["test"]
        )
        out.append("  FAILED %s" % f["name"])
        if f["message"]:
            out.append("     %s" % f["message"])
        out.append("     reproduce: %s" % reproduce)
    if len(info["failures"]) > MAX_FAILURES_SHOWN:
        out.append("  ... and %d more" % (len(info["failures"]) - MAX_FAILURES_SHOWN))
    return out


NOTE = (
    "These are candidates, not bugs: a failing test may be out of date, and an accepted edited "
    "input may be accepted on purpose. Check each by hand before you rely on it."
)
