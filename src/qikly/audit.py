"""Static call candidates and optional isolated checks of library behavior.

No project code, expression, path or argument is copied into a probe.
The checks use fixed examples and never establish project reachability.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from qikly.source_text import read_source

# Caches, builds and virtualenvs: code there is not yours to audit.
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".tox",
    ".nox",
    "build",
    "dist",
    "node_modules",
    ".idea",
    ".vscode",
    ".eggs",
}

PROBE_TIMEOUT = 120
THIRD_PARTY_TIMEOUT = 300

# Category, description and call names.
SINKS = (
    ("eval", "code evaluation", ("eval", "exec")),
    ("compile", "source compilation", ("compile",)),
    (
        "source-gen",
        "module loads and selected file writes",
        (
            "importlib.import_module",
            "importlib.util.spec_from_file_location",
            "importlib.machinery.SourceFileLoader",
            "pathlib.Path.write_text",
            "pathlib.Path.write_bytes",
        ),
    ),
    (
        "deserialize",
        "deserialization",
        (
            "pickle.loads",
            "pickle.load",
            "marshal.loads",
            "marshal.load",
            "yaml.load",
            "yaml.unsafe_load",
            "dill.loads",
        ),
    ),
    (
        "process",
        "process creation",
        (
            "os.system",
            "os.popen",
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.call",
            "subprocess.check_call",
            "subprocess.check_output",
            "os.execv",
            "os.execve",
            "os.spawnv",
        ),
    ),
    (
        "url-fetch",
        "URL handling",
        (
            "urllib.request.urlopen",
            "urllib.request.urlretrieve",
            "urllib.urlopen",
            "requests.get",
            "requests.post",
            "requests.request",
            "httpx.get",
            "httpx.post",
        ),
    ),
    (
        "decompress",
        "decompression",
        ("zlib.decompress", "lzma.decompress", "bz2.decompress"),
    ),
    (
        "extract",
        "archive extraction",
        (
            "zipfile.ZipFile.extractall",
            "zipfile.ZipFile.extract",
            "tarfile.TarFile.extractall",
            "tarfile.TarFile.extract",
            "shutil.unpack_archive",
        ),
    ),
    (
        "source-read",
        "source inspection",
        ("inspect.findsource", "inspect.getsource", "linecache.getline", "linecache.getlines"),
    ),
    (
        "annotation-eval",
        "type hint resolution",
        ("typing.get_type_hints", "get_type_hints"),
    ),
    (
        "regex",
        "regular expressions",
        ("re.compile", "re.match", "re.search", "re.fullmatch", "regex.compile"),
    ),
)

SINK_IDS = tuple(s[0] for s in SINKS)

_SINK_BY_NAME = {name: sink[0] for sink in SINKS for name in sink[2]}
_LABEL_FOR = {sink[0]: sink[1] for sink in SINKS}


class _UsageError(ValueError):
    """A word after --audit cannot be used, so nothing is scanned."""


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------


def _python_files(folder):
    """Every .py file under folder, skipping caches, builds and virtualenvs."""
    root = Path(folder)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(".py"):
                yield Path(dirpath) / name


def _dotted_name(node):
    """The dotted name of a call target, or None for anything more complex."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = node.value
        if isinstance(base, ast.Call):
            # A method on a call result keeps the callee's name chain, so
            # Path(name).write_text(...) reads as Path.write_text.
            base = _dotted_name(base.func)
        else:
            base = _dotted_name(base)
        return f"{base}.{node.attr}" if base else None
    return None


def _scope(node, parents):
    while node in parents:
        node = parents[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            break
    return node


def _import_aliases(tree, parents):
    """Conflicting bindings in one scope are unsuitable for isolated probes."""
    aliases = {}

    def bind(node, local, target):
        key = (_scope(node, parents), local)
        aliases[key] = target if aliases.get(key, target) == target else None

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                bind(node, alias.asname or alias.name, f"{module}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.partition(".")[0]
                bind(node, alias.asname or head, alias.name if alias.asname else head)
        elif isinstance(node, ast.arg):
            bind(node, node.arg, None)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bind(node, node.id, None)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(node, node.name, None)
    return aliases


def _resolve_call(node, dotted, parents, aliases):
    head, dot, tail = dotted.partition(".")
    scope = _scope(node, parents)
    while True:
        if (scope, head) in aliases:
            target = aliases[scope, head]
            return target + dot + tail if target else None
        if scope not in parents:
            return dotted
        scope = _scope(scope, parents)
        # Class locals are not visible as bare names inside methods.
        while isinstance(scope, ast.ClassDef):
            scope = _scope(scope, parents)


def _enclosing_target(node, parents):
    func = None
    cls = None
    current = parents.get(node)
    while current is not None:
        if func is None and isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func = current
        if cls is None and isinstance(current, ast.ClassDef):
            cls = current
        current = parents.get(current)
    if func is None:
        return "<module>"
    if cls is not None:
        return f"{cls.name}.{func.name}"
    return func.name


def scan_project(folder):
    """
    Every catalog call in the .py files under folder, sorted by file and line.

    Files that cannot be read or parsed are skipped: a syntax error is not a
    sink, and one broken file must not stop the sweep of the rest.
    """
    root = Path(folder)
    hits = []
    skipped = []
    parsed = 0
    for path in _python_files(root):
        try:
            source = read_source(str(path))
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError, ValueError, LookupError, RecursionError) as error:
            skipped.append(
                {"file": path.relative_to(root).as_posix(), "reason": type(error).__name__}
            )
            continue
        parsed += 1
        parents = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        aliases = _import_aliases(tree, parents)
        relative = path.relative_to(root).as_posix()
        calls = sorted(
            (node for node in ast.walk(tree) if isinstance(node, ast.Call)),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for node in calls:
            dotted = _dotted_name(node.func)
            if not dotted:
                continue
            resolved = _resolve_call(node, dotted, parents, aliases)
            # A name bound to something local (a parameter, a reassignment, a
            # conflicting import) is not the catalog call, however it is spelt.
            if resolved is None:
                continue
            sink = _SINK_BY_NAME.get(resolved)
            if sink is None:
                continue
            args = list(node.args) + [keyword.value for keyword in node.keywords]
            nonliteral = any(not isinstance(arg, ast.Constant) for arg in args)
            argnames = []
            for arg in args:
                if (
                    isinstance(arg, ast.Name)
                    and isinstance(arg.ctx, ast.Load)
                    and arg.id not in argnames
                ):
                    argnames.append(arg.id)
            try:
                segment = ast.get_source_segment(source, node) or ast.unparse(node)
            except Exception:
                segment = ast.unparse(node)
            hits.append(
                {
                    "file": relative,
                    "line": node.lineno,
                    "sink": sink,
                    "call": resolved,
                    "label": _LABEL_FOR[sink],
                    "target": _enclosing_target(node, parents),
                    "segment": segment,
                    "nonliteral": nonliteral,
                    "argnames": argnames,
                    "simple": all(isinstance(arg, (ast.Name, ast.Constant)) for arg in args),
                }
            )
    return hits, {"parsed": parsed, "skipped": len(skipped), "omissions": skipped}


# --------------------------------------------------------------------------
# Isolated checks
# --------------------------------------------------------------------------


# Only the lookup key comes from the scanner. Each check ends in one assertion.
_EXAMPLES = {
    "eval": 'assert eval("1 + 1") == 2',
    "exec": 'scope = {}\nexec("value = 2", scope)\nassert scope["value"] == 2',
    "pickle.loads": "import pickle\nassert pickle.loads(pickle.dumps(42)) == 42",
    "marshal.loads": "import marshal\nassert marshal.loads(marshal.dumps(42)) == 42",
    "subprocess.run": (
        "import subprocess, sys\n"
        'result = subprocess.run([sys.executable, "-I", "-c", "pass"])\n'
        "assert result.returncode == 0"
    ),
    "urllib.request.urlopen": (
        "import urllib.request\n"
        'with urllib.request.urlopen("data:text/plain,example") as response:\n'
        "    data = response.read()\n"
        'assert data == b"example"'
    ),
    "shutil.unpack_archive": (
        "import shutil, zipfile\nfrom pathlib import Path\n"
        'with zipfile.ZipFile("example.zip", "w") as archive:\n'
        '    archive.writestr("example.txt", b"example")\n'
        'shutil.unpack_archive("example.zip", "out")\n'
        'assert Path("out/example.txt").read_bytes() == b"example"'
    ),
    "re.compile": 'import re\nassert re.compile("a+").fullmatch("aaa")',
    "importlib.import_module": (
        "import importlib, sys, tempfile\nfrom pathlib import Path\n"
        "with tempfile.TemporaryDirectory() as temp:\n"
        '    (Path(temp) / "qikly_probe_mod.py").write_text("value = 2\\n", encoding="utf-8")\n'
        "    sys.path.insert(0, temp)\n"
        '    module = importlib.import_module("qikly_probe_mod")\n'
        "    assert module.value == 2"
    ),
    "importlib.util.spec_from_file_location": (
        "import importlib.util, tempfile\nfrom pathlib import Path\n"
        "with tempfile.TemporaryDirectory() as temp:\n"
        '    path = Path(temp) / "qikly_probe_mod.py"\n'
        '    path.write_text("value = 2\\n", encoding="utf-8")\n'
        '    spec = importlib.util.spec_from_file_location("qikly_probe_mod", path)\n'
        "    module = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(module)\n"
        "    assert module.value == 2"
    ),
    "pathlib.Path.write_text": (
        "import tempfile\nfrom pathlib import Path\n"
        "with tempfile.TemporaryDirectory() as temp:\n"
        '    path = Path(temp) / "example.txt"\n'
        '    path.write_text("example", encoding="utf-8")\n'
        '    assert path.read_text(encoding="utf-8") == "example"'
    ),
    "pathlib.Path.write_bytes": (
        "import tempfile\nfrom pathlib import Path\n"
        "with tempfile.TemporaryDirectory() as temp:\n"
        '    path = Path(temp) / "example.bin"\n'
        '    path.write_bytes(b"example")\n'
        '    assert path.read_bytes() == b"example"'
    ),
    **{
        f"{name}.decompress": (
            f'import {name}\nassert {name}.decompress({name}.compress(b"example")) == b"example"'
        )
        for name in ("zlib", "bz2", "lzma")
    },
}


def _run_probe(source):
    """Require one complete pytest run and distinguish the final assertion from errors."""
    from qikly.compare_checkouts import _check_run, _digest, _run

    try:
        with tempfile.TemporaryDirectory(prefix="qikly-audit-run-") as temp:
            root = Path(temp).resolve()
            probe = root / "test_audit_probe.py"
            probe.write_text(source, encoding="utf-8")
            digest = _digest(probe)
            nodes = [f"{probe.name}::test_probe"]
            evidence = _run(
                root,
                root,
                probe.name,
                probe.stem,
                nodes,
                PROBE_TIMEOUT,
                root / "evidence.json",
                sys.executable,
                (),
            )
            failure, error = _check_run(evidence, nodes, root, digest)
    except OSError:
        return "probe error"
    if error:
        return "probe error"
    if failure is None:
        return "isolated check passed"
    if failure == {"exception": "AssertionError", "test_line": len(source.rstrip().splitlines())}:
        return "isolated check failed"
    return "probe error"


# --------------------------------------------------------------------------
# Optional third-party tools
# --------------------------------------------------------------------------


def _relative(path, folder):
    if not path:
        return ""
    try:
        return os.path.relpath(str(path), folder).replace(os.sep, "/")
    except (TypeError, ValueError):
        return str(path)


def _third_party(folder):
    """
    Bandit and semgrep findings, if those tools happen to be installed.

    Both are optional enrichment. A missing tool, a timeout, a crash or
    unreadable output yields no findings rather than a failed audit.
    """
    folder = str(folder)
    findings = []
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG", "LC_ALL") if k in os.environ}
    bandit = shutil.which("bandit")
    if bandit:
        try:
            run = subprocess.run(
                [bandit, "-r", folder, "-f", "json", "-q"],
                env=env,
                capture_output=True,
                text=True,
                timeout=THIRD_PARTY_TIMEOUT,
            )
            data = json.loads(run.stdout or "{}") if run.stdout else {}
            for item in data.get("results") or []:
                test_id = str(item.get("test_id") or "")
                findings.append(
                    {
                        "source": "bandit",
                        "file": _relative(item.get("filename", ""), folder),
                        "line": int(item.get("line_number") or 0),
                        "rule": test_id,
                        "message": str(item.get("issue_text") or ""),
                    }
                )
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
            pass
    semgrep = shutil.which("semgrep")
    # Never allow implicit registry configuration, even when logged in.
    rules = Path(folder) / ".semgrep.yml"
    if semgrep and rules.is_file() and not rules.is_symlink():
        try:
            run = subprocess.run(
                [
                    semgrep,
                    "scan",
                    "--json",
                    "--quiet",
                    "--metrics=off",
                    "--disable-version-check",
                    "--config",
                    str(rules),
                    folder,
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=THIRD_PARTY_TIMEOUT,
            )
            data = json.loads(run.stdout or "{}") if run.stdout else {}
            for item in data.get("results") or []:
                check = str(item.get("check_id") or "")
                extra = item.get("extra") or {}
                start = item.get("start") or {}
                findings.append(
                    {
                        "source": "semgrep",
                        "file": _relative(item.get("path", ""), folder),
                        "line": int(start.get("line") or 0),
                        "rule": check,
                        "message": str(extra.get("message") or ""),
                    }
                )
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
            pass
    return findings


# --------------------------------------------------------------------------
# Words and report
# --------------------------------------------------------------------------


def _parse_words(words, folder):
    base = Path(folder or os.getcwd())
    project = None
    sink = None
    probes = None
    as_json = False
    for word in words or []:
        if word == "json":
            as_json = True
            continue
        if "=" in word:
            key, _, value = word.partition("=")
            if key == "sink":
                if value not in SINK_IDS:
                    raise _UsageError(f"Unknown sink {value!r}. Use one of: {', '.join(SINK_IDS)}.")
                sink = value
            elif key == "probes":
                if probes is not None:
                    raise _UsageError("Give probes= once.")
                if value not in ("auto", "none"):
                    raise _UsageError(f"probes must be auto or none, not {value!r}.")
                probes = value
            else:
                raise _UsageError(
                    f"Unknown key {key!r}. --audit takes sink=ID, probes=auto|none, and json."
                )
        else:
            if word == "":
                raise _UsageError("Empty word after --audit.")
            if project is not None:
                raise _UsageError(
                    f"Unexpected word {word!r}. --audit takes one project folder, "
                    "sink=ID, probes=auto|none, and json."
                )
            project = word
    if project is None:
        path = base
    else:
        candidate = Path(project)
        path = candidate if candidate.is_absolute() else base / candidate
    return path.resolve(), sink, probes or "none", as_json


def _format_report(report):
    hits = report["hits"]
    lines = [f"qikly --audit {report['project']}"]
    scan = report["scan"]
    lines.append(f"Files: {scan['parsed']} parsed, {scan['skipped']} skipped.")
    for item in scan["omissions"]:
        lines.append(f"  Skipped {item['file']} ({item['reason']})")
    files = {hit["file"] for hit in hits}
    lines.append(f"Files with static candidates: {len(files)}")
    for sink_id, label, _names in SINKS:
        group = [hit for hit in hits if hit["sink"] == sink_id]
        if not group:
            continue
        lines.append("")
        lines.append(f"== {sink_id} ({len(group)}): {label} ==")
        for hit in group:
            kind = "non-literal args" if hit["nonliteral"] else "literal args"
            lines.append(
                f"  [{hit['sink']}] {hit['file']}:{hit['line']}  "
                f"{hit['target']}  {kind}  {hit['verdict']}"
            )
    third = report["third_party"]
    if not third:
        lines.append("")
        lines.append("Third-party findings: none (bandit and semgrep are optional).")
    else:
        sources = list(dict.fromkeys(item["source"] for item in third))
        for source in sources:
            group = [item for item in third if item["source"] == source]
            lines.append("")
            lines.append(f"== third-party {source} ({len(group)}) ==")
            for item in group[:10]:
                lines.append(f"  [{item['rule']}] {item['file']}:{item['line']}  {item['message']}")
            if len(group) > 10:
                lines.append(f"  ... {len(group) - 10} more")
    probes = report["probes"]
    if probes:
        lines.extend(
            ["", "Isolated library checks using fixed inputs. Project functions did not run."]
        )
        for item in probes:
            lines.append(f"  {item['call']}: {item['verdict']}")
    passed = sum(item["verdict"] == "isolated check passed" for item in probes)
    failed = sum(item["verdict"] == "isolated check failed" for item in probes)
    lines.append("")
    lines.append(
        f"Summary: {len(hits)} static {'candidate' if len(hits) == 1 else 'candidates'}. "
        f"Isolated checks: {passed} passed, "
        f"{failed} failed, {len(probes) - passed - failed} errors."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def audit(words, folder):
    """
    `--audit`: scan, probe, report. Returns the process exit code: 0 when the
    run worked, 1 when the folder was missing or held no parseable Python files, 2 when
    the words were wrong.
    """
    try:
        project, sink_filter, probes_mode, as_json = _parse_words(words, folder)
    except _UsageError as error:
        print(str(error), file=sys.stderr)
        return 2
    if not project.is_dir():
        print(f"No such project folder: {project}", file=sys.stderr)
        return 1
    hits, scan = scan_project(project)
    if not scan["parsed"] and not scan["skipped"]:
        print(f"No .py files found under {project} to audit.", file=sys.stderr)
        return 1
    if sink_filter:
        hits = [hit for hit in hits if hit["sink"] == sink_filter]
    probes = []
    checked = set()
    for hit in hits:
        call = hit["call"]
        simple = hit.pop("simple")
        hit["verdict"] = "static candidate"
        if probes_mode == "none" or not hit["nonliteral"]:
            continue
        if not simple or call not in _EXAMPLES:
            hit["verdict"] = "manual review"
        elif call not in checked:
            checked.add(call)
            body = _EXAMPLES[call]
            source = "def test_probe():\n    " + body.replace("\n", "\n    ") + "\n"
            probes.append({"call": call, "example": body, "verdict": _run_probe(source)})
    report = {
        "probes": probes,
        "project": str(project),
        "hits": hits,
        "scan": scan,
        "third_party": _third_party(project) if scan["parsed"] else [],
    }
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_report(report))
    return 0 if scan["parsed"] else 1
