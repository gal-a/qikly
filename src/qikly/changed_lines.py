"""
Which lines changed since a commit, for `--score --changed-since REF`.

On a pull request the question is about the new code: would the tests notice
if one of these lines were different? This asks git which lines those are.

The comparison runs from the point where the current branch left REF (their
merge base) to the files as they are on disk, so work not yet committed counts
and commits that landed on REF afterwards do not. A file git does not track
yet counts as changed on every line.
"""

import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping
from typing import TypedDict

_QUOTED_STDOUT = 200
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class ChangedLinesError(ValueError):
    """Git could not say what changed. The message says what to do."""


class Provenance(TypedDict):
    commit: str | None
    base: str
    tests_changed: list[str] | None
    tests_deleted: list[str] | None


def _git(folder: str | os.PathLike[str], *args: str) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of one git command run in `folder`."""
    try:
        done = subprocess.run(
            ["git", "-c", "core.quotepath=off"] + list(args),
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        raise ChangedLinesError("--changed-since needs git, and no git command was found.")
    return done.returncode, done.stdout, done.stderr


def _what_git_said(code: int, out: str, err: str) -> str:
    """
    A failed git command's exit code and what it printed. Some failures print
    nothing on stderr, and a message that ended in a bare colon left the reader
    with nothing to act on. So the exit code is always there, then all of
    stderr (a Windows `git diff` prints line-ending warnings first and the
    error last, so the first line alone would be the wrong one) or, when stderr
    is empty, the first line of stdout. Names from `ls-files -z` are separated
    by NUL, so that counts as a line break, and the quoted line is cut short.
    """
    said = err.strip()
    if not said:
        said = re.split(r"[\r\n\0]", out.strip(), maxsplit=1)[0]
        if len(said) > _QUOTED_STDOUT:
            said = said[:_QUOTED_STDOUT] + "..."
    return f"exit code {code}, " + (said if said else "git printed nothing")


def key(path: str | os.PathLike[str]) -> str:
    """The form a path is looked up by in what `changed_since` returns."""
    found = os.path.normcase(os.path.realpath(path))
    # macOS disks usually ignore case and normcase does not, so a path typed
    # in another case than git records would match nothing.
    return found.lower() if sys.platform == "darwin" else found


def parse_diff(text: str) -> dict[str, set[int]]:
    """
    {path in the repository: set of new line numbers} from `git diff -U0`.

    A hunk that only removes lines adds no number: there is nothing left on
    those lines to plant a fault in.
    """
    changed: dict[str, set[int]] = {}
    path, header = None, False
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            # Only in a file's header: an added line starting "++ " looks the
            # same inside a hunk.
            name = line[4:].rstrip("\r\t")
            if len(name) > 1 and name[0] == name[-1] == '"':
                name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            path = name[2:] if name.startswith("b/") else None
        else:
            hunk = _HUNK.match(line)
            if not hunk:
                continue
            header = False
            start = int(hunk.group(1))
            count = 1 if hunk.group(2) is None else int(hunk.group(2))
            if path and count:
                changed.setdefault(path, set()).update(range(start, start + count))
    return changed


def changed_since(ref: str, where: str | os.PathLike[str]) -> dict[str, set[int] | None]:
    """
    {key(file): set of changed line numbers, or None for every line} for the
    repository holding `where`.
    """
    where = os.path.abspath(where)
    folder = where if os.path.isdir(where) else os.path.dirname(where)
    code, out, err = _git(folder, "rev-parse", "--show-toplevel")
    if code:
        raise ChangedLinesError(
            f"--changed-since needs a git repository, and git found none at {folder}: "
            f"{_what_git_said(code, out, err)}"
        )
    root = out.strip()

    # A ref that starts with a dash would be read by git as an option.
    if ref.startswith("-") or _git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0]:
        raise ChangedLinesError(
            f"git knows no commit called {ref}. Name a branch, tag or commit, "
            f"such as  --changed-since origin/main. In CI, fetch the history "
            f"first: with actions/checkout, set  fetch-depth: 0."
        )
    code, out, _ = _git(root, "merge-base", ref, "HEAD")
    if code:
        raise ChangedLinesError(
            f"git found no commit that {ref} and the current branch share, "
            f"usually because the checkout is shallow. With actions/checkout, "
            f"set  fetch-depth: 0."
        )
    base = out.strip()

    diff_args = (
        "diff",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        base,
        "--",
    )
    code, diff, err = _git(root, *diff_args)
    if code:
        raise ChangedLinesError(
            f"git diff failed ({_what_git_said(code, diff, err)}). "
            f"The command was: git {' '.join(diff_args)}, run in {root}"
        )
    changed: dict[str, set[int] | None] = {
        key(os.path.join(root, name)): lines for name, lines in parse_diff(diff).items()
    }

    ls_args = ("ls-files", "--others", "--exclude-standard", "-z")
    code, out, err = _git(root, *ls_args)
    if code:
        raise ChangedLinesError(
            f"git ls-files failed ({_what_git_said(code, out, err)}). "
            f"The command was: git {' '.join(ls_args)}, run in {root}"
        )
    for name in out.split("\0"):
        if name:
            changed[key(os.path.join(root, name))] = None
    return changed


def python_files_under(
    changed: Mapping[str, set[int] | None], where: str | os.PathLike[str]
) -> list[str]:
    """The changed .py files that `where`, a file or a folder, covers."""
    top = key(where)
    return sorted(
        p for p in changed if p.endswith(".py") and (p == top or p.startswith(top + os.sep))
    )


def touches(lines: Iterable[int] | None, span: tuple[int, int]) -> bool:
    """Whether a fault covering lines `span` sits on a changed line."""
    if lines is None:
        return True
    first, last = span
    return any(first <= n <= last for n in lines)


def provenance(
    ref: str, where: str | os.PathLike[str], tests: str | os.PathLike[str] | None = None
) -> Provenance:
    """
    What was scored, for `--json` and the pull request comment: the commit that
    was checked out, the commit the branch left `ref` at, and the Python test
    files under `tests` that this branch also changed or deleted (None when that
    cannot be told: no `tests` given, or they are outside the repository). A
    reader of a pull request can then see whether the tests it was scored with
    are the tests the pull request itself edited. A deleted file was not scored,
    so it is listed apart from the changed ones.
    """
    where = os.path.abspath(where)
    folder = where if os.path.isdir(where) else os.path.dirname(where)
    code, out, err = _git(folder, "rev-parse", "--show-toplevel")
    if code:
        raise ChangedLinesError(
            f"git found no repository at {folder}: {_what_git_said(code, out, err)}"
        )
    root = out.strip()
    code, out, err = _git(root, "merge-base", ref, "HEAD")
    if code:
        raise ChangedLinesError(
            f"git found no commit that {ref} and the current branch share: "
            f"{_what_git_said(code, out, err)}"
        )
    base = out.strip()
    code, head, _ = _git(root, "rev-parse", "HEAD")
    info: Provenance = {
        "commit": head.strip() if code == 0 and head.strip() else None,
        "base": base,
        "tests_changed": None,
        "tests_deleted": None,
    }
    if not tests:
        return info
    try:
        rel = os.path.relpath(os.path.realpath(tests), os.path.realpath(root)).replace(os.sep, "/")
    except ValueError:
        return info
    if rel == ".." or rel.startswith("../"):
        return info
    # --literal-pathspecs: a folder called tests/[ab] is that folder, not a pattern.
    found: dict[str, set[str]] = {}
    for key, args in (
        (
            "changed",
            (
                "--literal-pathspecs",
                "diff",
                "--name-only",
                "-z",
                "--diff-filter=d",
                base,
                "--",
                rel,
            ),
        ),
        (
            "deleted",
            (
                "--literal-pathspecs",
                "diff",
                "--name-only",
                "-z",
                "--diff-filter=D",
                base,
                "--",
                rel,
            ),
        ),
        (
            "new",
            ("--literal-pathspecs", "ls-files", "--others", "--exclude-standard", "-z", "--", rel),
        ),
    ):
        code, out, _ = _git(root, *args)
        if code:
            return info
        found[key] = {n for n in out.split("\0") if n and n.endswith(".py")}
    info["tests_changed"] = sorted(found["changed"] | found["new"])
    info["tests_deleted"] = sorted(found["deleted"])
    return info
