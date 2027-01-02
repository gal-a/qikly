"""Read question notes before expansion and filtering erase item positions."""

import re
from dataclasses import dataclass

import yaml

from qikly.score_questions import DROPPED, expand_answers, is_todo

PROPOSAL = "#? CHECK: proposed by --generate-criteria"


@dataclass(frozen=True)
class Item:
    position: int
    value: object
    status: str
    number: int | None


def items(text):
    """One row per file item. Only eligible rows get a test criterion number."""
    expanded, _, _ = expand_answers(text, keep_dropped=True)
    root = yaml.compose(expanded)
    if not isinstance(root, yaml.MappingNode):
        return []
    lines = expanded.split("\n")
    rows = []
    number = 0
    for key, seq in root.value:
        if key.value != "acceptance_criteria" or not isinstance(seq, yaml.SequenceNode):
            continue
        start = key.start_mark.line + 1
        for position, node in enumerate(seq.value, 1):
            notes = [line.strip() for line in lines[start : node.start_mark.line]]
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
            check = any(re.match(r"#\?\s*CHECK\b", line) for line in notes)
            value = node.value if isinstance(node, yaml.ScalarNode) else None
            if value == DROPPED:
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
