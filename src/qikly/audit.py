"""List static review candidates or export proposed changes without importing the project."""

import ast
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from qikly.security_faults import fault_for_call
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


def _is_linked_dir(path):
    """A symbolic link or, on Windows, a junction or other reparse point to a folder."""
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None:
        return isjunction(path)
    try:
        attributes = os.lstat(path).st_file_attributes
    except (AttributeError, OSError):
        return False
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _python_files(folder, skipped=None):
    """Regular Python files under folder, excluding links, caches and builds."""
    root = Path(folder)
    for dirpath, dirnames, filenames in os.walk(root):
        kept = []
        for name in sorted(dirnames):
            if name in SKIP_DIRS:
                continue
            full = Path(dirpath) / name
            if _is_linked_dir(full):
                if skipped is not None:
                    skipped.append(
                        {"file": full.relative_to(root).as_posix(), "reason": "linked folder"}
                    )
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            path = Path(dirpath) / name
            try:
                mode = path.lstat().st_mode
            except OSError as error:
                reason = type(error).__name__
            else:
                if stat.S_ISREG(mode):
                    yield path
                    continue
                reason = "symlink" if stat.S_ISLNK(mode) else "not a regular file"
            if skipped is not None:
                skipped.append({"file": path.relative_to(root).as_posix(), "reason": reason})


def _dotted_name(node):
    """Walk long attribute chains without consuming the Python call stack."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
        # Keep the constructor name in calls such as Path(name).write_text(...).
        if isinstance(node, ast.Call):
            node = node.func
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _scope(node, parents):
    while node in parents:
        node = parents[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            break
    return node


def _import_aliases(tree, parents):
    """Ignore names with conflicting bindings in one scope."""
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


def scan_project(folder, *, sink_filter=None, faults_relative_to=None):
    """
    Collect catalog matches or exportable faults, sorted by file and line.

    Files that cannot be read or parsed are skipped: a syntax error is not a
    sink, and one broken file must not stop the sweep of the rest.
    """
    root = Path(folder)
    hits = []
    skipped = []
    parsed = 0
    for path in _python_files(root, skipped):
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
        relative = _relative(path, faults_relative_to or root)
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
            if sink is None or (sink_filter and sink != sink_filter):
                continue
            if faults_relative_to is not None:
                fault = fault_for_call(source, relative, node, resolved)
                if fault:
                    hits.append(fault)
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
                    "verdict": "static candidate",
                }
            )
    return hits, {"parsed": parsed, "skipped": len(skipped), "omissions": skipped}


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
    semgrep = shutil.which("semgrep")
    rules = Path(folder) / ".semgrep.yml"
    if not bandit and not semgrep:
        return findings
    # Pass explicit files so neither tool can rediscover skipped symlinks.
    files = [str(path) for path in _python_files(folder)]
    if not files:
        return findings
    if bandit:
        try:
            run = subprocess.run(
                [bandit, "-f", "json", "-q", *files],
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
    # Never allow implicit registry configuration, even when logged in.
    if semgrep and not rules.is_symlink() and rules.is_file():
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
                    *files,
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


def _parse_words(words, folder, as_json=False):
    base = Path(folder or os.getcwd())
    project = None
    sink = None
    output = "json" if as_json else None
    for word in words or []:
        if word == "output=faults":
            if output is not None:
                raise _UsageError(
                    "Choose one output for --audit: --json or output=faults, not both. "
                    "output=faults already prints one JSON object per line."
                )
            output = word
        elif word.startswith("sink="):
            if sink is not None:
                raise _UsageError("Give sink= once.")
            sink = word.partition("=")[2]
            if sink not in SINK_IDS:
                raise _UsageError(f"Unknown sink {sink!r}. Use one of: {', '.join(SINK_IDS)}.")
        elif "=" in word:
            raise _UsageError(
                f"Unknown key or value {word!r}. --audit takes sink=ID and output=faults, "
                "and the --json flag."
            )
        elif word == "json" and not (project is None and (base / word).is_dir()):
            # A folder named json is still a project folder; any other json means --json.
            raise _UsageError(
                "The word json is not an --audit option. For the JSON report, use the "
                "--json flag: qikly --audit [PROJECT] --json."
            )
        elif not word or project is not None:
            raise _UsageError(f"Unexpected word {word!r}. --audit takes one project folder.")
        else:
            project = word
    return (base / (project or ".")).resolve(), sink, output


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
    lines.append("")
    lines.append(f"Summary: {len(hits)} static {'candidate' if len(hits) == 1 else 'candidates'}.")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def audit(words, folder, as_json=False):
    """Exit 2 on usage errors and 1 if no files parsed or the requested export is empty."""
    try:
        project, sink_filter, output = _parse_words(words, folder, as_json)
    except _UsageError as error:
        print(str(error), file=sys.stderr)
        return 2
    if not project.is_dir():
        print(f"No such project folder: {project}", file=sys.stderr)
        return 1
    export = output == "output=faults"
    hits, scan = scan_project(
        project,
        sink_filter=sink_filter,
        faults_relative_to=Path(folder or ".").resolve() if export else None,
    )
    if not scan["parsed"] and not scan["skipped"]:
        print(f"No .py files found under {project} to audit.", file=sys.stderr)
        return 1
    if export:
        for item in scan["omissions"]:
            print(f"Skipped {item['file']} ({item['reason']})", file=sys.stderr)
        if not hits:
            print(f"No swappable call found under {project}.", file=sys.stderr)
            return 1
        for fault in hits:
            print(json.dumps(fault))
        return 0
    report = {
        "project": str(project),
        "hits": hits,
        "scan": scan,
        "third_party": _third_party(project) if scan["parsed"] else [],
    }
    if output == "json":
        print(json.dumps(report, indent=2))
    else:
        print(_format_report(report))
    return 0 if scan["parsed"] else 1
