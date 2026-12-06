#!/usr/bin/env python3
"""
Run qikly on one library from the list, and print what to paste into Usage reports.

    python tools/try_library.py --list
    python tools/try_library.py xmltodict
    python tools/try_library.py --vet https://github.com/OWNER/REPO --module pkg/mod.py --tests tests

What it does for a library on the list, in a folder of its own (nothing of yours is touched):
clone it at the pinned commit, make a fresh virtual environment, install the library, pytest and
the same qikly you are running, run the library's own tests once, then `qikly --score` on the one
module the list names. No API key is passed on: the score needs none and calls no model.

`--vet` is for adding a library to the list: it checks the same things for a repository you
choose and prints the entry to paste into `tools/try_libraries.yaml`.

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
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
SECRET_PREFIXES = ("GEMINI", "OPENAI", "ANTHROPIC", "GOOGLE_API", "AZURE_OPENAI", "HF_", "HUGGING")
# Things a library on the list should not need. A hit is a warning for a person to read, not a verdict.
RISKY_IMPORTS = re.compile(
    r"^\s*(?:import|from)\s+(socket|requests|httpx|urllib\.request|http\.client|aiohttp|"
    r"subprocess|webbrowser|tkinter|sqlite3|ftplib|smtplib)\b",
    re.MULTILINE,
)
MIN_FAULTS = 40


def clean_env(environ=None):
    """The environment a library's code runs in: yours, without anything that looks like a key."""
    env = dict(os.environ if environ is None else environ)
    for name in list(env):
        upper = name.upper()
        if any(word in upper for word in SECRET_WORDS) or upper.startswith(SECRET_PREFIXES):
            del env[name]
    env["QIKLY_NO_LINKS"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PYTHONUTF8"] = "1"
    return env


def load_list(path=LIST_FILE):
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML is missing. Install qikly first (pip install qikly): it brings PyYAML.")
    with open(path, encoding="utf-8") as handle:
        entries = yaml.safe_load(handle) or []
    for entry in entries:
        missing = [key for key in REQUIRED if key not in entry]
        if missing:
            raise ValueError(f"{entry.get('name', '?')}: missing {', '.join(missing)}")
    return entries


def parse_json(text):
    """The JSON document in qikly's output, ignoring any line before or after it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON document in qikly's output")
    return json.loads(text[start : end + 1])


def venv_bin(venv, name):
    folder = "Scripts" if os.name == "nt" else "bin"
    suffix = ".exe" if os.name == "nt" else ""
    return str(Path(venv) / folder / (name + suffix))


def run(command, cwd=None, env=None, timeout=None, capture=False):
    print("$ " + " ".join(str(part) for part in command), flush=True)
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


MARKER = ".qikly-try"


def remove_tree(path):
    """Delete a folder this script made. Git's files are read-only on Windows, so clear that first."""
    import stat

    def clear(function, target, _error):
        os.chmod(target, stat.S_IWRITE)
        function(target)

    shutil.rmtree(path, onerror=clear)


def fresh_workdir(workdir):
    """An empty folder of ours. Never deletes a folder this script did not make."""
    workdir = Path(workdir)
    if workdir.exists():
        if not (workdir / MARKER).exists():
            if any(workdir.iterdir()):
                sys.exit(
                    f"{workdir} already exists and was not made by this script, so it is left alone. "
                    "Choose another --workdir."
                )
        else:
            remove_tree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / MARKER).write_text("made by tools/try_library.py", encoding="utf-8")
    return workdir


def qikly_version():
    try:
        from importlib.metadata import version

        return version("qikly")
    except Exception:
        return None


def prepare(entry, workdir, env):
    """Clone at the pinned commit, make the venv, install. Returns (clone folder, venv folder)."""
    workdir = Path(workdir)
    if os.name == "nt" and len(str(workdir)) > 50:
        print(
            "Note: this folder path is long, and Windows can fail on long paths while pip installs "
            "(a certificate or file not found). If it does, run again with a short folder, "
            "for example --workdir C:/qtry/NAME."
        )
    workdir = fresh_workdir(workdir)
    # Builds write to a temporary folder; keep it inside ours, where the path is short and ours to delete.
    scratch = workdir / "tmp"
    scratch.mkdir()
    for name in ("TMP", "TEMP", "TMPDIR"):
        env[name] = str(scratch)
    clone, venv = workdir / "src", workdir / "venv"
    git = ["git", "-c", "core.autocrlf=false"]
    if run(git + ["clone", "--quiet", entry["repo"], clone], env=env).returncode:
        sys.exit("The clone failed. Check the address and your network.")
    if (
        entry.get("commit")
        and run(["git", "-C", clone, "checkout", "--quiet", entry["commit"]], env=env).returncode
    ):
        sys.exit("The pinned commit could not be checked out.")
    run(["git", "-C", clone, "remote", "remove", "origin"], env=env)
    if run([sys.executable, "-m", "venv", venv], env=env).returncode:
        sys.exit("Could not create the virtual environment.")
    python = venv_bin(venv, "python")
    wanted = qikly_version()
    qikly_spec = f"qikly=={wanted}" if wanted else "qikly"
    install = [python, "-m", "pip", "install", "--quiet", "pytest", qikly_spec]
    install += list(entry.get("extra_requirements", []))
    if run(install, cwd=clone, env=env).returncode:
        sys.exit("Installing pytest and qikly failed.")
    if (
        entry["install"]
        and run(
            [python, "-m", "pip", "install", "--quiet"] + list(entry["install"]), cwd=clone, env=env
        ).returncode
    ):
        sys.exit("Installing the library failed.")
    return clone, venv


def own_tests(clone, venv, entry, env):
    """Run the library's own tests once. Returns (passed, seconds)."""
    python = venv_bin(venv, "python")
    start = time.time()
    done = run(
        [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", entry["tests"]],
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


def paste_block(entry, document, seconds, command, commit):
    lines = [
        f"Library: {entry['name']} (commit {commit[:7]})",
        f"Module: {entry['module']}",
        f"Command: {command}",
        f"qikly {qikly_version() or '?'}, Python {platform.python_version()}, {platform.system()}",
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
            lines.append(f"  missed: {miss.get('file')}:{miss.get('line')}  {miss.get('change')}")
    return "\n".join(lines)


def closing(block):
    return (
        "\n" + "=" * 70 + "\nPaste this into a new post in Usage reports "
        "(https://github.com/gal-a/qikly/discussions/categories/usage-reports), "
        "then add a line on whether the list matched what you would worry about:\n"
        + "=" * 70
        + "\n"
        + block
        + "\n"
    )


def choose(entries, name):
    for entry in entries:
        if entry["name"].lower() == name.lower():
            return entry
    names = ", ".join(entry["name"] for entry in entries)
    sys.exit(f"No library called {name!r} on the list. The list has: {names}")


def default_workdir(name):
    return Path(tempfile.gettempdir()) / f"qikly-try-{name}"


def cmd_list(entries):
    width = max((len(entry["name"]) for entry in entries), default=4)
    print(f"{'name'.ljust(width)}  minutes  module")
    for entry in entries:
        print(
            f"{entry['name'].ljust(width)}  {str(entry['expected_minutes']).rjust(7)}  {entry['module']}"
        )


def cmd_try(args, entries):
    entry = choose(entries, args.name)
    env = clean_env()
    workdir = Path(args.workdir) if args.workdir else default_workdir(entry["name"])
    print(f"Working in {workdir}. About {entry['expected_minutes']} minutes. No API key is used.\n")
    clone, venv = prepare(entry, workdir, env)
    passed, _ = own_tests(clone, venv, entry, env)
    if not passed:
        print(
            "\nThe library's own tests do not pass here, so a score would mean nothing. Stopping."
        )
        print("Please tell us in Usage reports which library and what failed: that is useful too.")
        return 1
    extra = ["--score-kinds", "all"] if args.kinds else []
    document, seconds, command = score(clone, venv, entry, env, extra)
    print(closing(paste_block(entry, document, seconds, command, entry["commit"])))
    if not args.keep:
        remove_tree(workdir)
    return 0 if document and document.get("status") == "scored" else 1


def head_commit(clone, env):
    done = run(["git", "-C", clone, "rev-parse", "HEAD"], env=env, capture=True)
    return (done.stdout or "").strip()


def cmd_vet(args):
    env = clean_env()
    name = args.repo.rstrip("/").split("/")[-1].removesuffix(".git")
    entry = {
        "name": name,
        "repo": args.repo,
        "commit": "",
        "module": args.module,
        "tests": args.tests,
        "install": ["-e", "."],
        "expected_minutes": 0,
    }
    workdir = Path(args.workdir) if args.workdir else default_workdir(name)
    clone, venv = prepare(entry, workdir, env)
    entry["commit"] = head_commit(clone, env)
    problems = []
    module_path = Path(clone) / args.module
    if not module_path.is_file():
        sys.exit(f"{args.module} is not a file in the repository.")
    risky = sorted(
        set(RISKY_IMPORTS.findall(module_path.read_text(encoding="utf-8", errors="replace")))
    )
    if risky:
        problems.append("the module imports " + ", ".join(risky) + " (check it needs no network)")
    start = time.time()
    passed, _ = own_tests(clone, venv, entry, env)
    test_seconds = time.time() - start
    if not passed:
        problems.append("the library's own tests do not pass")
    document, seconds, command = score(clone, venv, entry, env)
    planted = (document or {}).get("planted") or 0
    if document is None or document.get("status") != "scored":
        problems.append("qikly did not give a score")
    elif planted < MIN_FAULTS:
        problems.append(
            f"only {planted} faults could be planted (the list asks for at least {MIN_FAULTS})"
        )
    minutes = max(1, round((test_seconds + seconds) / 60))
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
        print(f"  commit: {entry['commit']}")
        print(f"  module: {args.module}")
        print(f"  tests: {args.tests}")
        print("  install: [-e, .]")
        print(f"  expected_minutes: {minutes}")
        print("  note: ")
    print("=" * 70)
    if not args.keep:
        remove_tree(workdir)
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("name", nargs="?", help="a library from the list")
    parser.add_argument("--list", action="store_true", help="show the libraries on the list")
    parser.add_argument("--kinds", action="store_true", help="also plant --score-kinds all")
    parser.add_argument("--keep", action="store_true", help="keep the working folder afterwards")
    parser.add_argument("--workdir", help="where to work (use a short path on Windows)")
    parser.add_argument(
        "--vet", metavar="REPO_URL", dest="repo", help="check a repository for the list"
    )
    parser.add_argument("--module", help="with --vet: the one module to score")
    parser.add_argument("--tests", help="with --vet: the tests folder or file")
    args = parser.parse_args(argv)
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
