"""
Everything in RELEASE_CHECKLIST.md that a machine can check, checked.

The checklist exists because every bug found in this project was found by
someone looking. The trouble with looking is that it is exactly as reliable as
the person doing it on the day, and the checklist itself has been wrong: it
told you to push the tag to `origin` for several releases, which is the private
repository, where nothing releases.

So this file is the checklist's teeth. It does not replace the prose, which
carries the reasoning. It refuses to let a release proceed past a failure that
has actually happened before.

    python tools/release_check.py              # before tagging
    python tools/release_check.py --after      # after the workflow finishes

Every check names the release it is defending against, because a check whose
reason nobody remembers is a check somebody eventually deletes.

The demo runs only when asked, with `--demo N`. It needs an API key and spends
real money, and a script that quietly spends money is worse than one that
reminds you to. Release day asks for it: `--demo 5` before tagging, and
`--after --demo 5` once PyPI has the version.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC_REMOTE_URL = "github.com/gal-a/qikly"
DEFAULT_BRANCH = "main"

# Task files the research harnesses write and delete. A wheel built mid-sweep
# ships them as though they were bundled tasks.
LEFTOVER = re.compile(r"_(EFI|EFR|CONV|ARM\d*|BASE)\.yaml$")

_results = []


def check(name, ok, detail="", why=""):
    _results.append((name, bool(ok), detail, why))
    print("  %s  %s" % ("PASS" if ok else "FAIL", name))
    if detail:
        print("        " + detail.replace("\n", "\n        "))
    if not ok and why:
        print("        why this is checked: " + why)
    return bool(ok)


def run(args, **kw):
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, **kw)


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


# --------------------------------------------------------------- versions --


def declared_versions():
    """
    Every place the version is written, and what it says.

    Six places have to agree. `server.json` alone holds three of them, and the
    third is a pin inside an argument string, which is the one a person reading
    quickly skips.
    """
    found = {}
    m = re.search(r'^version = "([^"]+)"', read("pyproject.toml"), re.M)
    found["pyproject.toml"] = m.group(1) if m else None

    m = re.search(r'__version__ = "([^"]+)"', read("src/qikly/__init__.py"))
    found["src/qikly/__init__.py"] = m.group(1) if m else None

    server = json.loads(read("server.json"))
    found["server.json:server"] = server.get("version")
    for pkg in server.get("packages") or []:
        found["server.json:package"] = pkg.get("version")
        for arg in pkg.get("runtimeArguments") or pkg.get("packageArguments") or []:
            value = arg.get("value") or ""
            m = re.search(r"qikly\[mcp\]==([\d.]+)", value)
            if m:
                found["server.json:mcp-pin"] = m.group(1)
    return found


def check_versions_agree():
    found = declared_versions()
    missing = [k for k, v in found.items() if not v]
    if missing:
        return check(
            "version is readable everywhere", False, "could not read: " + ", ".join(missing)
        )
    distinct = sorted(set(found.values()))
    ok = len(distinct) == 1
    check(
        "the six declared versions agree",
        ok,
        "\n".join("%-26s %s" % (k, v) for k, v in sorted(found.items())),
        "server.json's mcp pin is a version inside an argument string, and a "
        "missed bump there advertises one version and installs another",
    )
    return distinct[0] if ok else None


def check_skill_floor(version):
    """
    The Skill's minimum qikly version has to be true of the release going out.

    The Skill travels: a copy taken from a directory listing sits beside
    whatever qikly the user already has, so it names a floor. If that floor is
    above the version being released, every reader of the listing is told to
    use something that does not exist yet, and nothing else in this checklist
    would notice.

    It is a floor and not a pin, so a floor below the release is correct and
    ordinary. Only a floor above it is wrong.
    """
    import io
    import re

    # ROOT-anchored, like read() and run() above. This alone used a bare
    # relative path, so running the checklist from anywhere but the repository
    # root reported the Skill missing and failed a release for a reason that
    # was not true.
    relative = os.path.join("src", "qikly", "skills", "qikly", "SKILL.md")
    path = os.path.join(ROOT, relative)
    if not os.path.isfile(path):
        return check(
            "the agent Skill is present",
            False,
            "%s is missing, so --install-skill ships nothing" % relative,
        )

    text = io.open(path, encoding="utf-8").read()
    found = re.search(r"requires:\s*qikly\s*>=\s*(\d+\.\d+\.\d+)", text)
    if not found:
        return check(
            "the Skill names a minimum qikly version",
            False,
            "no 'requires: qikly >= X.Y.Z' in the frontmatter",
        )

    # Printed, not checked. The Skill carries its own version on purpose: it
    # moves when the instructions move, not when the tool releases, and a test
    # holds it to that. What was missing is anybody being told the pairing on
    # the day, so "0.5.7 ships Skill 0.3.2" stops being a surprise later.
    shipped = re.search(r"^\s*version:\s*(\S+)", text, re.M)
    print("        this release ships Skill %s" % (shipped.group(1) if shipped else "unknown"))

    floor = found.group(1)

    # Compare only the leading numeric components. A pre-release or build tag,
    # `0.5.3rc1` or `0.5.3+build2`, is a legal version here and used to raise
    # ValueError out of int(), taking the whole release checklist down with a
    # traceback before the suite, the wheel or the remote were ever checked.
    def parts(text):
        out = []
        for piece in text.split("."):
            digits = ""
            for character in piece:
                if not character.isdigit():
                    break
                digits += character
            out.append(int(digits) if digits else 0)
        return tuple(out)

    ok = parts(floor) <= parts(version)
    check(
        "the Skill's floor is at or below this release",
        ok,
        "Skill requires qikly >= %s, releasing %s" % (floor, version),
        "a floor above the release tells every reader to use a version that does not exist yet",
    )
    return ok


def check_lock_version(version):
    """
    `uv.lock` records the version of qikly itself, and CI installs with
    `uv sync --locked`, which refuses a lock that disagrees with
    pyproject.toml. A bump that forgets the lock turns every test and types
    job red on the release pull request, which is how 0.7.1 failed first.
    """
    m = re.search(r'^name = "qikly"\nversion = "([^"]+)"', read("uv.lock"), re.M)
    found = m.group(1) if m else None
    return check(
        "uv.lock records the version being released",
        found == version,
        "uv.lock says %s, releasing %s" % (found, version),
        "CI runs `uv sync --locked`, which fails every job on a stale lock. "
        "Edit only the qikly package's version line by hand: a local `uv lock` "
        "can rewrite the whole file's format",
    )


def check_prose_pins(version):
    """
    The Action pins written in prose are examples people copy, so a stale one
    hands out a tag predating the fix they came for. `@v0` is the moving alias
    and is meant to stay as it is.
    """
    stale = []
    for path in ("README.md", "docs/PROVIDER_KEY_SETUP.md"):
        for pin in re.findall(r"gal-a/qikly@v(\d+\.\d+\.\d+)", read(path)):
            if pin != version:
                stale.append("%s: @v%s" % (path, pin))
        for pin in re.findall(r"`@v(\d+\.\d+\.\d+)`", read(path)):
            if pin != version:
                stale.append("%s: `@v%s`" % (path, pin))
    check(
        "prose Action pins match the version",
        not stale,
        "\n".join(sorted(set(stale))) or "all exact pins read v" + version,
    )


def check_changelog(version):
    text = read("CHANGELOG.md")
    heading = "## %s" % version
    present = heading in text
    provisional = re.search(re.escape(heading) + r"\s*\(", text)
    check(
        "CHANGELOG has a finished entry for this version",
        present and not provisional,
        "missing '%s'" % heading
        if not present
        else "entry is still marked provisional"
        if provisional
        else heading,
    )


# ------------------------------------------------------------ the working --


def check_tree_clean():
    out = run(["git", "status", "--porcelain"]).stdout.strip()
    check(
        "working tree is clean",
        not out,
        out[:400],
        "a wheel is built from the tree, so anything uncommitted ships or silently does not",
    )


def check_no_experiment_leftovers():
    tasks = os.path.join(ROOT, "src", "qikly", "inputs_public", "config", "tasks")
    junk = [n for n in os.listdir(tasks) if LEFTOVER.search(n)]
    check(
        "no experiment task files in the bundled set",
        not junk,
        ", ".join(junk),
        "the research scripts write throwaway tasks here and delete them, so "
        "a wheel built mid-sweep ships them as bundled tasks",
    )


# The names cannot appear here as literals. CI greps the whole tree for them
# and does not exempt this file, so the one file whose job is to find the old
# name became the only thing either grep found, and the public workflow failed
# on its own checker. Assembled from halves instead, the way docs/index.html
# splits its own copy, so no exclusion is needed for this file and a real leak
# in it would still be caught.
OLD_NAMES = ("v_and" + "_v", "v-and" + "-v", "test_qik" + "ly", "test-qik" + "ly")


def check_stale_names():
    patterns = []
    for name in OLD_NAMES:
        patterns += ["-e", name]
    out = run(
        ["git", "grep", "-In"]
        + patterns
        + ["--", ".", ":!CHANGELOG.md", ":!RELEASE_CHECKLIST.md", ":!.github/workflows/ci.yml"]
    ).stdout.strip()
    check(
        "no stale project names",
        not out,
        out[:400],
        "three files name the old project on purpose; everywhere else is a leak",
    )


# ------------------------------------------------------------------ tests --


def check_suite():
    env = dict(os.environ)
    for key in (
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "LLM_PROVIDER",
        "LLM_MODEL",
        "QIKLY_PROJECT_ROOT",
    ):
        env.pop(key, None)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    # In parallel when pytest-xdist is installed: about 2.5 minutes rather
    # than 8 to 12 on a 12-core laptop. loadgroup keeps the tests that share
    # the project folder on one worker (the "project_root" group).
    import importlib.util

    parallel = ["-n", "auto", "--dist", "loadgroup"] if importlib.util.find_spec("xdist") else []
    done = run([sys.executable, "-m", "pytest", "tests/", "-q"] + parallel, env=env)
    tail = (done.stdout or done.stderr).strip().splitlines()[-1:]
    check(
        "suite passes with no API key set",
        done.returncode == 0,
        " ".join(tail),
        "a suite that needs credentials gets skipped in CI, and a skipped suite catches nothing",
    )

    done = run([sys.executable, "-m", "pytest", "tests/test_withholding.py", "-q"], env=env)
    check(
        "the central claim holds",
        done.returncode == 0,
        " ".join((done.stdout or "").strip().splitlines()[-1:]),
        "this is the one test whose failure invalidates the project rather "
        "than the build; never 'fix' it by changing the test",
    )


# ------------------------------------------------------------- the wheel ---


def check_wheel(version, demos=0):
    """
    Build, then install into a throwaway venv and look at what shipped.

    The source tree has every file whether or not the wheel carries it, so
    anything verified only in the working directory is not verified. An
    editable install imports the source tree and reports the release version
    while exercising nothing that ships, which nearly shipped a broken 0.4.3.
    """
    shutil.rmtree(os.path.join(ROOT, "dist"), ignore_errors=True)
    shutil.rmtree(os.path.join(ROOT, "build"), ignore_errors=True)
    done = run([sys.executable, "-m", "build"])
    if not check("wheel and sdist build", done.returncode == 0, (done.stderr or "").strip()[-300:]):
        return

    wheels = [n for n in os.listdir(os.path.join(ROOT, "dist")) if n.endswith(".whl")]
    named = [w for w in wheels if version in w]
    if not check("the wheel carries this version", bool(named), ", ".join(wheels)):
        return

    venv = tempfile.mkdtemp(prefix="qikly-release-")
    try:
        subprocess.run([sys.executable, "-m", "venv", venv], check=True, capture_output=True)
        binary = "Scripts" if os.name == "nt" else "bin"
        python = os.path.join(venv, binary, "python" + (".exe" if os.name == "nt" else ""))
        done = subprocess.run(
            [python, "-m", "pip", "install", "-q", os.path.join(ROOT, "dist", named[0])],
            capture_output=True,
            text=True,
        )
        if not check(
            "the wheel installs into a clean venv",
            done.returncode == 0,
            (done.stderr or "").strip()[-300:],
        ):
            return

        probe = (
            "import qikly, os, sys;"
            "p=os.path.dirname(qikly.__file__);"
            "print(qikly.__version__);"
            "print(os.path.exists(os.path.join(p,'inputs_public/config/settings.yaml')),"
            "os.path.isdir(os.path.join(p,'inputs_public/agent_defs')),"
            "os.path.isdir(os.path.join(p,'inputs_public/config/tasks')))"
        )
        done = subprocess.run([python, "-c", probe], capture_output=True, text=True)
        lines = (done.stdout or "").strip().splitlines()
        installed = lines[0] if lines else "?"
        data = lines[1] if len(lines) > 1 else ""
        check(
            "the installed wheel reports this version",
            installed == version,
            "wheel says %s, tree says %s" % (installed, version),
        )
        check(
            "packaged data shipped",
            data == "True True True",
            data,
            "a missing package-data entry is invisible from the source tree "
            "and fatal on a user's machine",
        )

        site = os.path.join(venv, "Lib" if os.name == "nt" else "lib")
        editable = [
            r for base, _, files in os.walk(site) for r in files if r.startswith("__editable__")
        ]
        check(
            "it is a real install, not editable",
            not editable,
            ", ".join(editable),
            "an editable venv imports the source tree and reports the release "
            "version while exercising nothing that ships",
        )
        check_commands(python, "the built wheel")
        if demos:
            check_demo(python, demos, "the built wheel")
    finally:
        shutil.rmtree(venv, ignore_errors=True)


def check_commands(python, source):
    """
    The commands the landing page, the README and the Skill directories tell
    people to run, run from the installed package in a folder that is not
    this repository. Free: no model call and no key.

    The suite tests these against the source tree, which has every file
    whether or not the wheel carries it, and resolves paths against the
    repository. A packaging or path bug shows only here, on the version a
    user can install.
    """
    import json
    import re

    def run_here(args, cwd, **kw):
        env = dict(os.environ)
        env["QIKLY_NO_VERSION_CHECK"] = "1"
        return subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=kw.pop("timeout", 300),
            env=env,
            **kw,
        )

    work = tempfile.mkdtemp(prefix="qikly-commands-")
    try:
        # 1. The landing page's first command, for every visitor.
        done = run_here([python, "-m", "qikly", "--explain", "CALC_TAX"], work)
        out = done.stdout or ""
        check(
            "`qikly --explain CALC_TAX` works from %s" % source,
            done.returncode == 0 and "VERDICT" in out and "acceptance_criteria" in out,
            (done.stderr or out).strip()[-300:],
            "it is the first command the landing page gives every visitor",
        )

        # 2. --score-code gives the same score twice, unseeded. Before 0.5.9 a
        # stale bytecode cache made the same input score 2, 3 or 4 of 8.
        project = os.path.join(work, "score")
        os.makedirs(os.path.join(project, "tests"))
        with open(os.path.join(project, "calc.py"), "w", encoding="utf-8") as fh:
            fh.write(
                "def f(x):\n    if x == 3:\n        return 1\n    return 2\n\n\n"
                "def g(y):\n    if y >= 5:\n        return 7\n    return 0\n"
            )
        with open(os.path.join(project, "tests", "test_calc.py"), "w", encoding="utf-8") as fh:
            fh.write(
                "from calc import f\n\n\ndef test_f():\n"
                "    assert f(3) == 1\n    assert f(4) == 2\n"
            )
        scores = []
        for _ in range(2):
            done = run_here(
                [python, "-m", "qikly", "--score-code", "calc.py", "--with-tests", "tests"], project
            )
            m = re.search(
                r"(\d+) of (\d+) planted faults missed[^,]*, (\d+) caught",
                (done.stdout or "") + (done.stderr or ""),
            )
            scores.append(m.group(0) if m and done.returncode == 0 else None)
        check(
            "`qikly --score-code` scores the same twice from %s" % source,
            scores[0] is not None and scores[0] == scores[1],
            " / ".join(str(s) for s in scores),
            "a score that moves between identical runs is not a score; 0.5.8 did exactly that",
        )

        # 3. The two setup commands the Skill directories and the page name.
        skill = os.path.join(work, "skill")
        os.makedirs(skill)
        done = run_here([python, "-m", "qikly", "--install-skill"], skill)
        installed = os.path.join(skill, ".claude", "skills", "qikly", "SKILL.md")
        check(
            "`qikly --install-skill` writes the Skill from %s" % source,
            done.returncode == 0 and os.path.isfile(installed),
            (done.stderr or done.stdout or "").strip()[-300:],
        )
        mcp_dir = os.path.join(work, "mcp")
        os.makedirs(mcp_dir)
        done = run_here([python, "-m", "qikly", "--install-mcp", "--dry-run"], mcp_dir)
        written = [
            n
            for n in (".mcp.json", ".vscode", ".cursor")
            if os.path.exists(os.path.join(mcp_dir, n))
        ]
        check(
            "`qikly --install-mcp --dry-run` plans and writes nothing from %s" % source,
            done.returncode == 0 and not written,
            ", ".join(written) or (done.stderr or "").strip()[-300:],
        )

        # 4. The MCP server answers its opening handshake. It needs the
        # optional extra, installed here the way the README tells users to.
        extra = subprocess.run(
            [python, "-m", "pip", "install", "-q", "mcp>=2.0,<3"], capture_output=True, text=True
        )
        binary = os.path.dirname(python)
        server = os.path.join(binary, "qikly-mcp" + (".exe" if os.name == "nt" else ""))
        hello = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "release-check", "version": "1"},
                },
            }
        )
        answer = ""
        if extra.returncode == 0 and os.path.isfile(server):
            try:
                answer = (
                    subprocess.run(
                        [server],
                        cwd=work,
                        input=hello + "\n",
                        capture_output=True,
                        text=True,
                        timeout=60,
                    ).stdout
                    or ""
                )
            except subprocess.TimeoutExpired as exc:
                answer = (
                    (exc.stdout or b"").decode("utf-8", "replace")
                    if isinstance(exc.stdout, bytes)
                    else (exc.stdout or "")
                )
        check(
            "the MCP server answers its handshake from %s" % source,
            '"serverInfo"' in answer,
            answer.strip()[:200] or (extra.stderr or "no reply").strip()[-200:],
            "it is a published surface, listed in the MCP Registry, that "
            "nothing else in this check starts",
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_demo(python, runs, source):
    """
    Run `qikly --demo` `runs` times from `python`, all at once, each in a fresh
    directory outside the repository, and require at least two fifths of them
    to converge.

    Opt-in because it spends money, about a cent a run. In parallel because
    the runs share nothing: separate processes, separate folders, so five
    take about as long as one.

    **What the bar is for.** The demo converges about six times in ten, and
    five runs cannot tell a release at sixty percent from one at fifty; that
    takes dozens. What five can do cheaply is catch a release that broke the
    demo outright. Two of five blocks a healthy release about one time in
    eleven and passes a release converging only one time in five about a
    quarter of the time; four of five, the bar that sounds safer, would block
    two good releases in three. So the number is a floor, not a measure, and
    the blocking test of every stalled run is printed to be read. A stall is
    sometimes the generated test being wrong rather than the code: on 0.5.9 a
    rounding test expected 0.42 where round-half-up gives 0.41, and nothing
    could pass it.
    """
    import math
    import re
    from concurrent.futures import ThreadPoolExecutor

    needed = max(1, int(math.ceil(runs * 0.4)))

    def one(n):
        where = tempfile.mkdtemp(prefix="qikly-demo-")
        try:
            done = subprocess.run(
                [python, "-m", "qikly", "--demo"],
                cwd=where,
                capture_output=True,
                text=True,
                timeout=900,
            )
            out = done.stdout or ""
            ok = done.returncode == 0 and "Converged" in out
            # The per-iteration "FAILED:" lines can arrive on either stream,
            # so both are searched; reading stdout alone reported a stalled
            # run as "an error" with no test named.
            blocked = re.findall(r"FAILED: ([^\n]+)", out + "\n" + (done.stderr or ""))
            note = (
                ""
                if ok
                else ", last blocked by " + blocked[-1]
                if blocked
                else ", stopped by an error: " + (done.stderr or out).strip()[-200:]
            )
            return ok, "converged" if ok else "did not converge" + note
        except subprocess.TimeoutExpired:
            return False, "timed out after 15 minutes"
        finally:
            shutil.rmtree(where, ignore_errors=True)

    started = time.time()
    with ThreadPoolExecutor(max_workers=runs) as pool:
        results = list(pool.map(one, range(runs)))
    for n, (_, line) in enumerate(results):
        print("        demo %d of %d from %s: %s" % (n + 1, runs, source, line))
    converged = sum(1 for ok, _ in results if ok)
    check(
        "the demo converges from %s" % source,
        converged >= needed,
        "%d of %d runs converged, %d needed, %.0fs in parallel"
        % (converged, runs, needed, time.time() - started),
        "the demo is the first thing a new user runs, so a release on which "
        "it rarely converges is broken whatever the suite says. Read the "
        "blocking test of every stalled run, pass or fail: a wrong test is "
        "a test-generation fault to fix, not chance",
    )


def check_published_demo(version, runs):
    """The demo again, from the version on PyPI rather than a local build."""
    venv = tempfile.mkdtemp(prefix="qikly-published-")
    try:
        subprocess.run([sys.executable, "-m", "venv", venv], check=True, capture_output=True)
        binary = "Scripts" if os.name == "nt" else "bin"
        python = os.path.join(venv, binary, "python" + (".exe" if os.name == "nt" else ""))
        done = subprocess.run(
            [python, "-m", "pip", "install", "-q", "--no-cache-dir", "qikly==%s" % version],
            capture_output=True,
            text=True,
        )
        if check(
            "qikly %s installs from PyPI" % version,
            done.returncode == 0,
            (done.stderr or "").strip()[-300:],
        ):
            check_commands(python, "PyPI")
            if runs:
                check_demo(python, runs, "PyPI")
    finally:
        shutil.rmtree(venv, ignore_errors=True)


# ------------------------------------------------------------- the remote --


def public_remote():
    """
    The remote that actually releases, found by URL rather than by name.

    Named remotes are the trap: `origin` here is the private repository, and
    the checklist told you to push tags there for several releases.
    """
    out = run(["git", "remote", "-v"]).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        # Exact repository path, not a substring. `gal-a/qikly` is a prefix of
        # `gal-a/qikly-initial`, which is the private one, so a substring test
        # picks the wrong remote and then reports confidently about it. This
        # function fell into that on its first run.
        url = parts[1].rstrip("/")
        if url.endswith(".git"):
            url = url[:-4]
        if (
            url.endswith("/" + PUBLIC_REMOTE_URL.split("/", 1)[1])
            and PUBLIC_REMOTE_URL.split("/")[0] in url
        ):
            return parts[0]
    return None


def check_remote_ready(version):
    remote = public_remote()
    if not check(
        "the public remote is identifiable by URL",
        bool(remote),
        "looking for %s; found: %s"
        % (PUBLIC_REMOTE_URL, run(["git", "remote"]).stdout.split() or "none"),
        "pushing a tag to the private remote publishes nothing and fails silently",
    ):
        return
    print("        public remote is '%s'" % remote)

    head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
    heads = run(["git", "ls-remote", "--heads", remote]).stdout
    remote_main = None
    for line in heads.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == "refs/heads/%s" % DEFAULT_BRANCH:
            remote_main = sha.strip()

    check(
        "%s on the public remote is the commit being released" % DEFAULT_BRANCH,
        remote_main == head,
        "remote %s = %s\nlocal HEAD   = %s\n"
        "fix with: git push %s %s:%s"
        % (
            DEFAULT_BRANCH,
            (remote_main or "missing")[:12],
            head[:12],
            remote,
            head[:12],
            DEFAULT_BRANCH,
        ),
        "0.4.9 tagged and released while the default branch stayed four "
        "commits behind. The tag still published, so nothing looked wrong, "
        "but every visitor saw the old code, the README's images resolve "
        "against this branch, and the CI badge reads it",
    )

    tag = "v%s" % version
    exists_locally = (
        run(["git", "rev-parse", "-q", "--verify", "refs/tags/%s" % tag]).returncode == 0
    )
    if exists_locally:
        at = run(["git", "rev-parse", "refs/tags/%s^{commit}" % tag]).stdout.strip()
        check(
            "the tag %s points at HEAD" % tag,
            at == head,
            "tag = %s, HEAD = %s" % (at[:12], head[:12]),
            "0.4.7 pushed a tag at a commit the remote did not have, so the "
            "workflow had no tree to build and the tag had to be recreated",
        )
    else:
        print("  ----  tag %s does not exist yet (expected before release)" % tag)


# -------------------------------------------------------------- after it --


def fetch_json(url, timeout=30, attempts=1):
    """
    `attempts` exists for the MCP registry, which is slow rather than down.

    On 2026-09-30 it answered in 40 seconds against a 30-second timeout, so
    the check reported "could not reach the registry" about a registry that
    was reachable and two releases out of date. Those two states call for
    opposite responses, and printing the same line for both hid the one that
    mattered. PyPI keeps the single short attempt: it is fast, and a slow
    PyPI is worth knowing about.
    """
    request = urllib.request.Request(url, headers={"User-Agent": "qikly-release-check"})
    last = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except Exception as exc:
            last = exc
    raise last


def check_published(version):
    """
    The three places a release lands, which can disagree silently.

    PyPI is guarded by the workflow. The registry is not guarded by anything,
    and a stale entry there installs the old software by pin rather than
    merely looking out of date.
    """
    try:
        data = fetch_json("https://pypi.org/pypi/qikly/json")
        live = data["info"]["version"]
        check("PyPI serves this version", live == version, "PyPI latest: " + live)
    except Exception as exc:  # pragma: no cover
        check("PyPI serves this version", False, "could not reach PyPI: %s" % exc)

    try:
        # Slow, not down: 40 seconds observed. Two attempts at 90 so a
        # timeout here means unreachable rather than merely unhurried.
        data = fetch_json(
            "https://registry.modelcontextprotocol.io/v0/servers?search=qikly",
            timeout=90,
            attempts=2,
        )
        pins, versions = set(), set()
        for server in data.get("servers", data if isinstance(data, list) else []):
            body = json.dumps(server)
            versions.update(re.findall(r'"version":\s*"([\d.]+)"', body))
            pins.update(re.findall(r"qikly\[mcp\]==([\d.]+)", body))
        check(
            "the MCP registry lists this version",
            version in versions,
            "versions listed: " + ", ".join(sorted(versions)),
            "the release workflow republishes this; if its mcp-registry "
            "job failed, re-run it from the Actions tab",
        )
        check(
            "the registry's install pin matches",
            version in pins,
            "pins listed: " + ", ".join(sorted(pins)),
            "the listing installs by pin, so a stale pin installs stale "
            "software rather than merely looking out of date",
        )
    except Exception as exc:  # pragma: no cover
        check(
            "the MCP registry lists this version", False, "could not reach the registry: %s" % exc
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument(
        "--after",
        action="store_true",
        help="verify what actually got published, after the release workflow has finished",
    )
    parser.add_argument(
        "--skip-wheel",
        action="store_true",
        help="skip the build and clean-venv install, which is the slow part",
    )
    parser.add_argument(
        "--demo",
        type=int,
        default=0,
        metavar="N",
        help="also run `qikly --demo` N times in parallel, "
        "from the built wheel before tagging or from PyPI "
        "with --after, and require two fifths to converge. "
        "Spends about a cent a run on your provider key, "
        "so it is opt-in; 5 is the release-day number",
    )
    args = parser.parse_args()

    print("\nqikly release check, %s\n" % ("after release" if args.after else "before tagging"))
    version = check_versions_agree()
    if not version:
        print("\nStopping: the version is not consistent, so nothing below can mean anything.")
        return 1
    print("        version under test: %s\n" % version)

    if args.after:
        check_published(version)
        check_remote_ready(version)
        # Always: the command checks are free, and the demo inside only runs
        # when --demo asks for it.
        check_published_demo(version, args.demo)
    else:
        # Cheap and read-only first, expensive last. Every check here ran in
        # this order for 0.5.7: the remote check costs about a second, failed
        # every time, and sat behind a 232-second suite and a 27-second wheel
        # build. Four minutes per attempt to be told something known at the
        # start. Nothing is skipped and no bar moves; the slow ones simply
        # stop gating the fast ones.
        check_prose_pins(version)
        check_lock_version(version)
        check_skill_floor(version)
        check_changelog(version)
        check_tree_clean()
        check_no_experiment_leftovers()
        check_stale_names()
        check_remote_ready(version)
        check_suite()
        if not args.skip_wheel:
            check_wheel(version, demos=args.demo)

    failed = [name for name, ok, _, _ in _results if not ok]
    print("\n%d checks, %d failed" % (len(_results), len(failed)))
    for name in failed:
        print("  FAILED: " + name)

    if not args.after and not failed:
        if not args.demo:
            print("\nStill yours to do, because it spends money:")
            print("  python tools/release_check.py --demo 5")
            print("    runs the demo five times at once from the built wheel,")
            print("    outside this repository, and needs two to converge.")
        # One command per line, and no `&&`: Windows PowerShell 5.1 does
        # not have it, and this list is printed for somebody who is nearly
        # done and reading quickly. `mcp-publisher` is a release binary
        # rather than a pip package and is rarely on PATH, so it is named
        # as something to locate rather than shown as a command to paste.
        print("\nThen, in this order:")
        remote = public_remote() or "public"
        print("  git push %s HEAD:%s" % (remote, DEFAULT_BRANCH))
        print("  wait for every leg of the tests workflow to pass on that")
        print("    commit. This check runs the suite once, on one OS and")
        print("    one Python, and 0.5.5 published over two red Windows")
        print("    legs because nothing here asked.")
        print("\nOnly once every leg of that run is green:")
        print("  git tag v%s" % version)
        print("  git push %s v%s" % (remote, version))
        print("\nThe release workflow then publishes PyPI, the GitHub")
        print("release, the v0 alias and the MCP registry listing. There")
        print("is no manual publish step any more: if the mcp-registry job")
        print("fails, re-run it from the Actions tab rather than running")
        print("mcp-publisher by hand, which races the job and fails on a")
        print("duplicate version. Afterwards:")
        print("  python tools/release_check.py --after")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
