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

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class ChangedLinesError(ValueError):
    """Git could not say what changed. The message says what to do."""


def _git(folder, *args, flag="--changed-since", env=None):
    """(exit code, stdout, stderr) of one git command run in `folder`."""
    # A hook or a wrapper may have set these, and they would point git somewhere else.
    environ = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    environ.update(env or {})
    try:
        done = subprocess.run(
            ["git", "-c", "core.quotepath=off"] + list(args), cwd=folder,
            capture_output=True, encoding="utf-8", errors="replace", env=environ)
    except FileNotFoundError:
        raise ChangedLinesError(
            f"{flag} needs git, and no git command was found.")
    return done.returncode, done.stdout, done.stderr


def key(path):
    """The form a path is looked up by in what `changed_since` returns."""
    found = os.path.normcase(os.path.realpath(path))
    # macOS disks usually ignore case and normcase does not, so a path typed
    # in another case than git records would match nothing.
    return found.lower() if sys.platform == "darwin" else found


def parse_diff(text):
    """
    {path in the repository: set of new line numbers} from `git diff -U0`.

    A hunk that only removes lines adds no number: there is nothing left on
    those lines to plant a fault in.
    """
    changed, path, header = {}, None, False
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


def merge_base(ref, where, flag="--changed-since", example=None):
    """
    (repository root, the commit where the current branch left `ref`) for the
    repository holding `where`. `flag` names the option in the messages, so
    --score and --bad-inputs each tell the user about their own flag.
    """
    where = os.path.abspath(where)
    folder = where if os.path.isdir(where) else os.path.dirname(where)
    code, out, err = _git(folder, "rev-parse", "--show-toplevel", flag=flag)
    if code:
        raise ChangedLinesError(
            f"{flag} needs a git repository, and git found none at "
            f"{folder}: {err.strip()}")
    root = out.strip()

    # A ref that starts with a dash would be read by git as an option.
    if ref.startswith("-") or _git(root, "rev-parse", "--verify", "--quiet",
                                   ref + "^{commit}", flag=flag)[0]:
        raise ChangedLinesError(
            f"git knows no commit called {ref}. Name a branch, tag or commit, "
            f"such as  {example or flag + ' origin/main'}. In CI, fetch the history "
            f"first: with actions/checkout, set  fetch-depth: 0.")
    code, out, _ = _git(root, "merge-base", ref, "HEAD", flag=flag)
    if code:
        raise ChangedLinesError(
            f"git found no commit that {ref} and the current branch share, "
            f"usually because the checkout is shallow. With actions/checkout, "
            f"set  fetch-depth: 0.")
    return root, out.strip()


def export_tree(root, commit, destination):
    """
    Write every tracked file as it was at `commit` into the new folder
    `destination`, using a temporary index so the user's own index, working
    tree and `.git` folder are not touched and no hook runs.
    """
    os.makedirs(destination, exist_ok=True)
    index = os.path.join(destination + ".index")
    env = {"GIT_INDEX_FILE": index}
    try:
        code, _, err = _git(root, "read-tree", commit, flag="--bad-inputs", env=env)
        if code:
            raise ChangedLinesError(f"git read-tree failed: {err.strip()}")
        prefix = destination.rstrip("/\\") + os.sep
        code, _, err = _git(root, "checkout-index", "-a", "--prefix=" + prefix,
                            flag="--bad-inputs", env=env)
        if code:
            raise ChangedLinesError(f"git checkout-index failed: {err.strip()}")
    finally:
        try:
            os.remove(index)
        except OSError:
            pass


def changed_since(ref, where):
    """
    {key(file): set of changed line numbers, or None for every line} for the
    repository holding `where`.
    """
    root, base = merge_base(ref, where)

    code, diff, err = _git(
        root, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv",
        "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", base, "--")
    if code:
        raise ChangedLinesError(f"git diff failed: {err.strip()}")
    changed = {key(os.path.join(root, name)): lines
               for name, lines in parse_diff(diff).items()}

    code, out, err = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    if code:
        raise ChangedLinesError(f"git ls-files failed: {err.strip()}")
    for name in out.split("\0"):
        if name:
            changed[key(os.path.join(root, name))] = None
    return changed


def python_files_under(changed, where):
    """The changed .py files that `where`, a file or a folder, covers."""
    top = key(where)
    return sorted(p for p in changed
                  if p.endswith(".py") and (p == top or p.startswith(top + os.sep)))


def touches(lines, span):
    """Whether a fault covering lines `span` sits on a changed line."""
    if lines is None:
        return True
    first, last = span
    return any(first <= n <= last for n in lines)
