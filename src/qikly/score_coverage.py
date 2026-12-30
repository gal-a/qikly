"""Explain missed faults after scoring, without selecting or reordering any tests."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile

from qikly import mutation_score as scoring
from qikly.mutation import site_spans
from qikly.score_output import _code


def _trace(target, code_root, files):
    # A fresh workspace keeps the optional run out of the baseline, timeout
    # calculation and all mutant verdicts. Only the plugin goes on PYTHONPATH.
    with tempfile.TemporaryDirectory() as tmp:
        workspace = scoring._workspace(target, tmp, code_root)
        for path, relative in target.files:
            copy = shutil.copy2(path, os.path.join(workspace, relative))
            if relative in files and scoring.read_source(copy) != files[relative]:
                return "The source changed during scoring. Rerun on a stable checkout."
        env = scoring._suite_env(workspace, target)
        plugin = Path(tmp) / "_qikly_coverage.py"
        shutil.copyfile(Path(__file__).with_name("_pytest_coverage.py"), plugin)
        (Path(tmp) / "files.json").write_text(json.dumps(sorted(files)), encoding="utf-8")
        env["PYTHONPATH"] = os.pathsep.join(p for p in (tmp, env.get("PYTHONPATH")) if p)
        # sys.monitoring does not support switching test contexts on all Pythons.
        env["COVERAGE_CORE"] = "ctrace"
        verdict = scoring._suite_verdict(
            workspace,
            target,
            env,
            plugin=plugin.stem,
            timeout=scoring.suite_limit(scoring.BASELINE_TIMEOUT),
        )
        if verdict == "timeout":
            return "The additional suite run timed out. Check QIKLY_SUITE_TIMEOUT."
        if verdict != "pass":
            return (
                "The additional suite run failed."
                if verdict == "fail"
                else "The tracing plugin or pytest could not complete."
            )
        if (Path(tmp) / "xdist").exists():
            return "The pytest-xdist controller cannot trace its workers. Run pytest without -n for coverage."
        if (Path(tmp) / "already_tracing").exists():
            return (
                "Another coverage.py session is active. Check pytest-cov options in PYTEST_ADDOPTS."
            )
        lines = (Path(tmp) / "observations.jsonl").read_text(encoding="utf-8").splitlines()
        if len(lines) != len(target.suites):
            return "Some test stages produced no trace."
        return [json.loads(line) for line in lines]


def _observations(survivors, runs):
    spans = {}
    for _, relative, source, family, index, _ in survivors:
        key = relative, family
        if key not in spans:
            spans[key] = site_spans(source, family)
        span = spans[key][index]
        if span is None:
            yield {"status": "unavailable", "tests": []}
            continue
        contexts = set()
        for run in runs:
            by_line = run[relative]
            for line in range(span[0], span[1] + 1):
                contexts.update(by_line.get(str(line), []))
        tests = sorted(c for c in contexts if c)
        status = "observed" if tests else "unattributed" if contexts else "not_observed"
        yield {"status": status, "tests": tests, "span": list(span), "outside_test": "" in contexts}


def _unavailable(reason):
    return {"status": "unavailable", "note": f"Coverage unavailable. {reason}"}


def explain(target, code_root, survivors, missed):
    if not missed:
        return {"status": "no_misses", "note": "No missed built-in changes to trace."}
    try:
        if importlib.util.find_spec("coverage") is None:
            return _unavailable("Install coverage.py 7 in Qikly's Python environment.")
        runs = _trace(target, code_root, {c[1]: c[2] for c in survivors})
        if isinstance(runs, str):
            return _unavailable(runs)
        observations = list(_observations(survivors, runs))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return _unavailable("Could not collect or read a complete trace.")
    for item, evidence in zip(missed, observations):
        item["coverage"] = evidence
    return {
        "status": "measured",
        "note": "Coverage shows which tests were active when the original lines ran, "
        "including fixture setup and teardown. A background task started by one test "
        "can run during another. "
        "It cannot prove an assertion checked the change and may miss subprocesses. "
        "Parameter cases are grouped by test.",
    }


def detail(evidence):
    tests = evidence["tests"]
    if tests:
        more = f" and {len(tests) - 3} more" if len(tests) > 3 else ""
        outside = " Also observed outside a test." if evidence["outside_test"] else ""
        return "Observed during " + ", ".join(_code(t) for t in tests[:3]) + more + "." + outside
    if evidence["status"] == "unattributed":
        return "Execution observed outside an identified test, for example during import."
    if evidence["status"] == "not_observed":
        return "No execution observed at these lines."
    return "No source span available."
