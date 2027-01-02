"""Read question notes before expansion and filtering erase item positions."""

import re
from dataclasses import dataclass

import yaml

from qikly.score_questions import DROPPED, _reserved_kind, expand_answers, is_todo

CHECK = re.compile(r"#\?[ \t]*CHECK\b")
PROPOSAL = "#? CHECK: proposed by --generate-criteria"


def _has_check(text):
    """A question note can mention the marker without being one. Keep inline checks too."""
    for line in text.splitlines():
        line = line.lstrip()
        if line.startswith("#?"):
            if CHECK.match(line):
                return True
        elif CHECK.search(line):
            return True
    return False


@dataclass(frozen=True)
class Item:
    position: int
    value: str | None
    status: str
    number: int | None


def items(text):
    """One row per file item. Only eligible rows get a test criterion number."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    original = text.split("\n")
    expanded, _, _ = expand_answers(text, keep_dropped=True)
    root = yaml.compose(expanded)
    if not isinstance(root, yaml.MappingNode):
        return []
    marked = _has_check(text)
    lines = expanded.split("\n")
    rows = []
    number = 0
    for key, seq in root.value:
        if marked and key.tag == "tag:yaml.org,2002:merge":
            raise RuntimeError("Expand merged task fields before running a task with CHECK items.")
        if key.value != "acceptance_criteria" or not isinstance(seq, yaml.SequenceNode):
            continue
        # PyYAML assigns an alias its anchor's marks, losing the actual
        # question position. Reusing that value could undo a CHECK.
        if marked and (
            seq.start_mark.index < key.start_mark.index
            or any(
                node.start_mark.index < seq.start_mark.index
                or (i and node.start_mark.index < seq.value[i - 1].end_mark.index)
                for i, node in enumerate(seq.value)
            )
        ):
            raise RuntimeError(
                "Expand YAML aliases in acceptance_criteria before using CHECK items."
            )
        start = key.start_mark.line + 1
        for position, node in enumerate(seq.value, 1):
            notes = [
                line.strip().removeprefix("-").strip()
                for line in lines[start : node.start_mark.line]
            ]
            if position == 1:
                header = lines[key.end_mark.line][key.end_mark.column :]
                notes.append(header.lstrip(" :[\t"))
            # An inline note belongs to this value. Expansion can replace the
            # whole line of a short answer, including its trailing comment.
            end = node.end_mark
            if end.column and end.line < len(lines):
                line = original[end.line]
                if line != lines[end.line] and "#?" in line:
                    notes.append(line[line.find("#?") :].strip())
                else:
                    notes.append(line[end.column :].lstrip(", \t"))
            if isinstance(node, yaml.ScalarNode) and node.style in ("|", ">"):
                notes.append(
                    lines[node.start_mark.line][node.start_mark.column + 1 :].lstrip(
                        "+-0123456789 "
                    )
                )
            start = node.end_mark.line + bool(node.end_mark.column)
            docs = any(
                line.startswith(
                    (
                        "#? Answer below drafted by qikly from your README",
                        "#? Drafted from your documentation",
                    )
                )
                for line in notes
            )
            check = any(CHECK.match(line) for line in notes)
            value = node.value if isinstance(node, yaml.ScalarNode) else None
            if value == DROPPED or (check and value and _reserved_kind(value) == "dm"):
                status = "unconstrained"
            elif not value or not value.strip() or node.tag != "tag:yaml.org,2002:str":
                status = "invalid"
            elif is_todo(value):
                status = "invalid" if " could not be read: " in value else "todo"
            elif PROPOSAL in notes:
                status = "proposal"
            elif check:
                status = "flagged_docs" if docs else "guess"
            else:
                status = "docs" if docs else "unmarked"
                number += 1
            rows.append(
                Item(position, value, status, number if status in ("unmarked", "docs") else None)
            )
    return rows


PENDING = ("guess", "flagged_docs", "proposal")


def decisions(rows, *, drafted=False):
    """Safe for run logs. Eligible positions are in criterion-number order."""
    groups = {"eligible": []}
    for row in rows:
        groups.setdefault(row.status, []).append(row.position)
        if row.number:
            groups["eligible"].append(row.position)
    if drafted and "proposal" in groups:
        groups["new_proposal"] = groups.pop("proposal")
    return groups


def describe(groups):
    """Use only counts and file positions. Question notes can quote source code."""
    from textwrap import wrap

    eligible = groups["eligible"]
    if not any(
        groups.get(k)
        for k in (*PENDING, "new_proposal", "todo", "invalid", "unconstrained", "docs")
    ):
        return []
    lines = [f"Eligible criteria: {len(eligible)}. Items in acceptance_criteria:"]
    for key, label in (
        ("guess", "CHECK guesses"),
        ("flagged_docs", "CHECK flagged documentation"),
        ("proposal", "CHECK saved proposals"),
        ("new_proposal", "CHECK new proposals"),
        ("todo", "Skipped TODOs"),
        ("invalid", "Unreadable answers"),
        ("unconstrained", "Unconstrained (doesn't matter)"),
        ("docs", "Eligible with docs note"),
        ("unmarked", "Eligible unmarked"),
    ):
        if positions := groups.get(key):
            from itertools import groupby

            spans = []
            for _, run in groupby(enumerate(positions), key=lambda pair: pair[1] - pair[0]):
                run = list(run)
                first, last = run[0][1], run[-1][1]
                spans.append(str(first) if first == last else f"{first}-{last}")
            lines.extend(wrap(f"{label} ({len(positions)}): " + ", ".join(spans), 60))
    if any(groups.get(k) for k in (*PENDING, "new_proposal")):
        lines += [
            "CHECK items stay out of test generation and repairs.",
            "To accept, keep or correct the answer and remove its",
            '#? CHECK lines. Use "TODO" to defer or "doesn\'t matter"',
            "to leave the question unconstrained.",
        ]
    elif groups.get("todo") or groups.get("invalid"):
        lines.append("Edit the indicated acceptance_criteria items and rerun.")
    return lines


def write_criteria(path, original, values, *, proposals=False, create=False):
    """Install one validated edit. Keep placeholders when adding proposals."""
    import json
    import os
    import tempfile
    from pathlib import Path

    path = Path(path)
    root = yaml.compose(original)
    keys = [(key, seq) for key, seq in root.value if key.value == "acceptance_criteria"]
    if len(keys) > 1:
        raise ValueError("Use one acceptance_criteria list before writing criteria.")
    expected = yaml.safe_load(original)
    before = expected.get("acceptance_criteria") or []
    prefix = "acceptance_criteria:\n"
    indent = "  "
    start = end = len(original)
    block = None
    if keys:
        key, seq = keys[0]
        if proposals and isinstance(seq, yaml.SequenceNode) and seq.flow_style:
            start = end = seq.end_mark.index - 1
            prefix = ""
            if before:
                last = seq.value[-1].end_mark.index
                if not original[last:start].lstrip().startswith(","):
                    prefix = ","
            block = (
                prefix
                + "\n"
                + ",\n".join(f"  {PROPOSAL}\n  {json.dumps(c)}" for c in values)
                + "\n"
            )
        elif proposals and before:
            # Insert after the last value without re-serializing existing questions.
            last = seq.value[-1].end_mark
            start = end = (
                last.index
                if not last.column
                else original.find("\n", last.index) + 1 or len(original)
            )
            indent = " " * seq.start_mark.column
            prefix = ""
        else:
            start, end = key.start_mark.index, seq.end_mark.index
    if block is None:
        note = f"{indent}{PROPOSAL}\n" if proposals else ""
        block = prefix + "".join(f"{note}{indent}- {json.dumps(c)}\n" for c in values)
        if start and original[start - 1] != "\n":
            block = "\n" + block
    if "\r\n" in original:
        block = block.replace("\n", "\r\n")
    updated = original[:start] + block + original[end:]
    expected["acceptance_criteria"] = (before if proposals else []) + values
    if yaml.safe_load(updated) != expected:
        raise ValueError("Could not safely edit this task. No criteria written.")
    if proposals and not all(row.status == "proposal" for row in items(updated)[-len(values) :]):
        raise ValueError("Could not mark every draft for review. No criteria written.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(updated.encode("utf-8"))
            tmp.close()
            if path.is_symlink() or (
                path.exists() if create else path.read_bytes() != original.encode("utf-8")
            ):
                raise ValueError("Task changed during drafting. Review the file and retry.")
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def suite_receipt(root, text, *, save=False):
    """Bind reusable suites to the task that produced them, never their test labels."""
    import hashlib
    from pathlib import Path

    root = Path(root)
    marker = root / ".qikly-input"
    if not save and not marker.exists():
        # Legacy suites predate the filter. They may contain any marked answer.
        return not _has_check(text)
    digest = hashlib.sha256(text.encode())
    for stage in ("integration", "system", "unit"):
        for path in sorted((root / stage).rglob("*.py")):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    if save:
        marker.write_bytes(digest.digest())
    return marker.read_bytes() == digest.digest()
