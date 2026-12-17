#!/usr/bin/env python3
"""
Run qikly on one library from the list, and print what to paste into Usage reports.

    python tools/try_library.py --list
    python tools/try_library.py xmltodict
    python tools/try_library.py --vet https://github.com/OWNER/REPO --module pkg/mod.py --tests tests

What it does for a library on the list, in a folder of its own: fetch it at the pinned commit
(and check that is what arrived), make a fresh virtual environment, install the library, pytest and
the same qikly you are running, run the library's own tests once, then `qikly --score` on the one
module the list names.

What it does not do: it is not a sandbox. The library's install and tests, and qikly's fault runs,
run as you, with your file access. It removes environment variables that are not on a short
allow-list (so no API key or token is passed on) and points the home folder at its own folder, but
a program that opens a file by its full path can still read it. If that matters to you, run it in
a container, a virtual machine or a Codespace. Every library on the list is pinned to a commit and
was run by the maintainers first; `--vet` is for a library you choose, and runs its code unreviewed.

`--vet` checks a repository for the list and prints the entry to add to `tools/try_libraries.yaml`.

Only the standard library and PyYAML (which qikly already needs) are used.
"""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST_FILE = HERE / "try_libraries.yaml"

REQUIRED = ("name", "repo", "commit", "module", "tests", "install", "expected_minutes")
OPTIONAL = ("extra_requirements", "flags", "faults", "min_python", "note")

# The environment a library's code runs in: only these names are passed on. Anything else, whether it
# looks like a key or not, is dropped.
ENV_ALLOW = {
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "OS",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "LANG",
    "TERM",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
}
ENV_ALLOW_PREFIX = ("LC_",)
# Handed to git and pip only, never to the library's tests or qikly (a proxy address can hold a login).
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
REPO_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
MIN_PYTHON_RE = re.compile(r"^3\.\d{1,2}$")
REQUIREMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(==[A-Za-z0-9._+!-]+)?$")
KINDS_RE = re.compile(r"^(all|none|arguments|strings|loops)(,(none|arguments|strings|loops))*$")
ALLOWED_INSTALL = (["-e", "."], ["."])

# Things a library on the list should not need. A hit is a warning for a person to read, not a verdict.
RISKY_IMPORTS = re.compile(
    r"^\s*(?:import|from)\s+(socket|requests|httpx|urllib\.request|http\.client|aiohttp|"
    r"subprocess|webbrowser|tkinter|sqlite3|ftplib|smtplib)\b",
    re.MULTILINE,
)
MIN_FAULTS = 40
MARKER = ".qikly-try"


def fail(message):
    sys.exit(message)


def clean_env(environ=None):
    """The environment a library's code runs in: only the allow-listed names of yours."""
    source = os.environ if environ is None else environ
    env = {
        name: value
        for name, value in source.items()
        if name.upper() in ENV_ALLOW or name.upper().startswith(ENV_ALLOW_PREFIX)
    }
    env["QIKLY_NO_LINKS"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["PYTHONUTF8"] = "1"
    return env


def isolate_home(env, folder):
    """Point the home folder and the temporary folder inside ours, so nothing of yours is the default."""
    folder = Path(folder)
    home = folder / "home"
    scratch = folder / "tmp"
    for place in (home, scratch):
        place.mkdir(parents=True, exist_ok=True)
    for name in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
    ):
        env[name] = str(home)
    for name in ("TMP", "TEMP", "TMPDIR"):
        env[name] = str(scratch)
    return env


def with_proxy(env, environ=None):
    """The same environment, plus a proxy setting if you have one: for git and pip only."""
    source = os.environ if environ is None else environ
    out = dict(env)
    for name in PROXY_VARS:
        for variant in (name, name.lower()):
            if source.get(variant):
                out[variant] = source[variant]
    return out


def _relative_path(value, what, name):
    text = str(value)
    if (
        not text
        or text.startswith("-")
        or text.startswith("/")
        or ":" in text
        or ".." in Path(text).parts
    ):
        raise ValueError(f"{name}: {what} must be a relative path inside the library, got {text!r}")


def validate_entry(entry):
    """Refuse anything in an entry that could do more than name a library, a commit and a module."""
    name = str(entry.get("name", "?"))
    missing = [key for key in REQUIRED if key not in entry]
    if missing:
        raise ValueError(f"{name}: missing {', '.join(missing)}")
    unknown = [key for key in entry if key not in REQUIRED + OPTIONAL]
    if unknown:
        raise ValueError(f"{name}: unknown field {', '.join(unknown)}")
    if not NAME_RE.match(name):
        raise ValueError(
            f"{name}: the name may hold letters, digits, dot, dash and underscore only"
        )
    if not REPO_RE.match(str(entry["repo"])):
        raise ValueError(f"{name}: repo must be https://github.com/OWNER/REPO")
    if not COMMIT_RE.match(str(entry["commit"])):
        raise ValueError(f"{name}: commit must be the full 40-character hash")
    _relative_path(entry["module"], "module", name)
    _relative_path(entry["tests"], "tests", name)
    if list(entry["install"]) not in ([list(x) for x in ALLOWED_INSTALL]):
        raise ValueError(f"{name}: install must be [-e, .] or [.]")
    for requirement in entry.get("extra_requirements", []):
        if not REQUIREMENT_RE.match(str(requirement)):
            raise ValueError(
                f"{name}: extra_requirements takes a plain package name, optionally ==version"
            )
    flags = list(entry.get("flags", []))
    index = 0
    while index < len(flags):
        flag = str(flags[index])
        if flag == "--score-exhaustive":
            index += 1
        elif (
            flag == "--score-kinds"
            and index + 1 < len(flags)
            and KINDS_RE.match(str(flags[index + 1]))
        ):
            index += 2
        else:
            raise ValueError(f"{name}: flags may only be --score-kinds KINDS or --score-exhaustive")
    if not 1 <= int(entry.get("faults", 60)) <= 200:
        raise ValueError(f"{name}: faults must be between 1 and 200")
    if not 1 <= int(entry["expected_minutes"]) <= 15:
        raise ValueError(f"{name}: expected_minutes must be between 1 and 15")
    if "min_python" in entry:
        # Quoted in the list: unquoted 3.10 is read as the number 3.1.
        value = entry["min_python"]
        if not isinstance(value, str) or not MIN_PYTHON_RE.match(value):
            raise ValueError(f'{name}: min_python must be a quoted version like "3.11"')
    return entry


def min_python_tuple(entry):
    """(3, 11) for an entry that says min_python: "3.11"; None when the entry says nothing."""
    if "min_python" not in entry:
        return None
    return tuple(int(part) for part in entry["min_python"].split("."))


def load_list(path=LIST_FILE):
    try:
        import yaml
    except ImportError:
        fail("PyYAML is missing. Install qikly first (pip install qikly): it brings PyYAML.")
    with open(path, encoding="utf-8") as handle:
        entries = yaml.safe_load(handle) or []
    return [validate_entry(entry) for entry in entries]


def parse_json(text):
    """The JSON document in qikly's output: the last object that decodes, ignoring other text."""
    decoder = json.JSONDecoder()
    found = None
    position = text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
        except ValueError:
            position = text.find("{", position + 1)
            continue
        if isinstance(value, dict) and "status" in value:
            found = value
        position = text.find("{", end)
    if found is None:
        raise ValueError("no JSON document in qikly's output")
    return found


def venv_bin(venv, name):
    folder = "Scripts" if os.name == "nt" else "bin"
    suffix = ".exe" if os.name == "nt" else ""
    return str(Path(venv) / folder / (name + suffix))


def run(command, cwd=None, env=None, timeout=None, capture=False):
    print("$ " + " ".join(str(part) for part in command), flush=True)
    try:
        return subprocess.run(
            [str(part) for part in command],
            cwd=cwd,
            env=env,
            timeout=timeout,
            stdout=subprocess.PIPE if capture else None,
            stderr=None,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        fail(f"Could not start {command[0]!r}. Is it installed and on your PATH?")
    except subprocess.TimeoutExpired:
        fail(f"That step took longer than {timeout} seconds, so it was stopped.")


def host_qikly_version():
    try:
        from importlib.metadata import version

        return version("qikly")
    except Exception:
        return None


def remove_tree(path):
    """Delete a folder this script made. Git's files are read-only on Windows, so clear that first."""
    import stat

    def clear(function, target, *_error):
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear)
    else:
        shutil.rmtree(path, onerror=clear)


def fresh_workdir(workdir):
    """A folder of ours: new, or one this script made before. Never one it did not make."""
    workdir = Path(workdir)
    if workdir.exists():
        if not (workdir / MARKER).exists():
            fail(
                f"{workdir} already exists and was not made by this script, so it is left alone. "
                "Choose a --workdir that does not exist yet."
            )
        remove_tree(workdir)
    workdir.mkdir(parents=True)
    (workdir / MARKER).write_text("made by tools/try_library.py", encoding="utf-8")
    return workdir


def fetch(entry, clone, env):
    """Get the library at its pinned commit, and check that is what arrived."""
    network = with_proxy(env)
    git = ["git", "-c", "core.autocrlf=false"]
    clone = Path(clone)
    clone.mkdir()
    if entry.get("commit"):
        steps = [
            git + ["init", "--quiet", str(clone)],
            git
            + [
                "-C",
                str(clone),
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "--",
                entry["repo"],
                entry["commit"],
            ],
            git + ["-C", str(clone), "checkout", "--quiet", "FETCH_HEAD"],
        ]
    else:
        clone.rmdir()
        steps = [git + ["clone", "--quiet", "--depth", "1", "--", entry["repo"], str(clone)]]
    for step in steps:
        if run(step, env=network).returncode:
            fail("Fetching the library failed. Check the address, the commit and your network.")
    head = (
        run(["git", "-C", str(clone), "rev-parse", "HEAD"], env=env, capture=True).stdout or ""
    ).strip()
    if entry.get("commit") and head != entry["commit"]:
        fail(
            f"The commit that arrived ({head[:7]}) is not the pinned one ({entry['commit'][:7]}). Stopping."
        )
    return head


def prepare(entry, workdir, env):
    """Fetch, make the venv, install. Returns (clone folder, venv folder, commit, env)."""
    if os.name == "nt" and len(str(workdir)) > 50:
        print(
            "Note: this folder path is long, and Windows can fail on long paths while pip installs "
            "(a certificate or file not found). If it does, run again with a short folder, "
            "for example --workdir C:/qtry/NAME."
        )
    workdir = fresh_workdir(workdir)
    env = isolate_home(env, workdir)
    clone, venv = workdir / "src", workdir / "venv"
    commit = fetch(entry, clone, env)
    if run([sys.executable, "-m", "venv", venv], env=env).returncode:
        fail("Could not create the virtual environment.")
    python = venv_bin(venv, "python")
    wanted = host_qikly_version()
    qikly_spec = f"qikly=={wanted}" if wanted else "qikly"
    install = [python, "-m", "pip", "install", "--quiet", "pytest", qikly_spec]
    install += list(entry.get("extra_requirements", []))
    network = with_proxy(env)
    if run(install, cwd=clone, env=network).returncode:
        fail("Installing pytest and qikly failed.")
    if (
        entry["install"]
        and run(
            [python, "-m", "pip", "install", "--quiet"] + list(entry["install"]),
            cwd=clone,
            env=network,
        ).returncode
    ):
        fail("Installing the library failed.")
    return clone, venv, commit, env


def venv_qikly_version(venv, env):
    code = "import importlib.metadata as m;print(m.version('qikly'))"
    done = run([venv_bin(venv, "python"), "-c", code], env=env, capture=True)
    return (done.stdout or "").strip() or "?"


def own_tests(clone, venv, entry, env):
    """Run the library's own tests once. Returns (passed, seconds)."""
    start = time.time()
    done = run(
        [
            venv_bin(venv, "python"),
            "-m",
            "pytest",
            "-q",
            "-x",
            "-p",
            "no:cacheprovider",
            entry["tests"],
        ],
        cwd=clone,
        env=env,
        timeout=900,
    )
    return done.returncode == 0, time.time() - start


def score(clone, venv, entry, env, extra_flags=()):
    command = [
        venv_bin(venv, "qikly"),
        "--score",
        entry["module"],
        "--with-tests",
        entry["tests"],
        "--score-mutants",
        str(entry.get("faults", 60)),
        "--score-seed",
        "0",
        "--score-workers",
        "2",
    ]
    command += list(entry.get("flags", [])) + list(extra_flags) + ["--json"]
    start = time.time()
    done = run(command, cwd=clone, env=env, timeout=3600, capture=True)
    seconds = time.time() - start
    try:
        document = parse_json(done.stdout or "")
    except ValueError:
        document = None
    shown = [part for part in command[1:] if part != "--json"]
    return document, seconds, "qikly " + " ".join(shown)


def source_line(clone, relative, line):
    """The text of one source line, so a reader can judge a miss without the clone."""
    try:
        lines = (Path(clone) / relative).read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[int(line) - 1].strip()[:110]
    except (OSError, ValueError, IndexError):
        return ""


def paste_block(entry, document, seconds, command, commit, qikly_version="?", clone=None):
    lines = [
        f"Library: {entry['name']} (commit {commit[:7]})",
        f"Module: {entry['module']}",
        f"Command: {command}",
        f"qikly {qikly_version}, Python {platform.python_version()}, {platform.system()}",
    ]
    if document is None:
        lines.append("Result: qikly did not give a score (see the output above).")
    elif document.get("status") != "scored":
        lines.append(f"Result: {document.get('status')}: {document.get('reason')}")
    else:
        lines.append(
            f"Result: {document['planted']} faults planted, {document['caught']} caught, "
            f"{document['missed']} missed, in {seconds:.0f} seconds."
        )
        for miss in (document.get("misses") or [])[:8]:
            text = source_line(clone, miss.get("file"), miss.get("line")) if clone else ""
            lines.append(
                f"  missed: {miss.get('file')}:{miss.get('line')}  {miss.get('change')}"
                + (f"   | {text}" if text else "")
            )
    return "\n".join(lines)


def closing(block):
    return (
        "\n" + "=" * 70 + "\nPaste this into a new post in Usage reports "
        "(https://github.com/gal-a/qikly/discussions/categories/usage-reports), "
        "into the result box, then answer 'Your reading of it':\n" + "=" * 70 + "\n" + block + "\n"
    )


def choose(entries, name):
    for entry in entries:
        if entry["name"].lower() == name.lower():
            return entry
    names = ", ".join(entry["name"] for entry in entries)
    fail(f"No library called {name!r} on the list. The list has: {names}")


def default_workdir(name):
    return Path(tempfile.gettempdir()) / f"qikly-try-{name}"


def cmd_list(entries):
    width = max((len(entry["name"]) for entry in entries), default=4)
    print(f"{'name'.ljust(width)}  minutes  {'needs'.ljust(12)}  module")
    for entry in entries:
        needs = f"Python {entry['min_python']}+" if "min_python" in entry else ""
        print(
            f"{entry['name'].ljust(width)}  {str(entry['expected_minutes']).rjust(7)}  "
            f"{needs.ljust(12)}  {entry['module']}"
        )


def compare_with_mutmut(entry, clone, venv, workdir, env, document):
    """--mutmut: run mutmut on the same module and tests, and print items to read with the tool hidden."""
    if not (document and document.get("status") == "scored"):
        print("mutmut was not run, because qikly did not give a score to compare with.")
        return 1
    sys.path.insert(0, str(HERE))
    import mutmut_compare

    out_dir = Path.cwd() / f"qikly-compare-{entry['name']}"
    print(
        f"\nNow mutmut {mutmut_compare.MUTMUT_VERSION}, on the same module and tests, with {mutmut_compare.WORKERS} workers "
        f"and a cap of {mutmut_compare.CAP_SECONDS // 60} minutes. It runs the library's tests thousands of times."
    )
    try:
        result = mutmut_compare.compare(
            clone,
            venv_bin(venv, "python"),
            venv_bin(venv, "mutmut"),
            entry,
            document,
            workdir,
            env,
            with_proxy(env),
            out_dir,
        )
    except RuntimeError as error:
        print(f"\n{error}")
        return 1
    print("\n" + "=" * 70)
    for line in mutmut_compare.describe(result, document):
        print(line)
    print(
        f"\nBefore you post, read {out_dir / 'items.md'}. The items do not say which tool listed them. For each, decide "
        f"whether you would write a test for it. Then open {out_dir / 'key.json'} and count how many of the items you marked "
        "came from each tool. Post the lines above and those two counts in 'Your reading of it'."
    )
    print("=" * 70)
    return 0


def cmd_try(args, entries):
    entry = choose(entries, args.name)
    needed = min_python_tuple(entry)
    if needed and sys.version_info[:2] < needed:
        print(
            f"{entry['name']} needs Python {entry['min_python']} or newer, and this is Python "
            f"{sys.version_info[0]}.{sys.version_info[1]}. Nothing was downloaded. "
            f"Run this again with Python {entry['min_python']} or newer."
        )
        return 1
    env = clean_env()
    workdir = Path(args.workdir) if args.workdir else default_workdir(entry["name"])
    print(
        f"Working in {workdir}. About {entry['expected_minutes']} minutes.\n"
        "This runs the library's install and tests on your machine, as you. No API key is passed on, "
        "but it is not a sandbox: use a container or virtual machine if that matters to you.\n"
    )
    try:
        clone, venv, commit, env = prepare(entry, workdir, env)
        passed, _ = own_tests(clone, venv, entry, env)
        if not passed:
            print(
                "\nThe library's own tests do not pass here, so a score would mean nothing. Stopping."
            )
            print(
                "Please tell us in Usage reports which library and what failed: that is useful too."
            )
            return 1
        extra = ["--score-kinds", "all"] if args.kinds else []
        document, seconds, command = score(clone, venv, entry, env, extra)
        block = paste_block(
            entry, document, seconds, command, commit, venv_qikly_version(venv, env), clone
        )
        print(closing(block))
        if args.mutmut:
            return compare_with_mutmut(entry, clone, venv, workdir, env, document)
        return 0 if document and document.get("status") == "scored" else 1
    finally:
        if Path(workdir).exists() and (Path(workdir) / MARKER).exists():
            if args.keep:
                print(f"Kept {workdir}.")
            else:
                remove_tree(workdir)


def cmd_vet(args):
    if not REPO_RE.match(args.repo):
        fail("--vet takes a repository address like https://github.com/OWNER/REPO")
    _relative_path(args.module, "--module", "vet")
    _relative_path(args.tests, "--tests", "vet")
    name = args.repo.rstrip("/").split("/")[-1]
    extra = list(args.extra or [])
    entry = {
        "name": name,
        "repo": args.repo,
        "commit": "",
        "module": args.module,
        "tests": args.tests,
        "install": ["-e", "."],
        "expected_minutes": 1,
        "extra_requirements": extra,
    }
    for requirement in extra:
        if not REQUIREMENT_RE.match(requirement):
            fail(f"--extra takes a plain package name, optionally ==version, not {requirement!r}")
    env = clean_env()
    workdir = Path(args.workdir) if args.workdir else default_workdir(name)
    print(
        f"This runs {args.repo}'s install and tests on your machine, as you, on its latest commit and "
        "unreviewed. It is not a sandbox: use a container or virtual machine if that matters to you.\n"
    )
    try:
        clone, venv, commit, env = prepare(entry, workdir, env)
        problems = []
        module_path = Path(clone) / args.module
        if not module_path.is_file():
            fail(f"{args.module} is not a file in the repository.")
        risky = sorted(
            set(RISKY_IMPORTS.findall(module_path.read_text(encoding="utf-8", errors="replace")))
        )
        if risky:
            problems.append(
                "the module imports " + ", ".join(risky) + " (check it needs no network)"
            )
        passed, test_seconds = own_tests(clone, venv, entry, env)
        if not passed:
            problems.append("the library's own tests do not pass")
        document, seconds, _ = score(clone, venv, entry, env)
        planted = (document or {}).get("planted") or 0
        if document is None or document.get("status") != "scored":
            problems.append("qikly did not give a score")
        elif planted < MIN_FAULTS:
            problems.append(
                f"only {planted} faults could be planted (the list asks for at least {MIN_FAULTS})"
            )
        minutes = min(15, max(1, round((test_seconds + seconds) / 60)))
        print("\n" + "=" * 70)
        if problems:
            print("Not ready for the list:")
            for problem in problems:
                print("  - " + problem)
        else:
            print(
                "Looks fit for the list. Add this to tools/try_libraries.yaml, and open a pull request:\n"
            )
            print(f"- name: {name}")
            print(f"  repo: {args.repo}")
            print(f"  commit: {commit}")
            print(f"  module: {args.module}")
            print(f"  tests: {args.tests}")
            print("  install: [-e, .]")
            if extra:
                print("  extra_requirements: [" + ", ".join(extra) + "]")
            print(f"  expected_minutes: {minutes}")
            print("  note: ")
        print("=" * 70)
        return 1 if problems else 0
    finally:
        if Path(workdir).exists() and (Path(workdir) / MARKER).exists():
            if args.keep:
                print(f"Kept {workdir}.")
            else:
                remove_tree(workdir)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("name", nargs="?", help="a library from the list")
    parser.add_argument("--list", action="store_true", help="show the libraries on the list")
    parser.add_argument("--kinds", action="store_true", help="also plant --score-kinds all")
    parser.add_argument("--keep", action="store_true", help="keep the working folder afterwards")
    parser.add_argument(
        "--mutmut",
        action="store_true",
        help="also run mutmut on the same module and tests, and print items to read with the tool hidden",
    )
    parser.add_argument(
        "--workdir", help="where to work: a folder that does not exist yet (short path on Windows)"
    )
    parser.add_argument(
        "--vet", metavar="REPO_URL", dest="repo", help="check a repository for the list"
    )
    parser.add_argument("--module", help="with --vet: the one module to score")
    parser.add_argument("--tests", help="with --vet: the tests folder or file")
    parser.add_argument(
        "--extra", action="append", help="with --vet: an extra package the tests need (repeatable)"
    )
    args = parser.parse_args(argv)
    if shutil.which("git") is None:
        fail("git is not installed or not on your PATH.")
    if args.repo:
        if not (args.module and args.tests):
            parser.error("--vet needs --module and --tests")
        return cmd_vet(args)
    entries = load_list()
    if args.list or not args.name:
        cmd_list(entries)
        return 0
    return cmd_try(args, entries)


if __name__ == "__main__":
    sys.exit(main())
