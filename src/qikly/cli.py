import argparse
import atexit
import json
import multiprocessing
import os
import re
import contextlib
import subprocess
import sys
import time
from datetime import datetime
from typing import Any

from qikly.paths import ENV_VAR, chdir_to_project_root

# Module scope, not inside __main__: every path constant in orchestrator.py,
# agent_interface.py, etc. is relative to this. On Windows, multiprocessing's
# spawn start method re-imports this module fresh in each child process (as
# "__mp_main__", not "__main__") without re-running the __main__ guard below
# -- putting the chdir here, rather than only inside that guard, is what
# makes it happen in child processes too, not just the parent. A spawned
# child inherits the parent's working directory, so it re-resolves to the
# same root the parent already selected.
# Where the user actually invoked us, captured before the chdir below moves
# us to the project root. --init and --scaffold are the commands a person runs
# to CREATE a project, so they must act on the directory the person is standing
# in, not on whichever project root the resolver happened to find.
INVOKED_FROM = os.getcwd()

PROJECT_ROOT = chdir_to_project_root()


def stamp(stream=None, project_root_matters=True):
    """
    One line saying which qikly this is, when it ran, and from where.

    It exists for the screenshot. A user reports a problem by sending a photo
    of their terminal, and the first two questions are always which version and
    when, neither of which the old output answered: 0.4.6 and 0.5.3 printed the
    same thing. Without it the first reply is a round trip asking for
    `qikly --version`, and a day can go past before anyone knows they were
    debugging a version that no longer exists.

    The directory is here for the same reason. Every confusion this has caused
    so far, a demo folder mistaken for a project, an example written where
    nobody looked, a sweep writing into the repository, was someone reading a
    relative path against the wrong root.

    Deliberately one line: anything longer gets skipped by the eye it is
    written for.
    """
    from qikly import __version__

    target = stream if stream is not None else sys.stdout
    target.write(
        "qikly %s  %s  run in %s\n"
        % (__version__, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), INVOKED_FROM)
    )

    # The mismatch, said out loud, because it is this project's most repeated
    # bug shape. qikly changes directory to a resolved project root at import,
    # so a command run in one place can operate on files somewhere else
    # entirely, and until now nothing said so. It has cost a sweep that wrote
    # into the repository, a smoke test that scored the wrong project, and a
    # first-time user who could not find files the tool had just reported
    # creating.
    # Not for commands the project root does not reach. `--score-code` takes
    # paths relative to where it was typed and writes its report beside them,
    # so telling that user to set QIKLY_PROJECT_ROOT or cd elsewhere offers a
    # remedy for a problem they do not have, at the moment they are working
    # out how qikly finds their module. The "run in <cwd>" line above is the
    # one that answers them, and it stays.
    if project_root_matters and os.path.abspath(PROJECT_ROOT) != os.path.abspath(INVOKED_FROM):
        target.write(
            "  project root is elsewhere: %s\n"
            "  (set %s to choose it, or cd there)\n" % (PROJECT_ROOT, ENV_VAR)
        )


# demo/throwaway_20260927_112524, the directory --demo runs in. The prefix is
# there because the timestamp alone says when and not what, and somebody who
# has just watched the demo work is standing in something that looks exactly
# like a working project. The bare stamp is still matched, because folders
# made by earlier versions are still on disk and the guard has to see them.
DEMO_PREFIX = "throwaway_"
_DEMO_STAMP = re.compile(r"^(throwaway_)?\d{8}_\d{6}$")

# Dropped into every demo directory as it is created, so the folder says what
# it is rather than being inferred from its name. The name is not enough:
# `--demo-dir ./try-it` produces `try-it/<timestamp>/` with no `demo` component
# anywhere, so a shape check could never see it, and that is the combination
# the CLI's own help text recommends.
DEMO_MARKER = ".qikly-demo"


def inside_a_demo(where=None):
    """
    The throwaway directory this is standing in, or None.

    `--demo` runs in `demo/throwaway_<timestamp>/` precisely so it touches nothing of
    yours, which also means everything in there is disposable. Someone who has
    just watched the demo work is standing in a folder that looks exactly like
    a working project, and the obvious next move is to start their own there.
    It was reported the day this was written: the files were created, the tool
    said where, and they were inside the scratch copy.

    Walks up rather than checking the immediate parent, because the reader may
    well have gone into `outputs/` or a task folder to look around first.
    """
    current = os.path.abspath(where or INVOKED_FROM)
    while True:
        if os.path.isfile(os.path.join(current, DEMO_MARKER)):
            return current
        parent, name = os.path.split(current)
        if not parent or parent == current:
            return None
        # The shape, still checked, for demo directories made by a version
        # that predates the marker. Case-insensitively, because a folder copied
        # or renamed to `Demo` on Windows is the same folder.
        if _DEMO_STAMP.match(name) and os.path.basename(parent).lower() == DEMO_DIR:
            return current
        current = parent


def stale_skill_notice(stream=None):
    """
    One line when a Skill installed here is older than the one this qikly ships.

    `pip install --upgrade qikly` replaces the package and cannot touch a Skill
    already copied into somebody's project, so an upgrade silently leaves them
    following instructions that name a different set of commands. The installer
    says so if you happen to re-run it, which nobody does.

    The same shape as the version notice, and for the same reason: the person
    who needs to know is working, not reading release notes.

    Silent unless there is something to say, and never fatal: a Skill somebody
    has edited by hand, or one with no readable version, produces nothing
    rather than a complaint or an exception.
    """
    try:
        from qikly.skill_install import TARGETS, is_stale

        target = stream if stream is not None else sys.stderr
        for host, relative in TARGETS.items():
            destination = os.path.join(INVOKED_FROM, relative)
            if not os.path.isdir(destination):
                continue
            if is_stale(destination) is True:
                target.write(
                    "  note: the qikly Skill in %s is older than this qikly, "
                    "so it describes a different set of commands. "
                    "`qikly --install-skill --force` replaces it and keeps a "
                    "copy of the old one.\n" % relative
                )
                return True
    except Exception:
        # A courtesy line must never take down a command.
        return None
    return None


def _refuse_inside_demo():
    """
    Stop, and say where to go instead. True when it refused.

    Called before anything is created or any provider key is checked: the
    first version of this ran after `init_project`, so it printed its refusal
    and made the project anyway, and the `--demo` path never reached it at all
    because the missing-API-key error came first.
    """
    scratch = inside_a_demo()
    if not scratch:
        return False
    stamp()
    print()
    print("  This is the demo's throwaway copy, not a project:")
    print(f"    {scratch}")
    print("  Everything in it is disposable and nothing in it is yours.")
    print("  Start somewhere of your own instead, for example:")
    print(f"    cd {os.path.expanduser('~')}")
    print("    qikly --example")
    print()
    # The way out, named. Somebody who kept a demo folder and made it their
    # own is otherwise blocked here forever by a hidden file whose name this
    # message never mentioned.
    print("  If you meant to keep this directory and work in it, delete the")
    print("  marker that identifies it as a demo and run the command again:")
    print(f"    del {os.path.join(scratch, DEMO_MARKER)}")
    return True


# Edit this to pin a seed directly instead of using the AGENT_SEED env var.
# The env var takes precedence over this when set.
HARDCODED_SEED = 42  # None

# --demo defaults to the task that converges fastest and most reliably (91%
# of 43 runs, median 2 FIX iterations, ~55 test executions), because the
# point of the demo is that a first-time reader watches the whole loop
# finish inside a minute. Any task can be demoed with --demo --tasks <id>.
DEMO_TASK = "CALC_TAX"
DEMO_DIR = "demo"


HEARTBEAT_SECONDS = 300


def _heartbeat(task_id, every=HEARTBEAT_SECONDS):
    """
    Say the process is alive, every `every` seconds, until the run ends.

    A converging run takes under two minutes, so this normally prints nothing
    at all. It exists for the case where something has gone wrong: a sweep once
    sat silent for two hours with four live processes and no output, and there
    was no way to tell a slow model call from a dead connection without
    checking the clock. Provider calls now time out, which removes the known
    cause, but "the process is not answering" should be visible rather than
    inferred.

    A daemon thread, so it can never hold the process open. It reports elapsed
    time only: anything more would need state from the orchestrator and this
    has to be safe to start before the orchestrator exists.
    """
    import threading
    import time

    started = time.monotonic()
    stop = threading.Event()

    def tick():
        while not stop.wait(every):
            minutes = (time.monotonic() - started) / 60.0
            print(f"still running, {minutes:.0f} minutes elapsed", flush=True)

    thread = threading.Thread(target=tick, name=f"heartbeat-{task_id}", daemon=True)
    thread.start()
    return stop


def _run_task_process(task_id, seed, generate_criteria, resume=False):
    """
    Entry point for one task's process. Prefixes every print() with the
    task_id, since when multiple tasks run concurrently their stdout
    interleaves line by line -- without a prefix there'd be no way to tell
    which task a given line belongs to.
    """
    # Before anything else, so an interrupt can take this task and everything
    # it starts without the signal also reaching the parent that sent it. No
    # effect on Windows, which kills the tree by parent id instead.
    _own_process_group()
    # A spawned child does not inherit the parent's UTF-8 streams: with
    # output to a file, CI or an MCP host it wrote cp1252, and one arrow or
    # Hebrew letter in a printed criterion failed the run.
    from qikly.console import use_utf8

    use_utf8()
    # The heartbeat writes to stderr, which the prefixing below does not
    # touch, so under a sweep thirteen concurrent tasks produced lines saying
    # "[test_integration] still waiting" with nothing to say whose they were.
    # One process is one task, so the environment is the simplest place to
    # carry it.
    os.environ["QIKLY_TASK_ID"] = task_id
    import builtins

    real_print = builtins.print
    prefix = f"[{task_id}]"

    # Lines the orchestrator already starts with the task id are left alone:
    # prefixing them again printed "[TASK] [TASK] ...".
    def prefixed(*args, **kwargs):
        if args and isinstance(args[0], str) and args[0].startswith(prefix):
            return real_print(*args, **kwargs)
        return real_print(prefix, *args, **kwargs)

    # Deliberate: the wrapper stands in for print for the life of this process.
    builtins.print = prefixed  # ty: ignore[invalid-assignment]

    heartbeat = _heartbeat(task_id)

    from qikly.orchestrator.orchestrator import (
        orchestrate,
        generate_and_write_acceptance_criteria_if_missing,
    )
    from qikly.orchestrator.reports.report import generate_report
    from qikly.orchestrator.reports.metrics_report import generate_metrics_report
    from qikly.orchestrator.run_summary import record

    # Explicit opt-in only (--generate-criteria) -- without it, a task
    # missing acceptance_criteria just gets orchestrate()'s own warning and
    # runs as-is. See generate_and_write_acceptance_criteria_if_missing()'s
    # docstring for why writing to the real task file is the right call
    # here specifically, unlike the read-only orchestrator/tuning/ scripts.
    if generate_criteria:
        generate_and_write_acceptance_criteria_if_missing(task_id, seed=seed)

    failed = False
    try:
        orchestrate(task_id, seed=seed, resume=resume)
    except RuntimeError as e:
        print(f"Run failed: {e}")
        failed = True
    except Exception as e:
        # Anything that isn't already an actionable RuntimeError. Without
        # this the exception escapes into multiprocessing, which prints the
        # raw traceback -- for a dropped network connection that is sixty
        # lines through httpx, httpcore and a retry library, with the one
        # useful word buried in the middle. Keep the traceback available,
        # but behind a flag, so the default output stays readable.
        print(f"Run failed: {type(e).__name__}: {e}")
        if os.environ.get("QIKLY_TRACEBACK"):
            import traceback

            traceback.print_exc()
        else:
            print("Set QIKLY_TRACEBACK=1 to see the full traceback.")
        failed = True

    heartbeat.set()

    # Reports replay a run's log, so they need one to exist. A stalled run
    # has a log and is often the more instructive artifact, so failure alone
    # is no reason to skip them. A run that died before writing anything --
    # no network, bad key -- has nothing to replay, and three "no transaction
    # log found" errors would only bury the one message that matters.
    from qikly.orchestrator import orchestrator as _orch

    log_path = getattr(_orch, "TRANSACTIONS_PATH", None)
    if not (log_path and os.path.exists(log_path)):
        if failed:
            print("No run log was written, so there is nothing to report on.")
        sys.exit(1 if failed else 0)

    try:
        report_path = generate_report(task_id)
        print(f"Report: {report_path}")
    except Exception as e:
        print(f"Report generation failed: {e}")

    try:
        metrics_path = generate_metrics_report(task_id)
        print(f"Metrics: {metrics_path}")
    except Exception as e:
        print(f"Metrics report generation failed: {e}")

    # Always written, like the two reports above -- it's the same numbers in a
    # form a script can read. It was briefly opt-in behind a `telemetry` setting,
    # which was wrong twice over: the name implied it was sent somewhere (it
    # isn't -- there's no network call in this codebase), and gating a local
    # file write behind consent implied there was something to consent to.
    try:
        summary_path = record(task_id)
        if summary_path:
            print(f"Run summary: {summary_path}")
    except Exception as e:
        print(f"Run summary generation failed: {e}")

    # The one artifact here that another system reads. Test management tools
    # and CI servers ingest JUnit XML, so this is what lets a generated suite
    # be filed as evidence against the ticket its criteria came from, rather
    # than staying inside this project's own reports.
    try:
        from qikly.agent_tools import junit
        from qikly.orchestrator import orchestrator as _o

        junit_path = junit.merge(
            task_id, getattr(_o, "RUN_TIMESTAMP", None), getattr(_o, "RUN_STAGES", ())
        )
        if junit_path:
            print(f"JUnit XML: {junit_path}")
    except Exception as e:
        print(f"JUnit XML generation failed: {e}")

    try:
        from qikly.agent_api.usage import USAGE, write_record

        print(USAGE.summary())
        for line in USAGE.breakdown():
            print(line)
        # On disk as well as on screen. Each task runs in its own process, so
        # the printed line is the only record a parent would otherwise have,
        # and by then it is text rather than numbers.
        write_record(task_id)
    except Exception:
        pass

    if failed:
        sys.exit(1)

    from qikly.pass_note import PASS_NOTE

    print("All tests passed.")
    print(PASS_NOTE)
    _say_where_the_new_tests_are(task_id)


def _say_where_the_new_tests_are(task_id):
    """
    After a green run on the user's own code: where the suite is, and the
    free command that says what it is worth.

    A new user's first question after a green run was where the suite was,
    and the run never said. Only for a task that tests code the user already
    has (`seed.implementation`): for a bundled or `--fresh` task there is no
    "your code", and in a demo the command would be typed from a directory
    that holds no run.
    """
    try:
        from qikly.orchestrator.orchestrator import load_seed_spec

        implementation, _ = load_seed_spec(task_id)
    except Exception:
        return
    if not implementation or inside_a_demo(os.getcwd()):
        return
    from qikly.mutation_score import TEST_ROOT

    print(f"Your new tests: {os.path.abspath(os.path.join(TEST_ROOT, task_id))}")
    print(
        "  They add to any tests you already have. The integration and "
        "system tests cover what your acceptance criteria name, the unit "
        "tests are written from the code, and all of them import qikly's "
        "copy of your code under outputs/agent_src/."
    )
    print(
        f"  See how many planted faults the integration and system tests "
        f"catch, free:  qikly --score-suite --tasks {task_id}"
    )


def _demo_root(where=None):
    r"""
    A fresh <somewhere>/demo/throwaway_<timestamp>/ for this run, and where that is.

    Default is the directory you invoked from, NOT the resolved project root.
    Those differ exactly when you are standing outside a project, which is the
    common case for a demo: `cd C:\Temp\scratch && qikly --demo` used to write
    into the qikly checkout instead, because the root resolver walks up looking
    for inputs_private/ and falls back to the source tree. `--init` had the
    same bug and was fixed the same way.

    Nothing here needs a project root anyway. The demo runs on a bundled task
    whose inputs travel inside the package, and it hands the child its own
    QIKLY_PROJECT_ROOT pointing at this directory.

    `--demo-dir` overrides it. A relative path is taken from where you are
    standing, for the same reason.
    """
    base = INVOKED_FROM
    if where:
        base = where if os.path.isabs(where) else os.path.join(INVOKED_FROM, where)
        return os.path.join(os.path.abspath(base), datetime.now().strftime("%Y%m%d_%H%M%S"))
    return os.path.join(base, DEMO_DIR, DEMO_PREFIX + datetime.now().strftime("%Y%m%d_%H%M%S"))


class _Tee:
    """
    Write to the terminal and the demo's console log at the same time.

    The demo's console output is the thing a first-time reader actually
    watches, and until now it was the one artifact the run did not keep:
    the record, reports and per-stage summaries were all on disk, but
    what scrolled past was gone. That is the part someone pastes into an
    issue, a README, or a post.
    """

    def __init__(self, stream, handle):
        self._stream = stream
        self._handle = handle

    def write(self, data):
        self._stream.write(data)
        self._handle.write(data)
        return len(data)

    def flush(self):
        self._stream.flush()
        self._handle.flush()


def _demo_facts(demo_root, task_id):
    """
    Gather what went in and what came out, for the demo's closing summary.
    Best-effort by design: every lookup is guarded, because a missing file
    should cost a line of the summary, never the run's real exit status.
    """
    import glob
    import json

    f = {
        "reqs": None,
        "crits": None,
        "spec": None,
        "fixtures": [],
        "impl": [],
        "impl_lines": 0,
        "suites": {},
        "log": None,
        "events": 0,
        "patches": 0,
        "reports": [],
        "calls": 0,
    }

    try:
        import yaml
        from qikly.agent_api.agent_interface import task_config_path

        f["spec"] = task_config_path(task_id)
        with open(f["spec"], encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
        f["reqs"] = len(cfg.get("requirements") or [])
        f["crits"] = len(cfg.get("acceptance_criteria") or [])
    except Exception:
        pass

    out = os.path.join(demo_root, "outputs")
    f["fixtures"] = sorted(
        glob.glob(os.path.join(demo_root, "inputs_private", "data", task_id, "*"))
    )

    # .orig files are GNU patch's backups, not written work.
    for p in sorted(glob.glob(os.path.join(out, "agent_src", "code", task_id, "*.py"))):
        f["impl"].append(p)
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                f["impl_lines"] += sum(1 for _ in fh)
        except Exception:
            pass

    f["patches"] = len(glob.glob(os.path.join(out, "logs", "patches", task_id, "*", "*.diff")))
    f["reports"] = sorted(glob.glob(os.path.join(out, "reports", "*", "*.html")))

    logs = sorted(glob.glob(os.path.join(out, "logs", f"transactions_{task_id}_*.jsonl")))
    if logs:
        f["log"] = logs[-1]
        last_total = {}
        try:
            with open(f["log"], encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip().startswith("{"):
                        continue
                    e = json.loads(line)
                    f["events"] += 1
                    a = e.get("action")
                    if a in ("agent_fix_requested", "agent_patch_requested", "tests_generated"):
                        f["calls"] += 1
                    if (
                        a == "test_run"
                        and not e.get("is_regression_check")
                        and not e.get("is_bootstrap")
                    ):
                        total = (e.get("counts") or {}).get("total")
                        if total:
                            last_total[e.get("stage")] = total
        except Exception:
            pass
        f["suites"] = last_total
    return f


# Convergence rates from the 427-run sweep of 14 August 2026, on
# gemini-3.5-flash-lite. HISTORICAL ONLY: nothing reads this any more.
#
# These numbers are sound, and were doubted for half a day. A re-measurement on
# 30 August returned 30% for CALC_TAX against the 91% here, which looked like a
# hosted model changing silently under a stable name. It was not. A local
# settings override, test_generation.criteria_per_batch = 4, had been left on
# from an experiment; it triples the generated suite sizes, so every run was
# clearing a bar three times the height. With it off, the same sweep returned
# 90% for CALC_TAX and 63% on average against this table's 59%, with 9 of 10
# tasks inside their intervals.
#
# The lesson stands even though the drift did not: a stored rate is a claim
# about a configuration as much as about a tool, and this table could not say
# which configuration it came from. The demo now explains that instead of
# printing a number.
_MEASURED_RATES_2026_08_14 = {
    "CALC_TAX": 91,
    "CALC_DISCOUNT": 79,
    "ETL_EMAIL": 72,
    "MERGE_SALES": 72,
    "CALC_CALENDAR": 63,
    "ETL_ADDRESS": 60,
    "AGG_RUNLOG": 51,
    "ETL_NAME_SPLIT": 37,
    "MERGE_STOCK": 33,
    "MERGE_CONTACTS": 32,
}


def _print_demo_note(task_ids, converged):
    """
    What the reader just watched, and what it does and does not prove.

    Without this the demo is a wall of passing tests, which is the least
    interesting reading of it: the point is not that tests passed, it is
    that they were written from a standard the code's author never saw.
    """
    print()
    print("  WHAT THIS DEMONSTRATED")
    print("    Every failure above was real. The coding agent had to infer the")
    print("    rule it had broken from the failing test, its source and its")
    print("    error, having never been shown the acceptance criteria, as the")
    print("    header at the top set out.")
    print()
    print("    The record holds the whole loop: a first run against no code at")
    print("    all, each stage cleared in order, a FIX (the reasoning) and a")
    print("    PATCH (the diff) per failure, and earlier stages re-run whenever")
    print("    a later one changed the code.")

    if not converged:
        print()
        print("    This run stopped without converging, and nothing shipped: non-zero")
        print("    exit, the blocking tests named, the full record kept. There is no")
        print("    path by which it reports success on code its own tests reject.")

    print()
    print("    One run is an artifact, not a rate, and a rate belongs to a model")
    print("    and a configuration as much as to a tool. Measure your own with")
    print("    `run_all --repeat N`; every run summary records the settings that")
    print("    produced it.")


def _print_demo_facts(demo_root, task_id, elapsed):
    """The INPUTS/OUTPUTS block. One input, three outputs, and what each cost."""
    f = _demo_facts(demo_root, task_id)

    def rel(p):
        return os.path.relpath(p, demo_root) if p and p.startswith(demo_root) else p

    spec_note = ""
    if f["reqs"] is not None:
        spec_note = f"{f['reqs']} requirements, {f['crits']} acceptance criteria"

    print("  INPUTS")
    # Which build produced everything below. A demo transcript outlives the
    # session it came from, and without this line the only way to tell which
    # version wrote a given report is to find the console log and grep it.
    # That came up on 0.4.9, when a shell prompt naming an old venv made a
    # correct run look like it had used the wrong build.
    from qikly import __version__ as _qikly_version

    print(f"    Code version   qikly {_qikly_version}")
    print(f"    Spec           {task_id}.yaml   {spec_note}")
    if f["spec"]:
        print(f"                   {f['spec']}")
    print(
        f"    Fixture data   {len(f['fixtures'])} file(s)   "
        f"{os.path.join('inputs_private', 'data', task_id)}"
    )
    model = os.environ.get("LLM_MODEL")
    if not model:
        try:
            from qikly.agent_api.providers.router import _PROVIDERS, _resolve_provider_name
            import importlib

            mod = importlib.import_module(_PROVIDERS[_resolve_provider_name()][0])
            model = getattr(mod, "DEFAULT_MODEL", "<provider default>")
        except Exception:
            model = "<provider default>"
    print(f"    Model          {model}   seed {os.environ.get('AGENT_SEED', HARDCODED_SEED)}")
    print()

    print("  OUTPUTS")
    if f["impl"]:
        names = ", ".join(os.path.basename(p) for p in f["impl"])
        print(f"    Implementation {names}   {f['impl_lines']} lines")
        print(f"                   {rel(os.path.dirname(f['impl'][0]))}")
    if f["suites"]:
        counts = ", ".join(f"{k} {v}" for k, v in f["suites"].items())
        print(f"    Test suites    {counts} tests, none written by hand")
        print(f"                   {os.path.join('outputs', 'tests', task_id)}")
    trail = (
        f"{f['events']} logged events, {f['patches']} patch(es), {len(f['reports'])} HTML report(s)"
    )
    print(f"    Audit trail    {trail}")
    if f["log"]:
        print(f"                   {rel(f['log'])}")
    for r in f["reports"]:
        print(f"                   {rel(r)}")
    print()
    # No model-call count here. This block used to print one derived from the
    # transaction log, which counts three specific actions and therefore
    # undercounts: a real run showed "16 model calls" directly above a usage
    # line saying 29. The usage counter counts every call the providers
    # actually made, so it is the only one that gets to report the number.
    print(f"  {elapsed:.0f}s wall clock, everything under {demo_root}")

    # Where the reader is actually standing when they decide what to do next,
    # and the moment one of them started building a real project inside this
    # folder. "Throwaway" appeared only as an adjective in the help text, which
    # nobody rereads after watching a run work.
    print()
    print("  THAT DIRECTORY IS A SCRATCH COPY")
    print("    Nothing in it is yours and nothing outside it was touched.")
    print("    Delete the whole folder when you are done with it.")
    print("    To start a project of your own, go somewhere else first:")
    print("      cd ~/my-project")
    print("      qikly --example      # a finished task, data and all")


def _run_demo(task_ids: list[str], where: str | None = None) -> int:
    """
    Run the demo in its own throwaway project directory, so a first run
    writes nothing into the tree the reader just cloned or installed into.

    Everything lands under <project>/demo/throwaway_<timestamp>/: its own outputs/,
    its own inputs_private/ fixtures, its own logs and reports. Delete the
    folder and the demo never happened.

    This re-executes the CLI as a subprocess rather than relocating in
    place, because chdir_to_project_root() runs at *import* time (see the
    module-scope PROJECT_ROOT above) -- by the time argv is parsed the
    working directory is already chosen, and every path constant in
    orchestrator.py is relative to it. A child process with QIKLY_PROJECT_ROOT
    preset resolves the root once, correctly, on its own import.
    """
    stamp()
    demo_root = _demo_root(where)
    os.makedirs(demo_root, exist_ok=True)

    # So the directory can say what it is later. Without this, a folder made
    # by `--demo-dir` is indistinguishable from a real project, and the guard
    # that stops someone building their own work inside a disposable copy
    # could not see it.
    try:
        with open(
            os.path.join(demo_root, DEMO_MARKER), "w", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(
                "This directory is a qikly demo. Everything in it is a "
                "throwaway copy\nand nothing in it is yours: delete the whole "
                "folder when you are done.\n"
                "Start your own project somewhere else, with `qikly "
                "--example`.\n"
            )
    except OSError as exc:
        # A marker is a convenience. Failing to write one must never stop a
        # demo that is otherwise fine. But it must not fail in silence either:
        # without it, a --demo-dir directory has no `demo` component to match
        # on and the guard that stops someone building here cannot see it, so
        # the bug this marker fixes is quietly back.
        print(
            f"  note: could not mark this directory as a demo ({exc}). "
            f"Nothing is broken, but qikly will not recognise it as "
            f"disposable later, so delete it yourself when you are done.",
            file=sys.stderr,
        )

    # Same reasoning as run_all.py's _subprocess_env(): `-m` in a child needs
    # the package's parent on PYTHONPATH, or a src-layout clone fails to
    # import what the parent process imported fine.
    import qikly

    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(qikly.__file__)))
    env = {**os.environ, ENV_VAR: demo_root}
    env["PYTHONPATH"] = os.pathsep.join(
        [pkg_parent] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
    )

    # Alongside the run's other logs, and stamped like them, rather than
    # loose in the demo root. The stamp is the demo root's own, which is
    # fixed before the child picks its run timestamp a second or two later.
    log_dir = os.path.join(demo_root, "outputs", "logs")
    os.makedirs(log_dir, exist_ok=True)
    console_log = os.path.join(log_dir, f"demo_console_{os.path.basename(demo_root)}.log")
    handle = open(console_log, "w", encoding="utf-8")
    stack = contextlib.ExitStack()
    stack.enter_context(handle)
    stack.enter_context(contextlib.redirect_stdout(_Tee(sys.stdout, handle)))
    with stack:
        return _demo_body(task_ids, demo_root, env, console_log)


def _demo_body(task_ids, demo_root, env, console_log):
    """The demo's own output, with stdout already teed to the console log."""
    print()
    print("=" * 72)
    print(f"  qikly demo: {', '.join(task_ids)}")
    print("=" * 72)
    print()
    # Separated from INPUTS on purpose. Where the demo writes is a fact about
    # the demo, not an input to the task, and the reassurance that nothing
    # outside it is touched is the first thing a cautious reader looks for.
    print("  DEMO FILES")
    print(f"    Location       {demo_root}")
    print("    Scope          nothing outside that folder is touched")
    print("    To undo        delete that folder")
    print()

    # Before the run, not after. Someone watching a demo has one question
    # underneath all the others: what makes this different from an agent
    # writing its own tests? Answering it first, from the real prompt
    # builders and with no model call, means everything that follows is read
    # in the right frame. It takes a fraction of a second and costs nothing.
    try:
        from qikly.explain import build, render

        print(render(build(task_ids[0])))
        print()
    except Exception:
        # A demo must never fail because an explanation could not be built.
        pass

    # Unbuffered, because reading the child through a pipe turns its stdout
    # from a TTY into a block-buffered stream -- without this the whole run
    # appears at once when it finishes, and watching it happen is the point.
    env["PYTHONUNBUFFERED"] = "1"
    # The parent invocation already checked, so keep the child quiet.
    env["QIKLY_NO_VERSION_CHECK"] = "1"
    env["QIKLY_QUIET_BANNER"] = "1"

    started = time.monotonic()
    proc = subprocess.Popen(
        [sys.executable, "-m", "qikly.cli", "--tasks", ",".join(task_ids)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None  # stdout=PIPE above
    for line in proc.stdout:
        print(line, end="")
    returncode = proc.wait()
    elapsed = time.monotonic() - started

    # Three outcomes, not two. A run that never started (bad key, exhausted
    # quota, no network) leaves no transaction log, and telling that user
    # their run "did not converge inside the retry budget" points them at a
    # log that does not exist and a problem they do not have.
    log_dir = os.path.join(demo_root, "outputs", "logs")
    ran = os.path.isdir(log_dir) and any(
        n.startswith("transactions_") and n.endswith(".jsonl") for n in os.listdir(log_dir)
    )

    print()
    print("=" * 72)
    if returncode == 0:
        print(f"  Converged in {elapsed:.0f}s. Passes every test in every stage.")
    elif ran:
        print(f"  Stopped after {elapsed:.0f}s without converging, which the tool reports")
        print("  rather than hides. The record names exactly what blocked it.")
    else:
        print("  The run never started, so this is a setup problem rather than a")
        print("  result. The error above says which one. Nothing was measured.")
        print()
        print(f"  Remove this empty demo directory: {demo_root}")
        print("=" * 72)
        return returncode
    # Explanation first, then the artefacts. A reader who does not yet know
    # what the loop was doing cannot tell which parts of a file listing
    # matter, so the "why" has to arrive before the "where".
    try:
        _print_demo_note(task_ids, returncode == 0)
    except Exception:
        pass  # cosmetic; never let it change what the demo reports

    print()
    try:
        # Every task, not just the first: --demo --tasks A,B runs both, and
        # summarising only A would quietly under-report half the run.
        for i, task_id in enumerate(task_ids):
            if i:
                print()
            if len(task_ids) > 1:
                print(f"  --- {task_id} ---")
            _print_demo_facts(demo_root, task_id, elapsed)
    except Exception as e:
        # Never let a cosmetic summary change what the demo reports.
        print(f"  (summary unavailable: {type(e).__name__}: {e})")
        print(f"  Everything is under {demo_root}")
    # What it cost, read back from the records the child processes wrote inside
    # the demo directory. The child printed its own totals as it went, but a
    # demo that spawns the run cannot add up lines it has already streamed
    # past, and "what did that cost me" is the first question anyone asks
    # after watching one.
    try:
        from qikly.agent_api.usage import read_records

        spent = read_records(demo_root)
        print()
        print(f"  {spent.summary()}")
        for line in spent.breakdown():
            print(" " + line)
        if spent.calls:
            print("  The money is an estimate from a static price table, not a bill.")
    except Exception:
        pass

    print()
    print(f"  This console output is saved to {os.path.relpath(console_log, demo_root)}")
    print("=" * 72)
    return returncode


def _parse_args():
    parser = argparse.ArgumentParser(
        description="Run one or more qikly tasks, each in its own process."
    )
    # The first thing anyone types against an unfamiliar CLI, and the first
    # thing a bug report needs. Reads the installed package rather than a
    # literal, so it cannot drift from what pip actually put on disk.
    import qikly as _qikly
    from qikly import __version__

    # The version alone answered the wrong question. Every confusing session
    # so far, a flag reported as unrecognised, a test suite exercising the
    # released package instead of the branch, an MCP server that would not
    # start, came down to which qikly was on PATH and which Python was
    # running it, and the number on its own cannot tell you that. A second
    # install shadowing the one you are editing looks identical until you
    # print the path.
    class _Version(argparse.Action):
        # argparse's own "version" action sends its text through the help
        # formatter, which reflows it onto one line. These three facts are
        # only readable stacked, so this prints them itself.
        def __init__(self, option_strings, dest, **kwargs):
            super().__init__(option_strings, dest, nargs=0, **kwargs)

        def __call__(self, parser, namespace, values, option_string=None):
            if any(
                arg.startswith("--check-t") and "--check-tests".startswith(arg.partition("=")[0])
                for arg in sys.argv[1:]
            ):
                parser.error("--check-tests cannot be combined with --version")
            if any(
                arg.startswith("--au") and "--audit".startswith(arg.partition("=")[0])
                for arg in sys.argv[1:]
            ):
                parser.error("--audit cannot be combined with --version")
            print("qikly %s" % __version__)
            print("  package  %s" % os.path.dirname(os.path.abspath(_qikly.__file__)))
            print("  python   %s" % sys.executable)
            parser.exit()

    parser.add_argument(
        "--version",
        action=_Version,
        help="Print the version, the package directory it was imported from, "
        "and the Python running it.",
    )
    parser.add_argument(
        "--tasks",
        default=None,
        help="Step 3: run the task for a module or folder --scaffold wrote, such "
        "as --tasks pricing.py, or comma-separated task ids (default: every "
        "task found in config/tasks/, bundled or private). Needs an API key.",
    )
    parser.add_argument(
        "--generate-criteria",
        action="store_true",
        help="For any task with no acceptance_criteria yet, generate a one-shot first draft "
        "from requirements alone and write it into that task's config file before running. "
        "Explicit opt-in only -- without this flag, such a task just runs with a warning "
        "(see docs/TASK_FILE_REFERENCE.md#auto-generating-acceptance-criteria). Never touches a task that "
        "already has acceptance_criteria.",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="STARTING POINT 1 of 4, for your own code with a blank form. "
        "Create the inputs_private/ layout and a commented starter task in the "
        "current directory, then stop. A fresh install has nowhere to put a task "
        "until this has been run. Never overwrites an existing file. See also "
        "--example (the same layout, form already filled in), --scaffold (a task "
        "written from a module you already have) and --demo (watch one run, "
        "change nothing).",
    )
    parser.add_argument(
        "--example",
        action="store_true",
        help="STARTING POINT 2 of 4, and the one to pick first. Copy a finished "
        "worked example into the project, at the paths its task files name, "
        "creating the inputs_private/ layout first if it is not there yet. "
        "Lays down my_metrics.py, its two task files, and sample data, so "
        "`qikly --tasks MY_METRICS_VERIFY` runs end to end without you writing "
        "anything first. This is --init's layout with the form already filled "
        "in. It is not the --scaffold command, which is a different thing. "
        "Never overwrites.",
    )
    parser.add_argument(
        "--install-skill",
        nargs="?",
        const="auto",
        choices=["auto", "claude", "agents", "cursor", "gemini", "copilot", "all"],
        metavar="AGENT",
        help="Copy qikly's agent Skill into the directory you are standing in, "
        "so a coding agent knows when to reach for qikly and how to split "
        "a spec into the half it reads and the half it must not. With no "
        "argument it writes wherever this project already shows an agent "
        "in use (.claude/, .agents/, .cursor/, .gemini/, or Copilot "
        "instructions under .github/), and falls back "
        "to .claude/ plus the cross-agent .agents/ path when there is no "
        "sign of one. Name a host to override that, or 'all' for every "
        "path. A Skill is instructions, not enforcement, and the "
        "withholding is enforced by the tool either way. Existing files "
        "are left alone unless you pass --force.",
    )
    parser.add_argument(
        "--score-suite",
        action="store_true",
        help="Plant one deliberate fault at a time in the code a run produced, "
        "re-run the suite against each, and report how many it caught. A "
        "suite that tests nothing passes everything, and this is the "
        "difference. No model calls and nothing of yours is modified: "
        "mutants are written to a temporary copy. Read the score beside "
        "the reachability warning the report prints above it.",
    )
    parser.add_argument(
        "--score",
        "--score-code",
        dest="score_code",
        metavar="PATH",
        default=None,
        help="Score your tests: the module or package to plant faults in, one "
        "at a time, to see which ones your tests notice. (--score-code is "
        "the older name.) "
        "plant faults in. Without --with-tests it finds the test files "
        "that import it, searched from the project root. Absolute, or relative to "
        "where you run the command, not to the project root. Needs no "
        "task file and no "
        "run: point it at code and tests you already have, and it reports "
        "what your tests would not have noticed. Free, no model call, and "
        "nothing of yours is modified.",
    )
    parser.add_argument(
        "--with-tests",
        "--score-tests",
        dest="score_tests",
        metavar="PATH",
        default=None,
        help="The suite to run against those planted faults: a test file or a "
        "directory of them, absolute or relative the same way. Goes with "
        "--score, and names the tests instead of letting "
        "them be found.",
    )
    parser.add_argument(
        "--score-mutants",
        type=int,
        default=None,
        help="How many faults --score-suite plants (default 12). Each one is a "
        "full run of your suite, so this is the time it takes.",
    )
    parser.add_argument(
        "--score-kinds",
        default=None,
        metavar="KINDS",
        help="With --score: also plant these kinds of fault, as a comma-separated "
        "list of arguments (a call made without one of its arguments), none (a "
        "value replaced by None), strings (a string's text changed) and loops (a "
        "break swapped for a continue, or the reverse), or all. "
        "Off by default, so scores stay comparable with earlier ones; the "
        "report says when they are on.",
    )
    parser.add_argument(
        "--extra-faults",
        action="append",
        metavar="FILE",
        help="With --score: also plant the faults listed in FILE, written by "
        "you or your coding agent, one JSON object per line with file, "
        "original (text found exactly once), replacement and why. They are "
        "scored apart from the built-in faults, and --max-missed N does not "
        "count them. qikly calls no model for this. The replacements are code "
        "that gets run, so read a file you did not write. With --changed-since, "
        "the original must span a changed line. --json lists these faults under extra.",
    )
    parser.add_argument(
        "--score-exhaustive",
        action="store_true",
        help="With --score: plant every fault qikly can find in the code, "
        "with no cap and no smaller sample for a slow suite. It says how long "
        "that will take first. Not with --score-mutants.",
    )
    parser.add_argument(
        "--score-seed",
        type=int,
        default=None,
        help="Which faults --score-suite plants, as a seed. The same seed "
        "plants the same sample, so a score can be compared with the one "
        "you took before you changed the suite.",
    )
    parser.add_argument(
        "--score-coverage",
        action="store_true",
        help="Experimental. With --score or --score-suite, run the untouched suite once more with "
        "coverage.py to show which tests were active when the original lines ran. Never skips tests.",
    )
    parser.add_argument(
        "--score-recheck",
        action="store_true",
        help="With --score: run the tests a second time for every fault they "
        "caught by failing a test, with the same fault still planted. A "
        "catch that does not repeat (a test failed once and then passed) is "
        "left out of the caught count, not listed as missed, and counted as "
        "missed in the limit on what the tests miss. It adds up to two more "
        "runs of the tests for each caught fault (about twice the time when "
        "every fault is caught), and faults you supply with --extra-faults "
        "are not rechecked. Not repeating can also mean a real "
        "fault that only shows sometimes.",
    )
    parser.add_argument(
        "--score-workers",
        type=int,
        default=None,
        metavar="N",
        help="How many planted faults --score and --score-suite run at once, "
        "each in its own copy of your code (default 4, or fewer on a "
        "machine with fewer processors). 1 plants one at a time. For a "
        "given number of faults, the same seed gives the same faults and "
        "verdicts whatever the worker count; without --score-mutants a slow "
        "suite may be given a smaller sample, and more workers can afford "
        "a larger one. If "
        "your tests fail with several copies running at once but pass "
        "alone, it falls back to one at a time and says so.",
    )
    parser.add_argument(
        "--changed-since",
        metavar="REF",
        default=None,
        help="With --score: plant faults only on the lines changed since this "
        "branch left REF (a branch, tag or commit, such as origin/main), "
        "including work not yet committed. Every fault on those lines is "
        "planted, up to 150. For pull requests; needs git and the history "
        "back to where the branch started.",
    )

    def missed_limit(value):
        if value == "extra=0":
            return None, True
        number = value.removesuffix(",extra=0")
        try:
            limit = int(number)
        except ValueError:
            raise argparse.ArgumentTypeError("use N, extra=0 or N,extra=0") from None
        if limit < 0:
            raise argparse.ArgumentTypeError("N must be a whole number of 0 or more")
        return limit, number != value

    parser.add_argument(
        "--max-missed",
        type=missed_limit,
        action="append",
        metavar="LIMIT",
        help="With --score, exit 3 above N built-in misses. Use extra=0 to score "
        "only --extra-faults FILE and require a previously passing test to fail "
        "for every fault. Use N,extra=0 to check both limits. Some faults cannot "
        "be caught by any test, so start without a limit.",
    )
    parser.add_argument(
        "--bad-inputs",
        nargs="*",
        default=None,
        metavar="KEY=VALUE | CONFIG",
        help="Break valid inputs in small mechanical ways (insert, replace, "
        "delete or duplicate something) and report which broken inputs "
        "your code still accepts. Give key=value words, as in "
        "target=parser:parse seeds=samples/ (optionally also "
        "reference=, reject=, after=, catalog=, timeout=), or the path "
        "of a YAML config file with the same keys; qikly --bad-inputs on "
        "its own lists them. Accepting a broken input is not a bug by "
        "itself, so nothing is called a candidate unless you also give "
        "a reference implementation and it rejects the input. Free, no "
        "model call, and nothing of yours is modified.",
    )
    parser.add_argument(
        "--find-candidates",
        nargs="*",
        default=None,
        metavar="[PROJECT] [KEY=VALUE | CONFIG]",
        help="One report from your project's own pytest run and from --bad-inputs, "
        "with the candidates grouped by the kind of edit. Optionally start with "
        "the project folder (default: the current folder); any other words are "
        "the same key=value words or config file that --bad-inputs takes, with "
        "relative paths read from the project folder, and without them only "
        "pytest runs. Two more keys are for the pytest run: pytest_timeout=SECONDS "
        "limits the whole run (default 900; timeout= is the limit for one edited "
        'input) and pytest_args="..." adds arguments, such as '
        'pytest_args="tests/unit -k parse". The words are checked, and the seeds '
        "run through your code and the reference, before pytest starts. "
        "Reports candidates, never bugs, and the "
        "exit code says whether the run worked (0), a run failed (1) or the "
        "words were wrong (2), never what it found. Free, no model call, and "
        "nothing of yours is modified beyond what your own tests do.",
    )
    parser.add_argument(
        "--audit",
        action="append",
        nargs="*",
        default=None,
        metavar="[PROJECT] [KEY=VALUE]",
        help="List static candidates for security review in a Python project "
        "(default: current folder). Use sink=ID to filter and --json for structured output. "
        "The built-in scan skips symlinked .py files and does not track objects "
        "through assignments or context managers (with ... as). "
        "Bandit is optional. Semgrep needs local .semgrep.yml rules. No model calls. "
        "Use output=faults instead of --json to export proposed changes as JSONL "
        "without modifying the project. Review before using --score PATH --extra-faults FILE. "
        "Scoring runs project code with your permissions. Relative paths use the working "
        "directory at the call and network clients may still contact configured proxies. "
        "Exit 0 for success, 1 if no files could be parsed or the requested fault export "
        "is empty, 2 for usage errors.",
    )
    parser.add_argument(
        "--propose-fixtures",
        action="store_true",
        help="For each acceptance criterion, ask whether any row in your input "
        "data reaches it, and propose a row for the ones nothing reaches. "
        "A criterion no row can trigger produces a test that passes "
        "whatever the code does. Writes a proposal file for you to read "
        "and copy from; never edits your fixtures. Qikly makes a separate "
        "provider API call per task that may cost money.",
    )
    parser.add_argument(
        "--check-tests",
        action="append",
        nargs="*",
        metavar=("FILE|KEY=VALUE", "WORD"),
        help="Check a pytest .py or .py.txt test file without running it, with advisory type "
        "hints if ty is installed. Add case=ID for each case to collect a trusted .py file with "
        "pytest in a temporary copy. Use plugins=NAME,NAME for explicit plugins. Collection runs "
        "project code with your permissions and reports IDs as JSON. "
        "Or replay a pytest control and trigger on two checkouts: give "
        "base=DIR patch=DIR module=NAME control=NODEID trigger=NODEID, or one .yaml, .yml "
        "or .json config file. The first word decides: a .yaml, .yml or .json name is a "
        "config, an existing file is a test file, a word such as base=DIR starts a replay, "
        "and anything else is read as a test file. "
        "Use base=commit:SHA patch=commit:SHA for two full commit IDs in the current "
        "repository. "
        "A config can choose the Python interpreter and pytest plugins, so write your own "
        "and never use one from the checkout under review. "
        "The replay runs trusted code from both checkouts in temporary copies with your "
        "permissions and a filtered environment, and prints JSON evidence. No model calls.",
    )
    parser.add_argument(
        "--propose-unit-tests",
        action="store_true",
        help="Use --tasks to select one scaffolded task by ID, module or folder. "
        "Qikly sends your task and source to the configured provider using "
        "its API key. These separate API calls may cost money. "
        "Writes pytest drafts for review without running them.",
    )
    parser.add_argument(
        "--scaffold",
        metavar="FILE",
        default=None,
        help="Step 2, for code you already have: a Python file, or a folder "
        "for one task file per module. Writes the task file with "
        "everything it can read from the code filled in, rows for the "
        "data file from your tests, and the questions your --score run "
        "raised under acceptance_criteria, each with what your code does "
        "there now, found by running it, for you to answer. Then run "
        "qikly --tasks with the same path. (Not the questions with "
        "--fresh or --from-doc.)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="With --scaffold: write a task that produces a fresh implementation of the "
        "file's interface, instead of the default task that tests the code you "
        "already have.",
    )
    parser.add_argument(
        "--task-id",
        default=None,
        help="task_id for --scaffold and --criteria-from. Defaults, for --scaffold, "
        "to the file's name upper-cased.",
    )
    parser.add_argument(
        "--criteria-from",
        metavar="FILE",
        default=None,
        help="Read acceptance criteria out of a ticket, markdown file or .feature "
        "file and print them as YAML. Bullet lists, a headed 'Acceptance "
        "Criteria' section, and Gherkin scenarios are all understood. With "
        "--task-id, writes them into that task instead, refusing if it already "
        "has criteria. Copying a ticket into a file is the whole integration: "
        "there is no API token and no vendor involved.",
    )
    parser.add_argument(
        "--criteria-from-jira",
        metavar="ISSUE",
        default=None,
        help="Read acceptance criteria from a Jira issue, e.g. PROJ-412. Needs "
        "JIRA_BASE_URL, JIRA_EMAIL and JIRA_API_TOKEN. Looks for a field named "
        "something like 'Acceptance Criteria', then falls back to the issue "
        "description, through the same parser --criteria-from uses. Same "
        "--task-id behaviour: prints unless you name a task.",
    )
    parser.add_argument(
        "--pr-comment",
        action="store_true",
        help="Print the most recent run(s) as markdown for a pull request comment: "
        "whether each task converged, where it stopped, and the model and "
        "settings behind it. Reads summaries already on disk, so no model call.",
    )
    parser.add_argument(
        "--artifacts-url",
        metavar="URL",
        default=None,
        help="Link included in --pr-comment output, for the run's uploaded artifacts.",
    )
    parser.add_argument(
        "--compare-criteria",
        metavar="TASK",
        default=None,
        help="Draft acceptance criteria from this task's requirements alone, then "
        "report them against the criteria you already wrote, treating yours as "
        "ground truth. Says what a generated bar would have missed. Two model "
        "calls; your task file is never modified.",
    )
    parser.add_argument(
        "--trends",
        action="store_true",
        help="Convergence per task over time, from the run summaries already on "
        "disk. No model call. Each period names the model and settings behind "
        "it, and a period where those changed is marked, because a rate that "
        "moved when the configuration moved is not a trend.",
    )
    parser.add_argument(
        "--by",
        default=None,
        choices=("day", "week", "month"),
        help="Period for --trends. Default day.",
    )
    parser.add_argument(
        "--compare-prompts",
        metavar="TASK",
        default=None,
        help="Did editing a prompt help? Groups this task's run summaries by "
        "the prompts that produced them and prints both arms. No model "
        "call and nothing written. Add --repeats N to run N more of each "
        "arm first, alternating, which does spend a model budget. Counts "
        "and ranges only: a run is an artifact, not a rate.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        metavar="N",
        help="The seed for the model calls of --scaffold, --tasks, --demo, "
        "--propose-fixtures, --propose-unit-tests and --compare-criteria "
        "(default 42, or AGENT_SEED). On Gemini and OpenAI the same seed tends "
        "to write the same tests, and another seed writes different ones; "
        "Anthropic ignores it.",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        metavar="N",
        help="With --compare-prompts, run N of each arm before reporting. "
        "Each is a full run, so this costs minutes to hours apiece.",
    )
    parser.add_argument(
        "--explain",
        metavar="TASK",
        default=None,
        # A task id, or the module or folder --scaffold was given.
        help="Print what test generation sees and what the coding agent sees for "
        "one task, and the difference between them, then stop. No model call "
        "and no API key: it builds the same prompts a run builds and shows "
        "them, so the central claim can be read rather than trusted.",
    )
    parser.add_argument(
        "--html",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help="With --explain, also write the two views side by side as one "
        "self-contained HTML page to share or screenshot. Defaults to "
        "qikly_explain_<TASK>.html where you ran the command.",
    )
    parser.add_argument(
        # Takes the module or folder --scaffold was given, or nothing and
        # --tasks: `qikly --validate pricing.py` is what step 2 says to run.
        "--validate",
        nargs="?",
        const=True,
        default=False,
        metavar="PATH",
        help="Check every task file offline and stop: valid YAML, required sections, "
        "acceptance_criteria a list rather than one long string, fixture paths "
        "that resolve, and criteria that name values instead of adjectives. "
        "Free, so it suits a pre-commit hook.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the result as one JSON object on stdout instead of prose. Works "
        "with --explain, --validate, and a normal run. Human output moves to "
        "stderr, so stdout stays parseable. With --audit it prints the audit report.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate every patch and apply none of them. The run cannot converge, "
        "which is the point: you get the complete set of changes the agent "
        "would have made, as diffs under outputs/logs/patches/, to read at "
        "your own pace. With --install-mcp it means the same thing for a "
        "different job: show the plan and write nothing.",
    )
    parser.add_argument(
        "--review-patches",
        action="store_true",
        help="Print each patch and wait for y/N before applying it. Anything other "
        "than a clear yes is a rejection, so an unattended run declines "
        "everything rather than assuming consent.",
    )
    parser.add_argument(
        "--from-doc",
        metavar="DOC",
        help="Build a task file from a document plus the code it describes. "
        "Use with --scaffold: the acceptance criteria come from DOC (a "
        "markdown page, a ticket export or a .feature file) and the "
        "interface comes from the module. requirements are still left for "
        "you, on purpose: the coding agent reads them, and a feature page "
        "usually restates its own criteria in the prose above them.",
    )
    parser.add_argument(
        "--mcp-config",
        nargs="?",
        const="vscode",
        choices=["vscode", "claude"],
        metavar="HOST",
        help="Print an MCP server config that works on this machine, for pasting. "
        "It names the full path of the Python that has qikly and the folder "
        "you run it from as the project, which fixes both ways the one-click "
        "install fails on Windows: qikly-mcp not on PATH, and the editor "
        "starting the server in the wrong folder. HOST is vscode (the "
        "default, for .vscode/mcp.json) or claude (the mcpServers shape used "
        "by Claude Code, Cursor and most other hosts). Run it as "
        "`python -m qikly --mcp-config` if the qikly command itself is not "
        "found. It only prints; nothing is written.",
    )
    parser.add_argument(
        "--install-mcp",
        nargs="?",
        const="all",
        choices=["all", "vscode", "claude", "cursor"],
        metavar="HOST",
        help="Register the qikly MCP server with the hosts found in this project, "
        "instead of printing a block to paste. It writes project-local files "
        "only, .mcp.json for Claude Code, .vscode/mcp.json for VS Code and "
        ".cursor/mcp.json for Cursor, "
        "never your global config, and it merges rather than overwrites: "
        "every other server in the file is kept and the file is backed up "
        "first. It refuses and prints instead when the file holds comments, "
        "or when a qikly entry already exists and differs. Running it twice "
        "changes nothing. Add --dry-run to see the plan, --force to replace "
        "an entry that differs.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="With --install-mcp, replace an existing qikly entry that differs "
        "from the one this machine needs.",
    )
    parser.add_argument(
        "--lock-task-files",
        action="store_true",
        help="With --install-mcp, also stop Claude Code's file tools reading or "
        "editing your task files, which hold the acceptance criteria. Use it "
        "when someone other than the assistant writes them.",
    )
    parser.add_argument(
        # `--run` is the spelling that matches the MCP tool this shares its
        # machinery with, `qikly_run`. `--start` was the original and still
        # works, so nothing that already scripts it breaks. Note the neighbour:
        # `--runs`, plural, lists past runs and starts nothing.
        "--run",
        "--start",
        metavar="TASK",
        dest="run",
        help="Start a run in the background and print its run id, without waiting. "
        "A run takes minutes to hours, so this is for when the terminal is not "
        "where you want to spend them: start it, close the window, ask later "
        "with --status. This is the same action the MCP server exposes as "
        "`qikly_run`, and it is the mechanism that server is built on. "
        "(`--runs`, plural, is a different flag that lists past runs.)",
    )
    parser.add_argument(
        "--take-tests",
        metavar="TASK",
        default=None,
        help="After step 3: copy the tests a run wrote into "
        "tests/qikly_generated/, rewritten to import your own module "
        "rather than qikly's copy of it, and run them on your code. TASK "
        "is the module or folder you ran, or a task id. A test that fails "
        "there is one to compare with your criteria. Free.",
    )
    parser.add_argument(
        "--status",
        metavar="RUN_ID",
        help="What happened, or is happening, to one run started with --run. "
        "Reads what the run itself writes, so it is accurate even if the "
        "process died: 'stalled' means gone without a summary, which is a "
        "crash rather than a failing suite.",
    )
    parser.add_argument(
        "--runs", action="store_true", help="List known runs, newest first, with the state of each."
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Keep the suites and implementation a previous attempt left on disk instead "
        "of regenerating them. Everything already generated cost model calls, and a "
        "run that died out of credit or mid-outage has all of it sitting there.",
    )
    parser.add_argument(
        "--check-criteria",
        action="store_true",
        help="One model call per task asking whether any implementation could satisfy "
        "both the requirements and the acceptance criteria, then stop. Advisory: "
        "it changes nothing. A contradiction here is a stage that spends its whole "
        "budget without converging.",
    )
    parser.add_argument(
        "--demo-dir",
        metavar="PATH",
        default=None,
        help="Where --demo writes. A timestamped folder is created inside it. "
        f"Default is {DEMO_DIR}/ under the directory you invoked from; a "
        "relative path here is taken from there too. Nothing outside the "
        "created folder is touched either way.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help=f"STARTING POINT 4 of 4, to watch before committing to anything. "
        f"Run one task end to end in a throwaway "
        f"{DEMO_DIR}/{DEMO_PREFIX}<timestamp>/ directory and print "
        f"where the code, tests, and full record landed. Defaults to {DEMO_TASK}; combine with "
        f"--tasks to demo a different one. Writes nothing outside that directory, and you "
        f"delete the directory afterwards: do not start your own project inside it.",
    )
    # Hidden from --help and undocumented, on purpose. Graded on five READMEs
    # on 2026-10-10 it mostly copied example lines rather than stating
    # behaviour, found about one in ten of the claims a reader would pull
    # out of prose, and its rejections were wrong more often than right. The
    # code stays so the work is not lost; it is not offered until it passes
    # that measurement.
    parser.add_argument(
        "--criteria-from-docs", metavar="DOC", nargs="+", default=None, help=argparse.SUPPRESS
    )
    # Help and version exit during parsing, before the mixed command check below.
    for i, word in enumerate(sys.argv[1:], 1):
        flag, attached, value = word.partition("=")
        if flag.startswith("--ma") and "--max-missed".startswith(flag):
            if not attached and i + 1 < len(sys.argv):
                value = sys.argv[i + 1]
            if "extra=" in value and any(
                a == "-h"
                or a.startswith("--")
                and len(a) > 2
                and ("--help".startswith(a) or "--version".startswith(a))
                for a in sys.argv[1:]
            ):
                parser.error("--max-missed extra=0 cannot be combined with --help or --version")
    args = parser.parse_args()
    # What every option defaults to and how it is spelt, so main() can tell what the user actually gave.
    args._qikly_options = {
        a.dest: (a.default, "/".join(a.option_strings))
        for a in parser._actions
        if a.option_strings and a.dest not in ("help", "version")
    }
    limits = args.max_missed or [(None, False)]
    args.max_missed, args.require_extra_faults = limits[-1]
    if any(required for _, required in limits):
        # Another command can return success before the score runs.
        if len(limits) != 1:
            parser.error("give both limits together as --max-missed N,extra=0")
        if not args.score_code or len(args.extra_faults or []) != 1:
            parser.error("--max-missed extra=0 needs --score PATH and one --extra-faults FILE")
        if args.score_mutants is not None and args.score_mutants < 0:
            parser.error("--score-mutants must be 0 or more with --max-missed extra=0")
        allowed = {
            "extra_faults",
            "changed_since",
            "max_missed",
            "json",
            "score_code",
            "score_tests",
            "score_workers",
            "score_coverage",
        }
        if args.max_missed is not None:
            allowed.update(
                {"score_mutants", "score_recheck", "score_exhaustive", "score_seed", "score_kinds"}
            )
        for dest, (default, flag) in args._qikly_options.items():
            if dest not in allowed and getattr(args, dest) != default:
                parser.error(f"--max-missed extra=0 cannot be combined with {flag}")
    if args.extra_faults:
        args.extra_faults = args.extra_faults[-1]  # Preserve the default when repeated.
    return args


def _print_run(info: dict[str, Any], brief: bool = False) -> int:
    """
    One run, for a human. Returns a shell exit code: 0 for a run that passed or
    is still going, 1 for one that failed or stalled, so this composes with &&.
    """
    import json as _json

    state = info.get("state", "unknown")
    progress = info.get("progress") or {}
    if brief:
        print(
            "%-34s %-8s %s"
            % (info.get("run_id"), state, progress.get("stage") or info.get("detail") or "")
        )
    else:
        print(_json.dumps(info, indent=2, default=str))
    return 0 if state in ("passed", "running") else 1


def _own_process_group():
    """
    Put this task process in a session of its own, on POSIX.

    So that the interrupt handler can signal the whole group later without the
    signal also reaching the parent doing the signalling. Windows has no
    equivalent and does not need one: taskkill walks the tree by parent id.

    Best effort. A platform without setsid, or a process that already leads a
    session, must not stop a run from starting.
    """
    if hasattr(os, "setsid"):
        try:
            os.setsid()
        except OSError:  # pragma: no cover
            pass


def _kill_process_tree(pid, name):
    """
    Kill a task process and everything it started. Returns True if it tried.

    The reason this exists rather than `Process.kill()`: a task is usually
    blocked in `subprocess.run` around pytest, and killing the task reaches
    the task alone. The pytest carries on, unsupervised, still appending to
    the iteration log, after the console has said the run stopped.
    """
    if os.name == "nt":
        # /T for the tree, /F because a console application that is mid-write
        # will not otherwise take it. Output is swallowed: taskkill reports
        # "process not found" on a race, which is not worth printing during a
        # shutdown the user asked for.
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            return True
        except Exception:  # noqa: BLE001
            return False

    try:
        import signal

        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return True
    except Exception:  # noqa: BLE001
        # The group may already be gone, or the worker may never have reached
        # setsid. Fall back to the single process rather than giving up.
        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except Exception:  # noqa: BLE001
            return False


def _do_init(with_example: bool = False) -> int:
    """Create the project layout. Prints what it made and what to do next."""
    from qikly.scaffold import init_project, install_example

    # Before anything is written. The first version of this guard printed its
    # refusal after init_project had already made the directories, so it
    # refused and created the project anyway.
    if _refuse_inside_demo():
        return 2

    root = INVOKED_FROM

    # Warned, not refused. A first-time user ran this in his home directory
    # and ended up with inputs_private/, outputs/, my_metrics.py and demo/
    # sitting beside Documents, Downloads and Dropbox, then could not tell
    # which of two identical-looking trees was his. Nothing here is
    # destructive, and somebody may mean it, so this says so loudly and
    # continues rather than deciding for them.
    if os.path.normcase(os.path.abspath(root)) == os.path.normcase(
        os.path.abspath(os.path.expanduser("~"))
    ):
        print()
        print("  NOTE: this is your home directory.")
        print("  qikly is about to create inputs_private/, outputs/ and a")
        print("  module here, beside Documents and Downloads. Most people")
        print("  want a folder of their own:")
        print("    mkdir qikly-test")
        print("    cd qikly-test")
        print("    qikly --example")
        print("  Carrying on here, since nothing is overwritten.")
        print()
    # The example is a finished task, so it arrives on its own rather than
    # beside a blank starter the reader never asked for.
    made, skipped = init_project(root, starter=not with_example)
    missing = []
    if with_example:
        # After init_project, so the example's files land in a layout that
        # already exists and the two lists print as one story.
        ex_made, ex_skipped, missing = install_example(root)
        made, skipped = made + ex_made, skipped + ex_skipped
    stamp()
    print(f"qikly init in {root}")
    for path in made:
        print(f"  created  {os.path.relpath(path, root)}")
    for path in skipped:
        print(f"  kept     {os.path.relpath(path, root)}   (already there)")
    if missing:
        # Not fatal: the layout is still usable, and saying which files were
        # absent points at the build rather than at the reader's project.
        print()
        print("  The example is not in this install, so it was not copied:")
        for name in missing:
            print(f"    missing  inputs_public/examples/{name}")
    print()
    if with_example and not missing:
        print("  Next: the example is finished, data and all, so it runs as it")
        print("  stands and needs nothing written first.")
        print("    qikly --validate --tasks MY_METRICS_VERIFY    # free, no model call")
        print("    qikly --tasks MY_METRICS_VERIFY               # the real thing")
        print()
        print("  Open inputs_private/config/tasks/MY_METRICS_VERIFY.yaml while it")
        print("  runs: requirements go to the coding agent, acceptance_criteria")
        print("  never do. Your own code instead:")
        print("    qikly --scaffold path/to/module.py")
        print()
        # The one page that disambiguates the four starting points was
        # reachable from neither --help nor from here, which is where somebody
        # who has just run one of them is standing.
        print("  The rest, including which starter is which:")
        print("    https://github.com/gal-a/qikly/blob/main/docs/QUICK_START_ON_YOUR_OWN_DATA.md")
    else:
        print("  Next: edit inputs_private/config/tasks/MY_FIRST_TASK.yaml, then run")
        print("    qikly --tasks MY_FIRST_TASK")
        print("  Or point it at code you already have:")
        print("    qikly --scaffold path/to/module.py")
    return 0


def _seed():
    """The run seed, from the environment or the module default."""
    env = os.environ.get("AGENT_SEED")
    return int(env) if env else HARDCODED_SEED


def _do_mcp_config(host: str) -> int:
    """
    Print an MCP server config that works on this machine.

    The one-click install badge cannot know the two facts that make a server
    start: where the Python that has qikly lives, and which folder holds the
    project. It writes a bare `qikly-mcp` and trusts both to work out, and on
    Windows neither reliably does. pip installs console scripts into a
    `Scripts` folder that is often not on `PATH`, and a host starts the server
    in whatever folder the editor has open. Both failures were hit on the
    author's own machine the first time the badge was clicked.

    This prints both facts in full, so neither can go wrong: `sys.executable
    -m qikly.mcp_server` needs no `PATH` entry, and `QIKLY_PROJECT_ROOT` pins
    the project whatever the editor opened.

    It prints rather than writes. Writing means merging into a file that holds
    the user's other servers, and VS Code's allows comments that a JSON
    round-trip would delete; a clobbered config is worse damage than a server
    that did not start. Only the JSON goes to stdout, so it can be piped or
    pasted whole; the guidance goes to stderr.
    """
    import json

    root = os.path.abspath(os.environ.get("QIKLY_PROJECT_ROOT") or INVOKED_FROM)
    server = {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "qikly.mcp_server"],
        "env": {"QIKLY_PROJECT_ROOT": root},
    }
    key, where = {
        "vscode": (
            "servers",
            "VS Code: .vscode/mcp.json in your project, or "
            "the file 'MCP: Open User Configuration' opens",
        ),
        "claude": (
            "mcpServers",
            "Claude Code: .mcp.json in your project; "
            "Cursor: ~/.cursor/mcp.json; most other hosts "
            "take this shape too",
        ),
    }[host]
    print(json.dumps({key: {"qikly": server}}, indent=2))
    # stdout is buffered and stderr is not, so without this the guidance lands
    # above the JSON whenever both streams go to one file or one pipe.
    sys.stdout.flush()

    try:
        import mcp  # noqa: F401  the protocol SDK, an optional extra
    except ImportError:
        print("", file=sys.stderr)
        print(
            "  warning: this Python does not have the MCP extra, so the "
            "server above will not start. Install it first:",
            file=sys.stderr,
        )
        print('    "%s" -m pip install "qikly[mcp]"' % sys.executable, file=sys.stderr)
    other = "claude" if host == "vscode" else "vscode"
    print("", file=sys.stderr)
    print("  Paste it into %s." % where, file=sys.stderr)
    print("  Project folder: %s" % root, file=sys.stderr)
    print("  For the other shape: --mcp-config %s" % other, file=sys.stderr)
    return 0


def _do_install_mcp(host: str, dry_run: bool, force: bool, lock_task_files: bool = False) -> int:
    """
    Write the server into the host config files this project actually has.

    Prints the same block `--mcp-config` does for anything it declines to
    write, so a refusal still leaves the user one paste from working rather
    than one search away from the documentation.
    """
    from qikly import mcp_install

    # The directory you are standing in, and not QIKLY_PROJECT_ROOT. That
    # variable is how you point a run at another project, and honouring it
    # here wrote config files into a folder the user was not in: on the first
    # real test of this command it created .mcp.json two directories away,
    # under a value left in the shell from an earlier session, and the only
    # clue was one line of output that is easy to read past. Printing a path
    # is not consent. Writing where you stand is predictable, and cd is a
    # clearer way to mean somewhere else.
    root = os.path.abspath(INVOKED_FROM)
    elsewhere = os.environ.get("QIKLY_PROJECT_ROOT")
    hosts = None if host == "all" else [host]
    if lock_task_files and hosts and mcp_install.CLAUDE not in hosts:
        print(
            "--lock-task-files locks task files in Claude Code only. Use it with "
            "--install-mcp claude, or all. Nothing was written.",
            file=sys.stderr,
        )
        return 2
    items = mcp_install.plan(root, hosts, lock_task_files)

    print("Project: %s" % root)
    if elsewhere and os.path.abspath(elsewhere) != root:
        print(
            "  note: QIKLY_PROJECT_ROOT is set to %s, and is not used here. "
            "These files belong to the project you are in, so they are being "
            "written to the directory above. cd there to register that one."
            % os.path.abspath(elsewhere)
        )
    print("")
    declined, wrote, registered, guarded = [], 0, 0, False
    for item in items:
        if dry_run:
            deny = item["host"] == mcp_install.DENY_HOST
            summary = {
                "create": "would create %s" % item["path"],
                "add": "would add %s to %s" % ("the deny rules" if deny else "qikly", item["path"]),
                "current": ("already present" if deny else "already registered, and identical"),
                "differs": "has a different qikly entry; --force would replace it",
                "comments": "holds comments, so it will not be written",
                "unreadable": item.get("detail", "cannot be read"),
            }[item["action"]]
            print("  %-12s %s" % (item["label"], summary))
            if deny and item["action"] in ("create", "add"):
                for rule in item["rules"]:
                    print("  %-12s   %s" % ("", rule))
            if item["action"] in ("comments", "unreadable", "differs"):
                declined.append(item)
            continue
        changed, message = mcp_install.write(item, force=force)
        wrote += 1 if changed else 0
        if item["host"] == mcp_install.DENY_HOST:
            guarded = changed or item["action"] == "current"
        else:
            registered += 1 if changed else 0
        print("  %-12s %s" % (item["label"], message))
        if not changed and item["action"] != "current":
            declined.append(item)

    if declined:
        print("")
        # stdout is buffered and stderr is not, so without this the guidance
        # lands above the plan whenever both streams go to one pipe.
        sys.stdout.flush()
        print("  Not written. Paste this into the file(s) above yourself:", file=sys.stderr)
        sys.stderr.flush()
        for item in declined:
            print("")
            print("  %s (%s)" % (item["label"], item["path"]), file=sys.stderr)
            sys.stderr.flush()
            if item["host"] == mcp_install.DENY_HOST:
                block = {"permissions": {"deny": item["wanted"]}}
            else:
                block = {item["key"]: {"qikly": item["entry"]}}
            print(json.dumps(block, indent=2))
            sys.stdout.flush()

    if any(item["host"] == mcp_install.DENY_HOST for item in items) and not dry_run:
        print("")
        if guarded:
            print(
                "  The deny rules stop Claude Code's file tools from reading your generated tests"
            )
            print(
                "  and saved criteria reports. They do not stop a program the assistant runs from"
            )
            print("  opening them: see docs/mcp.md.")
            if lock_task_files:
                print(
                    "  Task files are locked too: the assistant cannot read or edit them, so edit"
                )
                print("  them yourself.")
            else:
                print(
                    "  Task files are left as they were. To keep the assistant out of them too, add"
                )
                print("  --lock-task-files.")
        else:
            print(
                "  The deny rules are NOT in place, so the assistant can read what is written from"
            )
            print("  your criteria. Add the block shown above to .claude/settings.json yourself.")

    if not dry_run and registered:
        print("")
        print("  Restart the host so it picks the server up.")
        if any(item["host"] == mcp_install.CLAUDE for item in items):
            # A project-scoped .mcp.json is not trusted on sight, and it
            # should not be: cloning a repository must not silently run code
            # it ships. Claude Code lists the server as pending until you
            # approve it, and a user who stops at "created" has a server that
            # is registered and never starts.
            print(
                "  Claude Code will list qikly as pending approval until you run `claude` in this"
            )
            print("  directory once and approve it. That is deliberate on its side: a project file")
            print("  can ask a host to run anything.")
    try:
        import mcp  # noqa: F401  the protocol SDK, an optional extra
    except ImportError:
        print("")
        print(
            "  warning: this Python does not have the MCP extra, so the server "
            "will not start. Install it first:",
            file=sys.stderr,
        )
        print('    "%s" -m pip install "qikly[mcp]"' % sys.executable, file=sys.stderr)

    # A provisioning step needs to tell "nothing to do" from "refused
    # everything", and both printed a friendly message and exited 0.
    # The deny rules do not count either way: writing them registers no server,
    # and refusing only them, with nothing else declined, is not a failure.
    servers = [d for d in declined if d["host"] != mcp_install.DENY_HOST]
    if not dry_run and servers and not registered:
        return 2
    return 0


def _do_install_skill(agent: str, force: bool, dry_run: bool) -> int:
    """
    `--install-skill`: put the bundled Skill where an agent will find it.

    Writes into the directory you are standing in, for the same reason
    `--install-mcp` does: printing a path is not consent, and `cd` is a
    clearer way to mean somewhere else.
    """
    from qikly.skill_install import bundled_dir, detect, files_in, install_all

    root = os.path.abspath(INVOKED_FROM)

    # Say what the bare form decided and why, before it writes. Choosing for
    # somebody silently is only an improvement if they can see what was
    # chosen: a Cursor user who gets .claude/ and no explanation has been
    # given a directory their editor does not read.
    other_hosts = False
    if agent == "auto":
        found = detect(root)
        if found:
            print(
                "This project already uses %s, so that is where it goes."
                % ", ".join("." + host + "/" for host in found)
            )
        else:
            print(
                "Nothing in this folder says which agent you use, so "
                "this writes both of the usual paths: .claude/ for Claude "
                "Code, and .agents/ for Codex and Gemini CLI."
            )
            other_hosts = True

    results = install_all(root, [agent], force=force, dry_run=dry_run)

    wrote = False
    for host, destination, outcome, backup in results:
        relative = os.path.relpath(destination, root)
        if outcome == "missing":
            print(
                "The Skill is not in this install. A wheel built without its "
                "package data will do that; reinstall with 'pip install "
                "--upgrade qikly', or copy src/qikly/skills/qikly from a "
                "clone."
            )
            return 1
        if outcome == "exists":
            # The upgrade path nobody was told about. `pip install --upgrade`
            # replaces the package and cannot touch a Skill already copied into
            # somebody's project, so an upgrade leaves them following
            # instructions that name a different set of commands, and this
            # message used to say the same thing whether their copy was
            # identical or three releases behind.
            from qikly.skill_install import is_stale

            stale = is_stale(destination)
            if stale:
                print(
                    f"{relative} already exists and is OLDER than the Skill "
                    f"this qikly ships, so it names a different set of "
                    f"commands. Replace it with --force, which keeps a "
                    f"timestamped copy of what is there now."
                )
            else:
                print(
                    f"{relative} already exists, so nothing was changed. Pass "
                    f"--force to replace it, or delete it first if you have "
                    f"edited it."
                )
            continue
        if outcome == "blocked":
            print(
                f"{relative} was not written: something that is not a file "
                f"is sitting at .github/instructions/qikly.instructions.md, "
                f"which is the file Copilot opens. Move it and run this "
                f"again. Nothing has been changed."
            )
            continue
        if outcome == "pointer":
            wrote = True
            print(
                f"{relative} was already there, but the file Copilot opens "
                f"was missing, so qikly.instructions.md was written beside "
                f"it. Pass --force to replace the Skill itself."
            )
            continue
        if outcome == "would write pointer":
            print(f"{relative} exists; would write the missing qikly.instructions.md beside it")
            continue
        if outcome == "would write":
            print(f"Would write {len(files_in(bundled_dir()))} files to {relative}")
            continue
        if outcome.startswith("failed:"):
            # One host of several, reported and stepped over. With `all` the
            # others still install, and the summary says which did not.
            print(f"{relative} could not be written. {outcome[len('failed: ') :]}")
            continue
        wrote = True
        print(f"Skill written to {relative}")
        if backup:
            print(f"  what was there is kept at {os.path.relpath(backup, root)}")
        for name in files_in(destination):
            print(f"  {name}")

    if wrote:
        print()
        print(
            "Your agent loads it when what you ask matches its description. "
            "Try asking for tests for one of your own modules without naming "
            "qikly, and see whether it reaches for it."
        )
        # The first invocation is the only hard one: the listing is ranked by
        # how often each skill has been used, so one that has never been
        # invoked sorts below every one that has. Naming it once moves it
        # above them, and nothing said so at the point somebody finds out.
        print(
            'If it does not, name it once: "use the qikly skill to write '
            'tests for src/yours.py". That is usually enough for it to be '
            "found on its own next time."
        )
        if other_hosts:
            print()
            print(
                "Using something else? For Cursor, which reads only its own "
                "path: qikly --install-skill cursor"
            )
            print("For GitHub Copilot, which reads none of these: qikly --install-skill copilot")
        # Built from the hosts actually written, never from what was asked
        # for. `all` and `auto` are targets rather than agents, and
        # substituting one produced "the path all documents for skills", then
        # "the path auto documents for skills", the same defect twice.
        written = [host for host, _, outcome, _ in results if outcome in ("written", "replaced")]
        # What has actually been watched loading, per path, because the tools
        # are not the thing that was tested: saying "Gemini CLI" to somebody
        # who just wrote to .gemini/skills/ implies that path was validated,
        # and it is the one that was not.
        seen = {"claude": "Claude Code", "agents": "Gemini CLI and Codex", "cursor": "Cursor"}
        proven = [seen[host] for host in written if host in seen]
        unproven = [host for host in written if host not in seen]

        if [h for h in written if h != "claude"]:
            print()
            if proven:
                # Say what was seen and under what conditions, and let the
                # conditions carry the weight. The line used to end "which is
                # an anecdote rather than a guarantee", which reads as a
                # warning about the Skill rather than a description of the
                # test, and a user who has just installed something does not
                # need talking out of it.
                print(
                    "This was confirmed loading in %s, with a rival "
                    "testing skill installed beside it and a request that "
                    "never mentioned qikly." % ", ".join(proven)
                )
            for host in unproven:
                if host == "copilot":
                    # Copilot reads none of the skill directories, so the
                    # advice for the others would send somebody to a path
                    # their tool ignores.
                    print(
                        "Copilot reads .github/instructions/, so this also "
                        "wrote qikly.instructions.md there, which is the "
                        "file it opens. Use Copilot Chat in Agent mode. "
                        "This path has NOT been watched loading."
                    )
                    continue
                print(
                    "The .%s/ path has NOT been watched loading. Gemini CLI "
                    "reads .agents/skills/ too, and that is the one we saw "
                    "work, so try `qikly --install-skill agents` if it does "
                    "not pick this up." % host
                )
            print(
                "If it loads for you we would like to hear: "
                "https://github.com/gal-a/qikly/discussions/categories/usage-reports"
            )
    return 0


def _score_target_problem(code, check_case=True):
    """
    What is wrong with the module `--score` was given, or None. A missing
    file, a text file and a name in the wrong case were all reported as
    "No test files that import it were found", which sent people to look at
    their tests for a mistake in the path.
    """
    where = code if os.path.isabs(code) else os.path.join(INVOKED_FROM, code)
    if not os.path.exists(where):
        return (
            f"No such file: {code} (looked in {INVOKED_FROM}). Give the path "
            f"to your module from this folder, such as  qikly --score src/pricing.py"
        )
    if os.path.isdir(where):
        return None
    if not where.lower().endswith(".py"):
        return f"{code} is not a Python file. --score plants faults in a .py module"
    # Windows finds `Calc.py` for calc.py, but `import calc` in the tests
    # does not match it, so no test seemed to import it.
    folder, typed = os.path.split(os.path.abspath(where))
    # Only when the tests are searched for, which is what the case breaks;
    # and never when the name exists exactly as typed, as it can beside a
    # differently cased twin on a case-sensitive disk.
    try:
        names = os.listdir(folder)
    except OSError:
        names = [typed]
    if not check_case or typed in names:
        return None
    actual = next((n for n in names if n.lower() == typed.lower()), typed)
    if actual != typed:
        return (
            f"The file is called {actual}, not {typed}. Write it with that "
            f"case:  qikly --score {os.path.join(os.path.dirname(code), actual)}"
        )
    return None


def _long_path_hint(exc):
    """A hint when a path went past Windows' 260-character limit."""
    if os.name != "nt" or not isinstance(exc, OSError):
        return ""
    name = str(getattr(exc, "filename", "") or "")
    if getattr(exc, "winerror", None) == 206 or len(name) >= 250:
        return (
            ". That path is longer than Windows allows by default (260 "
            "characters), and qikly works in a copy of your project beside "
            "it. Move the project to a shorter folder, such as C:\\code\\, "
            "or turn on long paths in Windows"
        )
    return ""


def _do_bad_inputs(args: argparse.Namespace) -> int:
    """
    `--bad-inputs`: see bad_inputs.py. Free, no model call, nothing of the
    user's is modified. The words are checked before any work, so a missing or
    misspelt key names what to fix rather than starting something.
    """
    from qikly import bad_inputs as bi

    base = os.path.abspath(INVOKED_FROM)
    try:
        runs = bi.parse_spec(args.bad_inputs, base)
    except bi.BadInputsError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    stamp(project_root_matters=False)

    def progress(label, done, total):
        print(f"  {label}: {done} of {total}")

    status = 0
    for number, run in enumerate(runs, 1):
        if len(runs) > 1:
            label = f": {run['name']}" if run["name"] else ""
            print(f"\n=== run {number} of {len(runs)}{label} ===")
        try:
            items = bi.starter_catalog()
            if run["catalog"]:
                items = items + bi.load_catalog(run["catalog"])
            seeds = bi.read_seeds(run["seeds"])
            result = bi.run_bad_inputs(
                run["target"],
                seeds,
                items,
                reject=run["reject"],
                after=run["after"],
                reference=run["reference"],
                timeout=run["timeout"],
                sys_path=list(dict.fromkeys([run["base"], base])),
                progress=progress,
            )
        except bi.BadInputsError as exc:
            print(str(exc), file=sys.stderr)
            status = 1
            continue
        print(bi.format_report(result))
    return status


def _do_find_candidates(args: argparse.Namespace) -> int:
    """
    `--find-candidates`: see finder.py. Your own pytest run, then --bad-inputs
    on whatever check you describe, in one report. Exit 0 whenever the run
    worked, whatever it found; 1 when pytest or a check could not run; 2 when
    the words were wrong.

    Everything the --bad-inputs part needs (seeds, catalog, target and
    reference loading) is checked before pytest starts, so a mistyped name
    costs seconds rather than a whole test run.
    """
    from qikly import bad_inputs as bi
    from qikly import finder

    def error(text):
        # stdout first, so the message never lands above the report header.
        sys.stdout.flush()
        print(text, file=sys.stderr, flush=True)

    base = os.path.abspath(INVOKED_FROM)
    words = list(args.find_candidates)
    project = base
    if words and "=" not in words[0]:
        first = os.path.normpath(os.path.join(base, words[0]))
        if os.path.isdir(first):
            project = first
            words.pop(0)
        elif not (os.path.isfile(first) or first.lower().endswith((".yaml", ".yml", ".json"))):
            error(
                "folder not found: %s. The first word is the project folder, a config file or a "
                "key=value word.\n%s" % (first, finder.usage())
            )
            return 2
    try:
        runs, options = finder.parse_words(words, project)
    except bi.BadInputsError as exc:
        error(str(exc))
        return 2

    stamp(project_root_matters=False)
    print("qikly --find-candidates: %s" % project)
    root = finder.find_project_root(project)
    if root != project:
        print(
            "pytest runs from the project root %s, on this folder only; relative paths in the "
            "words are read from %s" % (root, project)
        )

    # Check everything the --bad-inputs part needs before pytest starts.
    prepared = []
    for number, run in enumerate(runs, 1):
        label = ""
        if len(runs) > 1:
            label = "run %d%s: " % (number, f" ({run['name']})" if run["name"] else "")
        sys_path = list(dict.fromkeys([run["base"], project, base]))
        try:
            items = bi.starter_catalog()
            if run["catalog"]:
                items = items + bi.load_catalog(run["catalog"])
            bi.check_catalog(items)
            files = bi.seed_files(run["seeds"])
            seeds = bi.read_seeds(run["seeds"])
            checked = bi.check_seeds(
                run["target"],
                seeds,
                reject=run["reject"],
                after=run["after"],
                reference=run["reference"],
                timeout=run["timeout"],
                sys_path=sys_path,
            )
        except bi.BadInputsError as exc:
            error(
                label + str(exc) + "\nNothing was run: pytest starts only once the words check out."
            )
            return 1
        flagged = set()
        for side in ("target", "reference"):
            for i, status in enumerate(checked[side] or []):
                if status == "accepted":
                    continue
                flagged.add(i)
                print(
                    "%sWarning: the %s did not accept the seed %s before any edit (%s). "
                    "Candidates from this seed may be artifacts of the seed, not of the edit."
                    % (label, side, os.path.normpath(files[i]), status.replace("_", " "))
                )
        prepared.append((run, items, seeds, sys_path, flagged))
    print()

    status = 0
    info = finder.run_pytest(project, timeout=options["timeout"], args=options["args"])
    for line in finder.format_pytest(info, root):
        print(line)
    if not info["ran"]:
        status = 1

    for number, (run, items, seeds, sys_path, flagged) in enumerate(prepared, 1):
        print()
        if len(runs) > 1:
            label = f": {run['name']}" if run["name"] else ""
            print(f"=== run {number} of {len(runs)}{label} ===")
        try:
            result = bi.run_bad_inputs(
                run["target"],
                seeds,
                items,
                reject=run["reject"],
                after=run["after"],
                reference=run["reference"],
                timeout=run["timeout"],
                sys_path=sys_path,
            )
        except bi.BadInputsError as exc:
            error(str(exc))
            status = 1
            continue
        spec = {"after": run["after"], "reject": run["reject"], "sys_path": sys_path}
        groups = finder.group_candidates(result)
        paths = finder.write_examples(result, groups, result["out_dir"], spec) if groups else []
        errors = finder.error_groups(result)
        shown = errors[: finder.MAX_ERROR_GROUPS]
        error_paths = (
            finder.write_examples(result, shown, result["out_dir"], spec, prefix="error")
            if shown
            else []
        )
        for line in finder.format_bad_inputs(result, groups, paths, errors, error_paths, flagged):
            print(line)
    print()
    print(finder.NOTE)
    return status


def _do_score(args: argparse.Namespace) -> int:
    """
    `--score` and `--score-suite`, with the two things a CI job needs: --json,
    one JSON document on stdout with everything else on stderr, and
    --max-missed, an exit code that can gate.
    """
    import contextlib

    from qikly import score_output

    limit = args.max_missed
    extras_only = args.require_extra_faults and limit is None
    kinds = ()
    if args.score_kinds is not None:
        from qikly.mutation import EXTRA_FAMILIES

        asked = [k.strip().lower() for k in args.score_kinds.split(",") if k.strip()]
        if asked == ["all"]:
            asked = list(EXTRA_FAMILIES)
        wrong = [k for k in asked if k not in EXTRA_FAMILIES]
        if wrong or not asked:
            print(
                f"--score-kinds takes arguments, none, strings, loops or all, not "
                f"{args.score_kinds!r}, as in: qikly --score pricing.py "
                f"--with-tests tests/ --score-kinds arguments,none",
                file=sys.stderr,
            )
            return 2
        kinds = tuple(k for k in EXTRA_FAMILIES if k in asked)
    if args.score_exhaustive and args.score_mutants is not None:
        print(
            "--score-exhaustive plants every fault, so --score-mutants has "
            "nothing to say: give one or the other.",
            file=sys.stderr,
        )
        return 2
    extra = None
    if args.extra_faults is not None:
        from qikly import extra_faults

        where = args.extra_faults
        if not os.path.isabs(where):
            where = os.path.join(INVOKED_FROM, where)
        try:
            extra = extra_faults.load(where)
        except extra_faults.ExtraFaultsError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    from qikly.start import score_questions_pasteable as pasteable

    # The same score, to repeat on the reader's own machine: `--scaffold` can
    # only pick up questions that a score saved there.
    again = ["qikly"]
    for flag, value in (
        ("--score", args.score_code),
        ("--with-tests", args.score_tests),
        ("--extra-faults", args.extra_faults),
        ("--changed-since", args.changed_since),
    ):
        if value:
            again += [flag, pasteable(value, INVOKED_FROM) if flag != "--changed-since" else value]
    if kinds:
        again += ["--score-kinds", ",".join(kinds)]
    if args.score_exhaustive:
        again += ["--score-exhaustive"]
    if args.score_coverage:
        again += ["--score-coverage"]
    if args.score_recheck:
        again += ["--score-recheck"]
    if args.require_extra_faults:
        again += ["--max-missed", "extra=0" if extras_only else f"{limit},extra=0"]
        if args.score_mutants is not None:
            again += ["--score-mutants", str(args.score_mutants)]
    record: dict[str, Any] = {"command": " ".join(again)}
    quiet = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
    with quiet:
        status = _do_score_suite(
            args.tasks,
            args.score_mutants,
            args.score_seed,
            code=args.score_code,
            tests=args.score_tests,
            workers=args.score_workers,
            since=args.changed_since,
            record=record,
            exhaustive=args.score_exhaustive,
            kinds=kinds,
            extra=extra,
            require_extra_faults=args.require_extra_faults,
            extras_only=extras_only,
            recheck=args.score_recheck,
            coverage=args.score_coverage,
        )
        failed = []
        if status == 0 and score_output.over_limit(record, limit):
            missed = len(record["result"]["missed"])
            print(
                f"{missed} planted fault{'' if missed == 1 else 's'} missed, "
                f"more than --max-missed {limit}."
            )
            failed.append("built_in")
        if args.require_extra_faults and extra is not None:
            record["required_extra_faults"] = len(extra)
            block = record.get("result", {}).get("extra") or {}
            confirmed = block.get("confirmed", 0)
            if status == 0 and confirmed != len(extra):
                print(
                    f"--max-missed extra=0 failed. Tests confirmed {confirmed} of {len(extra)} faults.",
                    file=sys.stderr,
                )
                failed.append("extra")
        if failed:
            record["failed_limits"] = failed
            status = 3
        elif status == 0 and limit is not None and not score_output.measured(record):
            print("Nothing could be scored, so --max-missed cannot pass.", file=sys.stderr)
            status = 1
    if args.json:
        provenance = None
        if args.changed_since:
            from qikly import changed_lines

            def from_here(path):
                return path if not path or os.path.isabs(path) else os.path.join(INVOKED_FROM, path)

            try:
                provenance = changed_lines.provenance(
                    args.changed_since, from_here(args.score_code), from_here(args.score_tests)
                )
            except changed_lines.ChangedLinesError:
                provenance = None
        print(
            score_output.dumps(record, status, args.changed_since, limit, INVOKED_FROM, provenance)
        )
    return status


def _do_score_suite(
    tasks: str | None,
    mutants: int | None,
    seed: int | None,
    code: str | None = None,
    tests: str | None = None,
    workers: int | None = None,
    since: str | None = None,
    record: dict[str, Any] | None = None,
    exhaustive: bool = False,
    kinds: tuple[str, ...] = (),
    extra: list | None = None,
    recheck: bool = False,
    coverage: bool = False,
    require_extra_faults: bool = False,
    extras_only: bool = False,
) -> int:
    """
    `--score-suite`: how much of your own code can be broken without the suite
    noticing.

    Free, because every fault is planted by an AST rewrite rather than by a
    model, and repeatable, because the sample of faults is seeded.

    Two ways in. `--tasks` scores a converged run's own output, which is what
    this did for one release and assumes a qikly project. `--score-code` and
    `--with-tests` score a suite and an implementation that already exist,
    which is what everybody actually has before they have anything else.
    """
    from qikly.mutation_score import DEFAULT_MUTANTS, default_workers, from_paths, run
    from qikly.orchestrator.orchestrator import discover_task_ids

    if workers is not None and workers < 1:
        # Checked before anything is copied or timed. 0 or a negative count
        # has no meaning, and reading it as 1 would hide the typo.
        print(
            f"--score-workers needs a whole number of 1 or more, not "
            f"{workers}: 1 plants one fault at a time, as in: qikly --score "
            f"pricing.py --with-tests tests/ --score-workers 1",
            file=sys.stderr,
        )
        return 2
    if workers is None:
        workers = default_workers()

    stamp(project_root_matters=not (code or tests))
    record = {} if record is None else record

    def failed(message, status):
        print(message, file=sys.stderr)
        record["reason"] = message
        return status

    def unchanged(message, skipped=0):
        print(message)
        record["nothing_changed"] = message
        if skipped:
            record["skipped"] = skipped
        return 0

    if code or tests:
        problem = _score_target_problem(code, check_case=not tests) if code else None
        if problem:
            return failed(problem, 1)
        changed = None
        if since and code:
            # Asked before the tests are looked for or run: a pull request
            # that touches none of this code has nothing to score.
            from qikly import changed_lines

            where = code if os.path.isabs(code) else os.path.join(INVOKED_FROM, code)
            try:
                changed = changed_lines.changed_since(since, where)
            except changed_lines.ChangedLinesError as exc:
                return failed(str(exc), 1)
            if not changed_lines.python_files_under(changed, where):
                return unchanged(
                    f"No Python lines under {code} changed since "
                    f"{since}, so there is nothing to score."
                )
        left_out: list[str] = []
        if code and not tests:
            # The test files that import the code, searched from the project
            # root: found the way --scaffold finds them for the data rows, so
            # both steps talk about the same tests.
            from qikly.start import auto_tests, score_questions_pasteable as shown_path

            where = code if os.path.isabs(code) else os.path.join(INVOKED_FROM, code)
            found = (
                auto_tests(os.path.abspath(where), INVOKED_FROM) if os.path.exists(where) else None
            )
            if not found:
                return failed(
                    "No test files that import it were found (test_*.py or "
                    "*_test.py, searched from the project root). Name them "
                    "with --with-tests <file or folder>.",
                    2,
                )
            code_dir = os.path.abspath(where if os.path.isdir(where) else os.path.dirname(where))
            if os.path.isdir(found) and (
                code_dir == os.path.abspath(found)
                or code_dir.startswith(os.path.abspath(found) + os.sep)
            ):
                # Tests beside the code in the folder being scored: as one
                # path they are both, which scoring refuses, and the refusal
                # named a --with-tests the user never typed.
                return failed(
                    f"The tests that import it sit inside {shown_path(found, INVOKED_FROM)}, "
                    f"the folder being scored. Score one module instead, such "
                    f"as  qikly --score <module>.py, or name the tests "
                    f"with --with-tests <file>.",
                    2,
                )
            # Absolute, not relative: a project on another drive than the
            # one the command ran from has no relative path, and relpath raised.
            tests = os.path.abspath(found)
            # A folder chosen because some of its files import the module is
            # run without its other test files: each fault ran all of them,
            # slow ones included (#112).
            from qikly.start import narrowed_to

            only, others = narrowed_to(os.path.abspath(where), found, INVOKED_FROM)
            shown = shown_path(found, INVOKED_FROM)
            left_out = others
            if only:
                names = ", ".join(shown_path(f, INVOKED_FROM) for f in only[:5])
                if len(only) > 5:
                    names += f" and {len(only) - 5} more"
                print(
                    f"Scoring against {len(only)} of the {len(only) + len(others)} test files "
                    f"in {shown}, the ones that import it: {names}. The others are not run, "
                    f"even if they use it indirectly. To run them too, add --with-tests {shown}"
                )
            else:
                print(
                    f"Scoring against {shown}, the test files that "
                    f"import it. To name others, add --with-tests <file or folder>."
                )
            # One path is scored, so tests --take-tests copied in elsewhere
            # (tests/qikly_generated/ beside a testing/ folder) are left out.
            # Said, rather than left out silently.
            from qikly.start import importing_tests, project_root

            chosen = os.path.abspath(found)
            left = [
                f
                for f in importing_tests(
                    os.path.abspath(where), project_root(os.path.abspath(where), INVOKED_FROM)
                )
                if "qikly_generated" in f.replace("\\", "/").split("/")
                and not (
                    os.path.abspath(f) == chosen or os.path.abspath(f).startswith(chosen + os.sep)
                )
            ]
            if left:
                print(
                    f"  {len(left)} test file{'s' if len(left) != 1 else ''} that --take-tests "
                    f"copied in {'are' if len(left) != 1 else 'is'} not under it, so "
                    f"{'they are' if len(left) != 1 else 'it is'} not scored. To score "
                    f"{'them' if len(left) != 1 else 'it'} too, name a folder holding "
                    f"both with --with-tests."
                )
        if not (code and tests):
            print(
                "--score is needed too: one says what to break, the other says what should notice.",
                file=sys.stderr,
            )
            return 2
        # Relative to where the user typed the command, not to the project
        # root this process moved to at import. Scaffold already does this;
        # the first version of this did not, and `--score-code pricing.py`
        # went looking in a directory the user had never heard of.
        code, tests = (
            p if os.path.isabs(p) else os.path.join(INVOKED_FROM, p) for p in (code, tests)
        )
        try:
            target = from_paths(code, tests)
        except ValueError as exc:
            return failed(str(exc), 1)
        for each in (target, target.fallback):
            if each is not None:
                each.skip = [os.path.relpath(f, each.root) for f in left_out]
        if changed is not None and not extras_only:
            from qikly import changed_lines, start
            from qikly.mutation_score import (
                PR_FAMILIES,
                changes_note,
                sites_on,
                skip_note,
            )

            on_changes = 0
            dropped = []
            from qikly.source_text import read_source

            for path, _ in target.files:
                where = changed_lines.key(path)
                if where not in changed:
                    continue
                try:
                    on_changes += len(sites_on(read_source(path), changed[where], dropped, kinds))
                except SyntaxError as exc:
                    return failed(
                        f"{os.path.basename(path)}, line {exc.lineno}, does not "
                        f"parse: {exc.msg}. Fix it so Python can import it, then "
                        f"score again.",
                        1,
                    )
            if not on_changes and not extra:
                if dropped:
                    return unchanged(
                        f"There is nothing to score on the lines changed since "
                        f"{since}. {skip_note(len(dropped))}",
                        skipped=len(dropped),
                    )
                return unchanged(
                    f"The lines changed since {since} hold nothing qikly knows "
                    f"how to change, so there is nothing to score. "
                    f"{changes_note(PR_FAMILIES, kinds)}"
                )
            if not mutants:
                # Every fault on the new lines: a sample would leave a pull
                # request half asked about.
                mutants = on_changes if exhaustive else min(on_changes, start.SCORE_CAP_MANY)
                if on_changes:
                    print(
                        f"Planting {mutants} of {on_changes} possible faults on the "
                        f"lines changed since {since}."
                    )
            if seed is None:
                seed = 0
        if extra:
            # Before the suite runs at all: a mistyped path cost a whole run
            # before it was mentioned.
            from qikly import extra_faults

            print("Checking the faults in --extra-faults.", flush=True)
            theirs, refused = extra_faults.candidates(extra, target.files, INVOKED_FROM, changed)
            if refused:
                record["extra"] = extra_faults.tally([], [], refused)
            for line in extra_faults.refusal_lines(refused):
                print(line, flush=True)
            if not theirs and changed is not None and not require_extra_faults:
                # On a pull request a fault outside the diff is refused, not
                # fatal: the built-in faults on the diff are still scored.
                if not on_changes:
                    return unchanged(
                        f"There is nothing to score on the lines changed since "
                        f"{since}: no built-in fault fits them, and no fault in "
                        f"--extra-faults touches them."
                    )
                extra = None
            elif not theirs:
                message = "None of the faults in --extra-faults could be planted."
                print(message, file=sys.stderr)
                record["reason"] = message
                return 1
        if not mutants and changed is None and not extras_only:
            # Every fault it can plant, up to a cap, and a sample only when
            # the suite is slow: a fixed 12 left faults unplanted on small code.
            from qikly import start
            from qikly.mutation_score import (
                FAMILIES,
                _skipped_everywhere,
                changes_note,
                skipped_lines,
            )

            try:
                sites, mutants = start.how_many(
                    start.Console(),
                    target,
                    tests,
                    INVOKED_FROM,
                    os.path.isdir(code),
                    workers=workers,
                    exhaustive=exhaustive,
                    kinds=kinds,
                )
            except (start.Stop, EOFError, KeyboardInterrupt):
                print("\nStopped before anything was planted.")
                return 130
            except start.SuiteStuck as stuck:
                return failed(str(stuck), 1)
            except SyntaxError as exc:
                # It reached the user as a raw Python traceback.
                where = os.path.basename(exc.filename or "") or "The module"
                if where == "<unknown>":
                    where = os.path.basename(code)
                return failed(
                    f"{where}, line {exc.lineno}, does not parse: {exc.msg}. "
                    f"Fix it so Python can import it, then score again.",
                    1,
                )
            if not mutants and not extra:
                # Not when skip comments may be why: naming comparisons right
                # after "nothing to change" contradicts a file full of skipped ones.
                marked = any(skipped_lines(start._read(path)) for path, _ in target.files)
                note = "" if marked else " " + changes_note(FAMILIES, kinds)
                skipped = _skipped_everywhere(target, kinds)
                return unchanged(
                    "There is nothing in that code qikly knows how to "
                    f"change, so there is nothing to score.{note}",
                    skipped=skipped,
                )
            if seed is None:
                seed = 0
        try:
            report = run(
                target,
                mutants=mutants,
                seed=seed,
                invoked_from=INVOKED_FROM,
                workers=workers,
                changed=changed,
                since=since if changed is not None else None,
                record=record,
                kinds=kinds,
                extra=extra,
                require_extra_faults=require_extra_faults,
                recheck=recheck,
                coverage=coverage,
            )
        except Exception as exc:
            message = (
                f"[{target.label}] could not be scored: "
                f"{type(exc).__name__}: {exc}{_long_path_hint(exc)}"
            )
            print(message)
            record["reason"] = message
            return 1
        from qikly.mutation_score import Unscored

        return 1 if isinstance(report, Unscored) else 0

    ids = [t.strip() for t in tasks.split(",")] if tasks else discover_task_ids()
    for task_id in [t for t in ids if t]:
        try:
            run(
                task_id,
                mutants=mutants or DEFAULT_MUTANTS,
                seed=seed,
                workers=workers,
                coverage=coverage,
            )
        except Exception as exc:
            print(f"[{task_id}] could not be scored: {type(exc).__name__}: {exc}")
    return 0


def _do_propose_fixtures(tasks: str | None) -> int:
    """
    Which criteria no row of your data reaches, and what row would reach one.

    It was reachable only as `python -m
    qikly.orchestrator.tuning.propose_fixtures`, filed with the research
    scripts, which is the wrong shelf: those measure this project, while this
    one is a step in preparing your own task, named in the task file reference
    as such. Nobody types that from memory, and a command that spends money
    belongs in the same accounting as every other.
    """
    from qikly.orchestrator.orchestrator import discover_task_ids
    from qikly.orchestrator.tuning.propose_fixtures import propose

    task_ids = [t.strip() for t in tasks.split(",")] if tasks else discover_task_ids()
    for task_id in task_ids:
        try:
            propose(task_id, seed=_seed())
        except Exception as exc:  # noqa: BLE001
            print(f"[{task_id}] failed: {type(exc).__name__}: {exc}")

    # Same reasoning as --check-criteria: one call per task is still a call,
    # and a command that spends money quietly teaches people not to trust the
    # accounting on the commands that spend a lot of it.
    try:
        from qikly.agent_api.usage import USAGE

        print()
        print(USAGE.summary())
        for line in USAGE.breakdown():
            print(line)
    except Exception:  # noqa: BLE001
        pass
    return 0


def _do_criteria_from_docs(paths: list[str], seed: int | None = None) -> int:
    """
    Criteria out of prose, with the quote that justifies each one.

    Advisory, and it needs no task file, no run and no code of yours.

    Paths are resolved against the directory the command was typed in, not
    the project root. `chdir_to_project_root()` has already run by this
    point, so a bare `README.md` would otherwise find qikly's own README,
    send that to the model, and report success. A silently wrong document
    and a paid call.

    The rejections are printed as prominently as the criteria, because a
    sentence that cannot be tested is usually the more useful finding, and
    because printing them is how a reader sees the rule was applied rather
    than skipped.
    """
    from qikly.criteria_from_docs import extract, render

    import contextlib
    import glob

    resolved = []
    for p in paths:
        p = p if os.path.isabs(p) else os.path.join(INVOKED_FROM, p)
        # Windows shells do not expand `docs/*.md`, so it arrives literally.
        matches = sorted(glob.glob(p)) if glob.has_magic(p) else [p]
        resolved.extend(matches or [p])
    paths = resolved
    folders = [p for p in paths if os.path.isdir(p)]
    if folders:
        print(
            "%s is a directory; name the documents in it instead, for "
            "example %s" % (", ".join(folders), os.path.join(folders[0], "*.md")),
            file=sys.stderr,
        )
        return 2
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        print("no document at: %s" % ", ".join(missing), file=sys.stderr)
        return 2
    source = [
        p
        for p in paths
        if os.path.splitext(p)[1].lower()
        in (
            ".py",
            ".js",
            ".ts",
            ".java",
            ".go",
            ".rs",
            ".c",
            ".cpp",
            ".cs",
            ".rb",
            ".php",
            ".kt",
            ".swift",
        )
    ]
    if source:
        # Allowed, because a docstring-heavy module can be the only written
        # rules a project has, but said: criteria read out of code describe
        # what the code does, which is the bar this project argues against.
        print(
            "note: %s looks like source code. Criteria read out of an "
            "implementation describe that implementation, so a suite "
            "written from them passes it by construction."
            % ", ".join(os.path.basename(p) for p in source),
            file=sys.stderr,
        )

    # stdout is the paste-ready report, so anything printed during the call,
    # such as the note about a slow model, goes to stderr instead of landing
    # inside the YAML.
    try:
        with contextlib.redirect_stdout(sys.stderr):
            criteria, rejected, unquoted = extract(paths, seed=seed)
    except Exception as exc:
        # A missing key, a provider error or a reply that will not parse all
        # end here. A traceback reads as a crash in qikly; the message is the
        # part a reader can act on.
        print("--criteria-from-docs: %s" % exc, file=sys.stderr)
        return 2
    print(render(paths, criteria, rejected, unquoted))

    # One call, but a paid one, and the siblings all say what it cost.
    # stderr, for the same reason as above.
    try:
        from qikly.agent_api.usage import USAGE

        print(file=sys.stderr)
        print(USAGE.summary(), file=sys.stderr)
        for line in USAGE.breakdown():
            print(line, file=sys.stderr)
    except Exception:
        pass
    return 0


def _do_check_criteria(tasks: str | None) -> int:
    """Look for specification contradictions before spending a stage budget."""
    from qikly.orchestrator.orchestrator import discover_task_ids
    from qikly.orchestrator.tuning.check_criteria import check, report

    task_ids = [t.strip() for t in tasks.split(",")] if tasks else discover_task_ids()
    total = 0
    for task_id in task_ids:
        total += report(task_id, check(task_id, seed=_seed()))

    # It is one call per task, but it is still a call, and a command that
    # spends money silently teaches people not to trust the accounting on the
    # commands that spend a lot of it.
    try:
        from qikly.agent_api.usage import USAGE

        print()
        print(USAGE.summary())
        for line in USAGE.breakdown():
            print(line)
    except Exception:
        pass
    return 1 if total else 0


def _effective_model(provider):
    """
    The model this run will actually use.

    LLM_MODEL wins; otherwise each provider module owns its own default, and
    reading it from there rather than from a second copy here is what keeps a
    cost estimate priced for the model that is really called.
    """
    override = os.environ.get("LLM_MODEL")
    if override:
        return override
    try:
        import importlib

        module = importlib.import_module(f"qikly.agent_api.providers.{provider}")
        return getattr(module, "DEFAULT_MODEL", "")
    except Exception:
        return ""


def _do_pr_comment(tasks: str | None, artifacts_url: str | None) -> int:
    """Markdown for a PR comment, from summaries already on disk."""
    from qikly.pr_comment import latest_runs, render

    task_ids = [t.strip() for t in tasks.split(",")] if tasks else None
    print(render(latest_runs(task_ids=task_ids), artifacts_url))
    return 0


def _do_compare_criteria(task_id: str, as_json: bool) -> int:
    """
    What --generate-criteria would have written, against what you wrote.

    Yours are the ground truth and are never touched. The point is the gap: a
    generated bar that misses three of your eleven rules is a different
    proposition from one that misses none, and until now the only way to find
    out was to read two lists side by side and do the matching in your head.
    """
    from qikly.criteria_compare import compare, render

    try:
        result = compare(task_id, seed=_seed())
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if as_json:
        import json as _json

        print(_json.dumps(result, indent=2))
    else:
        print(
            render(
                result["task_id"],
                result["reference"],
                result["draft"],
                {int(k): v for k, v in result["verdicts"].items()},
                result["extra"],
                result["summary"],
            )
        )
        try:
            from qikly.agent_api.usage import USAGE

            print()
            print(USAGE.summary())
        except Exception:
            pass
    # Non-zero when the draft would have lost a rule, so this can gate.
    return 1 if result["summary"]["missed"] else 0


def _do_compare_prompts(task_id: str, repeats: int) -> int:
    """
    Whether your edited prompts did anything, measured rather than felt.

    Reading is free and is the default. Running is opt-in through --repeats
    because each run costs minutes to hours and a model budget, and the
    number of them is a judgement the user has to make, not one this should
    make for them.
    """
    from qikly.orchestrator import compare_prompts

    if repeats < 0:
        print("--repeats cannot be negative.", file=sys.stderr)
        return 2
    if repeats:
        overrides = compare_prompts.load_overrides_present()
        if not overrides:
            print(
                "Nothing to compare: no prompts are overridden. Copy one "
                "out of the shipped agent_defs/ into "
                "inputs_private/agent_defs/ and edit it first.",
                file=sys.stderr,
            )
            return 2
        print(
            "Running %d of each arm for %s, alternating. %d runs in all, "
            "each one a full run." % (repeats, task_id, repeats * 2)
        )
        compare_prompts.run_arms(task_id, repeats)
    compare_prompts.report(task_id)
    return 0


def _do_trends(tasks: str | None, grain: str | None, as_json: bool) -> int:
    """Convergence over time, from summaries already on disk. No model call."""
    from qikly.orchestrator.reports.trend_report import collect, render, write_json

    task_ids = [t.strip() for t in tasks.split(",")] if tasks else None
    # The default lives here rather than in argparse. With a default on the
    # flag, a --by the user typed was indistinguishable from the one argparse
    # supplied, so it could not be guarded, so `qikly --by week` fell through
    # to the ordinary run and started a real one.
    trends = collect(task_ids, grain=grain or "day")

    if as_json:
        import json as _json

        print(_json.dumps(trends, indent=2))
        return 0

    print(render(trends, grain=grain))
    if trends:
        print()
        print(f"Written to {write_json(trends)}")
    return 0


def _do_criteria_from_jira(issue_key: str, task_id: str | None) -> int:
    """
    The same import as --criteria-from, over the network instead of from a file.

    Everything after the fetch is shared with the file path, deliberately: the
    only part that can break because Atlassian changed something is one GET,
    and the parsing it feeds is already covered.
    """
    from qikly.jira import criteria_for

    try:
        criteria, where = criteria_for(issue_key)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Could not read {issue_key}: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(
            "  Check JIRA_BASE_URL, that the issue key is right, and that the "
            "token has read access to that project.",
            file=sys.stderr,
        )
        return 2

    if not criteria:
        print(f"No acceptance criteria found in {issue_key} (looked in {where}).", file=sys.stderr)
        print(
            "  Prose is deliberately not split into criteria. Add a list to "
            "the issue, or use --criteria-from on a file you edit yourself.",
            file=sys.stderr,
        )
        return 2

    print(f"# {len(criteria)} criteria from {issue_key} ({where})")
    print("acceptance_criteria:")
    for item in criteria:
        print('  - "%s"' % item.replace("\\", "\\\\").replace('"', '\\"'))

    if not task_id:
        print(file=sys.stderr)
        print("  Paste this into your task file, or re-run with --task-id TASK.", file=sys.stderr)
        return 0

    return _append_criteria_to_task(task_id, criteria)


def _do_explain(task_id: str, as_json: bool, html_path: str | None = None) -> int:
    """
    Show the withholding rather than asserting it.

    `pytest tests/test_withholding.py` already proves it, and proves it to
    engineers. This shows it to everyone else: the criteria present in one
    column, absent from the other, in the text a real run would send.
    """
    from qikly.explain import build, render

    try:
        facts = build(task_id)
    except FileNotFoundError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    if as_json:
        import json as _json

        # The whole task text is the point on the console and noise in a
        # machine-readable document, where the counts and the verdict are what
        # a caller acts on.
        print(
            _json.dumps(
                {
                    k: v
                    for k, v in facts.items()
                    if k not in ("test_generation_sees", "coding_agent_sees")
                },
                indent=2,
            )
        )
    else:
        print(render(facts))

    if html_path is not None:
        from qikly.explain import render_html

        # Relative to where the command was typed, not the project root the
        # CLI has moved to, so the page lands where the user is looking.
        target = html_path or f"qikly_explain_{task_id}.html"
        if not os.path.isabs(target):
            target = os.path.join(INVOKED_FROM, target)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(render_html(facts))
        print(f"Wrote {target}", file=sys.stderr if as_json else sys.stdout)
    return 0 if facts["withheld_ok"] or not facts["criteria_count"] else 1


def _do_validate(tasks: str | None, as_json: bool) -> int:
    """Everything about a task file that can be known without calling anything."""
    from qikly.validate import check_all, render

    task_ids = [t.strip() for t in tasks.split(",")] if tasks else None
    results = check_all(task_ids)

    # Not in the JSON branch: that output is parsed, and a banner would be a
    # breaking change to anyone reading it with a script.
    if not as_json:
        stamp()

    if as_json:
        import json as _json

        print(
            _json.dumps(
                {
                    "tasks": {t: {"errors": e, "warnings": w} for t, (e, w) in results.items()},
                    "error_count": sum(len(e) for e, _ in results.values()),
                    "warning_count": sum(len(w) for _, w in results.values()),
                },
                indent=2,
            )
        )
        return 1 if any(e for e, _ in results.values()) else 0

    text, errors = render(results)
    print(text)
    _say_expanded(task_ids or [])
    return 1 if errors else 0


def _say_expanded(task_ids):
    """
    Each short answer as the criterion it becomes, so a person sees exactly
    what the test agent will be given before anything is spent.
    """
    from qikly.agent_api.agent_interface import task_config_path
    from qikly.score_questions import expand_answers

    for task_id in task_ids:
        try:
            with open(task_config_path(task_id), encoding="utf-8") as handle:
                _, expanded, _ = expand_answers(handle.read())
        except OSError:
            continue
        if expanded:
            print(f"{task_id}: your short answers, as the test agent gets them:")
            for answer, criterion in expanded:
                # None: answered "doesn't matter", so nothing goes to the agent.
                print(
                    f"  {answer:<6} ->  "
                    + (criterion if criterion is not None else "(doesn't matter: no test for this)")
                )
            print()


def _fill_criteria_from(text, doc, root):
    """Put a document's acceptance criteria into a freshly scaffolded task."""
    from qikly import from_doc as fd
    from qikly.criteria_import import parse_file

    path = doc if os.path.isabs(doc) else os.path.join(root, doc)
    if not os.path.isfile(path):
        return text, f"no such document: {shown(path)}"
    try:
        criteria = parse_file(path)
    except Exception as exc:  # noqa: BLE001
        return text, f"could not read {shown(path)}: {exc}"
    return fd.merge(text, criteria)


_HEADER = re.compile(r"^# The task file for (.+)\. Answer the questions under$")


def _module_of(task_file, as_written=False):
    """
    The module a --scaffold task file names on its first line, or None: as
    a path to compare, or `as_written`, as the file gives it, for printing.
    """
    try:
        # errors="replace": a file saved in another encoding is still read by
        # the run, so its first line must not end --validate in a traceback.
        with open(task_file, encoding="utf-8-sig", errors="replace") as handle:
            found = _HEADER.match(handle.readline().rstrip("\r\n"))
    except OSError:
        return None
    if not found:
        return None
    if as_written:
        return found.group(1)
    return os.path.normcase(os.path.abspath(os.path.join(INVOKED_FROM, found.group(1))))


def _tasks_by_module():
    """{module path: [task ids]} for every task file that names its module."""
    tasks_dir = os.path.join(INVOKED_FROM, "inputs_private", "config", "tasks")
    out = {}
    try:
        names = sorted(os.listdir(tasks_dir))
    except OSError:
        return out
    for name in names:
        if name.endswith(".yaml"):
            module = _module_of(os.path.join(tasks_dir, name))
            if module:
                out.setdefault(module, []).append(name[: -len(".yaml")])
    return out


def _task_ids_for(value, quiet=False):
    """
    The task ids for a --tasks, --validate, --explain or --take-tests value:
    task ids as given, or the module or folder --scaffold was run on. A task
    file names its module on its first line, so a module scaffolded under
    another name, with --task-id or beside a module of the same name, is
    still found. None, said why, when a path has no task file yet.
    """
    from qikly import score_questions, start

    tasks_dir = os.path.join(INVOKED_FROM, "inputs_private", "config", "tasks")
    by_module = _tasks_by_module()
    out = []
    for part in [t.strip() for t in value.split(",") if t.strip()]:
        where = part if os.path.isabs(part) else os.path.join(INVOKED_FROM, part)
        is_path = (
            part.lower().endswith(".py")
            or "/" in part
            or "\\" in part
            or (os.path.exists(where) and not re.match(r"^[A-Z][A-Z0-9_]*$", part))
        )
        if not is_path:
            out.append(part)
            continue
        if not os.path.exists(where):
            if not quiet:
                print(f"There is no file or folder at {where}.", file=sys.stderr)
            return None
        modules = start.modules_in(where) if os.path.isdir(where) else [where]
        found = []
        for m in modules:
            named = by_module.get(os.path.normcase(os.path.abspath(m)))
            if named:
                found += named
            else:
                # A task file written before its first line named the module.
                old = score_questions.task_for(m)
                path = os.path.join(tasks_dir, old + ".yaml")
                if os.path.isfile(path) and _module_of(path) is None:
                    found.append(old)
        if not found:
            if not quiet:
                from qikly.score_questions import _pasteable

                print(
                    f"There is no task file for {part} yet. Write it first:  "
                    f"qikly --scaffold {_pasteable(part)}",
                    file=sys.stderr,
                )
            return None
        out += found
    return ",".join(dict.fromkeys(out))


def _seed_module(task_id):
    """A task file's seed, where it is one module, for one written before
    task files named their module on their first line."""
    import yaml

    from qikly.agent_api.agent_interface import task_config_path

    try:
        with open(task_config_path(task_id), encoding="utf-8") as handle:
            seed = (yaml.safe_load(handle) or {}).get("seed") or {}
    except Exception:
        return None
    implementation = seed.get("implementation") if isinstance(seed, dict) else None
    return implementation if str(implementation or "").endswith(".py") else None


def _read_expanded(task_id):
    """
    A task file as both agents read it: short answers written out and the
    items answered "doesn't matter" removed. Returns (expanded, text), where
    `expanded` is expand_answers's (answer, criterion) pairs, or None when the
    file cannot be read.
    """
    from qikly.agent_api.agent_interface import task_config_path
    from qikly.score_questions import expand_answers

    try:
        with open(task_config_path(task_id), "rb") as handle:
            data = handle.read()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            import locale

            text = data.decode(locale.getpreferredencoding(False), errors="replace")
    except OSError:
        return None
    text, expanded, _ = expand_answers(text.replace("\r\n", "\n"))
    return expanded, text


def _all_todo(task_ids, decided_only=False):
    """
    The tasks among these with no real acceptance criterion: each is still a
    TODO, or was answered "doesn't matter". Judged on the file as the agents
    read it (the same text --validate checks), not on the raw YAML, where a
    bare `3` or `either` looks like an answer. With `decided_only`, only
    those holding an answer of "doesn't matter" (see --generate-criteria).
    """
    import yaml

    from qikly.score_questions import is_todo

    out = []
    for task_id in task_ids:
        read = _read_expanded(task_id)
        if read is None:
            continue
        expanded, text = read
        try:
            criteria = (yaml.safe_load(text) or {}).get("acceptance_criteria")
        except Exception:
            continue
        decided = any(criterion is None for _, criterion in expanded)
        if decided_only and not decided:
            continue
        if criteria is None and not decided:
            continue
        if not criteria or (isinstance(criteria, list) and all(is_todo(c) for c in criteria)):
            if criteria is None or isinstance(criteria, list):
                out.append(task_id)
    return out


def _say_take_tests(task_ids):
    """
    After a run of a task about code the person already has, the one step
    left: their own code under the tests the run wrote. A run only ever tested
    qikly's copy, so until then nothing has been said about theirs.
    """
    from qikly.agent_api.agent_interface import task_config_path
    from qikly.score_questions import _pasteable

    targets = []
    for task_id in task_ids:
        module = _module_of(task_config_path(task_id), as_written=True)
        if module is None:
            module = _seed_module(task_id)
            if module is None:
                continue
        # The module's path where it names this task alone; otherwise the
        # task id, which is never ambiguous.
        targets.append(
            _pasteable(module) if _task_ids_for(module, quiet=True) == task_id else task_id
        )
    if not targets:
        return
    print()
    print(f"Next: qikly --take-tests {','.join(targets)}")
    print("  copies the tests this run wrote into tests/qikly_generated/ and runs")
    print("  them on your own code, which this run never changed. A test that")
    print("  fails there is one to compare with its criterion: it says which")
    print("  side looks wrong, and the choice is yours.")


def _do_scaffold(
    source: str, task_id: str | None, doc: str | None = None, fresh: bool = False
) -> int:
    """
    Write the task file for existing Python code: one file, or a folder for
    one task file per module.

    Scaffolding from code means one of two jobs, and the command line cannot
    tell which: you want that code tested, or you want a fresh implementation
    of the same interface. Most people scaffolding from code they already have
    want the first, so that is the default, written as <NAME>_VERIFY.yaml, and
    `--fresh` writes the second, as <NAME>.yaml.

    It used to write both and ask you to delete one, which made the first thing
    a new user did a choice between two files they had not read yet.
    """
    root = INVOKED_FROM
    source = os.path.normpath(source if os.path.isabs(source) else os.path.join(root, source))
    if os.path.isdir(source):
        if fresh or doc or task_id:
            print("--fresh, --from-doc and --task-id take one file, not a folder.")
            return 2
        return _scaffold_folder(source)
    if not os.path.isfile(source):
        print(f"no such file: {source}")
        return 2
    return _scaffold_one(source, task_id, doc, fresh)


def _draft_answers(text, source, root, questions, brief=False):
    """
    (text, note): the task file with a first draft of its answers written by
    the spec agent, which reads the documentation and never the code, or the
    file as it was, with a line saying why, when there is no key or the draft
    could not be made. See spec_draft.py.
    """
    from qikly import spec_draft

    if os.environ.get(spec_draft.NO_DRAFT) == "1":
        return text, None
    try:
        from qikly.agent_api.providers.router import validate_config

        provider = validate_config()
    except Exception:
        if not brief:
            print(
                "  No API key is set, so the answers are left for you to write. With "
                "a key, --scaffold drafts them from your README, docs and docstrings."
            )
        return text, None
    name = os.path.basename(source)
    if len(spec_draft.documentation(source, root)) < spec_draft.MIN_DOCS:
        print(
            f"  {name} has no README and no docstrings, so there is nothing to draft "
            f"its answers from and they are left for you. A README saying what the "
            f"code is for, and its rules, is what the spec agent drafts from."
        )
        return text, None
    if not brief:
        print(
            f"Drafting the answers with {provider}: the spec agent reads {name}'s "
            f"README, docs and docstrings, never its code."
        )
    try:
        drafted = spec_draft.draft(source, root, questions)
    except KeyboardInterrupt:
        print("\n  Drafting stopped, so the answers are left for you to write.")
        return text, None
    except Exception as exc:  # noqa: BLE001
        print(
            f"  The draft could not be made ({type(exc).__name__}: {exc}), so the "
            f"answers are left for you to write."
        )
        return text, None
    if not drafted:
        print(
            "  The spec agent's reply could not be read, so the answers are left for you to write."
        )
        return text, None
    text, done, check = spec_draft.apply(text, drafted)
    note = (
        f"{done} of {len(questions)} answers drafted, {check} marked "
        f"{spec_draft.CHECK} to read first"
    )
    if drafted.get("dropped"):
        note += (
            f"; {drafted['dropped']} left as TODO because the quote given for it "
            f"is not in your documentation"
        )
    print(f"  {note}." if not brief else f"  {name}: {note}.")
    if drafted.get("requirements_dropped"):
        print(
            f"  The drafted line on what {name} is for gave away one of the answers, "
            f"and the coding agent reads that line, so it was not used: write it "
            f"yourself in place of the TODO."
        )
    return text, drafted


def _say_draft(drafted, dest, target):
    """The drafted answers on screen, the ones to check first, then the rest."""
    from qikly import spec_draft

    answers = sorted(drafted["answers"].items(), key=lambda kv: (not kv[1]["check"], kv[0]))
    print()
    print("  The draft:")
    if drafted.get("requirements"):
        print(f"    what it is for: {drafted['requirements']}")
    for _, answer in answers:
        tag = spec_draft.CHECK if answer["check"] else "docs "
        print(f"    {tag}  {answer['criterion']}")
    print(
        f"  {spec_draft.CHECK}: qikly's guess, so read it before you run; "
        f"docs: quoted from your README, docs or docstrings."
    )
    print(f"  To run it as it is:  qikly --tasks {target}")
    print(f"  To change an answer, edit:  {os.path.abspath(dest)}")


def _scaffold_folder(folder):
    """
    One task file per module that the folder's last --score asked about, the
    way --score on a folder scores every module in it. Modules it asked
    nothing about are left out: a task with no questions in it would only be
    a file of TODOs.
    """
    from qikly import score_questions, start

    root = INVOKED_FROM
    reports = os.path.join(root, "qikly-suite-score")
    asked = []
    for module in start.modules_in(folder):
        found, _ = score_questions.latest_for(module, reports)
        if found:
            asked.append(module)
    if not asked:
        from qikly.score_questions import _pasteable

        modules = [shown(m) for m in start.modules_in(folder)]
        print(
            f"{shown(folder)} is a folder. --scaffold writes a task file for each "
            f"module in it that its --score asked about, and none has been "
            f"asked about yet. Score it first:  qikly --score {_pasteable(shown(folder))}"
        )
        if modules:
            print("Or scaffold one module, for example:")
            print(f"    qikly --scaffold {_pasteable(modules[0])}")
            print(
                "The modules: "
                + ", ".join(modules[:10])
                + (f", and {len(modules) - 10} more" if len(modules) > 10 else "")
            )
        return 2
    print(
        f"Writing a task file for each of the {len(asked)} module"
        f"{'' if len(asked) == 1 else 's'} in {shown(folder)} your --score "
        f"asked about:"
    )
    written = 0
    for module in asked:
        written += _scaffold_one(module, None, None, False, brief=True) == 0
    print()
    if not written:
        return 2
    from qikly.score_questions import _pasteable

    path = _pasteable(shown(folder))
    print("  Next:")
    print("    1. answer the questions in each task file (lines starting #? are")
    print("       notes for you; a TODO you leave is skipped)")
    print(f"    2. check them, free:  qikly --validate {path}")
    print(f"    3. run them (needs an API key):  qikly --tasks {path}")
    return 0


def _scaffold_one(source, task_id, doc, fresh, brief=False):
    """The task file for one module. `brief`: one line, for a folder's list."""
    import yaml

    from qikly import start
    from qikly.scaffold import build_task, starter_columns

    root = INVOKED_FROM
    dest_dir = os.path.join(root, "inputs_private", "config", "tasks")
    name = os.path.basename(source)

    def refuse(reason):
        print(f"  {shown(source)}: not written, {reason}" if brief else reason)
        return 2

    inside = start.run_from_inside(source, root)
    if inside:
        return refuse(f"{shown(source)} is {inside}")
    seed_mode = None if fresh else "existing"
    text, problem = build_task(source, root, task_id=task_id, seed=seed_mode)
    if problem:
        return refuse(problem)
    if not fresh:
        # A module that imports its siblings needs its whole package seeded,
        # or qikly's copy fails on the import before any test runs.
        text = start.package_seed(text, source, root)
    # The questions a `--score` run raised about this file go into the
    # criteria section, where the answers belong. Not with --fresh, whose job
    # is a new implementation, and not with --from-doc, whose criteria come
    # from the document.
    asked, asked_on, found, drafted_answers = 0, None, [], None
    from qikly.scaffold import with_questions

    if not fresh and not doc:
        from qikly import score_questions

        found, asked_on = score_questions.latest_for(
            source, os.path.join(root, "qikly-suite-score")
        )
        if found:
            if not brief:
                print(
                    f"Running {name} beside the questions its score raised, "
                    f"for up to {start.HINT_BUDGET} seconds, in a separate "
                    f"process; nothing of yours is changed."
                )
            found = start.hinted(found, source, root)
            late = sum(1 for q in found if q.get("unhinted"))
            if late:
                print(
                    f"  Stopped after {start.HINT_BUDGET} seconds: {late} of the "
                    f"{len(found)} questions are written without numbered options, "
                    f"to answer in your own words."
                )
            # After the hints, which look a function up by its bare name.
            from qikly import spec_draft

            found = spec_draft.in_classes(found, start._read(source))
        text, used = with_questions(text, found, asked_on)
        asked = len(found) if used else 0

    if doc:
        text, doc_problem = _fill_criteria_from(text, doc, root)
        if doc_problem:
            return refuse(doc_problem)
    # build_task names the task, including the _VERIFY suffix, so this and the
    # MCP tool always agree on it.
    named = re.search(r'task_id:\s*"([^"]+)"', text)
    assert named is not None  # build_task always writes a task_id
    tid = named.group(1)
    dest = os.path.join(dest_dir, f"{tid}.yaml")
    mine = os.path.normcase(os.path.abspath(source))
    if os.path.exists(dest) and not fresh and not task_id and _module_of(dest) not in (None, mine):
        # Another module of the same name, in another folder, has this name:
        # take the parent folder's name too, then a number, and never write
        # into its task file or its data.
        from qikly.scaffold import VERIFY_SUFFIX

        base = tid[: -len(VERIFY_SUFFIX)]
        parent = re.sub(r"\W", "_", os.path.basename(os.path.dirname(mine))).upper()
        if not parent or parent[0].isdigit():
            # `01_extract` is a usual folder name and no import can start
            # with a digit: outputs.agent_src.code.2024_UTIL_VERIFY failed.
            parent = "DIR_" + parent
        for n in range(1, 100):
            candidate = f"{parent}_{base}" + (f"_{n}" if n > 1 else "")
            path = os.path.join(dest_dir, f"{candidate}{VERIFY_SUFFIX}.yaml")
            if not os.path.exists(path) or _module_of(path) == mine:
                break
        text, problem = build_task(source, root, task_id=candidate, seed=seed_mode)
        if problem:
            return refuse(problem)
        text = start.package_seed(text, source, root)
        if not doc:
            text, used = with_questions(text, found, asked_on)
            asked = len(found) if used else 0
        else:
            text, doc_problem = _fill_criteria_from(text, doc, root)
            if doc_problem:
                return refuse(doc_problem)
        tid = candidate + VERIFY_SUFFIX
        dest = os.path.join(dest_dir, f"{tid}.yaml")
    if os.path.exists(dest):
        return refuse(
            f"its task file already exists: {os.path.abspath(dest)}. "
            f"Edit that one, or move it aside to write it again"
            + ("." if brief else ", or pass --task-id to write a different name.")
        )
    if asked and not fresh and not doc:
        # Here, not earlier: after the name is settled and nothing already
        # exists, so a renamed task keeps its draft and no draft is paid for
        # that is then refused.
        text, drafted_answers = _draft_answers(text, source, root, found, brief)
    os.makedirs(dest_dir, exist_ok=True)
    with open(dest, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)

    # The data file. Never only a header: the rows are the values the tests
    # already call the code with, so they are real, and a person adds more.
    from qikly.validate import _input_exists

    inputs = (yaml.safe_load(text) or {}).get("inputs") or []
    columns = starter_columns(start._read(source))
    data_note, data_step = None, None
    for p in [p for p in inputs if not os.path.isfile(os.path.join(root, p))]:
        data = os.path.abspath(os.path.join(root, p))
        if _input_exists(p):
            # Not in this project, but a bundled example's data has the same
            # name. A file written here would replace that fixture for the
            # bundled task too, so nothing is written.
            from qikly.score_questions import _pasteable

            data_step = (
                f"{p} is also a bundled example's data, so give this "
                f"task its own name: move the task file aside and run  "
                f"qikly --scaffold {_pasteable(shown(source))} --task-id MY_NAME"
            )
        elif columns and p.lower().endswith(".csv"):
            rows = start.rows_from_tests(source, root, columns) if not fresh else []
            os.makedirs(os.path.dirname(data), exist_ok=True)
            import csv

            with open(data, "w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(columns)
                writer.writerows(rows)
            if rows:
                data_note = (
                    f"The data file has {len(rows)} row"
                    f"{'' if len(rows) == 1 else 's'} of values from your "
                    f"tests; add any your answers name:"
                )
            else:
                data_step = (
                    "add a few example rows to the data file. Its first "
                    "line already names the columns, one per named "
                    "argument, so add rows of values below it, separated "
                    "by commas, including the values your criteria name:"
                )
            data_note = (data_note + "\n      " + shown(data)) if data_note else None
            data_step = (data_step + "\n       " + data) if data_step else None
        elif columns is None:
            data_step = (
                "copy in a small real file of the kind your code reads, "
                "exactly as it arrives, header line included if it has "
                "one:\n       " + data
            )
        else:
            data_step = "add a small real sample of the data your code works on:\n       " + data

    if brief:
        print(f"  {shown(source)}: {shown(dest)}, {asked} question{'' if asked == 1 else 's'}")
        if data_step:
            print("    then " + data_step.replace("\n       ", "\n      "))
        return 0

    from qikly.score_questions import _pasteable

    path = _pasteable(shown(source))
    target = tid if fresh or task_id else path
    print(f"Wrote the task file for {name}:")
    # In full: it is the file every step below sends you to, and a relative
    # path is only right while you stay in this directory.
    print(f"    {os.path.abspath(dest)}")
    print()
    if fresh:
        print("  It writes a fresh implementation of the same interface. To test")
        print("  the code you already have instead, run it again without --fresh.")
    else:
        print("  It tests the code you already have. To write a fresh")
        print("  implementation of the same interface instead, add --fresh.")
    print()
    if doc:
        print(f"  Acceptance criteria came from {shown(doc)}.")
        print()
        print("  requirements is still yours: it says only to keep what the code")
        print("  does now, so say what the code must do, in your words.")
        print()
        print("  It is not filled from the document on purpose. The coding agent")
        print("  reads requirements, and a feature page usually restates its own")
        print("  acceptance criteria in the prose above them. Lifting that across")
        print("  would hand the criteria to the one agent that must never see")
        print("  them, by a route nobody would think to check.")
        print()
        print("  `qikly --validate` checks what you write there against the")
        print("  criteria and says so if the two say the same thing.")
    elif asked:
        print(
            f"  Its acceptance_criteria hold the {asked} question"
            f"{'' if asked == 1 else 's'} your --score run of {asked_on} raised."
        )
        drafted = "#? CHECK:" in text or "#? Drafted from" in text
        if drafted:
            print("  Each answer is a first draft by the spec agent, written without")
            print("  your code. Run it as it is, or read the ones marked CHECK first")
            print("  and change any that are wrong.")
        criteria_part = (
            text[text.index("acceptance_criteria:") :] if "acceptance_criteria:" in text else ""
        )
        if '- "TODO: ' in criteria_part:
            print(
                "  "
                + (
                    "Answer the questions it left as TODO"
                    if drafted
                    else "Replace each TODO line with your answer"
                )
                + ", with an option's number or a"
            )
            print("  sentence naming a value someone could check. A TODO you leave is")
            print("  skipped. Lines starting #? are notes for you: no agent reads them.")
        from qikly.score_questions import REQUIREMENT_MARK

        if REQUIREMENT_MARK in text:
            print("  Replace the requirements line too, marked TODO: MODIFY THIS:,")
            print("  with what the module is for in your own words.")
    elif not fresh:
        print("  No --score of it was found here, so there are no questions in it")
        print("  yet: write criteria of your own under acceptance_criteria, or")
        print(f"  move this file aside, run  qikly --score {path}  and scaffold again.")
    else:
        print("  It needs two sections from you, and neither can be derived from")
        print("  the code:")
        print("    requirements         the decisions: what the code must do, in your words")
        print("    acceptance_criteria  the consequences: what must hold, with boundary values")
    if drafted_answers and drafted_answers.get("answers"):
        _say_draft(drafted_answers, dest, target)
    if data_note:
        print()
        print("  " + data_note)
    steps = []
    if data_step:
        steps.append(data_step)
    left = (
        '- "TODO: ' in text[text.index("acceptance_criteria:") :]
        if "acceptance_criteria:" in text
        else True
    )
    if drafted_answers and drafted_answers.get("answers"):
        steps.append(
            "read the draft above, CHECK first, and change any answer you "
            "disagree with in the task file"
            + ("; answer or leave the ones left as TODO" if left else "")
        )
    else:
        steps.append(
            "answer the questions in the task file above"
            if asked
            else "fill in the task file above"
        )
    steps.append(f"check it, free:  qikly --validate {target}")
    steps.append(f"run it (needs an API key):  qikly --tasks {target}")
    print()
    print("  Next:")
    for number, step in enumerate(steps, 1):
        print(f"    {number}. {step}")
    return 0


def _do_criteria_from(source: str, task_id: str | None) -> int:
    """
    Lift acceptance criteria out of wherever they were already written.

    The blank `acceptance_criteria:` list is the biggest thing between someone
    and a first run, and for most teams the list is not actually blank: it is
    sitting in a ticket, written before any code was cut, because their process
    asked for it. This reads that ticket.

    Printing is the default and writing needs --task-id, because criteria are
    the one input the whole tool is judged against. Silently editing them is
    not a thing this should ever do without being asked by name.

    Only the YAML goes to stdout. Every explanation goes to stderr, so

        qikly --criteria-from ticket.md >> inputs_private/config/tasks/T.yaml

    appends a valid block rather than a block with advice wedged into the
    middle of it. A command whose output is meant to be pasted has to be
    pipeable, or the advice is worth less than the friction it adds.
    """
    from qikly.criteria_import import parse_file

    root = INVOKED_FROM
    path = source if os.path.isabs(source) else os.path.join(root, source)
    if not os.path.isfile(path):
        print(f"no such file: {path}", file=sys.stderr)
        return 2

    criteria = parse_file(path)
    if not criteria:
        print(f"No acceptance criteria found in {shown(path)}.", file=sys.stderr)
        print(file=sys.stderr)
        print("  Looked for a bullet list, an 'Acceptance Criteria' section, and", file=sys.stderr)
        print(
            "  Gherkin scenarios. Prose is deliberately not split into criteria:", file=sys.stderr
        )
        print("  a rule nobody wrote is exactly the invented bar this tool argues", file=sys.stderr)
        print("  against. Add a list and run this again.", file=sys.stderr)
        return 2

    print(f"# {len(criteria)} criteria from {shown(path)}")
    print("acceptance_criteria:")
    for item in criteria:
        print(f'  - "{item.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"')

    if not task_id:
        print(file=sys.stderr)
        print("  Paste this into your task file, or re-run with --task-id TASK to", file=sys.stderr)
        print("  have it written in for you.", file=sys.stderr)
        return 0

    return _append_criteria_to_task(task_id, criteria)


def shown(path, root=None):
    """
    A path as a reader wants to see it.

    A file outside the project relpaths into a wall of "..", which is worse
    than the absolute path it came from.
    """
    try:
        rel = os.path.relpath(path, root or INVOKED_FROM)
    except ValueError:
        return path  # on another drive, where no relative path exists
    return path if rel.startswith("..") else rel


def _append_criteria_to_task(task_id, criteria):
    """
    Write criteria into a task that has none. Shared by both importers, so a
    ticket read from a file and the same ticket read from Jira cannot end up
    with two different rules about overwriting.
    """
    import yaml

    root = INVOKED_FROM
    dest = os.path.join(root, "inputs_private", "config", "tasks", f"{task_id}.yaml")
    if not os.path.isfile(dest):
        print(file=sys.stderr)
        print(f"  No such task: {shown(dest)}", file=sys.stderr)
        print("  Create it with --init or --scaffold first, then run this again.", file=sys.stderr)
        return 2
    with open(dest, encoding="utf-8") as handle:
        text = handle.read()
    # Read as both agents read it, with short answers written out and the
    # questions answered "doesn't matter" removed; raw, a bare `3` looked like
    # a criterion the file already had.
    from qikly.score_questions import expand_answers, is_todo

    expanded_text, answers, problems = expand_answers(text)
    if problems:
        # An answer that could not be read is written back as a TODO, which
        # looks like a placeholder, so without this the person's answer (a
        # refused number, say) would be deleted along with the question.
        print(file=sys.stderr)
        print(
            f"  {task_id} has an answer that could not be read, so nothing was written over it:",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"    {problem}", file=sys.stderr)
        print("  Fix that answer (or put the TODO back) and run this again.", file=sys.stderr)
        return 2
    existing = (yaml.safe_load(expanded_text) or {}).get("acceptance_criteria") or []
    decided = sum(1 for _, criterion in answers if criterion is None)
    if decided and (not existing or all(is_todo(c) for c in existing)):
        print(file=sys.stderr)
        print(
            f"  {task_id} has {decided} question{'s' if decided != 1 else ''} "
            f'answered "doesn\'t matter", which are decisions, so nothing was '
            f"written over them.",
            file=sys.stderr,
        )
        print(
            "  Change those answers (or delete the questions) and run this again.", file=sys.stderr
        )
        return 2
    # A placeholder qikly wrote itself is not a bar to protect. --scaffold
    # seeds a TODO line so the shape of the file is obvious, and treating that
    # as real criteria blocked the natural sequence: scaffold from your code,
    # then import the criteria from the ticket that described it.
    from qikly.score_questions import is_todo

    placeholder = bool(existing) and all(is_todo(c) for c in existing)
    if placeholder:
        # Drop the placeholder block so the new criteria are the file's only
        # bar, rather than being appended under a TODO nobody meant to keep.
        kept, skipping = [], False
        for line in text.splitlines():
            if line.startswith("acceptance_criteria:"):
                skipping = True
                continue
            # Every indented line belongs to the block, not only the "  - "
            # that opens an item: --scaffold's placeholder wraps onto a second
            # line, and skipping just the first left that continuation behind
            # as a stray scalar, so the file stopped being valid YAML.
            if skipping and (not line.strip() or line[:1] in (" ", "\t")):
                continue
            skipping = False
            kept.append(line)
        text = "\n".join(kept).rstrip("\n") + "\n"
        with open(dest, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    if existing and not placeholder:
        print(file=sys.stderr)
        print(
            f"  {task_id} already has acceptance_criteria, so nothing was written.", file=sys.stderr
        )
        print("  Merging two bars automatically would be a guess about which rule", file=sys.stderr)
        print("  wins. Paste what you want from the list above.", file=sys.stderr)
        return 2

    block = "acceptance_criteria:\n" + "".join(
        '  - "%s"\n' % item.replace("\\", "\\\\").replace('"', '\\"') for item in criteria
    )
    with open(dest, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(("" if text.endswith("\n") else "\n") + "\n" + block)
    print(file=sys.stderr)
    print(f"  Written into {shown(dest)}.", file=sys.stderr)
    print("  Read them before you run. They are the standard the code is judged", file=sys.stderr)
    print("  against, and a criterion that came out of a ticket is a draft.", file=sys.stderr)
    return 0


def main() -> int | None:
    from qikly.console import use_utf8

    use_utf8()

    args = _parse_args()
    # Refuse mixed modes before dispatch. Some other modes can spend a model budget.
    for mode in (
        "bad_inputs",
        "find_candidates",
        "check_tests",
        "audit",
    ):
        if getattr(args, mode) is None:
            continue
        # --audit prints its report as JSON with the global --json flag.
        allowed = {mode, "json"} if mode == "audit" else {mode}
        others = sorted(
            flag
            for dest, (default, flag) in args._qikly_options.items()
            if dest not in allowed and getattr(args, dest, default) != default
        )
        if others:
            flag = args._qikly_options[mode][1]
            print(
                f"{flag} runs on its own and cannot be combined with {', '.join(others)}.",
                file=sys.stderr,
            )
            return 2
    # --check-tests has two forms, told apart by the first word: a test FILE, or
    # a replay of a control and trigger on two checkouts given as key=value words
    # or one .yaml, .yml or .json config file.
    replay = config = False
    if args.check_tests is not None and len(args.check_tests) == 1:
        from qikly.compare_checkouts import OPTIONAL, REQUIRED

        words = args.check_tests[0]
        if not words:
            print(
                "Give --check-tests a test file or replay words:\n"
                "  qikly --check-tests FILE [case=ID ...] [plugins=NAME,NAME]\n"
                "  qikly --check-tests base=DIR patch=DIR module=NAME control=NODEID "
                "trigger=NODEID [KEY=VALUE ...]\n"
                "  qikly --check-tests CONFIG.yaml\n"
                f"Replay keys, required: {', '.join(REQUIRED)}. "
                f"Optional: {', '.join(OPTIONAL)}.",
                file=sys.stderr,
            )
            return 2
        first = words[0]
        config = first.lower().endswith((".yaml", ".yml", ".json"))
        replay = config or (
            not os.path.isfile(os.path.join(INVOKED_FROM, first))
            and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", first) is not None
        )
        keys = {word.partition("=")[0] for word in words[1:] if "=" in word}
        if replay and not config:
            keys.add(first.partition("=")[0])
        if (replay and "case" in keys) or (not replay and keys & {"base", "patch"}):
            print(
                "Give --check-tests either a test FILE with optional case=ID words, or "
                "replay words with base= and patch= (or one config file), not both.",
                file=sys.stderr,
            )
            return 2
    if replay:
        from qikly.compare_checkouts import compare_spec

        try:
            report = compare_spec(args.check_tests[0], INVOKED_FROM, config=config)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2))
        return {"candidate": 0, "signature_matched": 0, "both_pass": 3, "inconclusive": 1}[
            report["verdict"]
        ]

    from qikly.orchestrator.orchestrator import discover_task_ids
    from qikly.agent_api.providers.router import validate_config

    if args.audit is not None:
        from qikly.audit import audit

        if len(args.audit) != 1:
            print("Give --audit once.", file=sys.stderr)
            return 2
        return audit(args.audit[0], INVOKED_FROM, as_json=args.json)
    if args.check_tests is not None:
        from qikly.check_draft import check

        if len(args.check_tests) != 1:
            print("Give --check-tests once.", file=sys.stderr)
            return 2
        filename, *words = args.check_tests[0]
        return check(filename, INVOKED_FROM, words)
    if args.propose_unit_tests:
        from qikly.generate_unit import generate

        others = [
            flag
            for dest, (default, flag) in args._qikly_options.items()
            if dest not in ("propose_unit_tests", "tasks", "seed")
            and getattr(args, dest) != default
        ]
        if others or not args.tasks:
            print(
                "Use qikly --propose-unit-tests --tasks SHIPPING_VERIFY "
                "with one task and an optional --seed.",
                file=sys.stderr,
            )
            return 2
        if os.path.realpath(INVOKED_FROM) != os.path.realpath(os.getcwd()):
            print("Run --propose-unit-tests from the Qikly project root.", file=sys.stderr)
            return 2
        resolved = _task_ids_for(args.tasks)
        if resolved is None:
            return 2
        if not resolved or "," in resolved:
            matched = f" Matched {resolved.replace(',', ', ')}." if resolved else ""
            print(
                f"--propose-unit-tests needs exactly one task.{matched} "
                "Name one task ID or a module with one task.",
                file=sys.stderr,
            )
            return 2
        seed = args.seed if args.seed is not None else _seed()
        return generate(resolved, seed)

    # --seed sets the one variable every model call already reads. Three runs
    # of jambo's task under the default seed wrote byte-identical tests, so
    # "three runs" were one sample.
    if args.seed is not None:
        os.environ["AGENT_SEED"] = str(args.seed)

    # Before the update check, on purpose. This prints a block to be pasted into
    # a config file, and the update notice goes to stdout: a pasted "qikly X is
    # available" line inside mcp.json is a parse error, in the one file the
    # user was trying to fix.
    if args.mcp_config:
        return _do_mcp_config(args.mcp_config)

    if args.install_mcp:
        return _do_install_mcp(args.install_mcp, args.dry_run, args.force, args.lock_task_files)

    # Once per invocation, before any work, and before the early returns below.
    # It sat after them, which quietly exempted --scaffold and --check-criteria:
    # two commands someone uses repeatedly, and therefore two of the better
    # moments to mention a new release. Safe here because it needs no provider
    # key, times out in 1.5 seconds, and is silent on every failure path.
    #
    # Not literally every invocation: --version and --help are argparse actions
    # that print and exit inside _parse_args() on the line above, so they never
    # reach this. That is deliberate rather than an oversight. The notice goes
    # to stdout, and `qikly --version` is the one command a script is likely to
    # parse, so adding a second line to it would break callers to tell them
    # something they did not ask for.
    #
    # Skipped for --criteria-from-docs for the same reason: its stdout is YAML
    # to be pasted, and an audit showed the notice landing in it as a junk key
    # that yaml.safe_load accepted silently. Only the notice is skipped. An
    # earlier fix dispatched the command above this point, which also skipped
    # the misattached-flag guard below.
    # --json for the same reason: the notice would sit above the document and
    # break whatever parses it.
    if not args.criteria_from_docs and not args.json:
        try:
            from qikly.version_check import check_for_update, repeat_notice

            check_for_update()
            # And the same courtesy for the Skill, which pip cannot upgrade
            # because it lives in the user's project rather than in the
            # package.
            stale_skill_notice()
            # And again on the way out. A run prints for minutes, so the
            # opening line has scrolled away by the time anyone reads the
            # result. atexit rather than a wrapper around the body below,
            # because main() returns from a dozen places and one of them
            # would eventually be missed.
            atexit.register(repeat_notice)
        except Exception:
            pass

    # The steps take the path the person gave --score and --scaffold, so no
    # one has to learn that pricing.py's task is called PRICING_VERIFY.
    if isinstance(args.validate, str):
        if args.tasks:
            print("--validate takes a path or --tasks, not both.", file=sys.stderr)
            return 2
        args.tasks, args.validate = args.validate, True
    for name in ("tasks", "take_tests", "explain"):
        value = getattr(args, name)
        if value:
            resolved = _task_ids_for(value)
            if resolved is None:
                return 2
            setattr(args, name, resolved)

    if args.take_tests:
        from qikly import take_tests

        return take_tests.main(args.take_tests, INVOKED_FROM)

    # These run before anything else and exit: they exist to make a project
    # runnable, so they must work when nothing is configured yet and must not
    # require a provider key.
    if args.run:
        from qikly import runs

        run_id = runs.start(args.run)
        print(run_id)
        return 0
    if args.status:
        from qikly import runs

        return _print_run(runs.status(args.status))
    if args.runs:
        from qikly import runs

        found = runs.list_runs()
        if not found:
            print("no runs recorded in %s" % runs.runs_dir())
            return 0
        for item in found:
            _print_run(item, brief=True)
        return 0

    # A flag that modifies another flag does nothing on its own, and until this
    # guard existed it did nothing *silently*: the dispatch chain fell through
    # to a normal run, so `qikly --fresh` (meaning `--scaffold X --fresh`) spent
    # real money running every task in the project rather than saying what it
    # should have been attached to. --html has had this check since it shipped;
    # these are the ones it missed.
    #
    # --by was deliberately absent for exactly the reason above: it carried a
    # default, so a --by the user typed was indistinguishable from the one
    # argparse supplied. That reasoning was right about the symptom and wrong
    # about the fix. `qikly --by week` fell through to the ordinary run path
    # and, with a provider key set, started a real one. The default now lives
    # in _do_trends and the flag is guarded like every other.
    for flag, given, wants, example in (
        ("--fresh", args.fresh, "--scaffold", "qikly --scaffold my_module.py --fresh"),
        (
            "--from-doc",
            args.from_doc is not None,
            "--scaffold",
            "qikly --scaffold my_module.py --from-doc feature.md",
        ),
        (
            "--task-id",
            args.task_id is not None,
            "--scaffold, --criteria-from or --criteria-from-jira",
            "qikly --scaffold my_module.py --task-id MY_TASK",
        ),
        (
            "--lock-task-files",
            args.lock_task_files,
            "--install-mcp",
            "qikly --install-mcp claude --lock-task-files",
        ),
        (
            "--force",
            args.force,
            "--install-mcp or --install-skill",
            "qikly --install-mcp claude --force",
        ),
        ("--demo-dir", args.demo_dir is not None, "--demo", "qikly --demo --demo-dir ./try-it"),
        # These two were missed, and missing them was not cosmetic. Neither
        # triggers the scoring branch on its own, so `qikly --score-mutants 5`
        # fell through to the ordinary run path and started a real, billed run
        # over every bundled task. An audit reproduced it by accident and spent
        # money doing so.
        (
            "--score-mutants",
            args.score_mutants is not None,
            "--score-suite, or --score with --with-tests",
            "qikly --score-suite --tasks CALC_TAX --score-mutants 8",
        ),
        (
            "--score-kinds",
            args.score_kinds is not None,
            "--score",
            "qikly --score pricing.py --with-tests tests/ --score-kinds arguments",
        ),
        (
            "--extra-faults",
            args.extra_faults is not None,
            "--score",
            "qikly --score pricing.py --with-tests tests/ --extra-faults faults.jsonl",
        ),
        (
            "--score-exhaustive",
            bool(args.score_exhaustive),
            "--score",
            "qikly --score pricing.py --with-tests tests/ --score-exhaustive",
        ),
        (
            "--score-coverage",
            args.score_coverage,
            "--score or --score-suite",
            "qikly --score pricing.py --with-tests tests/ --score-coverage",
        ),
        (
            "--score-recheck",
            bool(args.score_recheck),
            "--score",
            "qikly --score pricing.py --with-tests tests/ --score-recheck",
        ),
        (
            "--score-seed",
            args.score_seed is not None,
            "--score-suite, or --score with --with-tests",
            "qikly --score-suite --tasks CALC_TAX --score-seed 3",
        ),
        (
            "--score-workers",
            args.score_workers is not None,
            "--score-suite, or --score with --with-tests",
            "qikly --score pricing.py --with-tests tests/ --score-workers 2",
        ),
        # Found by the audit of the fix above, which is the point of auditing
        # a fix: the same unguarded fallthrough, in the sibling flag nobody
        # thought to check. Given alone it reached the ordinary run path and
        # was stopped only by a missing provider key.
        (
            "--changed-since",
            args.changed_since is not None,
            "--score",
            "qikly --score pricing.py --changed-since origin/main",
        ),
        (
            "--max-missed",
            args.max_missed is not None,
            "--score",
            "qikly --score pricing.py --max-missed 0",
        ),
        (
            "--artifacts-url",
            args.artifacts_url is not None,
            "--pr-comment",
            "qikly --pr-comment --artifacts-url https://ci.example.com/build/12",
        ),
        # The third one, and the one three separate audits walked past. --html
        # has had this check since it shipped and --json, which sits beside it
        # and is read by four different commands, never did.
        (
            "--json",
            args.json,
            "--score, --validate, --explain, --trends, --compare-criteria or --audit",
            "qikly --validate --json",
        ),
        # The fourth, found by the audit of the test written to catch the
        # third. See the test's own note on why it did not.
        ("--by", args.by is not None, "--trends", "qikly --trends --by week"),
        # The fifth. --repeats is the only option here that spends a model
        # budget on its own, so an unattached one is worse than a no-op.
        (
            "--repeats",
            args.repeats,
            "--compare-prompts",
            "qikly --compare-prompts CALC_TAX --repeats 3",
        ),
        # --seed alone fell through to the ordinary run path, like --repeats:
        # caught by the smoke test the day the flag was added.
        (
            "--seed",
            args.seed is not None,
            "--scaffold, --tasks, --demo, --propose-fixtures or --compare-criteria",
            "qikly --tasks pricing.py --seed 2",
        ),
    ):
        if not given:
            continue
        attached = {
            "--fresh": bool(args.scaffold),
            "--from-doc": bool(args.scaffold),
            "--task-id": bool(args.scaffold or args.criteria_from or args.criteria_from_jira),
            # Both installers take it. Listing only one here is what made
            # `--install-skill --force` exit 2 before it reached its handler,
            # while three separate places documented it as working.
            "--force": (args.install_mcp is not None or args.install_skill is not None),
            "--lock-task-files": args.install_mcp is not None,
            "--demo-dir": args.demo,
            "--score-mutants": bool(args.score_suite or args.score_code or args.score_tests),
            "--score-seed": bool(args.score_suite or args.score_code or args.score_tests),
            "--extra-faults": bool(args.score_code),
            "--score-exhaustive": bool(args.score_code),
            "--score-recheck": bool(args.score_code),
            "--score-coverage": bool(args.score_code or args.score_suite),
            "--score-kinds": bool(args.score_code),
            "--score-workers": bool(args.score_suite or args.score_code or args.score_tests),
            "--changed-since": bool(args.score_code),
            "--max-missed": bool(args.score_code),
            "--artifacts-url": bool(args.pr_comment),
            "--json": bool(
                args.validate
                or args.explain
                or args.trends
                or args.compare_criteria
                or args.score_code
            ),
            "--by": bool(args.trends),
            "--repeats": bool(args.compare_prompts),
            "--seed": bool(
                args.scaffold
                or args.tasks
                or args.demo
                or args.propose_fixtures
                or args.compare_criteria
            ),
        }[flag]
        if not attached:
            print(f"{flag} goes with {wants}, as in: {example}", file=sys.stderr)
            return 2

    # A demo inside a demo nests throwaway folders nobody can tell apart, and
    # the inner one is deleted with the outer. Checked here rather than in
    # _run_demo because the provider-key check runs first and would report a
    # missing key instead, which is true and useless.
    if args.demo and args.demo_dir is None and _refuse_inside_demo():
        return 2

    if args.criteria_from_docs:
        return _do_criteria_from_docs(args.criteria_from_docs, _seed())
    if args.init or args.example:
        return _do_init(with_example=args.example)
    if args.scaffold:
        return _do_scaffold(args.scaffold, args.task_id, args.from_doc, fresh=args.fresh)
    if args.criteria_from:
        return _do_criteria_from(args.criteria_from, args.task_id)
    if args.criteria_from_jira:
        return _do_criteria_from_jira(args.criteria_from_jira, args.task_id)
    if args.compare_criteria:
        return _do_compare_criteria(args.compare_criteria, args.json)
    if args.trends:
        return _do_trends(args.tasks, args.by, args.json)
    if args.compare_prompts:
        return _do_compare_prompts(args.compare_prompts, args.repeats or 0)
    if args.pr_comment:
        return _do_pr_comment(args.tasks, args.artifacts_url)
    if args.html is not None and not args.explain:
        print("--html goes with --explain, as in: qikly --explain CALC_TAX --html", file=sys.stderr)
        return 2
    if args.explain:
        if "," in args.explain:
            print(
                f"--explain shows one task at a time. Name one module, or one "
                f"of: {args.explain.replace(',', ', ')}",
                file=sys.stderr,
            )
            return 2
        return _do_explain(args.explain, args.json, args.html)
    if args.validate:
        return _do_validate(args.tasks, args.json)
    if args.check_criteria:
        return _do_check_criteria(args.tasks)
    if args.propose_fixtures:
        return _do_propose_fixtures(args.tasks)
    if args.install_skill:
        return _do_install_skill(args.install_skill, args.force, args.dry_run)
    if args.bad_inputs is not None:
        return _do_bad_inputs(args)
    if args.find_candidates is not None:
        return _do_find_candidates(args)
    if args.score_suite or args.score_code or args.score_tests:
        return _do_score(args)

    if args.demo and not args.tasks:
        task_ids = [DEMO_TASK]
    else:
        task_ids = [t.strip() for t in args.tasks.split(",")] if args.tasks else discover_task_ids()
    task_ids = [t for t in task_ids if t]
    if not task_ids:
        print("No tasks found in config/tasks/, bundled or private (and none given via --tasks).")
        sys.exit(1)

    # A task whose criteria are all still TODO would run with none, since a
    # run skips them, and spend money testing nothing anyone decided.
    # With --generate-criteria a file with no criteria at all gets a draft, but
    # one holding "doesn't matter" answers is never generated over, so it is
    # still a run with nothing to test.
    unanswered = _all_todo(task_ids, decided_only=args.generate_criteria)
    if unanswered and args.tasks:
        print(
            f"Nothing to test yet in {', '.join(unanswered)}: every "
            f"acceptance criterion is still a TODO or was answered \"doesn't "
            f'matter", and a run skips both. Pick a behaviour or write an '
            f"answer for at least one, then run it again.",
            file=sys.stderr,
        )
        sys.exit(2)
    if unanswered:
        print(
            f"Leaving out {', '.join(unanswered)}: nothing to test in it yet, "
            f"since every acceptance criterion is still a TODO or answered "
            f'"doesn\'t matter".'
        )
        task_ids = [t for t in task_ids if t not in unanswered]
        if not task_ids:
            sys.exit(2)

    # Fail fast on a misconfigured/unsupported LLM_PROVIDER or a missing
    # required env var, before spawning any per-task process -- otherwise
    # every task's process would hit (and print) the same error separately,
    # once real work is already underway.
    try:
        provider = validate_config()
    except RuntimeError as e:
        print(f"LLM configuration error: {e}")
        sys.exit(1)
    # The demo spawns this same entry point as a child, so without the guard
    # the provider banner appears twice, once from each process.
    if not os.environ.get("QIKLY_QUIET_BANNER"):
        from qikly.agent_api.providers.router import effective_model, speed_notice

        model = effective_model(provider)
        print(f"LLM provider: {provider} (model={model})")
        for line in speed_notice(provider, model):
            print(line)

    # After validate_config() so a missing API key fails before we create a
    # demo directory that would then sit there empty.
    if args.demo:
        sys.exit(_run_demo(task_ids, args.demo_dir))

    # Set before the task processes are spawned, because each inherits the
    # environment and nothing else carries this down to where a patch is
    # applied.
    from qikly import approval

    if args.dry_run and args.review_patches:
        print(
            "--dry-run and --review-patches contradict each other: one applies "
            "nothing, the other asks. Pick one."
        )
        sys.exit(2)
    if args.dry_run:
        os.environ[approval.ENV_MODE] = approval.DRY_RUN
        print(
            "Dry run: every patch will be generated and written to "
            "outputs/logs/patches/, and none will be applied. The run cannot "
            "converge, which is what you asked for."
        )
    if args.review_patches:
        if len(task_ids) > 1:
            print(
                "--review-patches runs one task at a time. Tasks run "
                "concurrently in separate processes, so several would compete "
                "for the same terminal and you could not tell which patch you "
                "were approving. Re-run with --tasks naming one."
            )
            sys.exit(2)
        os.environ[approval.ENV_MODE] = approval.REVIEW
        print(
            "Reviewing patches: each one is printed and waits for y/N. Anything else declines it."
        )

    # Said before the spend, not after. The moment someone hesitates is the
    # moment before they press enter, and a receipt afterwards does not help
    # with the decision they were making.
    try:
        from qikly import forecast

        print(forecast.render(forecast.estimate(task_ids, _effective_model(provider))))
    except Exception:
        pass

    seed_env = os.environ.get("AGENT_SEED")
    seed = int(seed_env) if seed_env else HARDCODED_SEED

    print("Project root:", PROJECT_ROOT)
    print(f"Running {len(task_ids)} task(s), one process each: {', '.join(task_ids)}")
    if seed is not None:
        print(f"Model seed {seed}, so a rerun repeats this one as closely as the provider allows.")

    processes = [
        multiprocessing.Process(
            target=_run_task_process,
            args=(task_id, seed, args.generate_criteria, args.resume),
            name=task_id,
        )
        for task_id in task_ids
    ]
    for p in processes:
        p.start()
    try:
        for p in processes:
            p.join()
    except KeyboardInterrupt:
        # Ctrl+C arrives while the parent is blocked in join(). Without this it
        # raises here, the parent unwinds, and the children keep running and
        # keep printing, so the console looks like it ignored the interrupt
        # entirely. Reported from a Windows shell, where it is worst: the only
        # process that reacted is the one that had stopped waiting.
        #
        # terminate() reaches the task process and nothing below it, and a task
        # spends most of its wall clock inside subprocess.run around pytest or
        # around the `patch` CLI. So this waits for each one to actually go,
        # rather than announcing the run stopped while a pytest nobody is
        # supervising is still writing to the iteration log.
        print()
        print("Interrupted. Stopping %d task process(es)." % len(processes))

        # The tree first, and the ordering is the whole fix. Asking the task
        # to stop politely and then taking its tree does not work: once the
        # task has exited there is no live parent to walk from, its pytest has
        # been reparented, and the tree kill finds nothing. Measured exactly
        # that way round, which is how the previous version came to print
        # "Stopped" beside a pytest that was still running.
        #
        # So the graceful step is given up deliberately. A run the user has
        # abandoned is not worth a process that outlives the message saying it
        # stopped, and the records that matter are written atomically
        # (runs.py's temp-file-and-replace) or one appended line at a time.
        for p in processes:
            if p.pid and p.is_alive():
                _kill_process_tree(p.pid, p.name)
        for p in processes:
            p.join(timeout=10)

        still = [p.name for p in processes if p.is_alive()]
        if still:
            # Said plainly rather than swallowed: a half-stopped run can still
            # be writing, and this line used to promise it was not.
            print(
                "  still running: %s. Check before starting the same task again." % ", ".join(still)
            )
        else:
            print("Stopped. Anything already written is under outputs/.")
        sys.exit(130)

    failed = [p.name for p in processes if p.exitcode != 0]
    _say_take_tests(task_ids)
    if failed:
        print(f"Task(s) failed: {', '.join(failed)}")
        sys.exit(1)

    print("All tasks passed.")


if __name__ == "__main__":
    # sys.exit(main()), not main(). The console-script wrapper setuptools
    # generates does this for you, so `qikly --validate` exited 2 on a
    # failure while `python -m qikly.cli --validate` exited 0 on the same
    # failure, printing the same message. A pipeline gating on the second
    # would have read every failure as a pass.
    sys.exit(main())
