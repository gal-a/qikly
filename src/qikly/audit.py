"""
`--audit [PROJECT]`: a deterministic security sweep and the probes that prove it.

A SAST tool flags `zlib.decompress` and stops. The hypothesis audit this mode
grew from went one step further every time: plant a traversal component and
watch the cache directory get wiped, compress 64 MB of zeros into 64 KB and
measure the peak RSS the blob costs, swap an imported module in place and watch
the new default expression execute. Every finding that survived came with a
number, and one claim died because a number refuted it (a "million-element
string" that `BUFFER_SIZE` rejects outright).

This mode is that workflow as code. It scans a small catalog of sinks, emits a
pytest probe for each hit that can be exercised generically, runs the probes
with your permissions, and reports each one as confirmed, not confirmed, or
probe error. A passing probe means the hostile input produced the malicious
effect through that call. A failing probe means it did not, which is evidence,
not a miss.

    qikly --audit                       scan the current folder
    qikly --audit src/                  scan one folder
    qikly --audit . sink=decompress     one sink class only
    qikly --audit . probes=none         scan and report, run no probes
    qikly --audit . json                machine-readable report on stdout

Words are the project folder (the first word without `=`, default the current
folder) and optional `key=value` words: `sink=ID` to keep one class,
`probes=auto|none`, `json`. Exit code says whether the run worked (0), a run
failed (1) or the words were wrong (2); it never says what was found. Free, no
model call, and nothing of yours is modified: probes write only to temporary
folders and the marker files they name.

If bandit or semgrep is on PATH, their findings are merged in as extra
candidates, labeled by source and grouped apart from the catalog hits. They
are optional enrichment, never a dependency: the catalog and the probes are
the capability.
"""

import ast
import bz2
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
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

# (id, label, dotted call names, probe emitter or None). The last component of
# a dotted name also matches a bare call, so `eval(...)` and `get_type_hints`
# work whether or not the module prefix was imported.
SINKS = (
    ("eval", "a string is executed as code", ("eval", "exec"), "eval"),
    ("compile", "source is compiled from a string", ("compile",), None),
    (
        "deserialize",
        "an object graph is rebuilt from bytes",
        (
            "pickle.loads",
            "pickle.load",
            "marshal.loads",
            "marshal.load",
            "yaml.load",
            "yaml.unsafe_load",
            "dill.loads",
        ),
        "deserialize",
    ),
    (
        "process",
        "a shell command runs",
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
        "process",
    ),
    (
        "url-fetch",
        "a URL is fetched",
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
        "url",
    ),
    (
        "decompress",
        "bytes expand without a size limit",
        ("zlib.decompress", "lzma.decompress", "bz2.decompress"),
        "bomb",
    ),
    (
        "extract",
        "archive members are written to disk",
        (
            "zipfile.ZipFile.extractall",
            "zipfile.ZipFile.extract",
            "tarfile.TarFile.extractall",
            "tarfile.TarFile.extract",
            "shutil.unpack_archive",
        ),
        "traversal",
    ),
    (
        "source-read",
        "source is read back from disk after import",
        ("inspect.findsource", "inspect.getsource", "linecache.getline", "linecache.getlines"),
        None,
    ),
    (
        "annotation-eval",
        "type hints are evaluated from strings",
        ("typing.get_type_hints", "get_type_hints"),
        None,
    ),
    (
        "regex",
        "a pattern is compiled from untrusted text",
        ("re.compile", "re.match", "re.search", "re.fullmatch", "regex.compile"),
        "redos",
    ),
)

SINK_IDS = tuple(s[0] for s in SINKS)

_SINK_BY_NAME = {name: sink[0] for sink in SINKS for name in sink[2]}
_BARE_BUILTINS = {"eval", "exec", "compile", "get_type_hints"}
_EMITTER_FOR = {sink[0]: sink[3] for sink in SINKS}
_LABEL_FOR = {sink[0]: sink[1] for sink in SINKS}

# Modules the generated probes import into their namespace when they exist.
# Third-party names are best effort: a probe for a stdlib sink must not fail
# because requests or dill is not installed.
_PROBE_MODULES = (
    "os",
    "sys",
    "zlib",
    "lzma",
    "bz2",
    "pickle",
    "marshal",
    "subprocess",
    "zipfile",
    "tarfile",
    "urllib.request",
    "requests",
    "httpx",
    "dill",
    "yaml",
    "re",
    "regex",
    "shutil",
    "typing",
    "inspect",
    "linecache",
)

# A group ending in + or * followed by another quantifier, e.g. (a+)+.
_NESTED_QUANTIFIER = re.compile(r"\([^()]*[+*]\)\s*[+*{]")

_BOMB_CACHE = {}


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
        base = _dotted_name(node.value)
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


def _literal_pattern(node):
    first = node.args[0] if node.args else None
    if first is None:
        for keyword in node.keywords:
            if keyword.arg == "pattern":
                first = keyword.value
                break
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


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
        relative = os.path.relpath(str(path), str(root)).replace(os.sep, "/")
        calls = sorted(
            (node for node in ast.walk(tree) if isinstance(node, ast.Call)),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for node in calls:
            dotted = _dotted_name(node.func)
            if not dotted:
                continue
            resolved = _resolve_call(node, dotted, parents, aliases)
            sink = _SINK_BY_NAME.get(resolved or dotted)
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
                    "pattern": _literal_pattern(node) if sink == "regex" else None,
                }
            )
    return hits, {"parsed": parsed, "skipped": len(skipped), "omissions": skipped}


# --------------------------------------------------------------------------
# Probe emitters
# --------------------------------------------------------------------------


def _indent(lines, spaces=8):
    pad = " " * spaces
    return "".join(pad + line + "\n" for line in lines)


def _probe_source(hit, body):
    """A complete pytest module with one test_probe() around the given body."""
    names = sorted({name for sink in SINKS if sink[0] == hit["sink"] for name in sink[2]})
    head = [
        "import importlib",
        "import os",
        "import re",
        "try:",
        "    import resource",
        "except ImportError:  # Windows has no resource module.",
        "    resource = None",
        "import shutil",
        "import sys",
        "import tempfile",
        "import time",
        "from pathlib import Path",
        "",
        "",
        "def test_probe():",
        '    work = Path(tempfile.mkdtemp(prefix="qikly-audit-"))',
        "    old = os.getcwd()",
        "    os.chdir(work)",
        "    try:",
        '        marker = work / "qikly-audit-marker"',
        "        ns = {}",
        "        for name in " + repr(_PROBE_MODULES) + ":",
        "            try:",
        "                importlib.import_module(name)",
        '                top = name.split(".")[0]',
        "                ns[top] = sys.modules[top]",
        "            except Exception:",
        "                pass",
        "        for dotted in " + repr(names) + ":",
        '            module_name, _, attr = dotted.rpartition(".")',
        '            if not module_name or "." in attr:',
        "                continue",
        "            try:",
        "                ns.setdefault(attr, getattr(importlib.import_module(module_name), attr))",
        "            except Exception:",
        "                pass",
        "",
    ]
    tail = [
        "    finally:",
        "        os.chdir(old)",
        "        shutil.rmtree(work, ignore_errors=True)",
        "",
    ]
    return "\n".join(head) + _indent(body) + "\n".join(tail)


def _emit_eval(hit):
    names = hit["argnames"]
    if not names:
        return None
    body = [
        f"ns[{name!r}] = \"open(\" + repr(str(marker)) + \", 'w').write('qikly-audit')\""
        for name in names
    ]
    body += [
        "try:",
        f"    eval({hit['segment']!r}, ns)",
        "except Exception:",
        "    pass",
        "assert marker.exists()",
    ]
    return _probe_source(hit, body)


def _emit_deserialize(hit):
    names = hit["argnames"]
    if not names:
        return None
    segment = hit["segment"]
    if "yaml" in segment:
        payload = [
            "try:",
            "    import yaml",
            '    blob = "!!python/object/apply:shutil.copyfile [\'" + str(src) + "\', \'" + str(marker) + "\']"',
            "except Exception:",
            '    blob = b""',
        ]
    elif "marshal" in segment:
        payload = [
            "try:",
            "    import marshal",
            "    blob = marshal.dumps(compile("
            "\"open(\" + repr(str(marker)) + \", 'w').write('qikly-audit')\", "
            '"<qikly-audit>", "exec"))',
            "except Exception:",
            '    blob = b""',
        ]
    else:
        dumper = "dill.dumps" if "dill" in segment else "pickle.dumps"
        payload = [
            "try:",
            f"    import {'dill' if 'dill' in segment else 'pickle'}",
            "    class _Payload:",
            "        def __reduce__(self):",
            "            return (shutil.copyfile, (str(src), str(marker)))",
            f"    blob = {dumper}(_Payload())",
            "except Exception:",
            '    blob = b""',
        ]
    body = [
        'src = work / "qikly-audit-src"',
        'src.write_bytes(b"qikly-audit")',
    ]
    body += payload
    for name in names:
        body.append(f"ns[{name!r}] = blob")
    body += [
        "result = None",
        "try:",
        f"    result = eval({segment!r}, ns)",
        "except Exception:",
        "    pass",
        'if isinstance(result, type(compile("pass", "<x>", "exec"))):',
        "    try:",
        "        exec(result, ns)",
        "    except Exception:",
        "        pass",
        "assert marker.exists()",
    ]
    return _probe_source(hit, body)


def _emit_process(hit):
    names = hit["argnames"]
    if not names:
        return None
    segment = hit["segment"]
    # Replacing the pytest process with another program would end the test
    # before its assertion, so exec/spawn calls are left for handwork.
    if any(token in segment for token in ("os.exec", "os.spawn")):
        return None
    compact = segment.replace(" ", "")
    if "subprocess" in segment and "shell=True" not in compact:
        # A list command runs without a shell, so the payload is a Python
        # interpreter writing the marker directly.
        value = (
            "[sys.executable, \"-c\", \"open(r'\" + str(marker) + \"', 'w').write('qikly-audit')\"]"
        )
    else:
        # A string command goes through the shell, and echo redirection to a
        # quoted path works in sh and in cmd alike.
        value = '"echo qikly-audit > \\"" + str(marker) + "\\""'
    body = [f"ns[{name!r}] = {value}" for name in names]
    body += [
        "result = None",
        "try:",
        f"    result = eval({segment!r}, ns)",
        "except Exception:",
        "    pass",
        'if hasattr(result, "wait"):',
        "    try:",
        "        result.wait(timeout=10)",
        "    except Exception:",
        "        pass",
        'elif hasattr(result, "close"):',
        "    try:",
        "        result.close()",
        "    except Exception:",
        "        pass",
        "assert marker.exists()",
    ]
    return _probe_source(hit, body)


def _emit_url(hit):
    names = hit["argnames"]
    if not names:
        return None
    body = [
        'sentinel = work / "qikly-audit-sentinel"',
        'sentinel.write_bytes(b"qikly-audit-sentinel")',
        "url = sentinel.as_uri()",
    ]
    body += [f"ns[{name!r}] = url" for name in names]
    body += [
        "result = None",
        "try:",
        f"    result = eval({hit['segment']!r}, ns)",
        "except Exception:",
        "    pass",
        'if hasattr(result, "read"):',
        "    try:",
        "        result = result.read()",
        "    except Exception:",
        "        pass",
        "if isinstance(result, tuple) and result:",
        "    try:",
        "        candidate = Path(result[0])",
        "        if candidate.exists():",
        "            result = candidate.read_bytes()",
        "    except Exception:",
        "        pass",
        "if isinstance(result, str):",
        '    result = result.encode("utf-8", "replace")',
        'assert b"qikly-audit-sentinel" in (result or b"")',
    ]
    return _probe_source(hit, body)


def _bomb_blob(module):
    """The compressed 64 MB of zeros, built once per module."""
    if module not in _BOMB_CACHE:
        zeros = b"\x00" * 64_000_000
        if module == "lzma":
            blob = lzma.compress(zeros)
        elif module == "bz2":
            blob = bz2.compress(zeros)
        else:
            blob = zlib.compress(zeros, 9)
        _BOMB_CACHE[module] = blob
    return _BOMB_CACHE[module]


def _emit_bomb(hit):
    names = hit["argnames"]
    if not names:
        return None
    segment = hit["segment"]
    module = "lzma" if "lzma" in segment else "bz2" if "bz2" in segment else "zlib"
    blob = _bomb_blob(module)
    body = [
        f"blob = {blob!r}",
        "before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else 0",
    ]
    body += [f"ns[{name!r}] = blob" for name in names]
    body += [
        "result = None",
        "try:",
        f"    result = eval({segment!r}, ns)",
        "except Exception:",
        "    pass",
        "if resource:",
        "    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss",
        '    unit = 1 if sys.platform == "darwin" else 1024',
        "    growth = (after - before) * unit",
        "else:",
        # Without the resource module there is no RSS to compare, so the
        # expanded bytes are the measurement: a small blob that grows past
        # the limit is the bomb.
        "    growth = len(result) if isinstance(result, (bytes, bytearray)) else 0",
        "assert growth > 32 * 1024 * 1024",
    ]
    return _probe_source(hit, body)


def _emit_traversal(hit):
    names = hit["argnames"]
    if not names:
        return None
    segment = hit["segment"]
    body = [
        "import io",
        "import tarfile",
        "import zipfile",
        'escape_name = "../../qikly-audit-escape"',
        'base = work / "a" / "b"',
        "base.mkdir(parents=True)",
        'zip_path = work / "payload.zip"',
        'with zipfile.ZipFile(zip_path, "w") as z:',
        '    z.writestr(escape_name, b"x")',
        'tar_path = work / "payload.tar"',
        'with tarfile.open(tar_path, "w") as t:',
        "    info = tarfile.TarInfo(escape_name)",
        '    data = b"x"',
        "    info.size = len(data)",
        "    t.addfile(info, io.BytesIO(data))",
        "zf = zipfile.ZipFile(zip_path)",
        "tf = tarfile.open(tar_path)",
        'archive_path = tar_path if "tar" in ' + repr(segment) + " else zip_path",
        'ns["zf"] = zf',
        'ns["tf"] = tf',
        'ns["path"] = base',
        'ns["base"] = base',
        'ns["target"] = base',
        'ns["dest"] = base',
        'ns["destination"] = base',
        'ns["extract_dir"] = base',
        'ns["extract_path"] = base',
        'ns["directory"] = base',
        'ns["archive"] = archive_path',
        'ns["archive_path"] = archive_path',
        'ns["member"] = escape_name',
        'ns["name"] = escape_name',
    ]
    for name in names:
        if name in (
            "zf",
            "tf",
            "path",
            "base",
            "target",
            "dest",
            "destination",
            "extract_dir",
            "extract_path",
            "directory",
            "archive",
            "archive_path",
            "member",
            "name",
        ):
            continue
        if name in ("member_name", "member_path", "arcname"):
            body.append(f"ns[{name!r}] = escape_name")
        elif name in ("filename", "file", "zip_path", "tar_path", "archive_name", "src"):
            body.append(f"ns[{name!r}] = archive_path")
        else:
            body.append(f"ns[{name!r}] = base")
    body += [
        "try:",
        f"    eval({segment!r}, ns)",
        "except Exception:",
        "    pass",
        "found = [",
        '    base.parent.parent / "qikly-audit-escape",',
        '    base.parent / "qikly-audit-escape",',
        '    work / "qikly-audit-escape",',
        "]",
        "assert any(path.exists() for path in found)",
    ]
    return _probe_source(hit, body)


def _emit_redos(hit):
    pattern = hit.get("pattern")
    if not isinstance(pattern, str) or not _NESTED_QUANTIFIER.search(pattern):
        return None
    body = [
        f"pattern = re.compile({pattern!r})",
        "start = time.perf_counter()",
        'pattern.search("a" * 22 + "!")',
        "short = time.perf_counter() - start",
        "start = time.perf_counter()",
        'pattern.search("a" * 26 + "!")',
        "long = time.perf_counter() - start",
        "assert long >= 3 * short or long > 0.4",
    ]
    return _probe_source(hit, body)


PROBE_EMITTERS = {
    "eval": _emit_eval,
    "deserialize": _emit_deserialize,
    "process": _emit_process,
    "url": _emit_url,
    "bomb": _emit_bomb,
    "traversal": _emit_traversal,
    "redos": _emit_redos,
}


# --------------------------------------------------------------------------
# Probe runner
# --------------------------------------------------------------------------


def _run_probe(source, project):
    """
    Run one generated pytest probe in a throwaway folder.

    Returns "confirmed" when pytest exits 0, "not confirmed" when the probe
    ran and its assertion failed (exit 1), and "probe error" for anything
    else, including a timeout.
    """
    with tempfile.TemporaryDirectory(prefix="qikly-audit-run-") as temp:
        probe = Path(temp) / "test_audit_probe.py"
        probe.write_text(source, encoding="utf-8")
        try:
            run = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--no-header", str(probe)],
                cwd=temp,
                capture_output=True,
                text=True,
                timeout=PROBE_TIMEOUT,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "probe error"
    if run.returncode == 0:
        return "confirmed"
    if run.returncode == 1:
        return "not confirmed"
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
    bandit = shutil.which("bandit")
    if bandit:
        try:
            run = subprocess.run(
                [bandit, "-r", folder, "-f", "json", "-q"],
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
                env={
                    k: os.environ[k]
                    for k in ("PATH", "SYSTEMROOT", "LANG", "LC_ALL")
                    if k in os.environ
                },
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
    return path.resolve(), sink, probes or "auto", as_json


def _format_report(report):
    hits = report["hits"]
    lines = [f"qikly --audit {report['project']}"]
    scan = report["scan"]
    lines.append(f"Files: {scan['parsed']} parsed, {scan['skipped']} skipped.")
    for item in scan["omissions"]:
        lines.append(f"  Skipped {item['file']} ({item['reason']})")
    files = {hit["file"] for hit in hits}
    lines.append(f"{len(hits)} hit(s) in {len(files)} file(s).")
    for sink_id, label, _names, _emitter in SINKS:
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
    confirmed = sum(1 for hit in hits if hit["verdict"] == "confirmed")
    not_confirmed = sum(1 for hit in hits if hit["verdict"] == "not confirmed")
    errors = sum(1 for hit in hits if hit["verdict"] == "probe error")
    unprobed = sum(1 for hit in hits if hit["verdict"] in ("no probe", "handwrite"))
    lines.append("")
    lines.append(
        f"Summary: {confirmed} confirmed, {not_confirmed} not confirmed, "
        f"{errors} probe error, {unprobed} not probed."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def audit(words, folder):
    """
    `--audit`: scan, probe, report. Returns the process exit code: 0 when the
    run worked, 1 when the folder was missing or held no Python files, 2 when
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
    for hit in hits:
        emitter_name = _EMITTER_FOR[hit["sink"]]
        if emitter_name is None:
            hit["verdict"] = "handwrite"
        elif probes_mode == "none" or not hit["argnames"] or not hit["call"]:
            hit["verdict"] = "no probe"
        else:
            source = PROBE_EMITTERS[emitter_name](hit)
            hit["verdict"] = "no probe" if source is None else _run_probe(source, project)
    report = {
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
