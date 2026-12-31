"""Compare a reviewed pytest pair in two local checkouts."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _record(report_path, module, import_root, test_file, control, trigger):
    """Run only in the child so pytest and the checkout have fresh import state."""
    import pytest

    checkout = Path.cwd()
    test_path = (checkout / test_file).resolve()
    digest_before = _digest(test_path)
    sys.path[:0] = [import_root, str(checkout)]
    collected = []
    collection_errors = []
    phases = []

    def module_origin():
        origin = getattr(sys.modules.get(module), "__file__", None)
        return str(Path(origin).resolve()) if origin else None

    class Recorder:
        def pytest_collection_finish(self, session):
            collected[:] = [item.nodeid for item in session.items]

        def pytest_collectreport(self, report):
            if not report.passed:
                collection_errors.append(report.nodeid)

        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_runtest_makereport(self, item, call):
            report = yield
            exception = line = None
            if call.excinfo:
                exception = call.excinfo.typename
                for frame in call.excinfo.traceback:
                    if Path(str(frame.path)).resolve() == test_path:
                        line = frame.lineno + 1
            phases.append(
                dict(
                    nodeid=item.nodeid,
                    phase=report.when,
                    outcome="xfail_or_xpass" if hasattr(report, "wasxfail") else report.outcome,
                    exception=exception,
                    test_line=line,
                    module_origin=module_origin(),
                )
            )
            return report

    exit_code = pytest.main(
        [
            "-q",
            "--tb=no",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--rootdir",
            str(checkout),
            "--confcutdir",
            str(checkout),
            control,
            trigger,
        ],
        plugins=[Recorder()],
    )
    evidence = dict(
        collected=collected,
        collection_errors=collection_errors,
        phases=phases,
        pytest_exit_code=int(exit_code),
        test_sha256=digest_before,
        test_unchanged=digest_before == _digest(checkout / test_file),
        module_origin=module_origin(),
    )
    Path(report_path).write_text(json.dumps(evidence), encoding="utf-8")


def _run(checkout, import_root, test_file, module, nodes, timeout, report_path):
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    try:
        run = subprocess.run(
            [
                sys.executable,
                "-E",
                "-B",
                "-X",
                f"pycache_prefix={report_path.parent}",
                str(Path(__file__).resolve()),
                str(report_path),
                module,
                str(import_root),
                test_file,
                *nodes,
            ],
            cwd=checkout,
            env=env,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except OSError:
        return {"error": "could_not_start_pytest"}
    if run.returncode:
        return {"error": "pytest_process_failed", "process_exit_code": run.returncode}
    try:
        evidence = json.loads(report_path.read_text(encoding="utf-8"))
        if isinstance(evidence, dict) and evidence.keys() == {
            "collected",
            "collection_errors",
            "phases",
            "pytest_exit_code",
            "test_sha256",
            "test_unchanged",
            "module_origin",
        }:
            return evidence
    except (OSError, ValueError):
        pass
    return {"error": "missing_or_invalid_pytest_report"}


def _check_run(evidence, nodes, import_root, digest, base):
    """Return the trigger fingerprint, or the reason this run is unusable."""
    if "error" in evidence:
        return None, evidence["error"]
    if evidence["test_sha256"] != digest or evidence["test_unchanged"] is not True:
        return None, "test_file_changed"
    if evidence["collection_errors"] or evidence["collected"] != nodes:
        return None, "unexpected_collection"
    phases = evidence["phases"]
    expected_phases = [(node, phase) for node in nodes for phase in ("setup", "call", "teardown")]
    if not isinstance(phases, list) or len(phases) != len(expected_phases):
        return None, "missing_or_extra_pytest_phases"
    signature = None
    for event, (node, phase) in zip(phases, expected_phases):
        if not isinstance(event, dict) or (event.get("nodeid"), event.get("phase")) != (
            node,
            phase,
        ):
            return None, "unexpected_pytest_phase"
        trigger_call = (node, phase) == (nodes[1], "call")
        origin = event.get("module_origin")
        if origin is not None and (
            not isinstance(origin, str) or not Path(origin).is_relative_to(import_root)
        ):
            return None, "module_imported_outside_root"
        if trigger_call and origin is None:
            return None, "module_missing_at_trigger"
        outcome, exception, line = (event.get(key) for key in ("outcome", "exception", "test_line"))
        if outcome == "passed" and exception is None and line is None:
            continue
        if (
            base
            and trigger_call
            and outcome == "failed"
            and isinstance(exception, str)
            and exception
        ):
            if type(line) is int and line > 0:
                signature = {"exception": exception, "test_line": line}
                continue
        return None, "unexpected_pytest_outcome"
    origin = evidence["module_origin"]
    if origin is not None and (
        not isinstance(origin, str) or not Path(origin).is_relative_to(import_root)
    ):
        return None, "module_imported_outside_root"
    if type(evidence["pytest_exit_code"]) is not int or evidence["pytest_exit_code"] != int(
        signature is not None
    ):
        return None, "unexpected_pytest_exit_code"
    return signature, None


def verify(
    invoked_from,
    base,
    patch,
    module,
    control,
    trigger,
    import_root=None,
    expected_exception=None,
    expected_line=None,
    timeout=None,
):
    """Run the comparison and return a local JSON-ready evidence record."""
    if not all(part.isidentifier() for part in module.split(".")):
        raise ValueError("--module must be a dotted Python module name")
    if (expected_exception is None) != (expected_line is None):
        raise ValueError("give --expected-exception and --expected-line together")
    if expected_line is not None and (expected_line < 1 or not expected_exception):
        raise ValueError("give a nonempty exception name and a positive test line")
    timeout = 60 if timeout is None else timeout
    if timeout < 1:
        raise ValueError("--timeout must be a positive number of seconds")

    nodes = []
    files = []
    for node in (control, trigger):
        file, sep, case = node.partition("::")
        path = Path(file)
        if (
            path.anchor
            or ".." in path.parts
            or path.suffix != ".py"
            or not sep
            or not case
            or file.startswith("-")
        ):
            raise ValueError(
                "give exact checkout-relative pytest node IDs such as tests/test_shop.py::test_checkout[free]"
            )
        nodes.append(f"{path.as_posix()}::{case}")
        files.append(path)
    if files[0] != files[1] or nodes[0] == nodes[1]:
        raise ValueError("--control and --trigger must name different cases in the same file")
    test_file = files[0].as_posix()
    relative_root = Path(import_root or ".")
    if relative_root.anchor or ".." in relative_root.parts:
        raise ValueError("--import-root must be relative to both checkouts")

    expected = (
        None
        if expected_exception is None
        else {"exception": expected_exception, "test_line": expected_line}
    )
    runs = []
    result = dict(
        verdict="inconclusive",
        base=base,
        patch=patch,
        module=module,
        import_root=relative_root.as_posix(),
        control=nodes[0],
        trigger=nodes[1],
        timeout=timeout,
        expected_failure=expected,
        observed_failure=None,
        runs=runs,
    )
    try:
        checkouts = [(Path(invoked_from) / path).resolve() for path in (base, patch)]
        result.update(base=str(checkouts[0]), patch=str(checkouts[1]))
        if checkouts[0] == checkouts[1]:
            raise ValueError("--base and --patch must be different checkouts")
        roots = [(checkout / relative_root).resolve() for checkout in checkouts]
        test_paths = [checkout / test_file for checkout in checkouts]
        for checkout, root, path in zip(checkouts, roots, test_paths):
            if not root.is_relative_to(checkout) or not root.is_dir():
                return dict(result, reason="invalid_import_root")
            if not path.resolve().is_relative_to(checkout) or not path.is_file():
                return dict(result, reason="invalid_test_file")
        if roots[0].is_relative_to(roots[1]) or roots[1].is_relative_to(roots[0]):
            return dict(result, reason="overlapping_import_roots")
        digests = [_digest(path) for path in test_paths]
    except (OSError, RuntimeError):
        return dict(result, reason="unreadable_checkout")
    result["test_sha256"] = dict(zip(("base", "patch"), digests))
    if digests[0] != digests[1]:
        return dict(result, reason="different_test_files")

    errors = []
    signatures = []
    with TemporaryDirectory(prefix="qikly-regression-") as temporary:
        for side, checkout, root in zip(("base", "patch"), checkouts, roots):
            repeats = []
            for attempt in (1, 2):
                report_path = Path(temporary) / f"{side}-{attempt}.json"
                evidence = _run(checkout, root, test_file, module, nodes, timeout, report_path)
                signature, error = _check_run(evidence, nodes, root, digests[0], side == "base")
                repeats.append(evidence)
                signatures.append(signature)
                errors.append(error)
                runs.append(dict(evidence, side=side, attempt=attempt, issue=error))
            if repeats[0] != repeats[1]:
                errors.append("inconsistent_repeats")
    try:
        if (
            any(
                not path.resolve().is_relative_to(checkout)
                for path, checkout in zip(test_paths, checkouts)
            )
            or [_digest(path) for path in test_paths] != digests
        ):
            return dict(result, reason="test_file_changed")
    except (OSError, RuntimeError):
        return dict(result, reason="test_file_changed")
    if any(errors):
        return dict(result, reason=next(error for error in errors if error))
    failure = signatures[0]
    if failure is None:
        return dict(result, verdict="both_pass", reason="both_cases_passed_on_both_checkouts")
    result["observed_failure"] = failure
    if expected is None:
        return dict(result, verdict="candidate", reason="repeatable_base_trigger_failure")
    if expected == failure:
        return dict(result, verdict="signature_matched", reason="expected_base_failure_observed")
    return dict(result, reason="unexpected_failure_signature")


if __name__ == "__main__":
    _record(*sys.argv[1:])
