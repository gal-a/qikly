# -*- coding: utf-8 -*-
"""
`--find-candidates`: one report from a project's own pytest run and from
`--bad-inputs`, with the candidates grouped by the kind of edit.

It calls no model and changes nothing of the project's. It reports candidates,
never bugs, and its exit code says whether the run worked, never what it found.

The grouping is by edit: what was done (insert, delete or replace), where it
sits in the input (start, end, inside or an edge) and what kind of characters
it touched (control, whitespace, digit, letter, punctuation, non-ASCII, mixed).
A parser that ignores trailing text would otherwise fill the report with one
line per control character; here those are one line. The groups say what was
edited, not why the code accepted it, so a reader still decides the cause.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime

DEFAULT_PYTEST_TIMEOUT = 900
MAX_FAILURES_SHOWN = 20
EXAMPLE_RADIUS = 30


def _char_class(ch):
    if ch in " \t\r\n":
        return "whitespace"
    if ord(ch) < 32 or ord(ch) == 127:
        return "control"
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

    operation is insert, delete, replace or none; position is start, end,
    inside, edge or whole. An insert or delete of a repeated character can sit
    in several places that give the same text (a doubled `}` after a `}`), so
    for those the leftmost and rightmost places are both tried and an edge
    wins. When the places reach both edges (one more `a` in `aa`) it is "edge".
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
    both_edges = False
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
        both_edges = at_start and at_end
        piece = new
    elif not new:
        op, piece = "delete", old
        lo = hi = prefix
        span = len(old)
        while lo > 0 and seed[lo - 1] == seed[lo - 1 + span]:
            lo -= 1
        while hi + span < len(seed) and seed[hi] == seed[hi + span]:
            hi += 1
        at_start, at_end = lo == 0, hi + span == len(seed)
        both_edges = at_start and at_end and len(old) < len(seed)
    else:
        op, piece = "replace", new
        at_start, at_end = prefix == 0, suffix == 0
    if both_edges:
        position = "edge"
    elif at_start and at_end:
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
        "edge": "at an edge",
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
    families that produced them), reject_families (how many of those the
    catalog marks reject) and the first row as the example.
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
        g = groups.setdefault(
            key, {"key": key, "rows": [], "seeds": set(), "families": [], "rejects": set()}
        )
        g["rows"].append(k)
        g["seeds"].add(v["seed"])
        for e in v["entries"]:
            name = items[e]["name"]
            if name not in g["families"]:
                g["families"].append(name)
            if items[e].get("expected") == "reject":
                g["rejects"].add(name)
    out = sorted(groups.values(), key=lambda g: (-len(g["rows"]), g["key"]))
    for g in out:
        g["seeds"] = len(g["seeds"])
        g["reject_families"] = len(g.pop("rejects"))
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


REPRO_TEMPLATE = """\
# Written by qikly --find-candidates. Calls your code and the reference on one
# edited input, each in a fresh process like the --bad-inputs run, and prints what
# each does beside what that run recorded. Nothing here changes your files.
import importlib
import importlib.util
import os
import subprocess
import sys

SPEC = %(spec)r
HERE = os.path.dirname(os.path.abspath(__file__))


def load(target):
    # The same lookup as the --bad-inputs worker: a file path or a module name,
    # then a dotted attribute such as Parser.parse.
    where, _, attr = target.rpartition(":")
    if where.endswith(".py") or "/" in where or "\\\\" in where:
        path = os.path.abspath(where)
        name = "_qikly_target_" + os.path.splitext(os.path.basename(path))[0]
        sys.path.insert(0, os.path.dirname(path))
        found = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(found)
        sys.modules[name] = mod
        found.loader.exec_module(mod)
    else:
        mod = importlib.import_module(where)
    obj = mod
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def run(side):
    with open(os.path.join(HERE, %(example)r), "rb") as handle:
        text = handle.read().decode("utf-8", errors="surrogatepass")
    for entry in reversed(SPEC["sys_path"]):
        sys.path.insert(0, entry)
    try:
        result = load(SPEC[side])(text)
        after = SPEC["after"] if side == "target" else None
        if after:
            result = getattr(result, after[1:])() if after.startswith(".") else load(after)(result)
    except BaseException as exc:
        names = {cls.__name__ for cls in type(exc).__mro__}
        message = " ".join(str(exc)[:80].split())
        shown = "(%%s: %%s)" %% (type(exc).__name__, message)
        return ("rejected " if names & set(SPEC["reject"]) else "other error ") + shown
    return "accepted"


if len(sys.argv) > 1:
    # Keep the result pipe private even if a parser writes to stdout at shutdown.
    with os.fdopen(os.dup(1), "w", encoding="utf-8", errors="backslashreplace") as report:
        os.dup2(2, 1)
        print(run(sys.argv[1]), file=report)
else:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for side, label in (("target", "your code:"), ("reference", "reference:")):
        if side == "reference" and not SPEC["reference"]:
            continue
        done = subprocess.run(
            [sys.executable, os.path.abspath(__file__), side],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        shown = done.stdout.strip() or "no output"
        if done.returncode:
            shown = f"replay failed (exit {done.returncode})"
        if done.returncode or not done.stdout.strip():
            print(f"For diagnostics, run this script by hand with {side} as its only argument.",
                  file=sys.stderr)
        print(label.ljust(11), shown, "(recorded in the run: " + SPEC["recorded"][side] + ")")
"""


def write_examples(result, groups, out_dir, spec):
    """
    Save each group's example input and a small script that calls your code
    and the reference on it, each in a fresh process. Returns the script paths.
    `spec` carries what the script needs: after, reject and sys_path.
    """
    folder = os.path.join(out_dir, "finder")
    os.makedirs(folder, exist_ok=True)
    t, r = result["target_status"], result["reference_status"]
    paths = []
    for n, g in enumerate(groups, 1):
        example = "group_%d_example.txt" % n
        with open(os.path.join(folder, example), "wb") as handle:
            handle.write(
                result["variants"][g["example"]]["text"].encode("utf-8", errors="surrogatepass")
            )
        script = os.path.join(folder, "repro_group_%d.py" % n)
        body = {
            "target": result["target"],
            "reference": result["reference"],
            "after": spec.get("after"),
            "reject": list(spec.get("reject") or ["ValueError"]),
            "sys_path": [os.path.abspath(p) for p in spec.get("sys_path") or []],
            "recorded": {
                "target": t[g["example"]].replace("_", " "),
                "reference": r[g["example"]].replace("_", " ") if r else "none",
            },
        }
        with open(script, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(REPRO_TEMPLATE % {"spec": body, "example": example})
        paths.append(script)
    return paths


def _quote(text):
    """One argument, quoted for the shell family qikly is running in."""
    if os.name == "nt":
        # Forward slashes: Git Bash drops backslashes outside quotes, and cmd and
        # PowerShell read forward slashes in a path as well.
        return subprocess.list2cmdline([text.replace("\\", "/")])
    return shlex.quote(text)


def _command(script):
    return "python " + _quote(script)


def _status_line(statuses):
    counts = {}
    for s in statuses:
        counts[s] = counts.get(s, 0) + 1
    return "accepted %d | rejected %d | other error %d | crashed %d | timeout %d | not run %d" % (
        counts.get("accepted", 0),
        counts.get("rejected", 0),
        counts.get("other_error", 0),
        counts.get("crashed", 0),
        counts.get("timeout", 0),
        counts.get("not_run", 0),
    )


def format_bad_inputs(result, groups, scripts):
    t, r = result["target_status"], result["reference_status"]
    out = []
    out.append("--bad-inputs: %s on %d seed(s)" % (result["target"], result["seeds"]))
    out.append("  target: " + _status_line(t))
    if result["aborted"]:
        out.append("  Stopped early: too many hangs or crashes. Later inputs were not run.")
    if r is None:
        out.append(
            "  No reference was given, so nothing is listed as a candidate. Add "
            "reference=MODULE:FUNCTION, a trusted check that must reject bad input. "
            "Read the counts above: a target that raises an unexpected error is not the "
            "same as one that rejects."
        )
    else:
        out.append("  reference: " + _status_line(r))
        unclean = sum(1 for s in r if s in ("other_error", "crashed", "timeout", "not_run"))
        if unclean * 2 > len(r):
            out.append(
                "  WARNING: the reference did not run cleanly on most inputs, so the list below "
                "says little. Check the reference name and signature, and that a reference which "
                "raises its own exception class has that name in reject=."
            )
        elif "rejected" not in r:
            out.append(
                "  Note: the reference rejected nothing. If it should reject some of these "
                "inputs, check that it raises the exception named in reject=."
            )
        rows = sum(len(g["rows"]) for g in groups)
        distinct = len({result["variants"][k]["text"] for g in groups for k in g["rows"]})
        complete = ("accepted", "rejected")
        incomplete = sum(a not in complete or b not in complete for a, b in zip(t, r, strict=True))
        out.append(
            "  candidate rows %d | distinct candidate inputs %d | groups %d"
            " | incomplete comparisons %d of %d" % (rows, distinct, len(groups), incomplete, len(t))
        )
        if not groups:
            out.append("  none")
        for n, g in enumerate(groups, 1):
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
            if g["reject_families"]:
                out.append(
                    "     the catalog says %d of these %d families should be rejected"
                    % (g["reject_families"], len(g["families"]))
                )
            out.append("     run both on the example: %s" % _command(scripts[n - 1]))
    out.append("  Every edited input and its result: %s" % result["results_path"])
    return out


# --------------------------------------------------------------------------
# pytest
# --------------------------------------------------------------------------

SAFE_ID = re.compile(r"^[\w./:\[\]=,+ -]+$")
RERUN_FROM_FILE = (8, 2)


def _version(text):
    try:
        return tuple(int(x) for x in text.split(".")[:2])
    except (ValueError, AttributeError):
        return None


def run_pytest(root, timeout=DEFAULT_PYTEST_TIMEOUT, python=None):
    """
    Run the project's own tests once with the current interpreter and read the
    result. Nothing is changed in the project beyond what its tests do: the
    cache goes to a temporary folder and no bytecode files are written.

    The exact node id of every failure comes from a small plugin loaded from
    outside the project, not from text the tests may have printed. pytest
    stopping early (exit code 2, 3 or 4) is a run that did not work, not a
    clean run with no failures.

    Returns a dict: ran (False when pytest could not run at all), reason,
    counts, failures (a list of {id, kind, collection, message}), unlisted,
    rerun_file and pytest (its version as a tuple).
    """
    python = python or sys.executable
    folder = tempfile.mkdtemp(prefix="qikly-finder-")
    try:
        xml_path = os.path.join(folder, "pytest.xml")
        shutil.copyfile(
            os.path.join(os.path.dirname(__file__), "_pytest_finder.py"),
            os.path.join(folder, "_qikly_finder.py"),
        )
        command = [
            python,
            "-m",
            "pytest",
            "-q",
            "--continue-on-collection-errors",
            "-p",
            "_qikly_finder",
            "-o",
            "cache_dir=" + os.path.join(folder, "cache"),
            "-o",
            "junit_family=xunit1",
            "--junitxml=" + xml_path,
        ]
        env = dict(
            os.environ,
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONIOENCODING="utf-8",
            PYTHONPATH=os.pathsep.join(p for p in (folder, os.environ.get("PYTHONPATH")) if p),
        )
        try:
            done = subprocess.run(
                command,
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return {"ran": False, "reason": "pytest did not finish in %d seconds" % timeout}
        except OSError as exc:
            return {"ran": False, "reason": "pytest could not start: %s" % exc}
        if done.returncode == 5:
            return {"ran": True, "counts": {}, "failures": [], "no_tests": True}
        if done.returncode not in (0, 1):
            meaning = {2: "interrupted", 3: "internal error", 4: "usage error"}.get(
                done.returncode, "unexpected exit"
            )
            tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
            return {
                "ran": False,
                "reason": "pytest stopped early (exit code %d, %s): %s"
                % (done.returncode, meaning, " | ".join(tail)),
            }
        if not os.path.isfile(xml_path):
            tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
            return {
                "ran": False,
                "reason": "pytest wrote no result file (exit code %d): %s"
                % (
                    done.returncode,
                    " | ".join(tail) or "the process ended without output, possibly from os._exit",
                ),
            }
        try:
            tree = ET.parse(xml_path)
        except ET.ParseError as exc:
            return {"ran": False, "reason": "pytest's result file could not be read: %s" % exc}
        counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
        for suite in tree.getroot().iter("testsuite"):
            for key in counts:
                counts[key] += int(suite.get(key) or 0)
        failures, version, header = [], None, {}
        try:
            with open(os.path.join(folder, "_qikly_finder.jsonl"), encoding="utf-8") as handle:
                for line in handle:
                    row = json.loads(line)
                    if "pytest" in row:
                        version = _version(row["pytest"])
                        header = row
                    else:
                        failures.append(row)
        except (OSError, ValueError):
            pass
        unlisted = max(0, counts["failures"] + counts["errors"] - len(failures))
        rerun_file = None
        if failures:
            parent = os.path.join(tempfile.gettempdir(), "qikly-finder")
            os.makedirs(parent, exist_ok=True)
            keep = tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=parent)
            rerun_file = os.path.join(keep, "rerun.txt")
            seen = []
            for f in failures:
                if f["id"] not in seen:
                    seen.append(f["id"])
            with open(rerun_file, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(seen) + "\n")
        return {
            "ran": True,
            "counts": counts,
            "failures": failures,
            "unlisted": unlisted,
            "rerun_file": rerun_file,
            "pytest": version,
            "stopped": header.get("stopped") or "",
            "collected": header.get("collected"),
        }
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def format_pytest(info, root):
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
    if info.get("stopped"):
        ran = c["tests"]
        collected = info.get("collected")
        left = (
            "; %d of %d collected tests did not run" % (collected - ran, collected)
            if isinstance(collected, int) and collected > ran
            else ""
        )
        out.append(
            "  pytest stopped early (%s)%s. A project's own -x or --maxfail does this."
            % (info["stopped"], left)
        )
    shown = info["failures"][:MAX_FAILURES_SHOWN]
    for f in shown:
        label = (
            "ERROR (while collecting)"
            if f["collection"]
            else ("ERROR (in setup or teardown)" if f.get("kind") == "ERROR" else "FAILED")
        )
        out.append("  %s %s" % (label, f["id"]))
        if f["message"]:
            out.append("     %s" % f["message"])
        if SAFE_ID.match(f["id"]):
            out.append('     reproduce: python -m pytest "%s"' % f["id"])
        else:
            out.append("     reproduce: its id has characters a shell changes; use the rerun file")
    if shown:
        out.append(
            "  (run the commands from %s, or the folder pytest reports as its rootdir)" % root
        )
    version = info.get("pytest")
    if info.get("rerun_file"):
        # Before Python 3.12 argparse reads the file in the locale's code page, so an id
        # with characters outside ASCII may not come back the same.
        readable = sys.version_info >= (3, 12) or all(f["id"].isascii() for f in info["failures"])
        if version and version >= RERUN_FROM_FILE and readable:
            out.append(
                "  rerun all of them: python -m pytest %s" % _quote("@" + info["rerun_file"])
            )
        else:
            out.append(
                "  their ids are in %s, one per line; pytest 8.2 or later can rerun them with "
                "`python -m pytest @FILE`" % info["rerun_file"]
            )
    if info.get("unlisted"):
        out.append(
            "  %d more failing or erroring results are not listed (their ids may repeat, as with "
            "subtests, or could not be read): run pytest to see them." % info["unlisted"]
        )
    if len(info["failures"]) > MAX_FAILURES_SHOWN:
        out.append("  ... and %d more" % (len(info["failures"]) - MAX_FAILURES_SHOWN))
    if any(f["collection"] for f in info["failures"]):
        out.append(
            "  A collection error is often an import that failed: qikly ran pytest with its own "
            "Python, so run qikly from the environment your tests use."
        )
    return out


NOTE = (
    "These are candidates, not bugs: a failing test may be out of date, and an accepted edited "
    "input may be accepted on purpose. Check each by hand before you rely on it."
)
