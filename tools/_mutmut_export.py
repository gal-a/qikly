"""
Run INSIDE the library's virtual environment, from the folder where mutmut ran:

    python tools/_mutmut_export.py MODULE OUT_SURVIVORS.json OUT_COUNTS.json

Reads mutmut's own result files (mutants/<MODULE>.meta) and writes the surviving mutants with their
diffs, and the counts by status. It imports mutmut, so it only works where mutmut 3.x is installed.
"""

import collections
import json
import sys
from pathlib import Path

from mutmut.mutation.data import SourceFileMutationData
from mutmut.mutation.diff_apply import get_diff_for_mutant
from mutmut.stats import status_by_exit_code

NOT_TESTED = ("not checked", "no tests", "skipped", "check was interrupted by user")


def main(module, out_survivors, out_counts):
    counts = collections.Counter()
    rows = []
    meta = Path("mutants") / (module + ".meta")
    if meta.exists():
        data = SourceFileMutationData(path=Path(module))
        data.load()
        for name, code in sorted(data.exit_code_by_key.items()):
            status = status_by_exit_code[code]
            counts[status] += 1
            if status != "survived":
                continue
            row = {"mutant": name, "line": None, "diff": None}
            try:
                row["diff"] = get_diff_for_mutant(name, path=Path(module))
            except Exception as error:
                row["error"] = repr(error)
            rows.append(row)
    tested = sum(v for k, v in counts.items() if k not in NOT_TESTED)
    summary = {
        "generated": sum(counts.values()),
        "tested": tested,
        "killed": counts["killed"],
        "survived": counts["survived"],
        "timeout": counts["timeout"],
        "no_tests": counts["no tests"],
        "suspicious": counts["suspicious"],
        "all_statuses": dict(counts),
    }
    Path(out_survivors).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    Path(out_counts).write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    main(*sys.argv[1:4])
