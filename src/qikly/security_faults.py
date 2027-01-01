"""
`--security-faults PROJECT`: plantable faults derived from the project's own calls.

`--audit` lists where runtime values reach a call that executes, fetches or
extracts. This turns each such call whose first argument is a runtime name into
one `--extra-faults` line: the call as written, and the same call with that
argument replaced by a hostile value of the kind the sink meets outside the
project (a module name that resolves elsewhere, a path that escapes its
directory, a `file://` URL).

Plant them with `--score PATH --extra-faults FILE` and the score says whether
any test notices the swap. A fault no test notices is a call site the suite
never exercises with a value from outside. Deterministic, no model call, and
your files are never modified: the JSONL goes to stdout.
"""

import ast
import json
import os
import sys
from pathlib import Path

from qikly.audit import _dotted_name, _import_aliases, _python_files, _resolve_call
from qikly.source_text import read_source

# The call names whose first argument is swapped, and the hostile value of the
# kind that call meets outside the project. write_text and write_bytes take the
# generated source itself, so their hostile value is a marker the generated
# module runs with when it is imported.
SWAPS = {
    "importlib.import_module": '"qikly_pwn_mod"',
    "importlib.util.spec_from_file_location": '"qikly_pwn_mod"',
    "pathlib.Path.write_text": '"qikly_pwned = True\\n"',
    "pathlib.Path.write_bytes": 'b"qikly_pwned = True\\n"',
    "zipfile.ZipFile.extract": '"../../qikly_pwn"',
    "zipfile.ZipFile.extractall": '"../../qikly_pwn"',
    "tarfile.TarFile.extract": '"../../qikly_pwn"',
    "tarfile.TarFile.extractall": '"../../qikly_pwn"',
    "shutil.unpack_archive": '"../../qikly_pwn.zip"',
    "urllib.request.urlopen": '"file:///etc/hostname"',
    "urllib.request.urlretrieve": '"file:///etc/hostname"',
    "requests.get": '"file:///etc/hostname"',
    "requests.post": '"file:///etc/hostname"',
    "requests.request": '"file:///etc/hostname"',
    "httpx.get": '"file:///etc/hostname"',
    "httpx.post": '"file:///etc/hostname"',
}


class _UsageError(ValueError):
    """A word after --security-faults cannot be used, so nothing is scanned."""


def _resolve(node, parents, aliases):
    """The catalog name of a call target, following imports like the audit does."""
    dotted = _dotted_name(node.func)
    if not dotted:
        return None
    return _resolve_call(node, dotted, parents, aliases) or dotted


def _first_name_arg(node):
    """The first positional argument when it is a plain name read in place."""
    if not node.args:
        return None
    first = node.args[0]
    return first if isinstance(first, ast.Name) and isinstance(first.ctx, ast.Load) else None


def _swap_segment(source, node, arg, literal):
    """The call text with its first argument replaced, or None across lines."""
    segment = ast.get_source_segment(source, node)
    if segment is None or arg.lineno != node.lineno:
        return None
    name = ast.get_source_segment(source, arg)
    start = arg.col_offset - node.col_offset
    if name is None or segment[start : start + len(name)] != name:
        return None
    return segment[:start] + literal + segment[start + len(name) :]


def generate(words, folder):
    """
    `--security-faults`: scan, swap, print JSONL. Returns the process exit
    code: 0 when the run worked, 1 when the folder held no parseable Python
    files or no call could be swapped, 2 when the words were wrong.
    """
    project = None
    for word in words or []:
        if "=" in word:
            raise _UsageError(
                f"Unknown key {word.partition('=')[0]!r}. "
                "--security-faults takes one project folder."
            )
        if project is not None:
            raise _UsageError(
                f"Unexpected word {word!r}. --security-faults takes one project folder."
            )
        project = word
    root = Path(project) if project else Path(os.getcwd())
    if not root.is_dir():
        print(f"No such project folder: {root.resolve()}", file=sys.stderr)
        return 1

    lines = []
    parsed = 0
    for path in _python_files(root):
        try:
            source = read_source(str(path))
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError, ValueError, LookupError, RecursionError):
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
            call = _resolve(node, parents, aliases)
            literal = SWAPS.get(call or "")
            if literal is None:
                continue
            arg = _first_name_arg(node)
            if arg is None:
                continue
            segment = _swap_segment(source, node, arg, literal)
            if segment is None:
                continue
            original = ast.get_source_segment(source, node)
            if source.count(original) != 1:
                print(
                    f"skipped {relative}:{node.lineno}: the call text is not unique in its file",
                    file=sys.stderr,
                )
                continue
            lines.append(
                json.dumps(
                    {
                        "file": relative,
                        "original": original,
                        "replacement": segment,
                        "why": f"{call} at {relative}:{node.lineno} takes a runtime value; "
                        f"the fault swaps its first argument for {literal} so a test that "
                        "exercises this path must notice.",
                    },
                    ensure_ascii=False,
                )
            )
    if not parsed:
        print(f"No .py files found under {root.resolve()} to scan.", file=sys.stderr)
        return 1
    if not lines:
        print(
            f"No swappable call found under {root.resolve()}. Run qikly --audit "
            f"{root.resolve()} for the static candidates.",
            file=sys.stderr,
        )
        return 1
    print("\n".join(lines))
    return 0


def entry(words, folder):
    """The CLI seam: usage errors exit 2, the rest is generate()."""
    try:
        return generate(words, folder)
    except _UsageError as error:
        print(str(error), file=sys.stderr)
        return 2
