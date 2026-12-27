"""Private qikly checks for a single, isolated Python callable."""

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile

LIMIT = 256 * 1024


def require(condition):
    if not condition:
        raise ValueError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT)
        data = stream.read(LIMIT + 1)
        require(0 < len(data) == info.st_size)
        return data


def validate(task_data):
    import qikly
    import yaml
    from qikly.validate import check_task

    with tempfile.TemporaryDirectory() as tmp:
        task = Path(tmp, task_data["task_id"] + ".yaml")
        task.write_text(yaml.safe_dump(task_data), encoding="utf-8")
        errors, _ = check_task(task)
        require(not errors)
    return qikly.__version__


def environment():
    import pytest
    from qikly.agent_tools import run_tests

    return {
        "grader": digest(Path(__file__).read_bytes()),
        "python": digest(Path("/usr/bin/python3").read_bytes()),
        "isolation": digest(Path("/usr/bin/bwrap").read_bytes()),
        "kernel": list(os.uname())[2:],
        "operator": sys.version,
        "pytest": pytest.__version__,
        "runner": digest(Path(run_tests.__file__).read_bytes()),
    }


def sandbox(*mounts):
    return [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--ro-bind",
        "/usr",
        "/usr",
        "--tmpfs",
        "/usr/local",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        *mounts,
    ]


def available():
    subprocess.run(
        sandbox() + ["/usr/bin/true"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
    )


# Only this bootstrap, the actual source bytes and one argument list enter the namespace.
WORKER = """
import ast, inspect, json, sys
source, signature, args = json.load(sys.stdin)
scope = {"__name__": "candidate"}
tree = ast.parse(source.encode())
functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
name = signature.split("(")[0]
if sum(n.name == name for n in functions) != 1:
    sys.exit(2)
for node in ast.walk(tree):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        modules = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
        if any(m not in ("math", "statistics", "itertools", "collections", "string", "re") for m in modules):
            sys.exit(2)
    if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
        sys.exit(2)
    if isinstance(node, ast.Name) and (node.id.startswith("__") or node.id in
        ("open", "print", "exec", "eval", "compile", "globals", "locals", "vars",
         "getattr", "setattr", "delattr", "breakpoint", "input", "help", "exit", "quit")):
        sys.exit(2)
exec(compile(tree, "<candidate>", "exec"), scope)
fn = scope[name]
params = inspect.signature(fn).parameters
if (name + "(" + ", ".join(params) + ")" != signature
    or any(p.kind != p.POSITIONAL_OR_KEYWORD or p.default != p.empty for p in params.values())):
    sys.exit(2)
value = fn(*args)
def supported(item):
    if type(item) is list:
        return all(supported(x) for x in item)
    if type(item) is dict:
        return all(type(k) is str and supported(x) for k, x in item.items())
    return item is None or type(item) in (int, bool, float, str)
if value is None or not supported(value):
    sys.exit(2)
print(json.dumps(value, allow_nan=False))
"""


def call(source, signature, args):
    command = sandbox() + [
        "/usr/bin/prlimit",
        "--cpu=2",
        "--as=134217728",
        "--core=0",
        "--fsize=65536",
        "--nproc=1",
        "--",
        "/usr/bin/python3",
        "-IS",
        "-c",
        WORKER,
    ]
    with tempfile.TemporaryFile() as output:
        subprocess.run(
            command,
            input=encode([source, signature, args]),
            timeout=5,
            stdout=output,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        output.seek(0)
        return json.loads(output.read(65537), object_pairs_hook=unique)


def authorize(grant, operation, reference):
    """The trusted caller issues a single grant. Neither field comes from the agent."""
    if grant != (operation, reference) or not re.fullmatch(r"[a-z0-9-]{1,64}", reference):
        raise PermissionError


def prepare(grant, reference, task, fixtures):
    """Freeze one native task and one generated integration test per criterion."""
    authorize(grant, "prepare", reference)
    from qikly.orchestrator.orchestrator import _validate_generated_tests
    from qikly.traceability import trace_source

    require(re.fullmatch("[A-Z][A-Z0-9_]{0,31}", task["task_id"]))
    require(set(task) == {"task_id", "requirements", "acceptance_criteria", "interface"})
    (signature,) = task["interface"]["integration_functions"]
    require(re.fullmatch(r"[a-zA-Z]\w*\([a-zA-Z]\w*(?:, [a-zA-Z]\w*)*\)", signature, re.ASCII))
    compile(f"def {signature}: pass", "<interface>", "exec")
    require(0 < len(fixtures) == len(task["acceptance_criteria"]) <= 32)
    require(len(encode([task, fixtures])) <= LIMIT)
    seen = set()
    for args, answer in fixtures:
        require(isinstance(args, list) and len(args) == 1 + signature.count(","))
        require(encode(args) not in seen and type(answer) in (int, bool, str, float, list, dict))
        seen.add(encode(args))
    version = validate(task)
    available()
    tests = """import json
from pathlib import Path
import pytest
from qikly.private_checks import call, encode

source, signature, fixtures = json.loads(Path(__file__).with_name("inputs.json").read_bytes())

def check(index):
    args, expected = fixtures[index]
    try:
        value = call(source, signature, args)
        actual = encode(value)
    except Exception:
        pytest.skip("Unavailable")
    assert actual == encode(expected)
"""
    for index in range(len(fixtures)):
        tests += (
            f'\ndef test_case_{index}():\n    """Criteria: {index + 1}"""\n    check({index})\n'
        )
    require(not _validate_generated_tests(tests, "integration"))
    require(trace_source(tests) == {f"test_case_{i}": [i + 1] for i in range(len(fixtures))})
    data = dict(
        task=task, fixtures=fixtures, tests=tests, environment=environment(), version=version
    )
    return json.loads(encode(data)), digest(encode(data))


def evaluate(grant, reference, plan, identity, candidate, revision):
    """Run frozen tests outside the candidate. A missing observation never counts as a match."""
    authorize(grant, "evaluate", reference)
    require(digest(encode(plan)) == identity and digest(candidate) == revision)
    require(len(candidate) <= LIMIT and plan["environment"] == environment())
    require(plan["version"] == validate(plan["task"]))
    available()
    (signature,) = plan["task"]["interface"]["integration_functions"]
    fixtures = plan["fixtures"]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp, "integration")
        directory.mkdir()
        (directory / "test_frozen.py").write_text(plan["tests"], encoding="utf-8")
        (directory / "inputs.json").write_bytes(encode([candidate.decode(), signature, fixtures]))
        # Run the normal qikly stage in a fresh private directory. Keep diagnostics there.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                """
from qikly.agent_tools.run_tests import run_tests
import json
from pathlib import Path
report = run_tests("integration", ".", traceback_mode="no")
Path("report.json").write_text(json.dumps([report["tests"], report["counts"], report["status"]]))
""",
            ],
            cwd=tmp,
            env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PATH": "/usr/bin", "HOME": tmp},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=15 + len(fixtures) * 5,
        )
        results, counts, status = json.loads(read(Path(tmp, "report.json")))
    require(counts["total"] == len(results) == len(fixtures) and not counts["error"])
    require(status == ("fail" if counts["failed"] else "pass"))
    statuses = {"passed": "matched", "failed": "disagreement", "skipped": "unavailable"}
    observations = []
    for i, (name, state) in enumerate(results):
        require(name == f"test_case_{i}")
        observations.append(statuses[state])
    require(environment() == plan["environment"])
    return dict(run=secrets.token_hex(16), plan=identity, revision=revision, outcomes=observations)
