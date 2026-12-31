"""
`--extra-faults FILE`: faults written by a person, or by their coding agent.

The built-in faults are mechanical rewrites. They cannot use the wrong variable,
treat seconds as milliseconds or do two steps in the wrong order. Someone who
has read the code can. This reads those faults from a file and hands them to the
same planting that runs the built-in ones. qikly calls no model for it.

The file is JSON Lines, one fault per line:

    {"file": "pricing.py", "original": "days > 30", "replacement": "days >= 30",
     "why": "the boundary at 30 days"}

`original` must appear exactly once in that file. A line that cannot be planted
is refused with its reason and never dropped silently. The replacement is code
that gets run, exactly as the tests are.

Their score is kept apart from the built-in one, which stays comparable with
earlier scores.
"""

import ast
import functools
import json
import os
import re

from qikly import changed_lines
from qikly.source_text import encoding_of, read_source

# The family a candidate from the file carries. Not one of mutation.FAMILIES:
# its candidate holds the finished source where a built-in one holds an index.
FAMILY = "extra"

# Each fault is a full run of the suite.
LIMIT = 200

REQUIRED = ("file", "original", "replacement", "why")


class ExtraFaultsError(ValueError):
    """The file itself cannot be used, so nothing is scored."""


def load(path):
    """
    [(line number, fault or None, reason)] for every line that is not blank.

    Raises ExtraFaultsError when the file cannot be read or holds nothing.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise ExtraFaultsError(
            f"--extra-faults could not read {path}: {type(exc).__name__}. It should be a "
            f"UTF-8 text file with one JSON object per line."
        ) from None
    entries = []
    # Split on newlines only: str.splitlines also splits on characters that are
    # legal inside a JSON string.
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            fault = json.loads(line)
        except (ValueError, RecursionError):
            entries.append((number, None, "is not one JSON object on one line"))
            continue
        if not isinstance(fault, dict):
            entries.append((number, None, "is not a JSON object"))
            continue
        missing = [k for k in REQUIRED if not isinstance(fault.get(k), str)]
        if missing:
            entries.append((number, None, f"needs text for: {', '.join(missing)}"))
        elif not fault["original"]:
            entries.append((number, None, "has an empty original"))
        else:
            entries.append((number, fault, None))
    if not entries:
        raise ExtraFaultsError(f"--extra-faults: {path} holds no faults.")
    return entries


def _same_file(path):
    return os.path.normcase(os.path.realpath(path))


# Both cached: parsing a large module takes a while, and the same faults are
# checked once before anything runs and again when they are planted.
@functools.lru_cache(maxsize=64)
def _tree(source):
    return ast.dump(ast.parse(source))


@functools.lru_cache(maxsize=2 * LIMIT)
def _unplantable(path, source, mutant):
    """Why this changed source cannot be planted, or None."""
    try:
        compile(mutant, path, "exec", dont_inherit=True)
        if ast.dump(ast.parse(mutant)) == _tree(source):
            return "changes only comments or layout"
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "gives code that does not compile"
    return None


def candidates(entries, files, invoked_from=None, changed=None):
    """
    (candidates, refused) for these entries against the files being scored.

    A candidate is the tuple the planting functions take, with the finished
    source where a built-in fault has its index. Only a scored file can be
    changed, so a fault cannot reach a test, a conftest.py or anything outside.
    """
    from qikly.mutation_score import skipped_lines

    scored = {_same_file(path): (path, relative) for path, relative in files}
    sources, out, refused, seen = {}, [], [], set()
    for number, fault, reason in entries:
        if fault is None:
            refused.append((number, reason))
            continue
        named = fault["file"]
        if not os.path.isabs(named):
            named = os.path.join(invoked_from or os.getcwd(), named)
        try:
            found = scored.get(_same_file(named))
        except (OSError, ValueError):
            found = None
        if found is None:
            refused.append((number, f"names {fault['file']!r}, which is not a file being scored"))
            continue
        path, relative = found
        # Before any parsing: nothing past the limit is worth the time.
        if len(out) >= LIMIT:
            refused.append((number, f"is past the limit of {LIMIT} faults"))
            continue
        if path not in sources:
            sources[path] = read_source(path)
        source = sources[path]
        original = fault["original"].replace("\r\n", "\n")
        replacement = fault["replacement"].replace("\r\n", "\n")
        # Overlapping matches count too: "aa" is in "aaa" twice.
        count = len(re.findall(f"(?={re.escape(original)})", source))
        if count != 1:
            refused.append(
                (
                    number,
                    "has an original that is not in the file"
                    if not count
                    else f"has an original found {count} times: include more of the line",
                )
            )
            continue
        at = source.index(original)
        mutant = source[:at] + replacement + source[at + len(original) :]
        # The line the change is on, not the one a leading newline ends.
        lead = len(original) - len(original.lstrip("\n"))
        first = source.count("\n", 0, at + lead) + 1
        last = first + original.strip("\n").count("\n")
        if changed is not None and not changed_lines.touches(
            changed.get(changed_lines.key(path), ()), (first, last)
        ):
            refused.append((number, "does not touch a changed line"))
            continue
        if skipped_lines(source) & set(range(first, last + 1)):
            refused.append((number, "changes a line marked to skip"))
            continue
        try:
            mutant.encode(encoding_of(path))
        except UnicodeEncodeError:
            refused.append((number, "uses a character the file's encoding cannot hold"))
            continue
        why_not = _unplantable(path, source, mutant)
        if why_not:
            refused.append((number, why_not))
            continue
        if (path, mutant) in seen:
            refused.append((number, "repeats an earlier fault"))
            continue
        seen.add((path, mutant))
        described = {"line": first, "why": _one_line(fault["why"])}
        out.append((path, relative, source, FAMILY, mutant, described))
    return out, refused


def _one_line(text):
    """Someone else's text, made safe to print and to put in a Markdown list."""
    text = "".join(c if c.isprintable() else " " for c in text)
    text = " ".join(text.split()).replace("`", "'").replace("<", "(").replace(">", ")")
    return text[:200] or "(no reason given)"


def refusal_lines(refused, shown=5):
    """The console's list of refused lines."""
    lines = [f"  line {number} of the faults file {reason}" for number, reason in refused[:shown]]
    if len(refused) > shown:
        lines.append(f"  and {len(refused) - shown} more refused")
    return lines


def tally(planted, verdicts, refused):
    """The result's own block, apart from the built-in counts."""
    block = {
        "caught": [],
        "missed": [],
        "no_import": [],
        "unrelated": [],
        "timed_out": 0,
        "refused": refused,
    }
    for (path, relative, _, _, _, described), verdict in zip(planted, verdicts):
        item = {"file": os.path.basename(path), "relative": relative, **described}
        if verdict == "pass":
            block["missed"].append(item)
        elif verdict == "unrelated":
            # pytest failed and nothing tied it to this fault: no evidence either way.
            block["unrelated"].append({**item, "exit_code": verdict.code, "reason": verdict.reason})
        elif verdict == "error":
            # pytest could not run the tests and the planted change is why (the
            # output names it, or the untouched run passed). Caught, as in the
            # built-in tally, and listed in no_import to say no assertion noticed it.
            block["no_import"].append(item)
            block["caught"].append(item)
        else:
            block["timed_out"] += verdict == "timeout"
            block["caught"].append(item)
    return block


def headline(block):
    """One line for the console and the report."""
    caught, missed = len(block["caught"]), len(block["missed"])
    total = caught + missed
    said = (
        f"Your extra faults: {caught} of {total} caught, {missed} missed."
        if total
        else "Your extra faults: none could be scored."
    )
    if block["timed_out"]:
        said += f" {block['timed_out']} of the caught ran past the time limit."
    if block["no_import"]:
        said += (
            f" {len(block['no_import'])} of the caught stopped the tests from loading, "
            f"so no assertion noticed {'it' if len(block['no_import']) == 1 else 'them'}."
        )
    if block["unrelated"]:
        said += (
            f" {len(block['unrelated'])} left out because pytest failed for a reason "
            f"unrelated to the change."
        )
    if block["refused"]:
        said += f" {len(block['refused'])} refused."
    return said


def report_lines(block, never_ran=()):
    """The report's section for these faults."""
    lines = [
        "## Your extra faults",
        "",
        headline(block),
        "",
        "These came from your file, and are scored apart from the built-in faults. A miss may "
        "be a fault that changes nothing a test could see.",
        "",
    ]
    if "confirmed" in block:
        lines += [
            f"Previously passing tests failed for {block['confirmed']} of the supplied faults.",
            "",
        ]
    for title, key in (
        ("Missed", "missed"),
        ("Left out, pytest failed for another reason", "unrelated"),
        ("Caught", "caught"),
    ):
        if not block[key]:
            continue
        lines += [f"### {title}", ""]
        for number, item in enumerate(block[key], 1):
            note = (
                " (this file never ran during the tests)"
                if key == "missed" and item["relative"] in never_ran
                else ""
            )
            lines.append(f"{number}. `{item['file']}`, line {item['line']}: {item['why']}{note}")
            if key == "unrelated":
                lines[-1] += f" ({item['reason']})"
        lines.append("")
    if block["refused"]:
        lines += ["### Refused", ""]
        lines += [
            f"- line {number} of the file {_one_line(reason)}"
            for number, reason in block["refused"]
        ]
        lines.append("")
    return lines
