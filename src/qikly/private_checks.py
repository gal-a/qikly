"""Private qikly checks for a single, isolated Python callable."""

import hashlib
import json
import os
from pathlib import Path
import re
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


def save(prefix, record):
    # Publish complete immutable records only. No mutable "latest" pointer on resume.
    data = encode(record)
    require(len(data) <= LIMIT)
    key = digest(data)
    path = Path(f"{prefix}-{key}.json")
    with tempfile.NamedTemporaryFile(dir=".", delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    return key


def validate(plan):
    import qikly
    import yaml
    from qikly.validate import check_task

    with tempfile.TemporaryDirectory(dir=".") as tmp:
        task = Path(tmp, "MANIFEST.yaml")
        task.write_text(yaml.safe_dump(plan["task"]), encoding="utf-8")
        errors, _ = check_task(task)
        require(not errors)
    return qikly.__version__


def environment():
    return {
        "grader": digest(Path(__file__).read_bytes()),
        "python": digest(Path("/usr/bin/python3").read_bytes()),
        "isolation": digest(Path("/usr/bin/bwrap").read_bytes()),
        "kernel": list(os.uname())[2:],
        "operator": sys.version,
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


# This process receives a single call, never its expected answer or the grader.
WORKER = """
import ast, json, sys
source, signature, args = json.load(sys.stdin)
tree = ast.parse(source.encode('utf-8'))
allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return,
           ast.Name, ast.Load, ast.Store, ast.Assign, ast.Constant, ast.If, ast.IfExp,
           ast.Compare, ast.cmpop, ast.BinOp, ast.operator, ast.UnaryOp, ast.unaryop,
           ast.BoolOp, ast.boolop, ast.Expr)
if any(not isinstance(n, allowed) for n in ast.walk(tree)):
    sys.exit(2)
functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
if len(functions) != 1 or any(not isinstance(n, (ast.FunctionDef, ast.Expr)) for n in tree.body):
    sys.exit(2)
fn = functions[0]
if (fn.decorator_list or fn.args.vararg or fn.args.kwarg or fn.args.kwonlyargs
        or fn.args.posonlyargs or fn.args.defaults
        or fn.name + "(" + ", ".join(a.arg for a in fn.args.args) + ")" != signature):
    sys.exit(2)
scope = {}
exec(compile(tree, "<candidate>", "exec"), scope)
value = scope[fn.name](*args)
if type(value) not in (int, bool):
    sys.exit(2)
print(json.dumps(value))
"""


def call(source, signature, args):
    cmd = sandbox() + [
        "/usr/bin/prlimit",
        "--cpu=2",
        "--as=134217728",
        "--core=0",
        "--",
        "/usr/bin/python3",
        "-IS",
        "-c",
        WORKER,
    ]
    try:
        result = subprocess.run(
            cmd,
            input=encode([source, signature, args]),
            timeout=5,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        value = json.loads(result.stdout)
        if type(value) in (int, bool):
            return value
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None
