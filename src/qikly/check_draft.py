"""Local review of a proposed pytest file. Neither the test nor its imports run."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tokenize

from qikly.agent_tools.vacuous_tests import REFUSAL
from qikly.orchestrator.orchestrator import _validate_generated_tests


def _hints(path, folder):
    ty = shutil.which("ty")
    if not ty:
        return None
    try:
        run = subprocess.run(
            [ty, "check", "--output-format", "gitlab", "--python", sys.executable, str(path)],
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
        if run.returncode not in (0, 1):
            return None
        # Diagnostic messages can quote unreviewed source and literal values.
        # Keep just the rule and position in this draft.
        messages = json.loads(run.stdout)
        if not isinstance(messages, list) or (run.returncode and not messages):
            return None
        hints = set()
        for message in messages:
            rule = message["check_name"]
            location = message["location"]
            if (Path(folder) / location["path"]).resolve() != path.resolve():
                continue
            line = int(location["positions"]["begin"]["line"])
            if re.fullmatch("[a-z0-9-]+", rule):
                hints.add((line, rule))
        return sorted(
            hints, key=lambda h: (h[1] != "missing-attribute", h[1] == "unresolved-import", h)
        )
    except (subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError):
        return None


def check(filename, folder):
    path = Path(folder) / filename
    if not path.is_file() or not path.name.endswith((".py", ".py.txt")):
        print("Give --check-draft one existing .py or .py.txt file.", file=sys.stderr)
        return 2
    try:
        with tokenize.open(path) as handle:
            reason = _validate_generated_tests(handle.read(), "draft")
    except (OSError, SyntaxError, UnicodeError, LookupError):
        print("Cannot read the draft as Python source.", file=sys.stderr)
        return 2
    if reason:
        # The retry prompt quotes the assertion, which can contain fixture data.
        print(reason.partition(":")[0] if REFUSAL in reason else reason, file=sys.stderr)
        return 1
    print("Qikly's generated-test checks passed. No tests ran.")
    hints = _hints(path, folder)
    if hints is None:
        print("ty unavailable. To get optional type hints, check that ty runs in this project.")
    elif hints:
        print("Advisory ty findings. Verify the API and import paths in the test environment.")
        for line, rule in hints[:10]:
            print(f"  line {line}  {rule}")
        if len(hints) > 10:
            print(f"  {len(hints) - 10} more. Run ty check on the draft for details.")
    else:
        print("ty reported no findings in the draft.")
    print(
        "For an ambiguous rejection, run a valid control, then change only the trigger "
        "and check the specific outcome."
    )
    return 0
