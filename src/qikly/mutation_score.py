"""
Scoring your own suite by breaking your own code, without any model call.

A run tells you the suite passed. It cannot tell you the suite would have
noticed if the code were wrong, and those are different questions: a suite
that tests nothing passes everything. So this plants one deliberate fault at a
time in the implementation a run produced, re-runs the suite against each, and
reports how many it caught.

    qikly --score-suite --tasks CALC_TAX

Caught means the suite failed on the broken code, which is the suite doing its
job. Missed means the suite passed code that is now wrong, which is a gap at
that exact point, named in the report so it can be read rather than guessed at.

## Why it refuses to print a score when the data cannot reach the criteria

This is the one thing the feature had to get right, and it is the reason it
was built second. Run mutation scoring on fixtures that never exercise half
the criteria and it returns roughly the number this project's own research
kept returning: about two thirds missed. A user reading that would draw a
conclusion about their suite that belongs to their data. The suite never had a
chance to catch those faults, because no input row makes the mutated line run.

So the report leads with the reachability check, and when criteria are
unreachable it says so above the score, in those terms.

## No model calls, and nothing of yours is modified

Mutants are written into a temporary workspace that is deleted afterwards.
Your implementation, your suite and your fixtures are read and never written.
"""

import ast
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

from qikly import extra_faults
from qikly.source_text import encoding_of, read_source
from qikly.only_tests import pytest_options
from qikly.mutation import EXTRA_FAMILIES, FAMILIES, PR_FAMILIES, count_sites, make_mutant

CODE_ROOT = os.path.join("outputs", "agent_src", "code")
TEST_ROOT = os.path.join("outputs", "tests")
OUT_DIR = os.path.join("outputs", "reports", "mutation_score")
STAGES = ("integration", "system")

# Enough for a number worth reading, few enough to stay in the seconds rather
# than the minutes: each mutant is a full pytest run of two stages.
DEFAULT_MUTANTS = 12

PYTEST_ADDOPTS_NOTE = (
    "PYTEST_ADDOPTS was set and may have changed which tests ran. "
    "Use the same environment options to repeat this score."
)

# The families in the words a user reads. The two "nothing to score" messages
# used to say what qikly had not found and stop there; a user asked what it does
# change, so both now name these. Examples, not the full set: a float, a chained
# comparison or a bare `return name` is left alone, so the sentence says
# "things like" and "whole numbers".
FAMILY_WORDS = {
    "arithmetic": ("comparisons", "and/or", "whole numbers", "True/False"),
    "validation": ("guards", "raise statements"),
    "behaviour": ("computed return values",),
    "arguments": ("arguments dropped from a call",),
    "none": ("values replaced by None",),
    "strings": ("changed strings",),
    "loops": ("break/continue",),
}


def _listed(words):
    if len(words) < 2:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def changes_note(families, kinds=()):
    """
    One sentence naming the kinds of line these families change, for the two
    "nothing to score" messages: a user asked what qikly does change.

    `families` is what the caller plants (`FAMILIES` over a whole module,
    `PR_FAMILIES` on the lines a pull request touched), and `kinds` is whatever
    `--score-kinds` added, so the sentence never names a fault the run was not
    looking for.
    """
    asked = families + tuple(k for k in EXTRA_FAMILIES if k in kinds)
    words = [word for family in asked for word in FAMILY_WORDS.get(family, ())]
    if not words:
        return ""
    return f"It changes things like {_listed(words)}."


def implementation(task_id, root=CODE_ROOT):
    """
    (real path, path relative to the project) for each implementation file.

    Both, never just the first, because the mutant goes into a temporary copy
    and `os.path.join(workspace, path)` silently discards the workspace
    whenever `path` is absolute. That is not theoretical: with an absolute
    `root` the mutant and its own restore would both land on the user's real
    file, overwriting an implementation this module promises never to touch.
    Carrying the relative half makes the join safe by construction rather than
    by remembering.
    """
    directory = os.path.join(root, task_id)
    if not os.path.isdir(directory):
        return []
    # Walked, not listed. An implementation seeded as a package sits one level
    # down, under the folder's own name, so a flat `os.listdir` found no `.py`
    # files at all and the score reported "nothing to score" for a perfectly
    # ordinary two-module implementation. Indistinguishable from a trivial
    # one, which is the worst way for a measurement to fail. Found by audit
    # 2026-09-29. `load_codebase` has always walked; this now agrees with it.
    found = []
    # Not `sorted(os.walk(...))`. That drains the generator before the body
    # runs, so it has already descended into every subdirectory and the
    # `dirs[:]` pruning below is a no-op: the in-place trick only steers a
    # live walk. Found by audit 2026-09-29, which put a stray `.py` inside a
    # `__pycache__` and watched it come back. Sorting `dirs` in place gives
    # the deterministic order the seeded fault sample needs, and prunes.
    for folder, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if not name.endswith(".py") or name.startswith("__"):
                continue
            real = os.path.join(folder, name)
            relative = os.path.relpath(real, directory)
            found.append((real, os.path.join(CODE_ROOT, task_id, relative)))
    return found


def suite_dirs(task_id, root=TEST_ROOT):
    """The stage directories of the current suite."""
    return [
        os.path.join(root, task_id, stage)
        for stage in STAGES
        if os.path.isdir(os.path.join(root, task_id, stage))
    ]


# Directories never worth copying into a scratch workspace, and the ones most
# likely to make a copy enormous rather than merely large.
_SKIP = (
    "__pycache__",
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    "dist",
    "build",
    ".idea",
    ".vscode",
    # qikly's own reports from earlier runs.
    "qikly-suite-score",
)

# A copy above this is a sign the wrong directory was chosen, not a sign of a
# big project. Refusing with an explanation beats copying a gigabyte in silence.
_MAX_FILES = 4000


class Target(object):
    """
    What to mutate, what to run against it, and what to copy so it runs.

    Both entry points produce one of these. The module used to thread a task
    id through every function, which fixed the layout to
    `outputs/agent_src/code/<task>/` and `outputs/tests/<task>/<stage>/`: a
    converged run's own output, and nothing else. That is the least likely
    thing a newcomer has. Everyone has a suite before they have a task file.
    """

    def __init__(self, label, files, suites, root, task_id=None):
        self.label = label  # what the report calls this
        self.files = files  # [(real path, path relative to root)]
        self.suites = suites  # paths relative to root, passed to pytest
        self.root = root  # the directory copied into the workspace
        self.task_id = task_id  # only a qikly task has one
        # The same files copied from a wider root, tried only when this one
        # cannot run the code. See from_paths.
        self.fallback = None
        # Test files to leave out, relative to root: those in the chosen folder
        # that --score found do not import the code. Empty runs everything.
        self.skip: list[str] = []

    def __bool__(self):
        return bool(self.files and self.suites)

    __nonzero__ = __bool__


def from_task(task_id, code_root=CODE_ROOT):
    """The original shape: a converged run's own implementation and suite."""
    return Target(
        label=task_id,
        files=implementation(task_id, code_root),
        suites=suite_dirs(task_id),
        root=os.getcwd(),
        task_id=task_id,
    )


def _nearby_suite(code, tests):
    """
    A hint naming test files that do exist, for a `--with-tests` path that
    does not.

    The usual cause is a `test_*.py` sitting beside the module rather than in
    the `tests/` folder the command names. A bare "no suite at ...\\tests" sent
    a first-time user looking for something that was there all along.
    """
    import glob

    here = os.path.dirname(code) if os.path.isfile(code) else code
    seen, found = set(), []
    for folder in (here, os.path.dirname(tests)):
        for pattern in ("test_*.py", "*_test.py"):
            for match in sorted(glob.glob(os.path.join(folder, pattern))):
                if match not in seen:
                    seen.add(match)
                    found.append(match)
    if not found:
        return (
            ". Point --with-tests at a test file or a folder of them, "
            "for example --with-tests tests/ or --with-tests test_my_module.py"
        )
    names = ", ".join(os.path.basename(f) for f in found[:3])
    # Relative to where the command was typed, which is the folder the given
    # --with-tests path sits in: this process has moved to a project root by
    # now, so the working directory says nothing about where the user is.
    pick = found[0]
    try:
        rel = os.path.relpath(found[0], os.path.dirname(tests))
        pick = found[0] if rel.startswith("..") else rel
    except ValueError:
        pass
    return f". Found {names} next to it: try --with-tests {pick if ' ' not in pick else repr(pick)}"


HEARTBEAT_SECONDS = 15
# The least time a fault gets before it counts as stuck, in seconds.
FAULT_TIMEOUT_FLOOR = 60.0
# The untouched suite's own limit. Without one, a test that waits on a
# socket or loops forever made --score hang with nothing on screen.
BASELINE_TIMEOUT = 900.0


def has_code(path):
    """Whether a file defines a function or a class at top level."""
    import ast

    try:
        tree = ast.parse(read_source(path))
    except (OSError, SyntaxError, ValueError):
        return False
    return any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in tree.body
    )


def from_paths(code, tests):
    """
    An implementation and a suite that already exist, anywhere.

    The workspace is a copy of the nearest directory containing both, because
    a suite imports whatever it imports and copying less breaks it in ways
    that look like a caught fault. `_SKIP` keeps that copy to source rather
    than to a virtualenv, and `_MAX_FILES` refuses rather than copying a tree
    that was clearly not what anyone meant.
    """
    code, tests = os.path.abspath(code), os.path.abspath(tests)
    for path, what in ((code, "implementation"), (tests, "suite")):
        if not os.path.exists(path):
            raise ValueError(
                f"no {what} at {path}" + (_nearby_suite(code, tests) if what == "suite" else "")
            )

    try:
        root = os.path.commonpath(
            [
                os.path.dirname(code) if os.path.isfile(code) else code,
                os.path.dirname(tests) if os.path.isfile(tests) else tests,
            ]
        )
    except ValueError:
        # Different drives on Windows. commonpath's own message is accurate
        # and says nothing about what to do, unlike every other failure here.
        raise ValueError(
            f"the code and the tests are on different drives, so there is no "
            f"directory holding both to copy.\n  code:  {code}\n"
            f"  tests: {tests}"
        )

    # The directory holding both can be a package itself, when the suite lives
    # inside it: `--score-code src/widget --with-tests src/widget/tests`.
    # Copying only that directory leaves no `widget` in the workspace, so a
    # suite doing `from widget.calc import ...` imported the original and
    # every mutant ran against untouched code. The fix is to copy from the
    # directory above the package instead.
    #
    # But not always. A flat project with a stray empty `__init__.py`, whose
    # suite does `from calc import ...`, is broken by that climb: `calc` is no
    # longer importable from the copy's root, and the untouched code was
    # reported as failing its own suite. The two layouts differ only in how
    # the suite imports, which nothing here can see in advance, so the climbed
    # root is kept as a fallback and `score` tries it only when the plain one
    # fails or never runs the code. An audit reproduced both cases.
    climbed = root
    while (
        os.path.isdir(code)
        and _inside(tests, code)
        and os.path.isfile(os.path.join(climbed, "__init__.py"))
    ):
        parent = os.path.dirname(climbed)
        if parent == climbed:
            break
        climbed = parent

    if os.path.isfile(code):
        sources = [code]
    else:
        sources = []
        for base, dirs, names in os.walk(code):
            # In place, so os.walk does not descend into them.
            dirs[:] = [d for d in dirs if d not in _SKIP]
            for name in names:
                path = os.path.join(base, name)
                # A suite inside the code directory is not code. Its files
                # were planted with faults too, and a broken test reads as a
                # fault caught, which inflated the score.
                # `__init__.py` counts when it holds code: tabulate and
                # inflection keep the whole library there, and skipping it
                # scored only a stray cli.py, or nothing at all.
                if (
                    name.endswith(".py")
                    and (not name.startswith("__") or name == "__init__.py" and has_code(path))
                    and not _inside(path, tests)
                ):
                    sources.append(path)
        sources.sort()

    if not sources and os.path.isdir(tests) and _inside(code, tests):
        # Everything under the code directory is also under the tests one,
        # so all of it was set aside as suite. Saying "no Python files" would
        # send the reader looking for a missing file instead.
        raise ValueError(
            f"--score and --with-tests are the same directory, so "
            f"every file in it counts as a test and there is nothing left to "
            f"mutate.\n  {code}\nPoint --with-tests at the test files "
            f"themselves, for example {os.path.join(code, 'test_*.py')}, or "
            f"move them into a tests/ folder."
        )
    if not sources:
        raise ValueError(f"no Python files to mutate under {code}")

    def at(base):
        return Target(
            label=os.path.basename(code.rstrip(os.sep)) or code,
            files=[(s, os.path.relpath(s, base)) for s in sources],
            suites=[os.path.relpath(tests, base)],
            root=base,
            task_id=None,
        )

    if climbed == root:
        return at(root)
    # The climbed root goes first. The other order was fooled: copying only
    # the package, pytest imported the copy's `__init__.py` as part of
    # collecting its tests, which ran the copied module and fired its marker,
    # while the test itself imported `widget.calc` from the installed copy.
    # The plain root is the fallback, for the flat project whose stray
    # `__init__.py` made the climb happen and whose suite cannot import from
    # the wider copy: that fails its own baseline at once, which is cheap.
    target = at(climbed)
    target.fallback = at(root)
    return target


def _inside(path, directory):
    """
    Whether `path` is `directory` or somewhere under it.

    Case-insensitive where the filesystem is: on Windows `--with-tests
    pkg/tests` names a folder that is `pkg/Tests` on disk, and a
    case-sensitive comparison scored the suite's own files as code.
    """
    n = os.path.normcase
    try:
        return n(os.path.commonpath([path, directory])) == n(directory)
    except ValueError:
        return False


SKIP_MARKER = re.compile(r"#\s*(?:qikly:\s*skip|pragma:\s*no mutate)(?![\w])")


def _first_line(node):
    """Where a statement starts, counting its decorators."""
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])


def skipped_lines(source):
    """
    The line numbers no fault is planted on: lines whose comment says
    `# qikly: skip` (or `# pragma: no mutate`, which mutmut users already
    write); the whole statement when the comment is on any line of a simple
    statement, and the header when it is on any line of an `if`, `for`,
    `while` or `match` header; the whole of a function or class when the comment is on
    any line of its signature or decorators; and the whole of any definition
    decorated `@overload` (or `x.overload`), whose signatures never run.
    """
    import io
    import tokenize

    marked = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and SKIP_MARKER.search(token.string):
                marked.add(token.start[0])
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return marked
    out = set(marked)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            overload = any(
                (d.id if isinstance(d, ast.Name) else getattr(d, "attr", None)) == "overload"
                for d in node.decorator_list
            )
            signature_end = (
                max(node.lineno, _first_line(node.body[0]) - 1) if node.body else node.lineno
            )
            if overload or marked & set(range(first, signature_end + 1)):
                out.update(range(first, (node.end_lineno or node.lineno) + 1))
        elif isinstance(node, ast.stmt):
            body = getattr(node, "body", None)
            if isinstance(node, ast.Match):
                span = range(node.lineno, max(node.lineno, node.cases[0].pattern.lineno - 1) + 1)
            elif isinstance(body, list) and body:
                span = range(node.lineno, max(node.lineno, _first_line(body[0]) - 1) + 1)
            else:
                span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
            if marked & set(span):
                out.update(span)
    return out


def _on_skipped(span, skipped):
    return (
        bool(skipped)
        and span is not None
        and any(n in skipped for n in range(span[0], span[1] + 1))
    )


def sites(source, dropped=None, kinds=()):
    """
    [(family, index, description)] for every fault this can plant. Faults on
    lines marked to skip are left out and appended to `dropped` when given.
    """
    from qikly.mutation import site_spans

    skipped = skipped_lines(source)
    out = []
    for family in FAMILIES + tuple(k for k in EXTRA_FAMILIES if k in kinds):
        spans = site_spans(source, family) if skipped else []
        for index in range(count_sites(source, family)):
            mutant, described = make_mutant(source, index, family)
            if mutant is not None and mutant != source:
                if skipped and index < len(spans) and _on_skipped(spans[index], skipped):
                    if dropped is not None:
                        dropped.append((family, index, described))
                    continue
                out.append((family, index, described))
    return out


def sites_on(source, lines, dropped=None, kinds=()):
    """
    The faults that sit on these line numbers, from the two families `sites` has and
    from the behaviour family, which is planted only here. Every one of them when
    `lines` is None, which is a file git does not track yet and so counts in full.
    """
    from qikly.changed_lines import touches
    from qikly.mutation import site_spans

    skipped = skipped_lines(source)
    out = []
    for family in PR_FAMILIES + tuple(k for k in EXTRA_FAMILIES if k in kinds):
        # Filtered before any mutant is built: building every one first took
        # minutes on a large module when a single line had changed.
        for index, span in enumerate(site_spans(source, family)):
            if lines is None or span is None or touches(lines, span):
                mutant, described = make_mutant(source, index, family)
                if mutant is not None and mutant != source:
                    if _on_skipped(span, skipped):
                        if dropped is not None:
                            dropped.append((family, index, described))
                        continue
                    out.append((family, index, described))
    return out


def _workspace(target, tmp, code_root=CODE_ROOT):
    """A copy of the project a suite can run against, minus the implementation."""
    workspace = os.path.join(tmp, "ws")

    if target.task_id is None:
        # A project qikly did not lay out, so there is no known set of
        # directories to copy: the suite imports what it imports.
        # followlinks, because the copy below dereferences. The two have to
        # agree: counting without following and copying with following was how
        # a project with a linked virtualenv measured as a handful of files and
        # then copied whole. Following needs its own cycle guard, which is why
        # os.walk does not do it by default.
        count, seen = 0, set()
        for base, dirs, names in os.walk(target.root, followlinks=True):
            real = os.path.realpath(base)
            if real in seen:
                # Refuse, rather than prune and carry on. Pruning made the
                # count finish, and the copy below has no visited set of its
                # own, so it followed the same loop until the path length ran
                # out and produced a wall of nested OS errors. A guard that
                # protects the count and not the copy protects nothing.
                raise ValueError(
                    f"a directory link under {target.root} points back at "
                    f"something already inside it, so there is no finite tree "
                    f"to copy:\n  {base}\nPoint --score and --with-tests "
                    f"at directories that do not contain that link."
                )
            seen.add(real)
            dirs[:] = [d for d in dirs if d not in _SKIP]
            count += len(names)
            if count > _MAX_FILES:
                raise ValueError(
                    f"{target.root} holds more than {_MAX_FILES} files, which "
                    f"is almost certainly wider than you meant. Point "
                    f"--score and --with-tests at directories closer to "
                    f"the code."
                )
        # Dereferencing, deliberately, now that the count above follows links
        # too. Recreating the links instead was tried and is worse: a link with
        # an absolute target is recreated pointing at the same place, so the
        # file in the "copy" is the original file, and the first restore raises
        # SameFileError. Worse than that, a mutant written through such a link
        # would land on the user's real source, which is the one thing this
        # module promises can never happen.
        # TMPDIR can be inside the project. Never copy the workspace into itself.
        ignore = shutil.ignore_patterns(*_SKIP)
        parent, scratch = os.path.split(os.path.realpath(tmp))

        def excluded(folder, names):
            skipped = ignore(folder, names)
            if scratch in names and os.path.realpath(folder) == parent:
                skipped.add(scratch)
            return skipped

        shutil.copytree(target.root, workspace, dirs_exist_ok=True, ignore=excluded)
        return workspace

    for relative in ("inputs_private", "inputs_public", "outputs"):
        if os.path.isdir(relative):
            shutil.copytree(
                relative,
                os.path.join(workspace, relative),
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", "old"),
            )
    os.makedirs(os.path.join(workspace, code_root, target.task_id), exist_ok=True)
    return workspace


def _resolves_into(workspace, name, env):
    """
    Whether `import name` already lands inside the workspace copy.

    Returns None when the name cannot be imported at all, which is not
    evidence either way: plenty of packages need extras that are not
    installed here.
    """
    if not name.isidentifier() or not os.path.isdir(workspace):
        return None
    try:
        probe = subprocess.run(
            [
                sys.executable,
                "-c",
                "import importlib, sys; m = importlib.import_module(sys.argv[1]);"
                " sys.stdout.buffer.write((getattr(m, '__file__', None) or '')"
                ".encode('utf-8'))",
                name,
            ],
            cwd=workspace,
            capture_output=True,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        # A probe that cannot even start says nothing about the import, and
        # must not take the whole run down with it.
        return None
    resolved = probe.stdout.decode("utf-8", "replace").strip()
    if probe.returncode != 0 or not resolved:
        return None
    return os.path.realpath(resolved).startswith(os.path.realpath(workspace) + os.sep)


def _suite_env(workspace, target):
    """
    The environment the suite runs in, adding a source root only where the
    suite cannot already reach the code being mutated.

    pytest is invoked with cwd=workspace, which puts only the workspace root
    on sys.path. That is enough for a flat layout and not enough for a src/
    one, where the package sits a directory down and the import falls through
    to whatever is installed.

    **Only roots that are not already reachable are prepended**, because a
    prepended directory puts every module in it ahead of the standard
    library. A flat project with a non-package `utils/` holding both `calc.py`
    and `logging.py` would otherwise shadow the real `logging` for the whole
    pytest process, and the suite dies on untouched code. That breaks projects
    that scored correctly before, which is worse than the src/ case this
    exists to fix.
    """
    env = dict(os.environ)
    # No bytecode cache. Mutants come from ast.unparse, so `==` to `!=` or 1
    # to 2 leaves a file the same size, and Python accepts a cached .pyc when
    # the source's size and whole-second mtime match. Two such mutants written
    # within one second, which a small suite manages easily, meant the second
    # ran the first one's bytecode: the same project gave four different
    # "missed" sets across four seeds, including faults its tests plainly
    # catch. Found by an audit on 2026-10-10, and older than the guard below.
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    roots = []
    for name, parent in _import_roots(target):
        if not parent:
            # The workspace root is already sys.path[0] under `python -m`.
            continue
        # Only a real package earns a path entry. That is precisely the src/
        # layout this exists for: `src/mdformat/` is a package, so `src` has
        # to be importable from. A loose module such as `utils/calc.py` is
        # not, and adding `utils` would expose every other file beside it,
        # including one named after a standard library module.
        if not os.path.isfile(
            os.path.join(target.root, *(parent.split("/") + [name, "__init__.py"]))
        ):
            continue
        if _resolves_into(workspace, name, env):
            continue
        where = os.path.join(workspace, *parent.split("/"))
        if where not in roots:
            roots.append(where)
    if not roots:
        return env
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(roots + ([existing] if existing else []))
    return env


class _Stuck(Exception):
    """The untouched suite did not finish within its time limit."""


def _baseline_verdict(workspace, target, env, timeout, baseline_tests, detail=None):
    """Record pytest outcomes for the control or a required fault."""
    if baseline_tests is None:
        return _suite_verdict(workspace, target, env, timeout=timeout)

    # Importing qikly in pytest would interfere with a suite testing qikly
    # itself. As with the watching run, put just the plugin on PYTHONPATH.
    baseline_tests.clear()  # A serial retry replaces the parallel control.
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(os.path.dirname(__file__), "_pytest_baseline.py")
        shutil.copyfile(source, os.path.join(folder, "_qikly_baseline.py"))
        env = dict(os.environ if env is None else env)
        env["PYTHONPATH"] = os.pathsep.join(p for p in (folder, env.get("PYTHONPATH")) if p)
        verdict = _suite_verdict(
            workspace, target, env, plugin="_qikly_baseline", timeout=timeout, detail=detail
        )
        if verdict in ("pass", "fail"):
            try:
                with open(os.path.join(folder, "_qikly_baseline.json"), encoding="utf-8") as handle:
                    baseline_tests.update(json.load(handle))
            except (OSError, ValueError):
                pass
        return verdict


def _suite_passes(workspace, target, env=None, timeout=None, baseline_tests=None):
    """
    True only when every stage of the suite passes in this workspace. Raises
    _Stuck when it runs past `timeout`, which is not the same answer as a
    failing suite and gets its own message.
    """
    verdict = _baseline_verdict(workspace, target, env, timeout, baseline_tests)
    if verdict == "timeout":
        raise _Stuck()
    return verdict == "pass"


def _drop_bytecode(workspace):
    """
    Delete every cached .pyc in the workspace before a suite run.

    PYTHONDONTWRITEBYTECODE alone was not enough: a test that starts a child
    process with an environment of its own does not pass it on, the child
    writes a cache, and a later same-size mutant written within the same
    second ran that cache. An audit reproduced faults in tested code reported
    missed in four of six seeds that way.
    """
    for base, dirs, _ in os.walk(workspace):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(base, "__pycache__"), ignore_errors=True)
            dirs.remove("__pycache__")


# How much of pytest's output is kept to decide whether a failure was the fault's
# doing. The run's own output is small (-q, --tb=no, -x); this only bounds what stays.
_OUTPUT_KEPT = 20000


def _pytest_command(where, plugin, leave_out):
    """The pytest command for one path: what every scoring run uses."""
    return (
        [
            sys.executable,
            "-m",
            "pytest",
            where,
            "-q",
            "--tb=no",
            # Stop at the first failing test: one is enough for "fail", and
            # the verdict reads nothing else. packaging's selected suite is
            # 118 seconds of tests, and a fault that broke Version failed
            # thousands of them, each reported, before the run could end;
            # a sample estimated at 24 minutes ran past an hour.
            "-x",
            # The project's own addopts already carry -q, and -qq suppresses
            # the count line entirely, so every parsed count reads as zero,
            # which looks exactly like a suite that ran and passed.
            "-o",
            "addopts=",
            "-p",
            "no:cacheprovider",
        ]
        + (["-p", plugin] if plugin else [])
        + leave_out
    )


def _suite_verdict(workspace, target, env=None, plugin=None, timeout=None, detail=None):
    """
    "pass", "fail", "error" or "timeout" for the suite in this workspace.

    Three outcomes rather than two, because pytest's return codes are not one
    thing: 0 passed, 1 tests failed, and anything else means it did not run
    the suite to a result: a collection error (2), a crash (3), a usage error
    (4), no tests (5) or a signal kill (a negative code). Reading anything
    non-zero as "the suite noticed" credits a mutant that broke collection as
    a fault caught, when no assertion ever ran. "error" is only a report that
    pytest did not finish; `_plant_one` decides whose doing that was.

    For "error" and "fail", a `detail` dict is given the exit code and the tail
    of the output, so that decision (and `_repeats`) can read them.
    """
    _drop_bytecode(workspace)
    env, leave_out = pytest_options(env, target.skip)
    for directory in target.suites:
        where = os.path.join(workspace, directory)
        if not os.path.exists(where):
            continue
        try:
            result = subprocess.run(
                _pytest_command(where, plugin, leave_out),
                cwd=workspace,
                capture_output=True,
                text=True,
                errors="replace",
                env=env,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            # A fault that makes the code loop forever. cachetools' scoring
            # stopped for good on one, with no time limit and no heartbeat.
            return "timeout"
        if result.returncode != 0:
            tail = (
                (result.stdout or "")[-_OUTPUT_KEPT:] + "\n" + (result.stderr or "")[-_OUTPUT_KEPT:]
            )
            if detail is not None:
                detail.update(code=result.returncode, output=tail)
            return "fail" if result.returncode == 1 else "error"
    return "pass"


# Errors a collection can hit that a change to the code does not cause.
_ENVIRONMENT_ERRORS = (
    "OSError",
    "PermissionError",
    "FileNotFoundError",
    "FileExistsError",
    "BlockingIOError",
    "ConnectionError",
    "TimeoutError",
    "MemoryError",
    "KeyboardInterrupt",
)


def _modules_of(relative):
    """The dotted names a file can be imported by: pkg.mod, and mod under src/."""
    parts = (
        relative.replace("\\", "/")[: -len(".py")].split("/") if relative.endswith(".py") else []
    )
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    names = [".".join(parts)] if parts else []
    if len(parts) > 1 and parts[0] in ("src", "lib"):
        names.append(".".join(parts[1:]))
    return [n for n in names if n]


def _caused_by(planted, relative, code, output):
    """
    True when the output ties a pytest error to the planted file.

    Evidence is the planted file's full path in the output (a conftest that
    failed to import it, a traceback through it), its path relative to the
    project (a conftest traceback prints it that way, with either slash), the
    file imported by its dotted name (`No module named 'pkg.calc'`, `from pkg.calc import`), or, for
    exit code 2, a collection error that is not about the machine (a file, a
    permission, memory). pytest prints no file name for a collection error
    under --tb=no, so that last form is what a fault in imported code usually
    looks like, and the untouched suite collected without error. No other code
    is trusted on that: no tests collected (5), a crash (3), a usage error (4)
    and a signal kill (negative) need a name.
    """

    def flat(text):
        return text.replace("\\", "/").lower()

    text = flat(output or "")
    for path in {os.path.abspath(planted), os.path.realpath(planted)}:
        if flat(path) in text:
            return True
    rel = flat(relative)
    if rel and re.search(r"(?<![\w./-])%s(?!\w)" % re.escape(rel), text):
        return True
    for name in _modules_of(relative):
        quoted = re.escape(name.lower())
        if re.search(r"""['"]%s['"]|\b(from|import) %s\b""" % (quoted, quoted), text):
            return True
    if code == 2 and re.search(r"errors? during collection", text):
        lines = [x for x in text.splitlines() if x.startswith("error ")]
        return bool(lines) and not any(e.lower() in x for x in lines for e in _ENVIRONMENT_ERRORS)
    return False


class _Unrelated(str):
    """
    The verdict for a fault whose run ended in a pytest error the fault did not
    cause, as far as could be told. It is left out of caught and missed.
    """

    def __new__(cls, code, reason):
        self = super().__new__(cls, "unrelated")
        self.code = code
        self.reason = reason
        return self


class _Unstable(str):
    """
    The verdict for a catch that did not repeat. It carries the id of the test
    that failed the first time, when pytest's summary named one, so the report
    can say which test to look at.
    """

    def __new__(cls, test=None):
        self = super().__new__(cls, "unstable")
        self.test = test
        return self


_CODE_MEANING = {
    2: "collection was interrupted",
    3: "pytest hit an internal error",
    4: "pytest was used wrongly or a conftest failed to load",
    5: "no tests collected",
}


# The line pytest prints for a failed test in its short summary, which it
# prints by default and `-o addopts=` does not remove: "FAILED path::name - msg".
# A setup or teardown error prints "ERROR path::name". The id ends at " - ".
_FAILED_LINE = re.compile(r"^(?:FAILED|ERROR) (.+)$", re.MULTILINE)


def _failed_test_id(output):
    """The id of the first test pytest reported as failed or errored, or None."""
    found = _FAILED_LINE.search(output or "")
    if not found:
        return None
    return found.group(1).split(" - ", 1)[0].strip() or None


def _resolve_test_id(workspace, target, test_id):
    """
    An argument pytest can run for a test id taken from its summary, or None.

    The id is relative to pytest's rootdir, which is the workspace, the suite's
    folder or one between, and a path given to pytest is read from the working
    directory, not the rootdir. So the id's path is looked for upwards from
    each suite path to the workspace, and the first folder that holds it makes
    an absolute path. Not found means None, and the caller reruns the whole
    suite instead, which does not need the id.
    """
    where, sep, rest = test_id.partition("::")
    root = os.path.realpath(workspace)
    for directory in target.suites:
        folder = os.path.realpath(os.path.join(workspace, directory))
        if not os.path.isdir(folder):
            folder = os.path.dirname(folder)
        while True:
            candidate = os.path.join(folder, where)
            if os.path.isfile(candidate):
                return candidate + sep + rest
            if folder == root or os.path.dirname(folder) == folder:
                break
            folder = os.path.dirname(folder)
    return None


def _repeats(workspace, target, env, output, timeout):
    """
    Whether a fault the suite caught is caught again, as a real catch is.

    A test that fails by chance on the broken code reads as a catch, and a
    second run of that test passes. Two stages, both on the file still
    planted, in the same copy:

    1. The one failing test alone, when its id can be read and found. Failing
       again settles it. A hang counts as failing, as it does for the fault.
    2. Otherwise, or when it passed alone, all the tests once more. A test
       that fails only after the tests before it, or only with the others
       around it, fails here again, so such a catch is never dropped. The suite
       passing now is the only way to be called unstable.

    Never called for a hang, an import break or a fault of the user's own.
    """
    test_id = _failed_test_id(output)
    argument = _resolve_test_id(workspace, target, test_id) if test_id else None
    if argument:
        _drop_bytecode(workspace)
        run_env, leave_out = pytest_options(env, target.skip)
        try:
            result = subprocess.run(
                _pytest_command(argument, None, leave_out),
                cwd=workspace,
                capture_output=True,
                text=True,
                errors="replace",
                env=run_env,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return True
        if result.returncode == 1:
            return True
    return _suite_verdict(workspace, target, env, timeout=timeout) != "pass"


def _unrelated(code, untouched):
    """
    The verdict and its reason, from the planted run's code and the untouched
    rerun's verdict. Used only when the rerun did not pass.
    """
    said = "pytest exited with code %s" % code
    if code in _CODE_MEANING:
        said += " (%s)" % _CODE_MEANING[code]
    elif code < 0:
        said += " (it was killed by a signal)"
    said += (
        "; the untouched code did not pass either (%s), so the planted change is not shown to be the cause"
        % (untouched)
    )
    return _Unrelated(code, said)


def _import_roots(target):
    """
    Each top-level package or module the mutated files belong to, with the
    directory it has to be imported from, both relative to the workspace.

    A file climbs out of its package by following `__init__.py` upwards, so
    `src/mdformat/_cli.py` yields ("mdformat", "src") and `sqlparse/sql.py`
    yields ("sqlparse", "").
    """
    roots = set()
    for _, relative in target.files:
        parts = relative.replace("\\", "/").split("/")
        if not parts[-1].endswith(".py"):
            continue
        # Climb while the directory above is still a package.
        i = len(parts) - 1
        while i > 0 and os.path.exists(os.path.join(target.root, *(parts[:i] + ["__init__.py"]))):
            i -= 1
        name = parts[i][:-3] if parts[i].endswith(".py") else parts[i]
        roots.add((name, "/".join(parts[:i])))
        if name == "src" and i + 1 < len(parts) - 1 and _suite_imports_bare(target, parts[i + 1]):
            # A stray src/__init__.py, as sqltesting ships, carries the climb
            # past the real package, which its tests import from src/ all the
            # same (`import sql_testing_library`). Only when they do: a
            # project that imports itself as `src.app` and keeps a
            # src/logging.py had that put ahead of the real logging module.
            roots.add((parts[i + 1], "/".join(parts[: i + 1])))
    return sorted(roots)


def _suite_imports_bare(target, name):
    """Whether any test file imports `name` itself, not as `src.name`."""
    bare = re.compile(r"^\s*(?:from\s+%s[\s.]|import\s+%s\b)" % (name, name), re.M)
    for suite in target.suites:
        where = os.path.join(target.root, suite)
        paths = (
            [where]
            if os.path.isfile(where)
            else [
                os.path.join(here, f)
                for here, _, names in os.walk(where)
                for f in names
                if f.endswith(".py")
            ]
        )
        for path in paths:
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    if bare.search(handle.read()):
                        return True
            except OSError:
                continue
    return False


# Put into each scored file for one watching run. It leaves a hit file beside
# the module, named from its own `__file__`, so it needs nothing from the
# environment. A version that imported a helper off PYTHONPATH never fired in
# a subprocess the suite started with its own environment, and a version that
# embedded a path was long enough to fail a line-length check and named a
# missing directory when the path was not ASCII. builtins, because a module is
# free to shadow `open`; every failure is swallowed so the marker can never be
# the thing that breaks a run.
MARKER = (
    "try:\n"
    "    __import__('builtins').open(__file__ + '.qkhit', 'w').close()\n"
    "except Exception:\n"
    "    pass\n"
)
HIT = ".qkhit"

# A pytest plugin for the watching run, recording every file the suite's own
# process loaded. A marker firing says the copy ran; it cannot say the copy
# was the one the tests used. With a namespace package whose suite lives
# inside it, pytest's collection ran the copy's `__init__.py` and fired its
# marker, while the test imported `acme.widgets` from the user's original.
# It also records, as a yes or no and never a path, whether pytest's own
# reading of its configuration (`-c`, `-o`, pytest.toml and all) gave
# `pythonpath` a value, which can put the user's folders ahead of the copy.
_WATCH_PLUGIN = (
    "import os, sys\n"
    "def pytest_sessionfinish(session, exitstatus):\n"
    "    flag = os.environ.get('QIKLY_PYTHONPATH')\n"
    "    if flag:\n"
    "        try:\n"
    "            mark = '1' if session.config.getini('pythonpath') else '0'\n"
    "        except Exception:\n"
    "            mark = None\n"
    "        if mark:\n"
    "            with open(flag, 'w', encoding='utf-8') as handle:\n"
    "                handle.write(mark)\n"
    "    out = os.environ.get('QIKLY_LOADED')\n"
    "    if not out:\n"
    "        return\n"
    "    with open(out, 'w', encoding='utf-8') as handle:\n"
    "        for module in list(sys.modules.values()):\n"
    "            name = getattr(module, '__file__', None)\n"
    "            if name:\n"
    "                handle.write(os.path.realpath(name) + '\\n')\n"
)


def _marker_line(source):
    """
    The 0-based line index the marker goes before, as early as Python allows.

    At the top rather than the end, because a script ending in
    `if __name__ == "__main__": sys.exit(main())` exits before an appended
    line runs, and was reported as never run while its faults were being
    caught. After the docstring, so `__doc__` survives; after any `from
    __future__` import, which must come first; and after a coding line, which
    only counts in the first two lines.
    """
    import ast

    lines = source.splitlines()
    at = 0
    try:
        body = ast.parse(source).body
    except (SyntaxError, ValueError):
        body = []
    i = 0
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        i = 1
    while i < len(body) and isinstance(body[i], ast.ImportFrom) and body[i].module == "__future__":
        i += 1
    if i:
        at = body[i - 1].end_lineno
        # `"""D."""; X = (1,` with the rest on later lines: the next
        # statement starts on the docstring's line and must be stepped over.
        while i < len(body) and body[i].lineno <= at:
            at = body[i].end_lineno
            i += 1
    while at < 2 and at < len(lines) and lines[at].lstrip().startswith("#"):
        at += 1
    return at


def _unreached(workspace, target, env=None, timeout=None, watched=None):
    """
    The scored files the suite never executed, found by watching it once.

    Returns a list of paths relative to the workspace, or None when the
    watching run did not pass and so says nothing either way. The caller must
    treat None as "unknown", never as "everything ran": reading it as the
    latter turned the guard off for any suite a marker trips, such as one
    that checks line lengths, and the invented score came back.

    Probing a package by name is a guess about what the suite imports, and
    two layouts defeat it: a namespace package, where the probed name resolves
    in the workspace while the suite imports `acme.widgets` from an installed
    copy, and a suite living inside its own package. Observing beats guessing:
    a marker in each scored file writes a file when that module runs, and the
    suite is run once. The originals are copied back afterwards whatever
    happens.

    `watched`, when given, receives what the run learned about pytest's own
    configuration: {"pythonpath": True} when it gave `pythonpath` a value. It
    is filled even when the run fails, which is the case the second NeverRan
    message is raised from, and left empty when pytest never reached the end.
    """
    marks = tempfile.mkdtemp()
    try:
        for _, relative in target.files:
            planted = os.path.join(workspace, relative)
            # Bytes, so a file in any declared encoding gets an ASCII line
            # inserted rather than a re-encoding of everything around it.
            try:
                with open(planted, "rb") as handle:
                    raw = handle.read()
            except OSError:
                # Nothing to watch means nothing confirmed, not a crash.
                return None
            # A byte-order mark stays first. ast.parse refuses a leading
            # U+FEFF, which put the marker in front of the mark, and Python
            # then refused the file.
            bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
            raw = raw[len(bom) :]
            at = _marker_line(raw.decode(encoding_of(planted), errors="replace"))
            chunks = raw.splitlines(keepends=True)
            if at and chunks and not chunks[min(at, len(chunks)) - 1].endswith((b"\n", b"\r")):
                chunks[min(at, len(chunks)) - 1] += b"\n"
            chunks.insert(at, MARKER.encode("ascii"))
            with open(planted, "wb") as handle:
                handle.write(bom + b"".join(chunks))
        with open(os.path.join(marks, "_qikly_watch.py"), "w", encoding="utf-8") as handle:
            handle.write(_WATCH_PLUGIN)
        loaded_list = os.path.join(marks, "loaded.txt")
        # The marks directory holds only the plugin, so putting it first on
        # the path cannot shadow anything the suite imports.
        watching = dict(env if env is not None else os.environ)
        existing = watching.get("PYTHONPATH", "")
        watching["PYTHONPATH"] = os.pathsep.join([marks] + ([existing] if existing else []))
        watching["QIKLY_LOADED"] = loaded_list
        flag_file = os.path.join(marks, "pythonpath.txt")
        watching["QIKLY_PYTHONPATH"] = flag_file
        verdict = _suite_verdict(
            workspace, target, watching, plugin="_qikly_watch", timeout=timeout
        )
        if watched is not None:
            try:
                with open(flag_file, encoding="utf-8") as handle:
                    watched["pythonpath"] = handle.read().strip() == "1"
            except OSError:
                pass
        if verdict != "pass":
            return None
        try:
            with open(loaded_list, encoding="utf-8") as handle:
                loaded = set(handle.read().splitlines())
        except OSError:
            loaded = set()
        never = []
        n = os.path.normcase
        inside = n(os.path.realpath(workspace)) + os.sep
        # Indexed by file name once. Rescanning every loaded path for each
        # scored file took 51 seconds for 500 files against 50,000 modules.
        outside = {}
        for p in loaded:
            if not n(p).startswith(inside):
                outside.setdefault(n(os.path.basename(p)), []).append(p)
        for path, relative in target.files:
            hit = os.path.exists(os.path.join(workspace, relative) + HIT)
            same_name = outside.get(n(os.path.basename(path)), [])
            if not hit or _shadowed(path, same_name):
                never.append(relative)
        return never
    finally:
        for path, relative in target.files:
            planted = os.path.join(workspace, relative)
            shutil.copy2(path, planted)
            try:
                os.remove(planted + HIT)
            except OSError:
                pass
        shutil.rmtree(marks, ignore_errors=True)


def _shadowed(original, loaded_outside):
    """
    Whether the suite loaded this file from somewhere other than the copy.

    A marker firing says the copy ran; it cannot say the copy was the one the
    tests used. Two ways the original turns up instead: the user's own file,
    loaded in place, as an editable install or a path entry does; and a copy
    of it elsewhere on the path, as a plain `pip install .` leaves in
    site-packages. The second is found by content, since its path has nothing
    in common with the original's: a loaded file with the same name and the
    same bytes is the same module. Paths are compared case-insensitively where
    the filesystem is, because realpath does not normalise case on every
    volume.
    """
    n = os.path.normcase
    real = n(os.path.realpath(original))
    name = n(os.path.basename(original))
    same_name = [p for p in loaded_outside if n(os.path.basename(p)) == name]
    if not same_name:
        return False
    if any(n(p) == real for p in same_name):
        return True
    try:
        with open(original, "rb") as handle:
            mine = handle.read()
    except OSError:
        return False
    for p in same_name:
        try:
            with open(p, "rb") as handle:
                if handle.read() == mine:
                    return True
        except OSError:
            continue
    return False


def _pythonpath_note(watched):
    """
    A sentence for the NeverRan messages when pytest, reading the scored copy's
    configuration itself, gave `pythonpath` a value. Found in a usage report on
    Apache Airflow: its `pythonpath` put the original checkout ahead of the
    scored copy, and the message only talked about an installed package.
    `watched` is filled by the watching run; empty means that run never got
    far enough to ask, and then nothing is said.
    """
    if not (watched or {}).get("pythonpath"):
        return ""
    return (
        " Your pytest configuration sets `pythonpath`, which can put your own "
        "folders ahead of the copy being scored. Clear it for the score by "
        "adding `-o pythonpath=` to PYTEST_ADDOPTS for this run, after any "
        "options already there."
    )


class NeverRan(ValueError):
    """The suite passed without running the code being scored."""


def score(
    target,
    mutants=DEFAULT_MUTANTS,
    seed=None,
    code_root=CODE_ROOT,
    workers=1,
    changed=None,
    kinds=(),
    extra=None,
    invoked_from=None,
    recheck=False,
    coverage=False,
    require_extra_faults=False,
):
    """
    Plant faults one at a time and report which the suite caught.

    Returns a dict, or None when there is nothing to score: no implementation,
    no suite, or an implementation with no mutation sites at all.

    When `from_paths` found the suite inside a package, the target is copied
    from above that package and carries the package's own directory as a
    fallback, tried only if the wider copy fails its baseline or never runs
    the code. Which of the two works depends on how the suite imports, and
    only running it shows that.

    `workers` above 1 plants that many faults at once, each in its own copy
    of the workspace; the faults, their verdicts and their order are the same
    as with 1. See _plant_in_parallel.

    `changed`, from changed_lines.changed_since, keeps only the faults on
    changed lines. Every file stays in the target: a new module no test
    imports has to read as missed, not as the whole suite missing the code.
    """
    if isinstance(target, str):
        # Kept because a task id reads naturally at a call site and this was
        # the only signature for a release.
        target = from_task(target, code_root)
    fallback = getattr(target, "fallback", None)
    more = (extra, invoked_from)
    again = {"recheck": recheck, "coverage": coverage, "require_extra_faults": require_extra_faults}
    try:
        result = _score_once(
            target, mutants, seed, code_root, workers, changed, kinds, *more, **again
        )
    except ValueError:
        # NeverRan, or the wider copy tripping the file-count limit. Either
        # way the plain root is still worth trying, and if it fails too its
        # own error is the one the reader needs.
        if fallback is None:
            raise
        return _score_once(
            fallback, mutants, seed, code_root, workers, changed, kinds, *more, **again
        )
    if result is not None and not result["baseline"] and fallback is not None:
        wider = _score_once(
            fallback, mutants, seed, code_root, workers, changed, kinds, *more, **again
        )
        if wider is not None and wider["baseline"]:
            return wider
    # Tests that read something beside the folder that was copied, such as a
    # data folder next to the package, fail in the copy and pass at home.
    # One more try from the project folder, only for a run that had no score.
    if result is not None and not result["baseline"] and not result.get("baseline_timeout"):
        project = _project_copy(target, invoked_from)
        # Only when the tests pass at home, run from the project folder as the
        # user would: for a suite that is simply red, a bigger copy cannot help.
        if project is not None and passes_in_place(project):
            try:
                whole = _score_once(
                    project, mutants, seed, code_root, workers, changed, kinds, *more, **again
                )
            except ValueError:
                # Too many files to copy, or the copy never ran the code: the
                # first result and its advice still stand.
                whole = None
            if whole is not None and whole["baseline"]:
                whole["copied_from"] = project.root
                return whole
            result["project_tried"] = True
    return result


# What marks the folder the command was run in as a project's root.
_PROJECT_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg", ".git")

# The wider copy is made once for each worker, so large data or model files
# beside the code rule it out. The file count has its own limit, _MAX_FILES.
_PROJECT_BYTES = 200 * 1024 * 1024


def _small_enough(folder):
    total = seen = 0
    for base, dirs, names in os.walk(folder, followlinks=True):
        dirs[:] = [d for d in dirs if d not in _SKIP]
        seen += len(names) + len(dirs)
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                continue
        if total > _PROJECT_BYTES or seen > 2 * _MAX_FILES:
            return False
    return True


def _project_copy(target, invoked_from):
    """
    The same target copied from the project folder the command was run in, or
    None. Never wider than that folder, and only when it looks like a project:
    a home folder must not be copied because a test failed.
    """
    if target.task_id is not None or not invoked_from:
        return None
    project = os.path.abspath(invoked_from)
    same = os.path.normcase(project) == os.path.normcase(target.root)
    if same or not _inside(target.root, project):
        return None
    if not any(os.path.exists(os.path.join(project, m)) for m in _PROJECT_MARKERS):
        return None
    if not _small_enough(project):
        return None

    def moved(relative):
        return os.path.relpath(os.path.join(target.root, relative), project)

    wide = Target(
        label=target.label,
        files=[(path, os.path.relpath(path, project)) for path, _ in target.files],
        suites=[moved(s) for s in target.suites],
        root=project,
        task_id=None,
    )
    wide.skip = [moved(s) for s in target.skip]
    return wide


# An import statement, not the string anywhere: a comment naming the path in
# someone's own suite was enough to send them to a task they never ran.
_GENERATED_IMPORT = re.compile(
    r"^[ \t]*(?:from|import)[ \t]+outputs\.agent_src\.code\.(\w+)\.", re.M
)


def _generated_suite_task(target):
    """The task whose generated suite this is, or None for anyone else's."""
    for suite in target.suites:
        path = os.path.join(target.root, suite)
        names = (
            [path]
            if os.path.isfile(path)
            else [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if f.endswith(".py")]
        )
        for name in names:
            try:
                with open(name, encoding="utf-8", errors="replace") as handle:
                    found = _GENERATED_IMPORT.search(handle.read())
            except OSError:
                continue
            if found:
                return found.group(1)
    return None


def _score_once(
    target,
    mutants,
    seed,
    code_root,
    workers=1,
    changed=None,
    kinds=(),
    extra=None,
    invoked_from=None,
    recheck=False,
    coverage=False,
    require_extra_faults=False,
):
    files = target.files
    if not target:
        return None

    candidates = []
    dropped = []
    # Skipping the count leaves mutants unset. Zero means we counted and found none.
    extras_only = require_extra_faults and mutants is None
    for path, relative in () if extras_only else files:
        # utf-8-sig, matching scaffold.py, which carries the same comment
        # because this was learned once already. A byte-order mark is normal on
        # Windows: PowerShell 5.1's `Set-Content -Encoding utf8` writes one, as
        # did older Notepad. Read as plain utf-8 the mark survives as U+FEFF and
        # ast.parse rejects a file Python itself runs happily. Found four hours
        # after 0.5.4 shipped, by running the release walkthrough on Windows.
        source = read_source(path)
        if changed is None:
            found = sites(source, dropped, kinds)
        else:
            from qikly.changed_lines import key

            where = key(path)
            found = sites_on(source, changed[where], dropped, kinds) if where in changed else []
        for family, index, described in found:
            candidates.append((path, relative, source, family, index, described))
    if not candidates and not extra:
        return None

    # Kept for the console note on a folder: how many files had anything to
    # plant, and whether the sample left any sites out.
    site_files = len(set(c[0] for c in candidates))
    site_count = None if extras_only else len(candidates)
    random.Random(seed).shuffle(candidates)
    candidates = candidates[:mutants]
    built_in = len(candidates)
    # After the sample, never in it: the user asked for each of theirs, and
    # the built-in faults a seed picks stay the same with a file or without.
    theirs, refused = (
        extra_faults.candidates(extra, files, invoked_from, changed) if extra else ([], [])
    )
    candidates = candidates + theirs

    caught, missed, unscorable, import_broken = [], [], 0, 0
    unrelated = []
    unstable = []
    with tempfile.TemporaryDirectory() as tmp:
        workspace = _workspace(target, tmp, code_root)
        # Filled by the watching run, which asks pytest itself whether the
        # copy's configuration gave `pythonpath` a value; both NeverRan
        # messages read it.
        watched = {}

        # The control. A suite that already fails on the untouched code cannot
        # say anything about a mutant, because every mutant would "fail" for
        # the reason the original does.
        for path, relative in files:
            shutil.copy2(path, os.path.join(workspace, relative))
        env = _suite_env(workspace, target)
        pytest_addopts_set = bool(env.get("PYTEST_ADDOPTS", "").strip())
        import time

        workers = max(1, min(int(workers or 1), len(candidates)))
        baseline_tests = {} if target.task_id is None else None
        early = (
            _check_together(workspace, tmp, target, env, workers, baseline_tests, watched)
            if workers > 1
            else None
        )
        if early is not None:
            baseline_passed, stuck = True, False
            fault_timeout = max(FAULT_TIMEOUT_FLOOR, 10 * early[2])
        else:
            baseline_began = time.monotonic()
            try:
                baseline_passed = _suite_passes(
                    workspace,
                    target,
                    env,
                    timeout=suite_limit(BASELINE_TIMEOUT),
                    baseline_tests=baseline_tests,
                )
                stuck = False
            except _Stuck:
                baseline_passed, stuck = False, True
            # Each fault gets ten times the untouched suite's time, and at least
            # a minute: slower than that, it is stuck rather than slow.
            fault_timeout = max(FAULT_TIMEOUT_FLOOR, 10 * (time.monotonic() - baseline_began))
        timed_out = 0
        if not baseline_passed:
            return {
                "task": target.label,
                "baseline": False,
                "pytest_addopts_set": pytest_addopts_set,
                "caught": [],
                "missed": [],
                "unscorable": 0,
                "total": 0,
                "baseline_timeout": stuck,
                "generated": target.task_id is not None,
            }

        # A green baseline is not enough on its own: a suite that imports an
        # installed copy also passes, and then reports every mutant missed.
        unreached = (
            early[3] if early is not None else _unreached(workspace, target, env, watched=watched)
        )
        unverified = unreached is None
        unreached = unreached or []
        if unreached and len(unreached) == len(files):
            generated = _generated_suite_task(target)
            if generated:
                # The obvious move after a run: score the new suite against
                # your own file. It imports qikly's copy instead, so the
                # general explanation below, an installed package, was wrong
                # for exactly the case a new user hits first.
                raise NeverRan(
                    "these tests are the suite qikly generated for %s, and "
                    "they import qikly's copy of your code under "
                    "outputs/agent_src/, not your file. Score them where "
                    "they run:\n  qikly --score-suite --tasks %s" % (generated, generated)
                )
            raise NeverRan(
                "the suite never ran the code being scored.\n"
                "  planting faults in: %s\n"
                "The suite passed, so it imported this code from somewhere "
                "else: usually an installed copy of the package, which a src/ "
                "layout, a namespace package or an editable install can all "
                "lead to. Every planted fault would run against untouched "
                "code and read as missed, which would be wrong rather than "
                "alarming. Score from an environment where the package is "
                "not installed.%s" % (", ".join(sorted(unreached)[:5]), _pythonpath_note(watched))
            )
        # Kept in the score, which stays a floor: a module no test imports
        # really is untested. Named, so its misses are not read as weak tests.
        never_ran = sorted(unreached)
        passed = set((baseline_tests or {}).pop("passed_ids", ()))
        if not require_extra_faults:
            passed = None

        fell_back = False
        verdicts = None
        if workers > 1:
            verdicts, fault_timeout = _plant_in_parallel(
                workspace,
                tmp,
                target,
                env,
                candidates,
                fault_timeout,
                workers,
                ready=early,
                recheck=recheck,
                passed=passed,
            )
            if verdicts is None:
                fell_back = True
                print(
                    f"  your tests do not pass with {workers} copies running "
                    f"at once, though they pass alone: they probably share a "
                    f"file, a port or a database. Planting one fault at a "
                    f"time instead, which takes longer. --score-workers 1 "
                    f"skips this check.",
                    flush=True,
                )
        if verdicts is None:
            workers = 1
            verdicts = _plant_in_turn(
                workspace, target, env, candidates, fault_timeout, recheck, passed
            )

        # Tallied in the sampled order whatever order the runs finished in,
        # so a parallel score and a sequential one list the same faults the
        # same way.
        for (path, relative, source, family, index, described), verdict in zip(
            candidates[:built_in], verdicts[:built_in]
        ):
            if verdict is None:
                unscorable += 1
                continue
            if verdict == "unrelated":
                unrelated.append(
                    {
                        "file": os.path.basename(path),
                        "family": family,
                        "change": described,
                        "path": path,
                        "exit_code": verdict.code,
                        "reason": verdict.reason,
                    }
                )
                continue
            if verdict == "unstable":
                # The suite failed once and then passed on a second run with the
                # same change in: a catch that did not repeat. Out of the caught
                # count and not a miss either; the bound counts it as missed.
                unstable.append(
                    {
                        "file": os.path.basename(path),
                        "family": family,
                        "change": described,
                        "path": path,
                        "test": getattr(verdict, "test", None),
                    }
                )
                continue
            if verdict == "timeout":
                # Counted as caught, as mutation testing does: the suite did
                # not pass with the fault in. Said in the result, not hidden.
                timed_out += 1
            if verdict == "error":
                # pytest could not collect the tests, and its output tied that to
                # the planted file (see _caused_by): the fault is in code that runs
                # when the package is imported, so every test run fails with it in.
                # The suite passed untouched, so this is the fault's doing.
                # Counted as caught, as a timeout is, and said apart in the result
                # because no assertion ran.
                import_broken += 1
            # `path` is kept so a missed fault can be turned into a
            # question that shows the line it was planted in.
            (missed if verdict == "pass" else caught).append(
                {
                    "file": os.path.basename(path),
                    "family": family,
                    "change": described,
                    "path": path,
                }
            )

    block = extra_faults.tally(theirs, verdicts[built_in:], refused) if extra else None
    if block and require_extra_faults:
        block["confirmed"] = sum(
            verdict == "confirmed" and not unverified and candidate[1] not in unreached
            for candidate, verdict in zip(theirs, verdicts[built_in:])
        )
    noticed = bool(caught) or bool(block and block["caught"])
    unnoticed = bool(missed) or bool(block and block["missed"])
    if unverified and unnoticed and not noticed:
        # The one combination that looks exactly like the bug this guards
        # against: nothing confirmed the suite ran this code, and nothing it
        # planted was noticed. Printing that as 0% with a caveat still puts
        # an invented number in front of someone, so it is refused instead.
        raise NeverRan(
            "every planted fault was missed, and the check that the suite "
            "runs this code could not complete, usually because a test reads "
            "the source files themselves, such as a line-length or snapshot "
            "check. Together those look exactly like a suite importing an "
            "installed copy of the package, so no score is given. Score from "
            "an environment where the package is not installed, or with the "
            "source-reading tests left out of --with-tests." + _pythonpath_note(watched)
        )

    result = {
        "task": target.label,
        "baseline": True,
        "baseline_tests": baseline_tests or None,
        "pytest_addopts_set": pytest_addopts_set,
        "caught": caught,
        "missed": missed,
        "unscorable": unscorable,
        "import_broken": import_broken,
        "unrelated": unrelated,
        "unstable": unstable,
        "recheck": bool(recheck),
        "total": len(caught) + len(missed),
        "generated": target.task_id is not None,
        "unreached": never_ran,
        "unverified": unverified,
        "timed_out": timed_out,
        "site_files": site_files,
        "sites": site_count,
        "attempted": built_in,
        "extra": block,
        "skipped": len(dropped),
        "workers": workers,
        "parallel_fallback": fell_back,
    }
    if coverage:
        from qikly import score_coverage

        survivors = [c for c, v in zip(candidates[:built_in], verdicts) if v == "pass"]
        result["coverage"] = score_coverage.explain(target, code_root, survivors, missed)
    return result


def default_workers():
    """
    How many faults to run at once when --score-workers is not given: four,
    or fewer on a machine with fewer processors. Each one is a full run of
    the suite in its own copy of the code, so more than the machine has
    processors only makes every run slower.
    """
    return max(1, min(4, os.cpu_count() or 1))


def _plant_one(workspace, target, env, candidate, fault_timeout, recheck=False, passed=None):
    """
    Plant one fault in this workspace, run the suite, put the original back.

    Returns the verdict, or None when the fault cannot be written. The suite
    run goes through _suite_verdict, which deletes every __pycache__ in this
    workspace first, so the bytecode rule holds in each copy on its own.

    With `recheck`, a built-in fault the suite caught by failing a test is
    checked again before the original goes back (see `_repeats`), and the
    verdict is "unstable" when it did not repeat. A fault of the user's own is
    not rechecked.
    """
    path, relative, source, family, index, described = candidate
    # A built-in fault regenerates the module, coding line and all, so it is
    # written as UTF-8. One from a file keeps that line, so it keeps the
    # file's encoding and line ends: nothing but the fault should differ.
    encoding, newline = "utf-8", "\n"
    if family == extra_faults.FAMILY:
        mutant = index  # already the finished source, checked to compile
        encoding = encoding_of(path)
        with open(path, "rb") as handle:
            newline = "\r\n" if b"\r\n" in handle.read() else "\n"
    else:
        mutant, _ = make_mutant(source, index, family)
    if mutant is None:
        return None
    planted = os.path.join(workspace, relative)
    try:
        with open(planted, "w", encoding=encoding, newline=newline) as handle:
            handle.write(mutant)
        detail = {}
        if family == extra_faults.FAMILY and passed is not None:
            observed = {}
            verdict = _baseline_verdict(workspace, target, env, fault_timeout, observed, detail)
            if verdict == "fail" and passed.intersection(observed.get("failed_ids", ())):
                return "confirmed"
        else:
            verdict = _suite_verdict(workspace, target, env, timeout=fault_timeout, detail=detail)
        if (
            recheck
            and verdict == "fail"
            and family != extra_faults.FAMILY
            and not _repeats(workspace, target, env, detail.get("output"), fault_timeout)
        ):
            return _Unstable(_failed_test_id(detail.get("output")))
        if verdict != "error" or _caused_by(
            planted, relative, detail.get("code"), detail.get("output")
        ):
            return verdict
        code = detail.get("code", 2)
        # pytest did not finish and the output does not name the planted file. Run
        # the suite once more on the untouched file, in this same copy. If that
        # passes, the planted change is what stopped pytest (an error raised
        # without naming the file, or a crash), so the verdict stands. If the
        # untouched run fails too, nothing shows the change caused it, and the
        # fault is left out of both counts.
        shutil.copy2(path, planted)
        again = _suite_verdict(workspace, target, env, timeout=fault_timeout)
        if again == "pass":
            return verdict
        return _unrelated(code, again)
    finally:
        shutil.copy2(path, planted)


def _heartbeat(done_count, total, caught, began, now, yours=0):
    """The progress line, the same for one fault at a time or several."""
    left = (now - began) / done_count * (total - done_count)
    # The final score keeps --extra-faults apart, so say they are counted here.
    theirs = f" ({yours} of the {total} are yours)" if yours else ""
    print(
        f"  still scoring: {done_count} of {total} faults "
        f"planted{theirs}, {caught} caught so far, about "
        + (
            f"{left / 60:.0f} minute{'' if round(left / 60) == 1 else 's'}"
            if left >= 90
            else f"{left:.0f} seconds"
        )
        + " left",
        flush=True,
    )


def _yours(candidates):
    return sum(c[3] == extra_faults.FAMILY for c in candidates)


def _caught(verdict):
    return verdict is not None and verdict not in ("pass", "unrelated", "unstable")


def _plant_in_turn(workspace, target, env, candidates, fault_timeout, recheck=False, passed=None):
    """
    One fault at a time, in one workspace: the verdict for each candidate.

    A heartbeat. Each fault reruns the whole suite, and on a real library
    scoring ran for over an hour with nothing on screen, which reads as a
    hang. A line about every 15 seconds says how far it is and what is
    left, estimated from the faults so far.
    """
    import time

    verdicts, caught = [], 0
    began = last_beat = time.monotonic()
    for done_count, candidate in enumerate(candidates):
        now = time.monotonic()
        if done_count and now - last_beat >= HEARTBEAT_SECONDS:
            last_beat = now
            _heartbeat(done_count, len(candidates), caught, began, now, _yours(candidates))
        verdict = _plant_one(workspace, target, env, candidate, fault_timeout, recheck, passed)
        caught += _caught(verdict)
        verdicts.append(verdict)
    return verdicts


def _moved_env(env, old, new):
    """
    The suite's environment for a copy of the workspace: every PYTHONPATH
    entry that points into the first workspace points into the copy instead,
    so a src/ layout imports the copy's own code and never a sibling's.
    """
    env = dict(env if env is not None else os.environ)
    entries = env.get("PYTHONPATH")
    if not entries:
        return env
    n = os.path.normcase
    moved = []
    for entry in entries.split(os.pathsep):
        if n(entry) == n(old) or n(entry).startswith(n(old) + os.sep):
            entry = new + entry[len(old) :]
        moved.append(entry)
    env["PYTHONPATH"] = os.pathsep.join(moved)
    return env


def _make_copies(workspace, tmp, env, workers):
    """The workspace and `workers - 1` more copies of it, with an environment for each."""
    copies, envs = [workspace], [env]
    for number in range(1, workers):
        other = os.path.join(tmp, f"ws{number}")
        # A fresh name if an earlier set left a folder behind: a delete that
        # half failed (a test's server still holding a file open on Windows)
        # must not turn into a crash here.
        extra = 0
        while os.path.exists(other):
            extra += 1
            other = os.path.join(tmp, f"ws{number}_{extra}")
        shutil.copytree(workspace, other, ignore=shutil.ignore_patterns("__pycache__"))
        copies.append(other)
        envs.append(_moved_env(env, workspace, other))
    return copies, envs


def _check_together(workspace, tmp, target, env, workers, baseline_tests=None, watched=None):
    """
    The suite's control runs and the watching run, all at once.

    They used to go one after another: the suite alone, the suite again with
    the files watched, then every copy at once. On a suite that takes five
    minutes that was a quarter of an hour before the first fault. Here the
    watching run goes in a copy of its own beside the copies that each run
    the suite untouched, so the wait is about one run of the suite.

    Returns (copies, environments, seconds, files never run), or None when
    any copy did not pass cleanly. The caller then takes the old order, which
    runs the suite alone and so can tell "the suite fails" from "the suite
    fails when run side by side".
    """
    import time
    from concurrent.futures import ThreadPoolExecutor

    copies, envs = _make_copies(workspace, tmp, env, workers)
    watch = os.path.join(tmp, "ws_watch")
    shutil.copytree(workspace, watch, ignore=shutil.ignore_patterns("__pycache__"))
    watch_env = _moved_env(env, workspace, watch)
    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers + 1) as pool:
        # With the same limit as the copies: a suite that hangs on untouched
        # code must be reported as stuck, not waited on for ever.
        watching = pool.submit(
            _unreached, watch, target, watch_env, suite_limit(BASELINE_TIMEOUT), watched
        )
        together = list(
            pool.map(
                lambda i: _baseline_verdict(
                    copies[i],
                    target,
                    envs[i],
                    suite_limit(BASELINE_TIMEOUT),
                    baseline_tests if i == 0 else None,
                ),
                range(workers),
            )
        )
        unreached = watching.result()
    if any(v != "pass" for v in together):
        # The old order makes its own copies, in the same places.
        for folder in copies[1:] + [watch]:
            shutil.rmtree(folder, ignore_errors=True)
        return None
    shutil.rmtree(watch, ignore_errors=True)
    seconds = time.monotonic() - began
    if unreached is None:
        # The watching run did not pass beside the copies. That may be the
        # extra copy running at once, not the marker, so ask again alone, as
        # the old order did, before reading None as "unknown".
        unreached = _unreached(workspace, target, env, watched=watched)
    return copies, envs, seconds, unreached


def _plant_in_parallel(
    workspace,
    tmp,
    target,
    env,
    candidates,
    fault_timeout,
    workers,
    ready=None,
    recheck=False,
    passed=None,
):
    """
    Several faults at once, each in its own copy of the workspace.

    Returns (verdicts in candidate order, the per-fault time limit used), or
    (None, fault_timeout) when the untouched suite does not pass in every
    copy running at the same time. That is a suite sharing something outside
    its folder, such as a file, a port or a database, and its verdicts in
    parallel would be one fault's tests tripping over another's: read as
    faults caught, which is the flattering misreading. The caller then plants
    one at a time.

    Each copy keeps the rules a single workspace has: one fault planted at a
    time in it, the original restored after, and every __pycache__ in it
    deleted before each run (PYTHONDONTWRITEBYTECODE stays set as well). The
    copies are taken from the untouched workspace, and without any
    __pycache__, so no copy starts from a cache another wrote.
    """
    import queue
    import time
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    copies, envs = (ready[0], ready[1]) if ready else _make_copies(workspace, tmp, env, workers)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        # The control again, every copy at once. A suite that binds a fixed
        # port or writes a fixed file outside its folder fails here, on
        # untouched code, before any fault is credited to it.
        # Not again when `_check_together` has just done it.
        if not ready:
            began = time.monotonic()
            together = list(
                pool.map(
                    lambda i: _suite_verdict(
                        copies[i], target, envs[i], timeout=suite_limit(BASELINE_TIMEOUT)
                    ),
                    range(workers),
                )
            )
            if any(v != "pass" for v in together):
                return None, fault_timeout
            # Runs side by side are slower than one alone, so the limit is ten
            # times the slower of the two baselines: a fault is not called stuck
            # because the machine was busy.
            fault_timeout = max(fault_timeout, 10 * (time.monotonic() - began))

        free = queue.Queue()
        for i in range(workers):
            free.put(i)

        def job(candidate):
            slot = free.get()
            try:
                return _plant_one(
                    copies[slot], target, envs[slot], candidate, fault_timeout, recheck, passed
                )
            finally:
                free.put(slot)

        verdicts = [None] * len(candidates)
        futures = {pool.submit(job, c): i for i, c in enumerate(candidates)}
        pending = set(futures)
        done_count = caught = 0
        began = last_beat = time.monotonic()
        try:
            while pending:
                finished, pending = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
                for future in finished:
                    # A worker that raised is re-raised here, so the score
                    # fails loudly instead of counting that fault as caught.
                    verdict = future.result()
                    verdicts[futures[future]] = verdict
                    done_count += 1
                    caught += _caught(verdict)
                now = time.monotonic()
                if pending and done_count and now - last_beat >= HEARTBEAT_SECONDS:
                    last_beat = now
                    _heartbeat(done_count, len(candidates), caught, began, now, _yours(candidates))
        except BaseException:
            # Ctrl-C or a failed worker: drop every fault not yet started,
            # so leaving the pool does not run the rest of the list first.
            for future in pending:
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    return verdicts, fault_timeout


def unreachable_criteria(task_id):
    """
    Criteria this task's data cannot trigger, or [] when it cannot be checked.

    Returns [] for a suite qikly did not write: there is no task file, so
    there are no criteria to be unreachable. That is a different thing from
    None, which means the check could not be run and the caveat is therefore
    unknown, and the report says so in both cases.

    The score is read beside this, never on its own: a suite cannot catch a
    fault in behaviour no input row exercises, so an unreachable criterion
    lowers the score for a reason that has nothing to do with the suite.
    """
    if task_id is None:
        return []
    try:
        import yaml

        from qikly.agent_api.agent_interface import task_config_path
        from qikly.fixture_reach import unreachable
        from qikly.validate import _readable_input

        with open(task_config_path(task_id), encoding="utf-8") as handle:
            task = yaml.safe_load(handle) or {}
        return unreachable(task, _readable_input)
    except Exception:
        # A score is still worth printing when the task file cannot be read;
        # the caveat is what is lost, and the report says when it is missing.
        return None


def percent(part, total):
    """
    A share as a whole percent, rounded half up. Floored, "2 of 3 caught"
    read 66%, and the report's caught and missed lines summed to 99.
    """
    return (part * 200 + total) // (2 * total)


def headline(caught, total):
    """
    The score in one line, misses first: "3 of 12 planted faults missed (25%),
    9 caught".

    Misses first because they are the finding. "9 of 12 caught" reads as a
    pass mark, and the three it did not catch are the lines worth reading.
    One function, so the report and the console cannot say it differently.
    """
    missed = total - caught
    return f"{missed} of {total} planted faults missed ({percent(missed, total)}%), {caught} caught"


BY_FILE_ROWS = 30


def per_file(result):
    """
    [(label, planted, caught, missed, path)] for every file a fault was planted in,
    most missed first, or [] when there was only one file. A folder score is
    one number over many files, and an improvement in the few that matter is
    easy to lose in it. Counts, not percentages: a file with three faults has
    no meaningful percentage.
    """
    rows = {}
    for key in ("caught", "missed"):
        for item in result.get(key) or []:
            path = item.get("path") or item.get("file") or "?"
            rows.setdefault(path, {"caught": 0, "missed": 0})[key] += 1
    if len(rows) < 2:
        return []
    folders = [os.path.dirname(p) for p in rows if os.path.isabs(p)]
    try:
        root = os.path.commonpath(folders) if folders else ""
    except ValueError:
        root = ""
    out = []
    for path, n in rows.items():
        shown = os.path.relpath(path, root) if root and os.path.isabs(path) else path
        out.append(
            (shown.replace("\\", "/"), n["caught"] + n["missed"], n["caught"], n["missed"], path)
        )
    return sorted(out, key=lambda r: (-r[3], r[0]))


def _skipped_everywhere(target, kinds=()):
    """How many faults the skip markers left out, for a run with nothing else to plant."""
    left_out = []
    for path, _ in target.files:
        try:
            sites(read_source(path), left_out, kinds)
        except (OSError, SyntaxError, ValueError):
            continue
    return len(left_out)


def tests_ran_note(result):
    """
    One sentence saying how many tests ran before any fault was planted, or ""
    when that was not counted. A score is about the tests that ran: five skipped
    tests once moved a score by eight faults, so the count sits beside it.
    """
    counts = result.get("baseline_tests") or {}
    passed = counts.get("passed")
    if passed is None:
        return ""
    skipped = counts.get("skipped") or 0
    text = f"Your tests before any fault was planted: {passed} passed"
    return text + (f", {skipped} skipped." if skipped else ".")


def without_timeouts_note(result):
    """
    The caught count with the timeouts taken out, or "" when none timed out.
    A timeout is counted as caught, as mutation testing does, and a reader who
    wants the stricter number should not have to work it out.
    """
    n = result.get("timed_out") or 0
    total = result.get("total") or 0
    if not n or not total:
        return ""
    caught = len(result["caught"]) - n
    return (
        f"Without the {n} timeout{'' if n == 1 else 's'}: {caught} of {total} caught "
        f"({100 - percent(total - caught, total)}%)."
    )


def skip_note(count):
    """One sentence for the faults left out because the code said to skip them."""
    return (
        f"{count} {'fault was' if count == 1 else 'faults were'} left out: "
        f"the line is marked `# qikly: skip` or `# pragma: no mutate`, or sits in an "
        f"`@overload` signature."
    )


def sampled(planted, possible):
    """
    One sentence saying the run planted a sample, or "" when it planted every
    fault it could. A short list reads as the whole picture unless it says how
    much of the picture it is.
    """
    if not planted or not possible or possible <= planted:
        return ""
    return (
        f"This is a sample: {planted} of {possible} possible faults were planted. "
        f"`--score-mutants {possible}` plants them all, and takes longer."
    )


def import_broken_note(count):
    """
    One sentence for caught faults that stopped pytest from collecting the tests,
    or "" when there were none. A fault in code that runs as the package is
    imported, such as a metaclass, makes every test run fail before one test
    starts. It counts as caught, but no assertion noticed it, so it is said apart.
    """
    if not count:
        return ""
    return (
        f"{count} of the caught {'fault' if count == 1 else 'faults'} broke the import, "
        f"so pytest could not collect your tests at all: counted as caught because the "
        f"tests cannot pass with {'it' if count == 1 else 'them'} in, but no test "
        f"assertion noticed {'it' if count == 1 else 'them'}."
    )


def _unrelated_summary(result):
    """(how many, their exit codes) for the faults left out as unrelated."""
    left = result.get("unrelated") or []
    return len(left), [u["exit_code"] for u in left]


def unrelated_note(count, codes):
    """
    One sentence for faults left out because pytest failed for a reason that
    was not the planted change, or "" when there were none.
    """
    if not count:
        return ""
    return (
        f"{count} {'fault was' if count == 1 else 'faults were'} left out because pytest "
        f"failed for a reason unrelated to the change (exit codes "
        f"{', '.join(str(c) for c in sorted(set(codes)))}): in neither count above."
    )


def unstable_note(count):
    """
    One sentence for catches that did not repeat on a second run, or "" when
    there were none. They are in neither the caught nor the missed count; the
    limit on what the tests miss counts them as missed.
    """
    if not count:
        return ""
    return (
        f"{count} {'catch' if count == 1 else 'catches'} did not repeat on a second run "
        f"(a test failed once and then passed with the same change in): left out of the "
        f"caught count and not listed as missed, and counted as missed in any limit on what the tests miss."
    )


def unstable_line(item):
    """
    One catch that did not repeat, in the report's style: the file, the change
    and its family, then the test that failed the first time when one is known.
    """
    line = f"`{item.get('file')}`: {item.get('change')} ({item.get('family')})"
    if item.get("test"):
        line += f", failed once in `{item['test']}`"
    return line


def unscorable_note(unscorable, attempted):
    """One sentence for faults that could not be written or run, in neither count."""
    if not unscorable or not attempted:
        return ""
    return (
        f"{unscorable} of the {attempted} planted faults could not be run, so they are in "
        f"neither count above."
    )


def kinds_note(kinds):
    """One sentence saying extra kinds of fault were planted, so the score is not the default one."""
    if not kinds:
        return ""
    return (
        f"Extra kinds of fault were planted ({', '.join(kinds)}), so this score is not "
        f"comparable with one taken without `--score-kinds`."
    )


def planted_all(planted, possible, since=None):
    """
    One sentence saying the run planted every fault it could, or "" when it
    planted a sample. Without it a short list reads as a sample, and a second
    seed on a small file reads as a second check: it plants the same faults.
    """
    if not planted or not possible or planted < possible:
        return ""
    where = f" on the lines changed since {since}" if since else ""
    return (
        f"Every possible fault{where} was planted ({planted} of {possible}), so "
        f"another seed would plant the same ones: it is not a second check."
    )


def missed_share(result):
    """
    What the sample says about the share of ALL possible faults the tests miss,
    as a dict, or None when the run did not draw a sample it can speak for.

    `--score` shuffles the fault sites it found with a seeded generator and
    plants the first N, so the planted faults are a random sample of the
    possible ones and an exact one-sided upper bound for the share is valid.
    That stops holding, and None is returned, when:
    - every possible fault was planted: nothing was sampled;
    - a fault was dropped after the draw (could not be run, or failed for a
      reason the change did not cause): what is left is no longer the draw.
      A catch that did not repeat on a second run (`unstable`) is not dropped:
      it is counted as missed here, which can only raise the limit;
    - the run could not confirm it ran the code, or nothing was scored;
    - every planted fault was missed: the bound would be 100% and say nothing.
    Faults the code marks to skip are out of the population before the draw,
    so they do not count against this. Extra faults of the user's own are not
    in the totals and play no part.
    """
    from qikly.bounds import CONFIDENCE, hypergeom_upper

    total = result.get("total") or 0
    unstable = len(result.get("unstable") or [])
    planted, possible = result.get("attempted"), result.get("sites")
    if (
        not result.get("baseline")
        or not total
        or result.get("unverified")
        or result.get("unscorable")
        or result.get("unrelated")
        or not planted
        or not possible
        or planted >= possible
        or total + unstable != planted
    ):
        return None
    # A catch that did not repeat stays in the drawn sample, so it is counted as
    # missed here: that can only raise the limit, never lower it.
    missed = len(result["missed"]) + unstable
    if missed >= planted:
        return None
    return {
        "planted": planted,
        "missed": missed,
        "unstable": unstable,
        "possible": possible,
        "upper": hypergeom_upper(missed, planted, possible),
        "confidence": CONFIDENCE,
        "sided": "one",
        "method": "exact (hypergeometric)",
    }


def escape_rate(result):
    """
    The share of the faults qikly planted that the tests missed, with a
    two-sided 95% interval for the share of ALL possible faults, or None when
    `missed_share` has nothing to say (same conditions: a random sample it can
    speak for). The interval is exact for a draw without replacement from the
    `possible` fault sites, so it does not assume the faults are independent;
    what it cannot cover is faults qikly does not plant, a timeout that counts
    as caught, or a flaky test.
    """
    from qikly.bounds import hypergeom_interval

    share = missed_share(result)
    if not share:
        return None
    low, high = hypergeom_interval(share["missed"], share["planted"], share["possible"])
    return {
        "planted": share["planted"],
        "missed": share["missed"],
        "possible": share["possible"],
        "rate": share["missed"] / share["planted"],
        "low": low,
        "high": high,
        "confidence": share["confidence"],
        "sided": "two",
        "method": share["method"],
        # With unstable catches counted as missed, the rate and both ends speak
        # for "missed or unstable", not for the strict miss share.
        "unstable": share["unstable"],
        "basis": "missed_or_unstable" if share["unstable"] else "missed",
    }


def bound_note(share, since=None, site_files=1, file=None):
    """
    The sentence that says what a sample of planted faults implies for all the
    faults qikly could plant, or "" when there is no bound to state.

    It names the population (how many faults, where), says "at most" and the
    confidence, says what it does not cover, and tells a reader that wrote
    tests for the missed faults not to quote it again from the same sample.
    """
    from qikly.bounds import percent_text

    if not share:
        return ""
    if since:
        where = f"on the lines changed since {since}"
    elif file:
        where = f"in {file}"
    elif site_files and site_files > 1:
        where = f"in {site_files} files"
    else:
        where = "in this code"
    shaky = share.get("unstable") or 0
    counted = (
        f" {shaky} {'catch that did not repeat is' if shaky == 1 else 'catches that did not repeat are'}"
        f" counted as missed here."
        if shaky
        else ""
    )
    return (
        f"Of all {share['possible']} possible faults of these kinds {where}, these tests "
        f"miss at most {percent_text(share['upper'])}, at 95% confidence.{counted} This covers these "
        f"kinds of fault, not bugs in general, and only until tests are written against "
        f"this sample: after adding tests for the missed faults, score again with a new "
        f"`--score-seed` before quoting it."
    )


def bound_sentence(result):
    """`bound_note` for a finished result, with the place worked out from it."""
    share = missed_share(result)
    if not share:
        return ""
    since = result.get("changed_since")
    # The place is where the POSSIBLE faults were, not where the sample fell:
    # a folder sample can land in one file, and two files can share a name.
    paths = {
        item.get("path") or item.get("file") or ""
        for key in ("caught", "missed")
        for item in result.get(key) or []
    } - {""}
    site_files = result.get("site_files") or len(paths)
    return bound_note(
        share,
        since=since,
        site_files=site_files,
        file=os.path.basename(next(iter(paths))) if site_files == 1 and len(paths) == 1 else None,
    )


SCORE_LIMITATIONS = (
    "This score covers only the kinds of change qikly plants. "
    "It does not show that the code is correct or that error paths are tested."
)


def render(result, gaps):
    """The report, with what the number does not mean stated after the lists."""
    task = result["task"]
    lines = [
        f"# Suite score for {task}",
        "",
        f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}. "
        f"No model calls, and nothing of yours was modified.",
        "",
    ]
    if result.get("pytest_addopts_set"):
        lines += [PYTEST_ADDOPTS_NOTE, ""]
    if result.get("changed_since"):
        lines += [
            f"Only faults on lines changed since `{result['changed_since']}` "
            f"were planted, so this says nothing about the rest of the code.",
            "",
        ]

    if not result["baseline"]:
        # The console message was made mode-aware and this one was not, so the
        # file a user actually keeps and pastes into a pull request still told
        # them to converge a run they had never started.
        nothing_yet = (
            "Check that the path given to `--with-tests` holds "
            "tests that run and pass on their own."
            if result.get("generated") is False
            else "Get the run to converge first."
        )
        if result.get("outside_copy"):
            lines += [
                "**Not scored.** " + result["outside_copy"][0],
                "",
                result["outside_copy"][1].strip().lstrip("- ").capitalize() + ".",
                "",
            ]
            return "\n".join(lines) + "\n"
        lines += [
            "**Not scored.** The suite does not pass the untouched "
            "implementation, so a mutant failing says nothing: it would "
            "fail for the reason the original does. " + nothing_yet,
            "",
        ]
        return "\n".join(lines) + "\n"

    if result.get("unverified"):
        # Above the score, not below it: this is the case where the number
        # may be invented, so it has to be read first.
        lines += [
            "**Could not confirm the suite ran the code being "
            "scored.** The run that checks failed, which usually means "
            "a test reads the source files themselves, such as a "
            "line-length or snapshot check. If the score below is near "
            "zero, make sure the suite is not importing an installed "
            "copy of the package instead of this one.",
            "",
        ]

    total = result["total"]
    caught = len(result["caught"])
    if total:
        # Both counts, each on its own line, so neither has to be worked out
        # from the other. The console keeps the one-line headline().
        missed = total - caught
        if result.get("extra"):
            lines += ["## Built-in faults", ""]
        lines += [
            f"**{caught} of {total} planted faults caught ({100 - percent(missed, total)}%).**",
            "",
            f"**{missed} of {total} planted faults missed ({percent(missed, total)}%).**",
            "",
        ]
        note = sampled(result.get("attempted"), result.get("sites")) or planted_all(
            result.get("attempted"), result.get("sites"), result.get("changed_since")
        )
        if note:
            lines += [note, ""]
        bound = bound_sentence(result)
        if bound:
            lines += [bound, ""]
        if result.get("kinds"):
            lines += [kinds_note(result["kinds"]), ""]
        if result.get("import_broken"):
            lines += [import_broken_note(result["import_broken"]), ""]
        if result.get("unscorable"):
            lines += [unscorable_note(result["unscorable"], result.get("attempted")), ""]
        if result.get("unrelated"):
            lines += [unrelated_note(*_unrelated_summary(result)), ""]
        if result.get("unstable"):
            lines += [unstable_note(len(result["unstable"])), ""]
        if result.get("skipped"):
            lines += [skip_note(result["skipped"]), ""]
        if result.get("timed_out"):
            n = result["timed_out"]
            lines += [
                f"{n} of the caught faults made "
                f"the tests run on past ten times their usual time, so "
                f"{'it was' if n == 1 else 'they were'} stopped and "
                f"counted as caught: the tests did not pass with "
                f"{'it' if n == 1 else 'them'} in. {without_timeouts_note(result)}",
                "",
            ]
        if result.get("parallel_fallback"):
            lines += [
                "The faults were planted one at a time: your tests did "
                "not pass with several copies running at once, though "
                "they pass alone, so they probably share a file, a port "
                "or a database.",
                "",
            ]

    elif result.get("unstable"):
        lines += [unstable_note(len(result["unstable"])), ""]

    # The tests that ran, whether the faults were built in or only your own.
    ran = tests_ran_note(result)
    if ran:
        lines += [ran, ""]

    if gaps is None:
        lines += [
            "Reachability could not be checked for this task, so read "
            "the score knowing that part of it may belong to the data "
            "rather than to the suite.",
            "",
        ]
    elif gaps:
        lines += [
            f"**Read the score with this first: {len(gaps)} "
            f"{'criterion' if len(gaps) == 1 else 'criteria'} name a "
            f"value your data never holds.** A suite cannot catch a "
            f"fault in behaviour no input row exercises, so those "
            f"criteria lower this number for a reason that is about "
            f"your fixtures, not your tests. "
            f"`qikly --propose-fixtures --tasks {task}` drafts the "
            f"rows.",
            "",
        ]
        for index, criterion, missing, fields in gaps:
            lines.append(
                f"- criterion {index} names {', '.join(missing[:3])} "
                f"for {' or '.join(fields[:2])}: {criterion[:70]}"
            )
        lines.append("")

    rows = per_file(result)
    if rows:
        lines += [
            "## By file",
            "",
            "| File | Faults planted | Caught | Missed |",
            "|---|---|---|---|",
        ]
        for name, n, c, m, _ in rows[:BY_FILE_ROWS]:
            label = name.replace("|", "\\|").replace("`", "'")
            lines.append(f"| `{label}` | {n} | {c} | {m} |")
        if len(rows) > BY_FILE_ROWS:
            lines.append("")
            lines.append(
                f"{len(rows) - BY_FILE_ROWS} more files, with the fewest missed, are left out "
                f"of this table. `--json` lists every file."
            )
        lines += [
            "",
            "Each file gets only a share of the faults, so read the counts, not percentages.",
            "",
        ]

    if result.get("unreached"):
        # A miss in a file the suite never ran says nothing about the tests'
        # assertions, and the two call for different work. Not "every fault
        # was missed" or "no tests at all": a file run only in a subprocess
        # can still have its faults caught, and a shadowed import is not the
        # same thing as an untested file.
        lines += [
            f"**{len(result['unreached'])} scored file(s) never ran "
            f"during the suite** ({', '.join(result['unreached'][:5])}), "
            f"so faults planted there cannot be caught: either nothing "
            f"tests them, or the suite loaded them from somewhere else. "
            f"Their misses are counted, so the score stays a floor.",
            "",
        ]

    if result.get("unstable"):
        lines += [
            "## Catches that did not repeat",
            "",
            "Each line is a change that a test failed on once, and that the tests "
            "passed when run again with the change still in. The test named is the "
            "first that failed on the first run. It, or a test that ran before it, "
            "may depend on timing, randomness or state left by the first run.",
            "",
        ]
        for number, item in enumerate(result["unstable"], 1):
            lines.append(f"{number}. {unstable_line(item)}")
        lines.append("")

    if result.get("coverage"):
        lines += [result["coverage"]["note"], ""]
    if result["missed"]:
        lines += [
            "## What it missed",
            "",
            "Each line is a change to your code that the suite still "
            "passed. Some are equivalent to the original and cannot be "
            "caught by any test, which is why a miss is a question "
            "rather than a verdict.",
            "",
        ]
        for number, item in enumerate(result["missed"], 1):
            lines.append(f"{number}. `{item['file']}`: {item['change']} ({item['family']})")
            if "coverage" in item:
                from qikly.score_coverage import detail

                lines.append("   " + detail(item["coverage"]))
        lines.append("")
        if result.get("questions"):
            from qikly import score_questions

            lines += score_questions.report_lines(
                result["questions"], len(result["missed"]), result.get("questions_advice") or []
            )

    if result["caught"]:
        lines += ["## What it caught", ""]
        for number, item in enumerate(result["caught"], 1):
            lines.append(f"{number}. `{item['file']}`: {item['change']} ({item['family']})")
        lines.append("")
    if result.get("copied_from"):
        lines += [copied_note(result["copied_from"]), ""]
    if result.get("extra"):
        lines += extra_faults.report_lines(result["extra"], result.get("unreached") or ())
    if total:
        # The sentence that stops the number being read as a grade. A suite
        # scored 8 of 8 here while a suite written from the specification found
        # four real bugs in the same file: mutation scoring asks whether your
        # tests notice changes to the code that exists, and nothing can plant a
        # fault in a rule nobody implemented. At the end, after the lists it
        # qualifies, so the counts are the first thing read.
        lines += [
            "## What the score cannot tell you",
            "",
            "The score says how much of the code that **is** here your "
            "tests would notice being changed. It cannot say anything "
            "about a rule nobody implemented, because there is nothing "
            "there to break, so a high score is not a clean bill of "
            "health (read the result as a floor rather than a verdict).",
            "",
            SCORE_LIMITATIONS,
            "",
        ]
    lines += _invite_lines(result)
    return "\n".join(lines) + "\n"


def report_dir(target, invoked_from=None):
    """
    Where the report goes, which is not the same place for the two modes.

    A qikly task's report belongs in the project's `outputs/`, beside every
    other artefact of the run that produced it. A report about somebody else's
    code does not: this process has already moved to a resolved project root,
    which may be a clone of qikly on the other side of the disk, and writing
    there both loses the report and litters a tree the user never asked us to
    touch. That happened on the first run of this feature, into this
    repository's own `outputs/`.
    """
    if target.task_id is not None:
        return OUT_DIR
    return os.path.join(invoked_from or os.getcwd(), "qikly-suite-score")


def write(result, gaps, out_dir=OUT_DIR, invoked_from=None, advice=None):
    """
    The report, with the questions in it, and beside it the same questions
    saved for `--scaffold` to put into a task file.

    Questions are asked only about a suite qikly did not write. A qikly task
    already has its criteria, and `--scaffold` will not rewrite it, so there
    they would lead nowhere.
    """
    os.makedirs(out_dir, exist_ok=True)
    # A task id is already a safe name; a label taken from a path is not, and
    # "src/pricing.py" in a filename is a directory that does not exist.
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", result["task"]) or "suite"
    base = os.path.join(out_dir, f"{safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    # Two reports of the same thing inside one second overwrote each other in
    # silence, which is the one outcome a report is supposed to prevent.
    path, suffix = base + ".md", 2
    while os.path.exists(path):
        path = f"{base}_{suffix}.md"
        suffix += 1
    scored = [
        item["path"]
        for item in result.get("caught", []) + result.get("missed", [])
        if item.get("path")
    ]
    if result.get("generated") is False and scored:
        from qikly import score_questions

        questions = score_questions.build(result["missed"])
        # Saved where `--scaffold` looks, so the next command can put the
        # questions into the task file, which is where acceptance criteria
        # live. Saved even when there are none: a score that now catches
        # everything has to replace the older one that asked.
        asked = path[: -len(".md")] + score_questions.QUESTIONS_SUFFIX
        score_questions.save(questions, asked, result["task"], scored)
        if questions:
            result.update(
                questions=questions,
                questions_path=asked,
                # A caller can pass its own next step.
                questions_advice=advice
                if advice is not None
                else score_questions.advice(questions, invoked_from),
            )
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(render(result, gaps))
    return path


def passes_in_place(target, env=None):
    """
    True when the suite passes in the user's own tree, run the way scoring
    runs it.

    Scoring runs the suite in a copy of `target.root`, the folder that holds
    both the code and the tests. A test that reads a file outside that
    folder, such as a manifest one level up, fails in the copy and passes at
    home. Told only "your tests fail on their own", next to a pytest run that
    said "12 passed", the user was sent to fix an environment that was fine.

    Not through `_suite_verdict`, which deletes `__pycache__` folders before
    it runs: harmless in a copy, a change to the user's files here. Writing
    bytecode is switched off instead, so the run leaves nothing behind.
    """
    env = dict(env if env is not None else os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env, leave_out = pytest_options(env, target.skip)
    try:
        for suite in target.suites:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    os.path.join(target.root, suite),
                    "-q",
                    "--tb=no",
                    "-x",
                    "-o",
                    "addopts=",
                    "-p",
                    "no:cacheprovider",
                    *leave_out,
                ],
                cwd=target.root,
                capture_output=True,
                text=True,
                env=env,
                timeout=suite_limit(BASELINE_TIMEOUT),
            )
            if result.returncode != 0:
                return False
        return bool(target.suites)
    except Exception:
        return False


def copied_note(root):
    """Said when the first copy could not run the tests and a wider one did."""
    return (
        f"Your tests need files from outside the code's folder, so qikly scored "
        f"a copy of the whole project: {root}"
    )


def outside_copy_lines(target, project_tried=False):
    """What to say when the suite passes at home and fails in qikly's copy."""
    if project_tried:
        return [
            "Your tests pass in your own folder but fail in qikly's copy, including "
            "a copy of the whole project. A test or conftest.py may reach your files "
            "by a full path, or import an installed copy of the package.",
        ]
    return [
        f"Your tests pass in your own folder but fail in qikly's copy of it. "
        f"qikly scores a copy of {target.root}, the folder that holds both the "
        f"code and the tests, so your tests most likely read a file or import "
        f"a module from outside it, such as a file one folder up.",
        "  - to score them, put the tests (or a copy) in a folder that sits above "
        "everything they read, such as your repository's root folder, and point "
        "--with-tests at it",
    ]


def _has_pip():
    """Whether the Python qikly runs in can install packages with pip."""
    import importlib.util

    try:
        return importlib.util.find_spec("pip") is not None
    except (ImportError, ValueError):
        return True  # cannot tell: keep the usual advice


def setup_advice(said, target):
    """
    What to look at when a suite fails before any fault is planted, said as
    the project's setup rather than a fault in qikly: a first user read
    "No module named 'click'" as qikly being broken.
    """
    import sys

    text = "\n".join(said or [])
    tests = " ".join(target.suites) or "your tests"
    missing = re.search(r"No module named '([\w.]+)'", text)
    if missing:
        package = missing.group(1).split(".")[0]
        lines = [
            f"Your tests failed under qikly's Python ({sys.executable}) before any fault "
            f"was planted, so this is a setup problem, not a fault in qikly. "
            f"It could not import {missing.group(1)}."
        ]
        if _has_pip():
            lines.append(
                f"  - install the missing package in the Python qikly runs in: "
                f"{sys.executable} -m pip install {package}"
            )
            lines.append(
                "    (if it is your own package, install your project instead: pip install -e .)"
            )
        else:
            lines.extend(
                [
                    "This Python has no pip.",
                    "  - if your tests already pass in a uv project, run from its root: "
                    "uv run --no-sync --with qikly qikly ...",
                    f"  - for one run with the missing package: uvx --with {package} qikly ...",
                    f"  - for a new tool installation: uv tool install --with {package} qikly",
                    "  - or install qikly in your project's test environment: pip install qikly",
                ]
            )
    else:
        lines = [
            "This is a problem in your project's environment (not a problem with "
            "qikly): your tests fail on their own, before any fault is planted. "
            "To fix it:"
        ]
    if re.search(r"requires a different Python", text):
        lines.append(
            f"  - check the Python version: qikly runs Python "
            f"{sys.version.split()[0]}; your project may need another"
        )
    elif re.search(r"SyntaxError|invalid syntax", text):
        # A typo in a test file is far likelier than a version mismatch, so
        # the version is offered as the second explanation, not the only one.
        lines.append(
            f"  - fix the syntax error pytest names; if that code is valid, "
            f"it may need a newer Python than the {sys.version.split()[0]} qikly "
            f"runs in"
        )
    lines.append(
        f"  - from your project's root folder, run  python -m pytest {tests}  "
        f"and fix what it reports until it passes, then score again"
    )
    return lines


def _invite_lines(result):
    """
    A short request at the end of the report, made only when the user has
    just learned something they did not know.

    The Skill is built to make qikly invisible: it installs into an agent
    somebody already uses, so a user whose agent quietly scored their suite
    has no reason to think about this project at all. A fault their own tests
    did not notice is the exception, and the most useful thing anyone outside
    this project can send: the generated suites are measured against what
    real suites miss, and there is no other source for that.

    In the report, not the terminal. Printed after the next-step advice, it
    competed with it, and a first-time user read it, in two wordings, as part
    of their result. In the report it sits right below the misses it asks
    about. Silent when nothing was missed, because a request after good news
    is an advertisement. Silent for a suite qikly wrote, because there the
    misses are qikly's own, not evidence of what real suites miss (found by
    audit before 0.5.7).
    """
    result = result or {}
    if not result.get("missed") or result.get("generated") is not False:
        return []
    return [
        "## Optional: tell me what this found",
        "",
        "If a miss above surprised you, a one-line note about it at "
        "https://github.com/gal-a/qikly/discussions helps me make "
        "qikly's own tests better, for example \"nothing checked "
        "rate = 100\". Please don't post your code.",
        "",
    ]


def suite_limit(default):
    """
    How long the untouched suite may take, in seconds: QIKLY_SUITE_TIMEOUT if
    it is set to a positive number, else `default`. A suite that genuinely
    takes longer than the default could not be scored at all without it.
    """
    import math
    import threading

    try:
        value = float(os.environ.get("QIKLY_SUITE_TIMEOUT", ""))
    except ValueError:
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    # Past this, subprocess raises OverflowError: a huge value means "no
    # practical limit", so it gets the largest one the platform takes.
    return min(value, threading.TIMEOUT_MAX)


def stuck_message(label, suites, seconds):
    """What to say when the untouched suite does not finish."""
    took = f"{seconds / 60:.3g} minutes" if seconds >= 60 else f"{seconds:g} seconds"
    return (
        f"[{label}] your tests did not finish within {took} on the untouched "
        f"code, so nothing was planted. Either a test is waiting for input or "
        f"a network connection, or stuck in a loop: run  python -m pytest "
        f"{' '.join(suites)}  to see which one. Or the suite is just slow: "
        f"allow it more time with QIKLY_SUITE_TIMEOUT=<seconds>, or name a "
        f"smaller set with --with-tests <file>."
    )


class Unscored(str):
    """
    The report's path, when the suite failed before any fault was planted.
    Still the path, so callers that print it are unchanged; marked, so the
    command can exit non-zero. It exited 0, which told a script or CI that
    the score had been taken.
    """


def run(
    target,
    mutants=DEFAULT_MUTANTS,
    seed=None,
    invoked_from=None,
    workers=1,
    changed=None,
    since=None,
    record=None,
    kinds=(),
    extra=None,
    recheck=False,
    coverage=False,
    require_extra_faults=False,
):
    """
    The command's body: score, report, and say what the number is worth.

    `record`, a dict, is given the result and the report's path, for --json
    and --max-missed.
    """
    if isinstance(target, str):
        target = from_task(target)
    task_id = target.label

    result = score(
        target,
        mutants=mutants,
        seed=seed,
        workers=workers,
        changed=changed,
        kinds=kinds,
        extra=extra,
        invoked_from=invoked_from,
        recheck=recheck,
        coverage=coverage,
        require_extra_faults=require_extra_faults,
    )
    if result is not None and kinds:
        result["kinds"] = list(kinds)
    if result is not None and since:
        result["changed_since"] = since
    if result is None:
        left_out = _skipped_everywhere(target, kinds)
        if left_out:
            print(f"[{task_id}] nothing to score: " + skip_note(left_out))
        elif target.task_id is None:
            print(
                f"[{task_id}] nothing to score: no Python files to mutate, "
                f"or no tests at the path given."
            )
        else:
            print(
                f"[{task_id}] nothing to score: this needs an implementation "
                f"and a generated suite from a run that converged."
            )
        return None

    gaps = unreachable_criteria(target.task_id)
    if result.get("pytest_addopts_set"):
        print(f"[{task_id}] {PYTEST_ADDOPTS_NOTE}")
    if (
        not result["baseline"]
        and not result.get("baseline_timeout")
        and target.task_id is None
        and passes_in_place(target)
    ):
        # Decided before the report is written, so the file a user keeps
        # says the same as the console.
        result["outside_copy"] = outside_copy_lines(target, result.get("project_tried"))
    path = write(result, gaps, report_dir(target, invoked_from), invoked_from)
    if record is not None:
        record.update(result=result, report=path)

    if not result["baseline"] and result.get("baseline_timeout"):
        print(stuck_message(task_id, target.suites, suite_limit(BASELINE_TIMEOUT)), file=sys.stderr)
        return Unscored(path)
    if not result["baseline"]:
        if result.get("outside_copy"):
            print(f"[{task_id}] nothing was scored. Report at {path}")
            for line in result["outside_copy"]:
                print(f"[{task_id}] {line}")
        elif target.task_id is None:
            # No run exists in this mode, so "get the run to converge" is
            # advice about something the user does not have. The usual cause
            # is that pytest collected nothing at all.
            print(
                f"[{task_id}] your suite does not pass your untouched code, "
                f"so planting a fault would prove nothing: every mutant "
                f"would fail for the reason the original does. Check that "
                f"these tests run and pass on their own: {', '.join(target.suites)}. Report "
                f"at {path}"
            )
            # What pytest itself said, so the cause is on screen: on a real
            # library it was a module generated at build time, which no
            # amount of checking --with-tests would have found.
            try:
                from qikly.start import _pytest_tail

                # With the same source roots scoring adds, so the error shown
                # is the one scoring met, not a different import failure.
                env = dict(os.environ)
                # This one runs in the user's own folder, so it must not
                # leave __pycache__ there: nothing of theirs is modified.
                env["PYTHONDONTWRITEBYTECODE"] = "1"
                extra = [
                    os.path.join(target.root, *parent.split("/"))
                    for _, parent in _import_roots(target)
                    if parent
                ]
                if extra:
                    env["PYTHONPATH"] = os.pathsep.join(extra + [env.get("PYTHONPATH", "")]).rstrip(
                        os.pathsep
                    )
                said = []
                for suite in target.suites:
                    where = os.path.join(target.root, suite)
                    tail = _pytest_tail(where, target.root, lines=4, env=env, skip=target.skip)
                    if tail:
                        if not os.environ.get("QIKLY_NO_PYTEST_QUOTE"):
                            print(f"[{task_id}] what pytest said:")
                            for line in tail:
                                print(f"[{task_id}]     {line}")
                        said = tail
                        break
                if target.skip:
                    print(
                        f"[{task_id}] only the test files that import the code were run. "
                        f"To run the whole folder, add --with-tests {' '.join(target.suites)}"
                    )
                for line in setup_advice(said, target):
                    print(f"[{task_id}] {line}")
            except Exception:
                pass
        else:
            print(
                f"[{task_id}] the suite does not pass your current code, so a "
                f"score would mean nothing. Report at {path}"
            )
        return Unscored(path)

    total, caught = result["total"], len(result["caught"])
    scope = f", on the lines changed since {since}" if since else ""
    print(
        f"[{task_id}] {headline(caught, total)}{scope}."
        if total
        else f"[{task_id}] no {'built-in ' if result.get('extra') else ''}faults planted."
    )
    site_files = result.get("site_files") or 0
    ran = tests_ran_note(result)
    if ran:
        print(f"[{task_id}] {ran}")
    if total:
        stricter = without_timeouts_note(result)
        if stricter:
            n = result["timed_out"]
            print(
                f"[{task_id}] {n} {'fault' if n == 1 else 'faults'} timed out and "
                f"{'was' if n == 1 else 'were'} counted as caught. {stricter}"
            )
    if result.get("coverage"):
        print(f"[{task_id}] {result['coverage']['note']}")
    if total and result.get("skipped"):
        print(f"[{task_id}] {skip_note(result['skipped'])}")
    if total and result.get("kinds"):
        print(f"[{task_id}] {kinds_note(result['kinds'])}")
    if total and result.get("import_broken"):
        print(f"[{task_id}] {import_broken_note(result['import_broken'])}")
    if total and result.get("unscorable"):
        print(f"[{task_id}] {unscorable_note(result['unscorable'], result.get('attempted'))}")
    if result.get("unrelated"):
        print(f"[{task_id}] {unrelated_note(*_unrelated_summary(result))}")
    if result.get("unstable"):
        print(f"[{task_id}] {unstable_note(len(result['unstable']))} The report names them.")
    bound = bound_sentence(result) if total else ""
    if bound:
        print(f"[{task_id}] {bound}")
    # Not with --changed-since: the command already said how many of the
    # possible faults on the changed lines it planted.
    note = sampled(result.get("attempted"), result.get("sites"))
    if site_files <= 1 and note and not since:
        print(f"[{task_id}] {note}")
    elif total and not since and not note:
        every = planted_all(result.get("attempted"), result.get("sites"))
        if every:
            print(f"[{task_id}] {every}")
    if total and site_files > 1 and result.get("sites", 0) > (result.get("attempted") or total):
        # The cap is per run, not per file, and a folder looked as if each
        # file had been given the same scrutiny as a single module. Counted
        # over files that had something to plant, and "plant more" only when
        # the sample left sites out.
        more = (
            f" Plant more with --score-mutants, such as --score-mutants "
            f"{min(result['sites'], total * 4)}."
        )
        print(
            f"[{task_id}] those {total} (of {result['sites']} possible) were "
            f"spread at random over {site_files} files, so a larger folder gets fewer per "
            f"file.{more}"
        )
    if gaps is None:
        print(
            f"[{task_id}] reachability could not be checked, so part of that "
            f"number may belong to your data rather than to your suite."
        )
    elif gaps:
        print(
            f"[{task_id}] read that beside {len(gaps)} criteria your data "
            f"never triggers: a suite cannot catch what no row exercises. "
            f"Run --propose-fixtures --tasks {task_id} first."
        )
    if result.get("copied_from"):
        print(f"[{task_id}] {copied_note(result['copied_from'])}")
    block = result.get("extra")
    if block:
        print(f"[{task_id}] {extra_faults.headline(block)}")
    print(f"[{task_id}] what it missed, one line each: {path}")
    if result.get("questions_path"):
        # The step people stopped at was the blank task file. This is the
        # moment they know what their tests leave open, so the way from here
        # to a suite is printed in full rather than left to the docs.
        count = len(result["questions"])
        print(
            f"[{task_id}] {count} question{'' if count == 1 else 's'} your "
            f"tests leave open, in the same report."
        )
        for line in result["questions_advice"]:
            print(f"[{task_id}] {line}")
    if total:
        print(f"[{task_id}] {SCORE_LIMITATIONS}")
    return path
