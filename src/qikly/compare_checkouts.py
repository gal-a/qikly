"""Collect a reviewed pytest file or compare a pair in two local checkouts."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _record(report_path, module, import_root, test_file, *args):
    """Run only in the child so pytest and the checkout have fresh import state."""
    import pytest

    checkout = Path.cwd()
    test_path = (checkout / test_file).resolve()
    collect_only = not module
    if collect_only:
        nodes = ["--collect-only", str(test_path)]
        plugins = args
    else:
        nodes, plugins = args[:2], args[2:]
        digest_before = _digest(test_path)
    sys.path[:0] = [import_root, str(checkout)]
    evidence = {}
    collected = []
    collection_errors = []
    phases = []

    def module_origin():
        origin = getattr(sys.modules.get(module), "__file__", None)
        return str(Path(origin).resolve()) if origin else None

    class Recorder:
        def pytest_collection_finish(self, session):
            collected[:] = [item.nodeid for item in session.items]
            if collect_only:
                if any(item.path.resolve() != test_path for item in session.items):
                    evidence["error"] = "unexpected_test_file"
                evidence["collected"] = [node.partition("::")[2] for node in collected]

        def pytest_collectreport(self, report):
            if not report.passed:
                collection_errors.append(report.nodeid)
                if collect_only:
                    evidence["error"] = (
                        "collection_skipped" if report.skipped else "collection_failed"
                    )

        def pytest_exception_interact(self, call):
            if collect_only:
                evidence["exception"] = call.excinfo.typename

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
            *(arg for name in plugins for arg in ("-p", name)),
            "--tb=no",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--rootdir",
            str(checkout),
            "--confcutdir",
            str(checkout),
            *nodes,
        ],
        plugins=[Recorder()],
    )
    evidence["pytest_exit_code"] = int(exit_code)
    if collect_only:
        empty = exit_code == pytest.ExitCode.NO_TESTS_COLLECTED and evidence.get("collected") == []
        if "collected" not in evidence or (exit_code and not empty) or phases:
            evidence["error"] = "collection_failed"
    else:
        evidence.update(
            collected=collected,
            collection_errors=collection_errors,
            phases=phases,
            test_sha256=digest_before,
            test_unchanged=digest_before == _digest(checkout / test_file),
            module_origin=module_origin(),
        )
    Path(report_path).write_text(json.dumps(evidence), encoding="utf-8")


_ignore = shutil.ignore_patterns(
    ".git", ".venv", "venv", ".tox", "__pycache__", ".pytest_cache", ".env", ".env.*"
)


def _copy(source, destination):
    # Do not follow symlinks into the original tree or copy an in-tree TMPDIR recursively.
    def excluded(folder, names):
        skipped = _ignore(folder, names)
        for name in names:
            path = Path(folder) / name
            if path == destination.parent:
                skipped.add(name)
            elif name not in skipped and path.is_symlink():
                raise ValueError("comparison requires checkouts without symlinks")
        return skipped

    shutil.copytree(source, destination, ignore=excluded)


def _run(checkout, import_root, test_file, module, nodes, timeout, report_path, python, plugins):
    from qikly.bad_inputs import _kill_tree

    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG", "LC_ALL") if k in os.environ}
    home = report_path.with_suffix(".home")
    home.mkdir()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", HOME=str(home), USERPROFILE=str(home))
    try:
        # Isolated mode keeps this script's directory (including qikly/jira.py) off sys.path.
        run = subprocess.Popen(
            [
                python,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                str(report_path),
                module,
                str(import_root),
                test_file,
                *nodes,
                *plugins,
            ],
            cwd=checkout,
            env=env,
            start_new_session=os.name != "nt",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return {"error": "could_not_start_pytest"}
    try:
        run.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(run)
        return {"error": "timeout"}
    except KeyboardInterrupt:
        _kill_tree(run)
        raise
    if run.returncode:
        return {"error": "pytest_process_failed", "process_exit_code": run.returncode}
    try:
        evidence = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            not module
            and isinstance(evidence, dict)
            and ("error" in evidence or isinstance(evidence.get("collected"), list))
        ):
            return evidence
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


def collect_cases(path, folder, timeout, plugins):
    project = Path(folder).resolve()
    path = path.resolve()
    if not path.is_relative_to(project):
        raise ValueError("collect a file inside the current project")
    relative = path.relative_to(project)
    _validate_plugins(plugins)
    try:
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp).resolve()
            checkout = workspace / "project"
            _copy(project, checkout)
            if not (checkout / relative).is_file():
                return {"error": "test_file_excluded"}
            return _run(
                checkout,
                checkout,
                relative.as_posix(),
                "",
                (),
                timeout,
                workspace / "collection.json",
                sys.executable,
                plugins,
            )
    except (ValueError, OSError):
        return {"error": "could_not_copy_project"}


def _validate_plugins(plugins):
    if any(not name or name.startswith(("-", "no:")) for name in plugins):
        raise ValueError("plugins must be comma-separated plugin names")


def _check_run(evidence, nodes, import_root, digest):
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
        if trigger_call and outcome == "failed" and isinstance(exception, str) and exception:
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


def _export_commit(repo, sha, destination):
    """Read raw blobs so checkout filters, attributes and local edits cannot change the inputs."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"

    def git(*args, data=b"", output=subprocess.PIPE):
        return subprocess.run(
            ["git", "--no-replace-objects", *args],
            cwd=repo,
            env=env,
            input=data,
            stdout=output,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        ).stdout

    oid = sha.encode("ascii")
    if not git("cat-file", "--batch-check", data=oid + b"\n").startswith(oid + b" commit "):
        return "invalid_commit"
    files = []
    for entry in git("ls-tree", "-rz", "--full-tree", sha).split(b"\0"):
        if not entry:
            continue
        info, name = entry.split(b"\t", 1)
        mode, _, blob = info.split()
        path = Path(os.fsdecode(name))
        if path.anchor or ".." in path.parts or (os.name == "nt" and ":" in str(path)):
            return "invalid_git_path"
        if _ignore("", list(path.parts)) or mode == b"160000":
            continue
        if mode not in (b"100644", b"100755"):
            return "unsupported_git_entry"
        files.append((blob, destination / path, mode))
    with TemporaryFile() as objects:
        git(
            "cat-file",
            "--batch",
            data=b"".join(blob + b"\n" for blob, _, _ in files),
            output=objects,
        )
        objects.seek(0)
        for blob, target, mode in files:
            header = objects.readline().split()
            if len(header) != 3 or header[:2] != [blob, b"blob"]:
                return "missing_git_blob"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                remaining = int(header[2])
                while remaining:
                    chunk = objects.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        return "missing_git_blob"
                    handle.write(chunk)
                    remaining -= len(chunk)
            if objects.read(1) != b"\n":
                return "missing_git_blob"
            if mode == b"100755":
                target.chmod(0o755)


NUMBERS = ("timeout", "repeats", "expected_line")
REQUIRED = ("base", "patch", "module", "control", "trigger")
OPTIONAL = ("import_root", "python", "plugins", "expected_exception", "test_source") + NUMBERS


def compare_spec(words, cwd, config=False):
    """Read one comparison. All external paths share the spec's base."""
    from qikly.cli_spec import parse_spec

    required, optional, numbers = REQUIRED, OPTIONAL, NUMBERS
    usage = (
        "To replay, give --check-tests key=value words or one .yaml, .yml or .json file,\n"
        "e.g. qikly --check-tests compare.yaml.\n"
        f"Required: {', '.join(required)}. Optional: {', '.join(optional)}.\n"
        "Use exact pytest node IDs for control and trigger. Separate plugins with commas.\n"
        "For CI, use base=commit:SHA patch=commit:SHA (full commit IDs) with "
        "expected_exception and expected_line."
    )
    options, directory, _ = parse_spec(words, cwd, usage, config=config)
    for key, value in options.items():
        if key not in required + optional:
            raise ValueError(f"Unknown key {key!r}.\n{usage}")
        if key in numbers:
            if type(value) is not int and not (isinstance(value, str) and value.isdecimal()):
                raise ValueError(f"{key} must be a whole number")
            options[key] = int(value)
        elif not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"{key} must be nonempty text")
    missing = [key for key in required if key not in options]
    if missing:
        raise ValueError(f"The replay requires {', '.join(missing)}.\n{usage}")
    if "plugins" in options:
        options["plugin"] = [name.strip() for name in options.pop("plugins").split(",")]
    return compare(directory, repo=cwd, **options)


def compare(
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
    python=None,
    plugin=None,
    repeats=None,
    repo=None,
    test_source=None,
):
    """Run the comparison and return a local JSON-ready evidence record."""
    if not all(part.isidentifier() for part in module.split(".")):
        raise ValueError("module must be a dotted Python module name")
    if (expected_exception is None) != (expected_line is None):
        raise ValueError("give expected_exception and expected_line together")
    if expected_line is not None and (expected_line < 1 or not expected_exception):
        raise ValueError("give a nonempty exception name and a positive test line")
    if base.startswith("rev:") or patch.startswith("rev:"):
        raise ValueError("the prefix is commit:, not rev:, as in base=commit:SHA patch=commit:SHA")
    revisions = base.startswith("commit:") or patch.startswith("commit:")
    if revisions:
        if base == patch or not all(
            re.fullmatch(r"commit:(?:[0-9a-f]{40}|[0-9a-f]{64})", value) for value in (base, patch)
        ):
            raise ValueError(
                "give two distinct full Git commit IDs (40 or 64 hex characters, not a "
                "branch, tag or short ID) as base=commit:SHA patch=commit:SHA"
            )
        if not expected_exception or not expected_exception.isidentifier():
            raise ValueError("commit: requires an expected_exception class and expected_line")
    elif test_source is not None:
        raise ValueError("test_source requires two commit: IDs")
    timeout = 60 if timeout is None else timeout
    if timeout < 1:
        raise ValueError("timeout must be a positive number of seconds")

    repeats = 2 if repeats is None else repeats
    if repeats < 2:
        raise ValueError("repeats must be at least 2")
    if python is None:
        python = sys.executable
    elif os.path.dirname(python):
        # Resolving a virtualenv's interpreter symlink can silently leave that environment.
        python = os.path.abspath(os.path.join(invoked_from, python))
    else:
        python = shutil.which(python)
    if not python or not os.path.isfile(python) or not os.access(python, os.X_OK):
        raise ValueError("python must name a Python executable")
    plugins = plugin or []
    _validate_plugins(plugins)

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
        raise ValueError("control and trigger must name different cases in the same file")
    test_file = files[0].as_posix()
    relative_root = Path(import_root or ".")
    if relative_root.anchor or ".." in relative_root.parts:
        raise ValueError("import_root must be relative to both checkouts")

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
        python=python,
        plugins=plugins,
        repeats=repeats,
        expected_failure=expected,
        observed_failure=None,
        observed_patch_failure=None,
        runs=runs,
    )
    sides = ("base", "patch")
    errors = []
    signatures = {}
    with TemporaryDirectory(prefix="qikly-comparison-") as temporary:
        workspace = Path(temporary).resolve()
        try:
            if revisions:
                checkouts = [workspace / side for side in sides]
                result["commits"] = {"base": base[7:], "patch": patch[7:]}
                for side, checkout in zip(sides, checkouts):
                    try:
                        error = _export_commit(repo, result["commits"][side], checkout)
                    except (OSError, subprocess.SubprocessError):
                        error = "git_export_failed"
                    if error:
                        return dict(result, reason=error, side=side)
                if test_source is not None:
                    result["test_source"] = test_source
                    source = Path(invoked_from) / test_source
                    if not source.is_file():
                        return dict(result, reason="invalid_test_source")
                    reviewed = source.read_bytes()
                    for checkout in checkouts:
                        target = checkout / test_file
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(reviewed)
            else:
                checkouts = [(Path(invoked_from) / path).resolve() for path in (base, patch)]
                result.update(base=str(checkouts[0]), patch=str(checkouts[1]))
                if checkouts[0] == checkouts[1]:
                    raise ValueError("base and patch must be different checkouts")
            roots = [(checkout / relative_root).resolve() for checkout in checkouts]
            for checkout, root in zip(checkouts, roots):
                if not root.is_relative_to(checkout) or not root.is_dir():
                    return dict(result, reason="invalid_import_root")
            if roots[0].is_relative_to(roots[1]) or roots[1].is_relative_to(roots[0]):
                return dict(result, reason="overlapping_import_roots")
            test_paths = [checkout / test_file for checkout in checkouts]
            for checkout, path in zip(checkouts, test_paths):
                if not path.resolve().is_relative_to(checkout) or not path.is_file():
                    return dict(result, reason="invalid_test_file")
            digests = [_digest(path) for path in test_paths]
        except (OSError, RuntimeError):
            return dict(result, reason="unreadable_checkout")
        result["test_sha256"] = dict(zip(sides, digests))
        if digests[0] != digests[1]:
            return dict(result, reason="different_test_files")
        if not revisions:
            for side, source in zip(sides, checkouts):
                checkout = workspace / side
                try:
                    _copy(source, checkout)
                except OSError:
                    return dict(result, reason="checkout_copy_failed")
                if not (checkout / relative_root).is_dir() or not (checkout / test_file).is_file():
                    return dict(result, reason="missing_from_copy")
        for side in sides:
            checkout = workspace / side
            root = checkout / relative_root
            for attempt in range(1, repeats + 1):
                report_path = checkout.parent / f"{side}-{attempt}.json"
                evidence = _run(
                    checkout, root, test_file, module, nodes, timeout, report_path, python, plugins
                )
                signature, error = _check_run(evidence, nodes, root, digests[0])
                runs.append(dict(evidence, side=side, attempt=attempt, issue=error))
                if error:
                    errors.append(error)
                if attempt == 1:
                    first = evidence
                    signatures[side] = signature
                elif first != evidence:
                    errors.append("inconsistent_repeats")
    if errors:
        return dict(result, reason=errors[0])
    failure = signatures["base"]
    result["observed_failure"] = failure
    result["observed_patch_failure"] = signatures["patch"]
    if signatures["patch"] is not None:
        return dict(result, reason="both_fail" if failure else "patch_only_failure")
    if failure is None:
        return dict(result, verdict="both_pass", reason="both_cases_passed_on_both_checkouts")
    if expected is None:
        return dict(result, verdict="candidate", reason="repeatable_base_trigger_failure")
    if expected == failure:
        return dict(result, verdict="signature_matched", reason="expected_base_failure_observed")
    return dict(result, reason="unexpected_failure_signature")


if __name__ == "__main__":
    _record(*sys.argv[1:])
