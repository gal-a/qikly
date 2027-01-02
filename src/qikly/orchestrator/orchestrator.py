import ast
import contextlib
import hashlib
import json
import uuid
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime

import yaml

from qikly.agent_api.agent_interface import (
    agent_generate_fix,
    agent_generate_patch,
    agent_src_code_path,
    task_config_path,
    agent_generate_integration_tests,
    agent_generate_system_tests,
    agent_generate_unit_tests,
    criteria_batches,
)
from qikly import approval
from qikly.agent_tools import junit
from qikly.agent_tools.apply_patch import apply_patch
from qikly.agent_tools import run_tests as run_tests_mod
from qikly.agent_tools.run_tests import run_tests
from qikly.agent_api.usage import BudgetExceeded
from qikly.agent_tools.inspect_code import inspect_failure, failure_signature
from qikly.orchestrator.write_scope import (
    blocked_fault_message,
    implicated_files,
    unreachable_import_hint,
    unwritable_imports,
    workaround_warning,
)
from qikly.paths import (
    PUBLIC_INPUTS_DIR,
    ensure_task_data,
    list_input_dir,
    private_input_path,
    private_inputs_dir,
    project_root,
)

LOG_DIR = "outputs/logs"
PATCH_DIR = "outputs/logs/patches"
GENERATED_TESTS_ROOT = "outputs/tests"

DEFAULT_STAGE_ORDER = ["integration", "system", "unit"]
DEFAULT_MAX_ATTEMPTS_PER_STAGE = 10
TASK_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# stage name -> (generator function, filename for the generated test file)
TEST_GENERATORS = {
    "integration": (agent_generate_integration_tests, "test_integration.py"),
    "system": (agent_generate_system_tests, "test_system.py"),
    "unit": (agent_generate_unit_tests, "test_unit.py"),
}

_BATCH_OVERRIDE = None


def criteria_per_batch():
    """
    How many acceptance criteria one test-generation call is shown.

    0, the default, means one call carrying the whole bar, which is the
    behaviour every published number was measured under. A positive value
    splits the bar and makes one call per batch, so a longer bar produces more
    test code instead of the same amount spread thinner. Set under
    `test_generation:` in settings.yaml.
    """
    if _BATCH_OVERRIDE is not None:
        return _BATCH_OVERRIDE
    section = load_settings().get("test_generation") or {}
    try:
        return int(section.get("criteria_per_batch", 0) or 0)
    except (TypeError, ValueError):
        return 0


def diagnostic_feedback():
    """
    How much of a failure the coding agent is shown: "full" or "staged".

    "full", the default, hands over pytest's default traceback, which is what
    every published convergence figure was measured under. "staged" starts at
    the least detail that can still locate a fault and adds more only when a
    patch has failed to change the outcome. Set under `agent:` in
    settings.yaml.

    Off by default deliberately. The mechanism is one pytest flag and carries
    little implementation risk, but nobody has measured what starting narrow
    does to convergence, and ten runs per arm could not tell a small change
    from noise. Until that measurement exists the published numbers describe
    "full" and only "full".
    """
    section = load_settings().get("agent") or {}
    value = str(section.get("diagnostic_feedback", "full") or "full").strip().lower()
    return value if value in ("full", "staged") else "full"


def traceability_markers_visible():
    """
    Whether the coding agent sees `# Criteria: N` lines. Default false.

    The opposite default to `diagnostic_feedback`, and for the opposite
    reason. Withholding a docstring is a real trade, so it stays off until
    somebody measures it. Withholding a criterion's *number* trades nothing:
    the number is not a rule and no repair has ever turned on one. Set
    `traceability_markers_visible: true` under `agent:` to restore the old
    behaviour, which is what every published convergence figure was measured
    under; the markers are not repair-relevant, so this is not expected to
    move those figures, and "not expected to" is not a measurement.
    """
    section = load_settings().get("agent") or {}
    return bool(section.get("traceability_markers_visible", False))


def _hide_markers():
    """One place, so a new call site cannot quietly reopen the channel."""
    return not traceability_markers_visible()


# Attempts per rung for the time-based backstop below.
_ESCALATE_EVERY = 3


def traceback_mode_for(ineffective_streak, mode=None, attempts=0):
    """
    The traceback rung to run the next attempt at.

    Under "staged" the rung is the higher of two signals, and it needs both.

    The first is a patch that applied cleanly and left the failure signature
    untouched: nothing was learned, so show more next time. That is the
    sharpest signal available and it drives escalation one rung at a time.

    The second is simply how many attempts this stage has taken. Added after
    an audit on 2026-09-22 found the first signal blind in precisely the cases
    that need it most. `ineffective_streak` counts *identical* consecutive
    failures, and it is reset whenever the signature changes or a patch fails
    to apply. So the two stall patterns this codebase already has names for,
    oscillation (two tests disagreeing, each patch fixing one and breaking the
    other, see `_disagreement_hint`) and patches that repeatedly fail to
    apply, both reset the streak every iteration and would have pinned the
    agent at the narrowest rung for a whole stage. The backstop makes the
    ladder depend on elapsed effort as well as on repetition, so a stage
    always reaches the full traceback whatever shape its stall takes.

    Either way "staged" converges on "full", which is where it and the default
    agree. Staged can cost extra iterations; it cannot strand a run at a rung
    that will never be enough.
    """
    if (mode or diagnostic_feedback()) != "staged":
        return run_tests_mod.TB_FULL
    by_streak = max(int(ineffective_streak or 0), 0)
    by_attempts = max(int(attempts or 0), 0) // _ESCALATE_EVERY
    index = min(max(by_streak, by_attempts), len(run_tests_mod.TB_LADDER) - 1)
    return run_tests_mod.TB_LADDER[index]


@contextlib.contextmanager
def criteria_batching(value):
    """
    Force a batch size for the enclosed convergence, overriding settings.

    Exists so an experiment can hold suite SIZE constant while varying the
    criteria. A larger suite rejects foreign code more often whether or not
    its bar is stricter, so comparing two arms of unequal size cannot separate
    a better bar from more tests.
    """
    global _BATCH_OVERRIDE
    previous = _BATCH_OVERRIDE
    _BATCH_OVERRIDE = value
    try:
        yield
    finally:
        _BATCH_OVERRIDE = previous


@contextlib.contextmanager
def criteria_batching_disabled():
    """
    Run the enclosed convergence with one generation call for the whole bar.

    For a convergence whose only purpose is to produce an implementation to
    look at, a bigger suite is pure cost: more calls, more iterations, and a
    much higher chance of exhausting the budget before any code exists. The
    refinement loop is exactly that case, and when batching was first switched
    on its internal convergence began failing so often that refinement
    returned no new criteria on 14 of 24 attempts, against 3 of 16 before.
    """
    global _BATCH_OVERRIDE
    previous = _BATCH_OVERRIDE
    _BATCH_OVERRIDE = 0
    try:
        yield
    finally:
        _BATCH_OVERRIDE = previous


TRANSACTIONS_PATH = None  # set per run in orchestrate()
# The run's own timestamp and stage list, exposed for the same reason
# TRANSACTIONS_PATH is: the CLI has to assemble this run's artifacts after
# orchestrate() returns, and re-deriving a timestamp there would produce a
# different one and silently point at nothing.
RUN_TIMESTAMP = None

RUN_TIMESTAMP_ENV = "QIKLY_RUN_TIMESTAMP"


def _injected_run_timestamp():
    """
    A run timestamp chosen by whoever started this process, or None.

    Validated rather than trusted: it becomes part of several file paths, so a
    value with a separator in it would write outside the run's directories.
    """
    import re

    value = (os.environ.get(RUN_TIMESTAMP_ENV) or "").strip()
    if not value:
        return None
    return value if re.fullmatch(r"\d{8}_\d{6}", value) else None


RUN_STAGES = ()
SAVE_TRANSACTIONS = True  # overridden per run from settings.yaml


def load_settings():
    """
    The bundled defaults, with your inputs_private/config/settings.yaml
    overlaid on top if you have one.

    Overlaid one top-level section at a time, not merged key by key: setting
    `orchestrator.max_retries_per_stage` privately keeps the bundled
    `orchestrator.test_order`, but a private `orchestrator:` section that
    omits a key it doesn't care about still inherits it. Whole-file
    replacement was the alternative and it's worse -- it means every private
    settings file has to restate every default, and silently drifts the day
    a new default is added.
    """
    settings = {}
    for path in (
        os.path.join(PUBLIC_INPUTS_DIR, "config", "settings.yaml"),
        os.path.join(project_root(), private_inputs_dir(), "config", "settings.yaml"),
    ):
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f) or {}
        for section, value in loaded.items():
            if isinstance(value, dict) and isinstance(settings.get(section), dict):
                settings[section].update(value)
            else:
                settings[section] = value
    if not settings:
        raise FileNotFoundError(
            f"No settings.yaml found. Expected bundled defaults at "
            f"{os.path.join(PUBLIC_INPUTS_DIR, 'config', 'settings.yaml')}"
        )
    return settings


def discover_task_ids():
    """
    List every task_id with a config in config/tasks/, across both the
    bundled examples and your own inputs_private/ -- the default set run.py
    runs when no specific task is requested. A private task file shadows a
    bundled one of the same name rather than running twice.
    """
    return sorted(
        os.path.splitext(os.path.basename(p))[0]
        for p in list_input_dir("config/tasks")
        if p.endswith(".yaml")
    )


def verify_task_id(task_id):
    """
    task_id namespaces this task's own inputs_private/data/, outputs/data/,
    outputs/tests/, and outputs/agent_src/code/ subtrees, so any number of
    differently shaped V&V tasks -- including several running concurrently
    in separate processes -- can coexist in this same project without their
    files colliding. It must double as a Python package segment (test files
    import the generated code through it), hence the identifier
    restriction. task_id is supplied by the caller (see run.py); this just
    validates it and confirms config/tasks/<task_id>.yaml agrees
    with itself, catching a renamed file whose internal task_id wasn't
    updated to match.
    """
    if not task_id or not TASK_ID_RE.match(task_id):
        raise ValueError(
            f"task_id must be a valid identifier (letters/digits/underscore, "
            f"not starting with a digit) -- got {task_id!r}"
        )
    path = task_config_path(task_id)
    if not os.path.exists(path):
        raise FileNotFoundError(f"task config not found at: {path}")
    with open(path, "r", encoding="utf-8") as f:
        task_config = yaml.safe_load(f) or {}
    configured_id = task_config.get("task_id")
    if configured_id != task_id:
        raise ValueError(
            f"{path} is named for task_id {task_id!r} but its own task_id "
            f"field says {configured_id!r} -- rename the file or fix the field"
        )
    return task_id


def _say_what_validate_finds(task_id, printer=print):
    """
    A run never called `--validate`, so an answer it could not read, `1)` or
    `first`, was left out of the run without a word, and the person found
    out only from tests that never asked their question. Say what --validate
    would have said, before anything is spent. Said, not enforced: the run
    goes ahead as it always has, and a check that fails here never stops it.
    """
    # All of it inside the try, printing included: a message that quotes an
    # arrow or a Hebrew letter could not be written to a cp1252 stream, and
    # that ended the run this exists only to inform.
    try:
        from qikly.validate import check_task

        errors, _ = check_task(task_config_path(task_id))
        if errors:
            printer(
                f"[{task_id}] WARNING: qikly --validate finds {len(errors)} "
                f"problem(s) in this task file. The run goes ahead as it is, "
                f"and any criterion it cannot read is left out of it:"
            )
            for error in errors:
                printer(f"[{task_id}]   - {error}")
            printer(
                f"[{task_id}]   Fix them and run  qikly --validate --tasks "
                f"{task_id}  to check, before the next run."
            )
        return errors
    except Exception:
        return []


def _warn_if_no_acceptance_criteria(task_id):
    """
    acceptance_criteria isn't required by anything in this file -- test
    generation (agent_generate_*_tests, agent_api/agent_interface.py) reads
    the task config in full regardless of whether it's set, and the coding
    agent's prompts only ever strip it if it's there. So a task missing it
    doesn't error, it just quietly loses the whole point: without a bar
    sharper than `requirements`, the coding agent has nothing hidden to fail
    against, and the run will likely converge trivially on the first
    attempt instead of exercising the FIX/PATCH loop at all. Surfaced as a
    warning, not an error, since an empty-criteria run is still valid to
    run deliberately (e.g. orchestrator/tuning/refine_acceptance_criteria.py's
    first round starts from a freshly-generated list, not a hand-written
    one -- see docs/TASK_FILE_REFERENCE.md#auto-generating-acceptance-criteria).
    """
    # As test generation will read it: criteria left as TODO are skipped,
    # so a file of nothing but TODOs has none.
    # Read as test generation reads it: a BOM or the local encoding is fine
    # there, and plain UTF-8 here stopped the run before it began.
    from qikly.agent_api.agent_interface import _read_task

    task_config = yaml.safe_load(_read_task(task_id)) or {}
    if not task_config.get("acceptance_criteria"):
        print(
            f"[{task_id}] WARNING: no acceptance_criteria defined. Test generation "
            f"only has `requirements` to work with, so this run will likely converge "
            f"on the first attempt instead of exercising the FIX/PATCH loop. See "
            f"docs/TASK_FILE_REFERENCE.md#auto-generating-acceptance-criteria. Re-run with "
            f"--generate-criteria to have run.py generate and save a first draft for "
            f"you to review. That run stops after drafting (exit 2)."
        )


def generate_and_write_acceptance_criteria_if_missing(task_id, seed=None):
    """
    Explicit, opt-in *criteria seeding* for a task with no acceptance_criteria
    yet (run.py --generate-criteria) -- generates a one-shot first draft
    (agent_generate_acceptance_criteria) and writes it directly into this
    task's real config file.

    This is deliberately different from orchestrator/tuning/{eval,refine}_
    acceptance_criteria.py, which never write to a task's real config: those
    tools exist to evaluate generation quality against a task's existing,
    hand-tuned ground truth, so overwriting it would destroy the thing being
    measured. A task with no acceptance_criteria at all has no ground truth
    to protect -- writing a first draft is the actual point here, not a
    side effect to avoid. Always prints what it did (loudly, not silently)
    since a generated draft landing in version control unannounced would be
    a surprise worth avoiding.

    Does nothing and returns False if acceptance_criteria is already
    present, so a hand-tuned bar is never clobbered. Returns True if it
    generated and wrote a draft.
    """
    from pathlib import Path
    from qikly.agent_api.agent_interface import agent_generate_acceptance_criteria
    from qikly.criteria import items, write_criteria
    from qikly.score_questions import expand_answers

    path = Path(task_config_path(task_id))
    text = path.read_bytes().decode("utf-8")
    rows = items(text.lstrip("\ufeff"))
    if any(row.status == "unconstrained" for row in rows):
        print(
            f'[{task_id}] Questions answered "doesn\'t matter" are decisions, so nothing was generated.'
        )
        return False
    if any(row.status != "todo" for row in rows) or expand_answers(text)[2]:
        return False
    if not rows and (yaml.safe_load(text) or {}).get("acceptance_criteria"):
        return False

    print(
        f"[{task_id}] --generate-criteria: no acceptance_criteria yet, generating a first draft from requirements alone..."
    )
    try:
        criteria = agent_generate_acceptance_criteria(task_id, seed=seed)
    except Exception as exc:
        raise RuntimeError(
            "Draft failed. No authoritative checks ran. Review the task and retry."
        ) from exc
    if not criteria:
        print(f"[{task_id}] No proposals returned. The task file is unchanged.")
        return False

    out_path = private_input_path(f"config/tasks/{task_id}.yaml")
    write_criteria(out_path, text, criteria, proposals=True, create=Path(out_path) != path)
    print(
        f"[{task_id}] --generate-criteria: wrote {len(criteria)} auto-generated "
        f"acceptance_criteria to {out_path}. This is a first draft, not hand-tuned "
        f"ground truth -- review it (see docs/TASK_FILE_REFERENCE.md#auto-generating-acceptance-criteria) "
        f"rather than treating it as settled."
    )
    return True


def resolve_stage_order(settings):
    """
    Use settings.yaml's orchestrator.test_order when it's a sane permutation
    of the known stages, otherwise fall back to the default. "unit" must run
    last regardless of what the config says: it's generated from the code
    under test, which doesn't exist until the integration stage's interface-
    discovery bootstrap has created it and system has exercised it end-to-end.

    Two further things depend on "unit" being last, so don't relax this:
    regression re-checks only re-run *earlier* stages, so the last stage is
    never itself re-checked (nothing runs after it that could break it), and
    the bootstrap probe below targets stages[0], which must be a stage whose
    tests were written without seeing the implementation.
    """
    configured = (settings.get("orchestrator") or {}).get("test_order")
    if not configured:
        return DEFAULT_STAGE_ORDER
    if sorted(configured) != sorted(DEFAULT_STAGE_ORDER) or configured[-1] != "unit":
        return DEFAULT_STAGE_ORDER
    return configured


def log_transaction(entry):
    """
    Append one JSON event to this run's transactions log. Stamps "ts" (ISO
    timestamp) automatically so consumers (orchestrator/reports/report.py,
    orchestrator/reports/metrics_report.py, orchestrator/live_view.py) can
    compute durations and tail the log for live progress without every call
    site having to pass its own timestamp.
    """
    if not SAVE_TRANSACTIONS:
        return
    entry = {"ts": datetime.now().isoformat(), **entry}
    with open(TRANSACTIONS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()


def generate_patch_id():
    return str(uuid.uuid4())[:8]


def ensure_dirs(run_patch_dir):
    os.makedirs(run_patch_dir, exist_ok=True)


def backup_and_clear_agent_src(run_timestamp, agent_src_dir):
    """
    Start each run from a clean outputs/agent_src/code/<task_id>/, moving
    whatever's there into a timestamped folder under
    outputs/agent_src/code/<task_id>/old/ first. agent_src_dir is already
    task-specific (see agent_src_code_path()), so two tasks' runs -- even
    concurrent ones in separate processes -- never touch the same directory.
    """
    if not os.path.isdir(agent_src_dir):
        return

    entries = [e for e in os.listdir(agent_src_dir) if e != "old"]
    if not entries:
        return

    backup_dir = os.path.join(agent_src_dir, "old", run_timestamp)
    os.makedirs(backup_dir, exist_ok=True)

    for name in entries:
        shutil.move(os.path.join(agent_src_dir, name), os.path.join(backup_dir, name))


def backup_and_clear_generated_tests(run_timestamp, tests_dir):
    """
    Move any test files generated by a previous run out of tests_dir into a
    timestamped backup folder under tests_dir/old/ before this run generates
    fresh ones -- mirrors backup_and_clear_agent_src().
    """
    if not os.path.isdir(tests_dir):
        return

    entries = [e for e in os.listdir(tests_dir) if e != "old"]
    if not entries:
        return

    backup_dir = os.path.join(tests_dir, "old", run_timestamp)
    os.makedirs(backup_dir, exist_ok=True)

    for name in entries:
        shutil.move(os.path.join(tests_dir, name), os.path.join(backup_dir, name))


def load_seed_spec(task_id):
    """
    Read a task's optional `seed:` block, which lets a user supply their own
    starting point instead of having this run generate one:

        seed:
          implementation: "seeds/CALC_TAX/calc.py"   # file or directory
          tests:
            integration: "seeds/CALC_TAX/test_integration.py"
            unit: "seeds/CALC_TAX/unit/"             # file or directory

    Returns (implementation_path_or_None, {stage: path}). Paths are relative
    to the project root (everything here runs after chdir_to_project_root()).

    Both keys are optional and independent: seed the code, seed some or all
    test stages, seed both, or neither. Seeding tests for a stage suppresses
    generation for that stage only. Seeding the implementation suppresses the
    interface-discovery bootstrap, since there is already code to test.

    Note that acceptance_criteria are *already* user-supplied by default --
    hand-writing them in the task config is the normal path, and
    --generate-criteria is the opt-in for a task that has none. So this
    completes the set: all three inputs to the loop (criteria, code, tests)
    can come from outside it.
    """
    with open(task_config_path(task_id), "r", encoding="utf-8") as f:
        task_config = yaml.safe_load(f) or {}
    seed = task_config.get("seed") or {}
    if not isinstance(seed, dict):
        raise ValueError(
            f"[{task_id}] `seed:` must be a mapping with optional "
            f"`implementation:` and `tests:` keys -- got {type(seed).__name__}"
        )
    implementation = seed.get("implementation")
    tests = seed.get("tests") or {}
    if not isinstance(tests, dict):
        raise ValueError(
            f"[{task_id}] `seed.tests:` must be a mapping of stage name to "
            f"path (e.g. `integration: path/to/test_integration.py`) -- got "
            f"{type(tests).__name__}"
        )
    unknown = sorted(set(tests) - set(TEST_GENERATORS))
    if unknown:
        raise ValueError(
            f"[{task_id}] `seed.tests:` names unknown stage(s) {unknown} -- "
            f"valid stages are {sorted(TEST_GENERATORS)}"
        )
    return implementation, tests


def seed_filename(src):
    """
    The name a seeded file goes in under, or None to keep its own.

    Only a single file whose stem Python cannot import is renamed, to the name
    `--scaffold` wrote into interface.module: my-calc.py goes in as my_calc.py.
    A package keeps its folder name, which is part of its imports.
    """
    if not src or not os.path.isfile(src):
        return None
    from qikly.scaffold import importable

    stem = os.path.splitext(os.path.basename(src))[0]
    return None if importable(stem) == stem else importable(stem) + ".py"


def install_seed(src, dest_dir, filename=None, keep_directory_name=False):
    """
    Copy a seed file or directory into dest_dir, which the caller has already
    reset. Copying *after* the reset rather than skipping the reset is
    deliberate: every run still starts from one declared state, so repeated
    runs of a task stay comparable to each other and no run inherits the
    previous run's residue. The declared state is just a supplied one instead
    of an empty one.

    A single file keeps its own basename unless `filename` overrides it --
    the implementation's basename has to match the task's interface.module,
    so it is renamed only when its own name cannot be imported (my-calc.py
    goes in as my_calc.py, the name --scaffold wrote), while a seeded test
    file is renamed to the
    canonical name for its stage.

    Returns the list of paths written.
    """
    if not os.path.exists(src):
        raise FileNotFoundError(
            f"seed path not found: {src} (paths are relative to the project root, {project_root()})"
        )
    # A seeded *package* keeps its own folder name, because the name is part
    # of the code: `from mypkg.money import to_cents`, which is how most real
    # packages refer to themselves, stops resolving the moment `mypkg/` is
    # flattened away. Seeded test directories do not do this, and neither did
    # implementations before 0.5.5; see the matrix in
    # tests/test_multi_module_seed.py for what each shape does.
    if keep_directory_name and os.path.isdir(src):
        name = os.path.basename(os.path.normpath(src))
        # Validated rather than trusted. `seed.implementation: ".."` is an
        # easy thing to write, paths here are relative to the project root,
        # and `basename(normpath(".."))` is `".."`, which would send the
        # install one level up into outputs/agent_src/code/ itself, the
        # directory every task shares. Worse, the destination then contains
        # the source, so the walk below recurses into what it has just
        # written and copies until the path length runs out. Found by audit
        # 2026-09-29, before release.
        # `os.altsep` is None on POSIX, and `"" in name` is true of every
        # string, so the obvious `(os.altsep or "") in name` spelling rejects
        # every package on Linux while passing on Windows, where altsep is
        # "/". The separator checks are belt-and-braces anyway: `basename`
        # has already removed anything that could contain one.
        if name in ("", ".", "..") or os.sep in name or (os.altsep and os.altsep in name):
            raise ValueError(
                f"seed.implementation must name a directory, not a path that "
                f"resolves to {name!r}: {src}. Point it at the package folder "
                f'itself, for example `implementation: "mypkg"`.'
            )
        # A package seed makes this name importable for the whole test
        # subprocess, and PYTHONPATH sits ahead of the standard library. A
        # package called `json` or `types` would therefore shadow the real one
        # for every module in the run, including pytest's own imports, and the
        # failures that follow name anything except their cause. Refused here,
        # where the message can say what to do, rather than discovered later.
        if name in sys.stdlib_module_names:
            raise ValueError(
                f"seed.implementation names a package called {name!r}, which is "
                f"also a standard-library module. Seeding it would shadow the "
                f"real one for everything the run imports. Rename the package, "
                f"or seed the single module instead of the directory."
            )
        dest_dir = os.path.join(dest_dir, name)

    if os.path.isdir(src):
        # The condition that actually matters, and the one a name check
        # cannot see. If the destination lies inside the source, the walk
        # below recurses into the files it has just written and copies until
        # the path length runs out, having meanwhile pulled other tasks'
        # implementations into the nest. Rejecting `..` by name caught one
        # spelling of that; an audit on 2026-09-29 pointed
        # `seed.implementation` at `outputs/agent_src`, whose basename is
        # perfectly ordinary, and reproduced the whole thing. So the check
        # asks about the relationship rather than about the name.
        source = os.path.normcase(os.path.abspath(src))
        target = os.path.normcase(os.path.abspath(dest_dir))
        if target == source or target.startswith(source + os.sep):
            raise ValueError(
                f"seed.implementation points at {src}, which contains the "
                f"directory the run installs into ({dest_dir}). Copying it "
                f"would copy the copy. Point it at the package holding your "
                f"code, somewhere outside outputs/."
            )
    os.makedirs(dest_dir, exist_ok=True)
    written = []

    if os.path.isfile(src):
        target = os.path.join(dest_dir, filename or os.path.basename(src))
        shutil.copy2(src, target)
        return [target]

    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "old")]
        rel = os.path.relpath(root, src)
        target_root = dest_dir if rel == "." else os.path.join(dest_dir, rel)
        os.makedirs(target_root, exist_ok=True)
        for name in files:
            if name.endswith(".pyc"):
                continue
            target = os.path.join(target_root, name)
            shutil.copy2(os.path.join(root, name), target)
            written.append(target)

    if not written:
        raise ValueError(f"seed directory contained no files to copy: {src}")
    return written


def _has_top_level_test(tree):
    return any(
        isinstance(node, ast.FunctionDef) and node.name.startswith("test_") for node in tree.body
    )


def validate_seed_tests(stage, installed):
    """
    Same guard as _validate_generated_tests below, applied to a seeded stage.
    A seeded suite gates the run exactly as a generated one does, so the same
    failure mode applies: an unparseable or empty suite makes pytest report a
    collection error or "no tests collected", the loop reads that as an
    ordinary test failure, and the coding agent burns its whole budget on a
    problem that is in the test file rather than in its code.

    Unlike generated tests this raises instead of retrying. There is no second
    sample to draw from a file the user wrote, so the useful response is to
    stop immediately and say what is wrong with it.

    Checks are collective across the stage, since a seeded directory may
    legitimately split helpers out from tests: every .py file must parse, and
    at least one must be named test_*.py and contain a def test_* function,
    which is what pytest will actually collect.
    """
    problems = []
    collectible = []

    for path in installed:
        if not path.endswith(".py"):
            continue
        with open(path, "rb") as f:
            raw = f.read()
        try:
            # Parse the bytes so Python honors the file's encoding declaration.
            tree = ast.parse(raw, path)
            compile(tree, path, "exec")
        except (SyntaxError, RecursionError, MemoryError, ValueError) as e:
            problems.append(f"{path} is not valid Python: {e}")
            continue
        if os.path.basename(path).startswith("test_") and _has_top_level_test(tree):
            collectible.append(path)

    if not collectible:
        problems.append(
            "nothing here is collectible: pytest only picks up files named "
            "test_*.py containing `def test_*` functions"
        )

    if problems:
        raise ValueError(
            f"seeded {stage} tests would gate this run but are unusable:\n  - "
            + "\n  - ".join(problems)
        )


def _validate_generated_tests(source, stage):
    """
    Catch a garbage LLM test-generation response before it's used to gate
    the whole pipeline. Without this, invalid syntax or a file with no
    test_ functions would just make pytest report "no tests collected" (or
    a collection error) as a normal test failure -- and the coding agent
    would then burn its entire attempt budget on a failure it structurally
    cannot fix, since the problem is the test file, not its code.
    Returns an error string, or None if the source looks usable.
    """
    filename = f"<generated {stage} tests>"
    try:
        tree = ast.parse(source, filename)
        compile(tree, filename, "exec")
    except (SyntaxError, RecursionError, MemoryError, ValueError) as e:
        return f"generated {stage} test file is not valid Python: {e}"

    if any(
        isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("test_")
        for node in ast.walk(tree)
    ):
        # pytest runs an async test only through a plugin: without one it
        # skips it (before 8.4) or fails it (since), and either way the test
        # says nothing about the code. Any one is refused, not only a file of
        # them: a mixed file failed on correct code every attempt. Said
        # plainly, because this goes back to the agent, which, told only "no
        # test_ functions", wrote the same async tests three times running.
        return (
            f"generated {stage} test file has `async def test_` functions, "
            f"which pytest does not run here: without a plugin it skips or "
            f"fails them. Write each as `def test_...` and call the async "
            f"function with asyncio.run(...)"
        )
    if not _has_top_level_test(tree):
        return f"generated {stage} test file contains no test_ functions"

    # A test that reads a name before anything assigns it raises NameError on
    # every run, so it fails identically every iteration and the coding agent
    # has nothing to learn from. That is the case this whole function's
    # docstring describes, and until now it caught only the syntactic half of
    # it. Measured on the worked example: 4 runs in 37 failed, every one of
    # them on a test flagged by this check, and it flags nothing else in 513
    # real generated files.
    from qikly.agent_tools.undefined_names import describe as _undefined

    detail = _undefined(source)
    if detail:
        return f"generated {stage} test file uses a name before assigning it: {detail}"

    # A test whose only assertion is always true passes whatever the code
    # does. On jambo the test agent called clear_ref_cache(namespace=None) and
    # then `assert True`, so the planted fault it should have caught escaped.
    from qikly.agent_tools.vacuous_tests import REFUSAL, describe as _vacuous

    detail = _vacuous(source)
    if detail:
        return f"generated {stage} test file {REFUSAL}: {detail}"

    return None


GENERATE_TESTS_MAX_ATTEMPTS = 3


def generate_and_write_tests(stage, tests_dir, task_id, seed=None, guidance=None):
    """
    Call the LLM to generate the test file for `stage` and write it to
    <tests_dir>/<stage>/<filename>. Returns the written path.
    Retries generation up to GENERATE_TESTS_MAX_ATTEMPTS times if the result
    fails basic validation -- a syntax error is a one-off generation
    mistake, not a sign the model can't do the task, so a run shouldn't
    crash outright on the first two failures in a row when a third
    independent sample is likely to succeed.

    Each retry perturbs the seed (seed+attempt-1) rather than reusing the
    exact same one. When a run seed is set, generation is deliberately
    near-deterministic (see README.md's Determinism note) -- confirmed
    directly: retrying with the identical seed reproduced the exact same
    invalid line, byte-for-byte, three times in a row on a real run, so a
    same-seed retry was providing no real second chance at all. This only
    affects internal test-generation retries; the seed passed everywhere
    else (FIX/PATCH, the run's other test stages) is untouched, so run-level
    reproducibility is unaffected.
    """
    generator, filename = TEST_GENERATORS[stage]
    batches = criteria_batches(task_id, criteria_per_batch())

    stage_dir = os.path.join(tests_dir, stage)
    os.makedirs(stage_dir, exist_ok=True)
    # A rejected later batch must not leave a half-rewritten suite for --resume.
    with tempfile.TemporaryDirectory(dir=tests_dir) as pending:
        names = []
        offset = 0
        for index, batch in enumerate(batches, start=1):
            source = _generate_one(stage, generator, task_id, seed, batch, index, guidance=guidance)
            if batch is not None:
                # Each prompt numbers its own slice from one.
                source += f"\n# qikly criterion range: {offset + 1}-{offset + len(batch)}\n"
                offset += len(batch)
            # Separate modules let pytest collect same-named tests from different batches.
            name = filename if len(batches) == 1 else f"{filename[:-3]}_{index}.py"
            test_path = os.path.join(stage_dir, name)
            candidate = os.path.join(pending, name)
            with open(candidate, "w", encoding="utf-8", newline="\n") as f:
                f.write(source)
            # Read the bytes as pytest will, including any encoding declaration.
            with open(candidate, "rb") as f:
                compile(f.read(), test_path, "exec")
            names.append(name)

        for index, (name, batch) in enumerate(zip(names, batches), start=1):
            test_path = os.path.join(stage_dir, name)
            os.replace(os.path.join(pending, name), test_path)
            log_transaction(
                {
                    "stage": stage,
                    "test_path": test_path,
                    "batch": index,
                    "batches": len(batches),
                    "criteria_in_batch": None if batch is None else len(batch),
                    "action": "tests_generated",
                }
            )

    return os.path.join(stage_dir, names[0])


def _takes_guidance(generator):
    import inspect

    try:
        params = inspect.signature(generator).parameters
    except (TypeError, ValueError):
        return False
    return "guidance" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def _generate_one(
    stage,
    generator,
    task_id,
    seed,
    criteria,
    batch_index,
    guidance=None,
    *,
    check=None,
    record=None,
):
    """
    One generation call, retried on invalid output.

    Each retry perturbs the seed rather than reusing it: with a run seed set,
    generation is near-deterministic, and a same-seed retry was confirmed to
    reproduce the identical invalid line three times in a row, so it provided
    no second chance at all. Batches perturb it further so two batches of the
    same task do not come back as the same file.
    """
    record = record or log_transaction
    source, rejected = None, None
    for attempt in range(1, GENERATE_TESTS_MAX_ATTEMPTS + 1):
        attempt_seed = seed
        if seed is not None:
            attempt_seed = seed + attempt - 1 + 1000 * (batch_index - 1)
        # A retry is told why the last draft was refused. A new seed alone
        # left inflect's run with three invalid files and no run at all: the
        # model never learned what was wrong. The reason is about its own
        # file, a syntax error or an undefined name, so it carries nothing of
        # the code under test.
        told = guidance
        if rejected:
            told = ((guidance + "\n\n") if guidance else "") + (
                f"Your previous draft of this file was rejected: {rejected}. "
                f"Write the whole file again, as valid Python."
            )
        # Guidance is passed only when there is some, so a generator written
        # before it existed, or a test's stand-in, keeps working unchanged.
        extra = {"guidance": told} if told and _takes_guidance(generator) else {}
        source = generator(task_id, seed=attempt_seed, criteria=criteria, **extra)
        error = _validate_generated_tests(source, stage)
        if not error and check:
            error = check(source)
        if not error:
            return source
        # On the last attempt, a file refused only for an always-true assert
        # keeps its tests with that assert taken out: one `assert True` in a
        # file of good tests should cost the assert, not the whole run.
        from qikly.agent_tools.vacuous_tests import REFUSAL, strip as _strip_vacuous

        if attempt == GENERATE_TESTS_MAX_ATTEMPTS and REFUSAL in error:
            stripped = _strip_vacuous(source)
            if (
                stripped != source
                and not _validate_generated_tests(stripped, stage)
                and (not check or not check(stripped))
            ):
                record(
                    {
                        "stage": stage,
                        "error": error,
                        "source": source,
                        "attempt": attempt,
                        "action": "tests_generation_vacuous_stripped",
                    }
                )
                return stripped
        rejected = error
        if attempt < GENERATE_TESTS_MAX_ATTEMPTS:
            record(
                {
                    "stage": stage,
                    "error": error,
                    "source": source,
                    "attempt": attempt,
                    "action": "tests_generation_invalid_retry",
                }
            )
        else:
            # Log the invalid source before raising: otherwise the only trace
            # of what the model produced is the error message, which is not
            # enough to tell a one-off fluke from a prompt problem.
            record(
                {
                    "stage": stage,
                    "error": error,
                    "source": source,
                    "attempt": attempt,
                    "action": "tests_generation_invalid_failed",
                }
            )
            raise RuntimeError(
                f"LLM-generated {stage} tests failed validation "
                f"{GENERATE_TESTS_MAX_ATTEMPTS} times in a row: {error}"
            )
    return source


def agent_src_has_code(agent_src_dir):
    if not os.path.isdir(agent_src_dir):
        return False
    for root, dirs, files in os.walk(agent_src_dir):
        dirs[:] = [d for d in dirs if d != "old"]
        if any(f.endswith(".py") for f in files):
            return True
    return False


def check_for_regressions(
    prior_stages, tests_dir, task_id, run_timestamp, total_stages, attempt_label, import_roots=None
):
    """
    Re-run every stage that already passed earlier in this run, to catch a
    later stage's patch silently breaking one of them -- nothing else in the
    loop re-verifies a stage once it's moved past, since each stage only
    re-runs its own tests. Returns (stage_name, result) for the first
    regressed stage found, or (None, None) if all of them still pass.
    """
    for idx, prior_stage in enumerate(prior_stages, start=1):
        result = run_tests(
            prior_stage,
            tests_dir,
            task_id=task_id,
            iteration=attempt_label,
            run_timestamp=run_timestamp,
            stage_number=idx,
            total_stages=total_stages,
            junit_path=junit.stage_path(task_id, run_timestamp, prior_stage),
            import_roots=import_roots,
        )
        log_transaction(
            {
                "action": "test_run",
                "stage": prior_stage,
                "iteration": attempt_label,
                "stage_number": idx,
                "status": result["status"],
                "counts": result.get("counts"),
                "tests": result.get("tests"),
                "failed_tests": result.get("failed_tests"),
                "is_regression_check": True,
            }
        )
        if result["status"] != "pass":
            return prior_stage, result
    return None, None


def run_fix_patch_cycle(
    task_id,
    stage,
    failure_info,
    run_patch_dir,
    iteration,
    seed=None,
    previous_patch=None,
    previous_patch_error=None,
    previous_ineffective_patch=None,
    previous_patch_too_large=False,
    max_patch_size=None,
):
    """
    One FIX -> PATCH -> apply cycle. Returns (success, fix_id, patch_path, error, failure_kind).
    failure_kind identifies *why* success is False ("fix_generation_failed",
    "patch_generation_failed", "too_large", "apply_failed"), so the caller can
    give the next attempt retry guidance that matches the actual problem
    instead of generic apply-failure advice.
    """
    fix_id = generate_patch_id()

    log_transaction(
        {
            "iteration": iteration,
            "fix_id": fix_id,
            "stage": stage,
            "failure": failure_info,
            "repeat_failure": previous_ineffective_patch is not None,
            "action": "agent_fix_requested",
        }
    )

    # Ask agent for FIX (reasoning)
    try:
        fix = agent_generate_fix(
            task_id, failure_info, seed=seed, previous_ineffective_patch=previous_ineffective_patch
        )
    except BudgetExceeded:
        # A spend ceiling is not a failed generation, and must not be handled
        # like one. Caught here it would be logged as "fix_generation_failed",
        # the loop would call `continue` for a fresh attempt, and every one of
        # those attempts spends real tokens before raising again. The run would
        # burn its whole attempt budget past the ceiling and then stop with
        # "Exceeded N attempts without passing tests", which names the wrong
        # cause. Found by audit 2026-09-22; it applied to QIKLY_MAX_CALLS too,
        # so this fixes a ceiling that has never actually stopped a repair loop.
        raise
    except Exception as e:
        log_transaction(
            {
                "iteration": iteration,
                "fix_id": fix_id,
                "stage": stage,
                "error": str(e),
                "action": "fix_generation_failed",
            }
        )
        return False, fix_id, None, str(e), "fix_generation_failed"

    log_transaction(
        {
            "iteration": iteration,
            "fix_id": fix_id,
            "stage": stage,
            "fix": fix,
            "action": "agent_fix_generated",
        }
    )

    # Ask agent for PATCH (diff), including the previous failed attempt if any
    try:
        patch = agent_generate_patch(
            task_id,
            fix,
            seed=seed,
            previous_patch=previous_patch,
            previous_patch_error=previous_patch_error,
            previous_patch_too_large=previous_patch_too_large,
        )
    except BudgetExceeded:
        raise  # see the FIX call above
    except Exception as e:
        log_transaction(
            {
                "iteration": iteration,
                "fix_id": fix_id,
                "stage": stage,
                "error": str(e),
                "action": "patch_generation_failed",
            }
        )
        return False, fix_id, None, str(e), "patch_generation_failed"

    patch_path = os.path.join(run_patch_dir, f"{fix_id}.diff")
    # encoding="utf-8" explicitly. Without it Python uses the platform's
    # locale encoding, which on Windows is cp1252, so the diff is written
    # in one encoding and read back in another. That is how byte 0x97
    # reached a reader: the model emitted an em dash, cp1252 stored it as
    # one byte, and the UTF-8 read raised on it. A character cp1252 cannot
    # represent at all would have failed here instead, at write time.
    with open(patch_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(patch)

    log_transaction(
        {
            "iteration": iteration,
            "fix_id": fix_id,
            "stage": stage,
            "patch_path": patch_path,
            "action": "patch_created",
        }
    )

    if max_patch_size and len(patch) > max_patch_size:
        error = (
            f"Generated PATCH is {len(patch)} characters, exceeding the "
            f"configured max_patch_size of {max_patch_size}. Keep the diff "
            f"smaller and change only what's necessary."
        )
        log_transaction(
            {
                "iteration": iteration,
                "fix_id": fix_id,
                "stage": stage,
                "error": error,
                "action": "patch_too_large",
            }
        )
        return False, fix_id, patch_path, error, "too_large"

    # The human gate, when there is one. Default is apply, so this is a
    # no-op unless someone asked for review or a dry run.
    approved, why = approval.decide(patch, fix_id, stage, iteration)
    if not approved:
        log_transaction(
            {
                "iteration": iteration,
                "fix_id": fix_id,
                "stage": stage,
                "patch_path": patch_path,
                "reason": why,
                "action": "patch_not_applied",
            }
        )
        # The diff stays on disk. A rejection is a fact about this run, and a
        # patch that vanished when it was declined would make a steered run
        # indistinguishable from an unsteered one afterwards.
        return False, fix_id, patch_path, why, "not_applied"

    try:
        # The task's own directory, so a diff naming a file that does not
        # exist can be matched against the files that do. Never wider than
        # this task: the repair must not be able to reach another's.
        apply_patch(patch_path, code_dir=agent_src_code_path(task_id))
    except Exception as e:
        log_transaction(
            {
                "iteration": iteration,
                "fix_id": fix_id,
                "stage": stage,
                "error": str(e),
                "action": "patch_apply_failed",
            }
        )
        return False, fix_id, patch_path, str(e), "apply_failed"

    return True, fix_id, patch_path, None, None


def existing_stage_tests(tests_dir, stage):
    """Test files already on disk for one stage, ignoring the archive."""
    d = os.path.join(tests_dir, stage)
    if not os.path.isdir(d):
        return []
    return sorted(os.path.join(d, n) for n in os.listdir(d) if n.endswith(".py"))


def resumable(task_id):
    """
    What a previous run left behind that a new one could continue from.

    A run that dies partway, out of credit, killed, a provider outage, leaves
    generated suites and often a converged implementation on disk, and every
    one of those cost model calls. Starting again throws all of it away and
    pays for it a second time, which is the whole reason this exists.
    """
    tests_dir = os.path.join(GENERATED_TESTS_ROOT, task_id)
    stages = {}
    for stage in TEST_GENERATORS:
        files = existing_stage_tests(tests_dir, stage)
        if files:
            stages[stage] = files
    code_dir = agent_src_code_path(task_id)
    return {"tests": stages, "implementation": agent_src_has_code(code_dir)}


def _stuck_reason(patch_hashes):
    """
    Why this stage cannot make progress, or None if it still might.

    A model that has run out of ideas does not fail in new ways. It proposes
    the diff it already tried, or alternates between two of them, and every
    attempt after that costs a call and cannot succeed. An attempt budget
    catches this eventually, but only by spending the whole budget: one
    observed demo run burned nine identical iterations on the same failing
    test before the limit stopped it.

    Two patterns, both needing three applied patches before they can fire, so
    that a model legitimately refining the same area twice is not cut off:

      repetition   the last three diffs are byte for byte identical
      oscillation  the last three alternate between two diffs, A B A

    Only APPLIED patches count. A diff that failed to apply is a different
    problem, and the retry prompts for that already exist.
    """
    if len(patch_hashes) < 3:
        return None
    a, b, c = patch_hashes[-3:]
    if a == b == c:
        return "the last three patches were byte for byte identical"
    if a == c and a != b:
        return "the last three patches alternated between the same two diffs"
    return None


def _disagreement_hint(failure_trail):
    """
    A sentence for the stop message when two tests are pulling in opposite
    directions, or None.

    `failure_trail` is one (suite, failing test names) pair per attempt,
    oldest first. When the last three alternate between two different sets of
    failing tests, each patch is fixing one test by breaking the other. Seen
    on a real run: an integration test warned at exactly 2.00 seconds and a
    system test did not, and the stop message said only that the patches
    alternated, which points a reader at the code or the spec instead of at
    the tests.
    """
    if len(failure_trail) < 3:
        return None
    (suite_a, tests_a), (suite_b, tests_b), (suite_c, tests_c) = failure_trail[-3:]
    if not (tests_a and tests_b and tests_c) or tests_a != tests_c or tests_a == tests_b:
        return None
    where = (
        f" in the '{suite_a}' and '{suite_b}' suites"
        if suite_a != suite_b
        else f" in the '{suite_a}' suite"
    )
    return (
        f"The failing tests alternate between {', '.join(tests_a)} and "
        f"{', '.join(tests_b)}{where}: each fix for one breaks the other, which "
        f"usually means two generated tests expect different results for the same "
        f"case. Compare them with the acceptance criteria before changing the spec."
    )


def _unit_stall_hint(stage, failure_trail, tests_dir=None):
    """
    A sentence for the stop message when the unit stage keeps failing on the
    same tests, or None.

    Unit tests are the one stage written from the code, after the
    integration and system suites already pass on it. So a unit test that
    fails on every attempt is either a real fault the earlier suites missed,
    or a test that is wrong itself, and the coding agent cannot tell which.
    Seen on the 0.5.9 demo: `test_rounding_half_up` expected a 4.125% tax on
    10.00 to round to "0.42", where round-half-up of 0.4125 gives 0.41. No
    code could pass it, the run spent its budget, and the stop message said
    only that attempts ran out, which sent the reader to the code.

    Names the criterion the test cites when it can find the test's
    `# Criteria:` line, because that is what the expected value has to be
    checked against. This is the stop message, which goes to the user, never
    to the coding agent.
    """
    if stage != "unit" or len(failure_trail) < 3:
        return None
    recent = [tests for _, tests in failure_trail[-3:]]
    if not recent[0] or any(t != recent[0] for t in recent):
        return None
    names = list(recent[0])
    cited = _cited_criteria(names, os.path.join(tests_dir, stage)) if tests_dir else {}
    parts = []
    for name in names[:3]:
        parts.append("%s (criterion %s)" % (name, cited[name]) if name in cited else name)
    return (
        "The unit stage failed on the same test%s every time: %s. Unit tests "
        "are written from code that already passes the integration and system "
        "suites, so a test that never passes may itself be wrong. Check its "
        "expected value against the criterion it cites before changing the "
        "code or the spec." % ("s" if len(names) > 1 else "", ", ".join(parts))
    )


def _cited_criteria(test_names, directory):
    """{test name: the criteria its `# Criteria:` line cites}, best effort."""
    from qikly.traceability import trace_source

    try:
        files = [name for name in os.listdir(directory) if name.endswith(".py")]
    except OSError:
        return {}
    traces = {}
    for filename in files:
        try:
            with open(
                os.path.join(directory, filename), encoding="utf-8", errors="replace"
            ) as handle:
                traces[filename] = trace_source(handle.read())
        except OSError:
            continue

    found = {}
    for test_id in test_names:
        path, sep, name = test_id.removeprefix("FAILED ").partition("::")
        function = (name if sep else path).partition("[")[0].partition(" ")[0]
        if sep:
            filename = path.replace("\\", "/").rsplit("/", 1)[-1]
            indices = traces.get(filename, {}).get(function)
        else:
            matches = [trace[function] for trace in traces.values() if function in trace]
            indices = matches[0] if len(matches) == 1 else None
        if isinstance(indices, list) and indices:
            found[test_id] = ", ".join(map(str, indices))
    return found


# Added to the run seed when a suite is written again after a failed check. A
# same-seed rewrite reproduces the same file, and the finding with it.
REGENERATION_SEED_OFFSET = 7919


def suite_check_enabled(settings=None):
    """
    Whether to check the generated suites before any code is written.

    Off unless `test_generation.check_suites` is true. Measured, it found the
    wrong suites but did not raise convergence, and a wrong finding can make a
    rewrite worse; the comment on the setting has the numbers.
    """
    settings = load_settings() if settings is None else settings
    return bool((settings.get("test_generation") or {}).get("check_suites"))


def check_and_repair_suites(
    task_id, tests_dir, generated_stages, seed=None, checker=None, regenerate=None, printer=print
):
    """
    Check the suites written this run, rewrite any that fail once, and check again.

    One model call when the suites agree, which is the common case. On a
    finding, one rewrite per suite named, with the finding as guidance, and one
    more check. Returns whatever the second check still reports, and carries on
    either way: a judgement about whether two tests can both pass is advice,
    not a reason to refuse a run.

    `checker` and `regenerate` exist so the control flow can be tested without
    a model.
    """
    from qikly.orchestrator.tuning import check_suites

    checker = checker or check_suites.check
    regenerate = regenerate or generate_and_write_tests
    generated_stages = list(generated_stages)

    findings = checker(task_id, tests_dir, generated_stages, seed=seed)
    log_transaction({"action": "suite_check", "round": 1, "findings": findings})
    if not findings:
        printer("the generated suites agree with the criteria and with each other")
        return []

    for line in check_suites.report_lines(findings):
        printer(line)
    named = [st for st in generated_stages if any(f.get("suite") == st for f in findings)]
    for stage in named or generated_stages:
        replaced = check_suites.suite_sources(tests_dir, [stage])
        printer(f"writing the {stage} tests again, with that finding as guidance ...")
        regenerate(
            stage,
            tests_dir,
            task_id,
            seed=None if seed is None else seed + REGENERATION_SEED_OFFSET,
            guidance=check_suites.guidance_for(stage, findings),
        )
        # The replaced draft goes into the log, because a suite that vanished
        # when it was rewritten would make this step impossible to audit.
        log_transaction(
            {
                "action": "suite_regenerated",
                "stage": stage,
                "replaced": [{"file": name, "source": source} for _, name, source in replaced],
            }
        )

    remaining = checker(task_id, tests_dir, generated_stages, seed=seed)
    log_transaction({"action": "suite_check", "round": 2, "findings": remaining})
    if remaining:
        printer(
            "the suites still disagree after one rewrite; continuing, since the "
            "check is advice rather than a verdict:"
        )
        for line in check_suites.report_lines(remaining):
            printer(line)
    else:
        printer("the rewritten suites agree with the criteria and with each other")
    return remaining


class NothingToTest(RuntimeError):
    """No authoritative checks can run yet."""


def orchestrate(task_id, seed=None, resume=False, generate_criteria=False):
    from qikly import criteria
    from qikly.agent_api.agent_interface import read_task_text

    global TRANSACTIONS_PATH, SAVE_TRANSACTIONS, RUN_TIMESTAMP, RUN_STAGES

    task_id = verify_task_id(task_id)
    drafted = generate_criteria and generate_and_write_acceptance_criteria_if_missing(task_id, seed)
    text = read_task_text(task_id)
    rows = criteria.items(text)
    groups = criteria.decisions(rows, drafted=drafted)
    for line in criteria.describe(groups):
        print(f"[{task_id}] {line}")
    if not groups["eligible"] and (rows or generate_criteria):
        raise NothingToTest(
            "Nothing to test yet. No authoritative checks ran. Review the task and rerun."
        )
    _say_what_validate_finds(task_id)
    _warn_if_no_acceptance_criteria(task_id)
    # Before anything reads the spec: the generated code will open this
    # task's fixtures at inputs_private/data/<task_id>/ relative to the working
    # directory, so they have to exist there. No-op after the first run, and
    # never overwrites a fixture you've edited.
    ensure_task_data(task_id)
    settings = load_settings()
    SAVE_TRANSACTIONS = (settings.get("logging") or {}).get("save_transactions", True)
    max_attempts_per_stage = (settings.get("orchestrator") or {}).get(
        "max_retries_per_stage", DEFAULT_MAX_ATTEMPTS_PER_STAGE
    )
    max_patch_size = (settings.get("agent") or {}).get("max_patch_size")
    stages = resolve_stage_order(settings)
    tests_dir = os.path.join(GENERATED_TESTS_ROOT, task_id)
    agent_src_dir = agent_src_code_path(task_id)

    # Normally generated here. QIKLY_RUN_TIMESTAMP lets a caller that started
    # this process decide it in advance, which is what makes a detached run
    # addressable: every artefact path below is derived from this string, so a
    # parent that chose it already knows where the run will write before the
    # run has written anything. Nothing else sets it, and an absent or
    # malformed value falls back to now, so the normal path is unchanged.
    run_timestamp = _injected_run_timestamp() or datetime.now().strftime("%Y%m%d_%H%M%S")
    # task_id is embedded in every per-run path below (transactions log,
    # patch dir, and inside run_tests()'s report filenames) so that two
    # tasks' runs -- including concurrent ones in separate processes --
    # never share a file, even if their timestamps collide.
    TRANSACTIONS_PATH = os.path.join(LOG_DIR, f"transactions_{task_id}_{run_timestamp}.jsonl")
    RUN_TIMESTAMP = run_timestamp
    RUN_STAGES = tuple(stages)
    # At the top of every run, because a console capture is often all anyone
    # keeps afterwards. The version alone does not identify the code when
    # qikly runs from a checkout.
    from qikly.code_identity import describe

    print(f"[{task_id}] {describe()}")
    run_patch_dir = os.path.join(PATCH_DIR, task_id, run_timestamp)

    ensure_dirs(run_patch_dir)

    log_transaction(
        {
            "action": "task_decisions",
            "items": groups,
            "task_digest": hashlib.sha256(text.encode()).hexdigest(),
        }
    )
    seed_implementation, seed_tests = load_seed_spec(task_id)
    if seed_implementation or seed_tests:
        seeded = (["implementation"] if seed_implementation else []) + sorted(seed_tests)
        print(
            f"[{task_id}] NOTE: this run uses your own {' and '.join(seeded)}, from "
            f"the task's `seed:` block, instead of writing them, so its results "
            f"are not comparable with runs where qikly writes them."
        )
        # A supplied implementation is the one case where withholding cannot be
        # enforced, only evidenced: this process did not write that code and
        # cannot know what its author read. Version control can still say
        # whether the criteria were settled first, which is the part a reader of
        # the report needs. Recorded now rather than derived later, because the
        # answer is about the repository as it stood when the run happened.
        if seed_implementation:
            try:
                from qikly.independence import check as check_independence, console_lines

                evidence = check_independence(task_config_path(task_id), seed_implementation)
                for line in console_lines(task_id, evidence):
                    print(line)
                log_transaction({"action": "criteria_independence", **evidence})
            except Exception as exc:
                # Defence in depth. independence.py promises never to raise, and
                # its tests hold it to that, but a note about a run must never
                # be the thing that ends one.
                print(f"[{task_id}] independence check skipped: {exc}")

    # Generate this run's pre-implementation test files from the spec alone,
    # before outputs/agent_src/code/<task_id>/ is cleared -- they don't
    # depend on the implementation. The "unit" stage's tests are generated
    # later, once real code exists for them to target. Any stage named in
    # `seed.tests` is installed from the user's file instead of generated.
    # Resuming keeps whatever the previous attempt generated. Clearing it is
    # what makes an ordinary re-run cost full price after a failure: the
    # suites and the implementation are both already paid for, and neither
    # gets better by being generated again.
    reusable = resumable(task_id) if resume else {"tests": {}, "implementation": False}
    if reusable["tests"] or reusable["implementation"]:
        if not criteria.suite_receipt(tests_dir, text):
            log_transaction({"action": "repair_held"})
            raise RuntimeError(
                "Repair held. Cannot verify saved suites against this task. "
                "Run again without --resume to generate fresh tests."
            )
        for stage in seed_tests:
            reusable["tests"].pop(stage, None)
        log_transaction(
            {
                "action": "resuming",
                "stages": sorted(reusable["tests"]),
                "implementation": reusable["implementation"],
            }
        )
        print(
            f"[{task_id}] resuming: keeping "
            f"{', '.join(sorted(reusable['tests'])) or 'no suites'}"
            f"{' and the implementation' if reusable['implementation'] else ''}"
        )
    else:
        backup_and_clear_generated_tests(run_timestamp, tests_dir)

    if not reusable["implementation"]:
        backup_and_clear_agent_src(run_timestamp, agent_src_dir)
    os.makedirs(tests_dir, exist_ok=True)
    criteria.suite_receipt(tests_dir, text, save=True)

    for stage, path in seed_tests.items():
        _, canonical_filename = TEST_GENERATORS[stage]
        installed = install_seed(path, os.path.join(tests_dir, stage), canonical_filename)
        validate_seed_tests(stage, installed)
        criteria.suite_receipt(tests_dir, text, save=True)
        log_transaction(
            {
                "action": "seed_installed",
                "kind": "tests",
                "stage": stage,
                "source": path,
                "files": installed,
            }
        )
    # Say what is happening. Generating a suite is one model call per stage
    # and takes a few seconds each, during which nothing else prints: the run
    # looked hung between "Running with seed=..." and the first test result.
    # An unexplained pause in a tool that spends money reads as a fault.
    pending = [
        st for st in stages if st != "unit" and st not in seed_tests and st not in reusable["tests"]
    ]
    for number, stage in enumerate(pending, start=1):
        # No [task_id] prefix here: _run_task_process already wraps print()
        # to add one, so writing it by hand prints it twice.
        print(
            f"generating {stage} tests from the spec ({number} of {len(pending)}) ...", flush=True
        )
        generate_and_write_tests(stage, tests_dir, task_id, seed=seed)
        criteria.suite_receipt(tests_dir, text, save=True)
        print(f"{stage} tests written, before any code exists", flush=True)

    # Before the first line of code: a generated test that contradicts a
    # criterion, or another test, cannot be passed by any implementation, and
    # the coding agent sees only failure output, so it cannot tell. Only suites
    # written this run are checked; seeded and resumed suites are the user's.
    if pending and suite_check_enabled(settings):
        print(
            "checking the generated suites against the criteria and each other "
            "(one model call) ...",
            flush=True,
        )
        check_and_repair_suites(task_id, tests_dir, pending, seed=seed)

    # A directory seed is a package: it keeps its folder name, and the task's
    # code directory becomes importable so that name resolves. Only then, so
    # that a file seed and an unseeded run behave exactly as they always have
    # and nothing new becomes importable for them.
    seeded_package = bool(seed_implementation) and os.path.isdir(seed_implementation)
    if seed_implementation and not reusable["implementation"]:
        # A file whose stem is not a Python name, such as my-calc.py, goes in
        # under the name `--scaffold` wrote into interface.module, or no test
        # could import it. The user's own file keeps its name.
        renamed = seed_filename(seed_implementation)
        if renamed:
            print(
                f"copying {os.path.basename(seed_implementation)} in as "
                f"{renamed}, so the tests can import it",
                flush=True,
            )
        installed = install_seed(
            seed_implementation, agent_src_dir, filename=renamed, keep_directory_name=True
        )
        log_transaction(
            {
                "action": "seed_installed",
                "kind": "implementation",
                "source": seed_implementation,
                "files": installed,
                "package": seeded_package,
            }
        )
    # Read from the task's own declaration rather than from the installed
    # tree, so a resumed run, where the seed is not reinstalled, reaches the
    # same answer as the run that installed it. The one case that misses is a
    # `seed.implementation` edited between a run and its resume, which changes
    # what the task means and is visible in the config either way.
    import_roots = [agent_src_dir] if seeded_package else None

    criteria.suite_receipt(tests_dir, text, save=True)
    if not agent_src_has_code(agent_src_dir):
        # No implementation: outputs/agent_src/code/<task_id>/ was just reset
        # and no `seed.implementation` was supplied to refill it. So this
        # first run of the first stage's tests is guaranteed to fail on
        # collection ("No module named '<interface.module>'"). Run it for
        # real anyway. The point is NOT that the failure teaches the agent
        # the interface -- it already has interface.module and every
        # signature from the task config, which is stripped of
        # acceptance_criteria only. What running it for real buys:
        #
        #   1. First code is created by the same FIX/PATCH cycle as every
        #      later repair. There is no separate "write the initial
        #      implementation" prompt or code path to keep in sync.
        #   2. The traceback shows the generated test's actual import line,
        #      so the agent targets the module path as pytest resolves it
        #      here rather than as it reads the dotted name in the config.
        #
        # It doesn't count against the stage's attempt budget since we
        # already know it'll fail.
        bootstrap_result = run_tests(
            stages[0],
            tests_dir,
            task_id=task_id,
            iteration=0,
            run_timestamp=run_timestamp,
            stage_number=1,
            total_stages=len(stages),
            junit_path=junit.stage_path(task_id, run_timestamp, stages[0]),
            import_roots=import_roots,
        )
        log_transaction(
            {
                "action": "test_run",
                "stage": stages[0],
                "iteration": 0,
                "stage_number": 1,
                "status": bootstrap_result["status"],
                "counts": bootstrap_result.get("counts"),
                "tests": bootstrap_result.get("tests"),
                "failed_tests": bootstrap_result.get("failed_tests"),
                "is_regression_check": False,
                "is_bootstrap": True,
            }
        )
        if bootstrap_result["status"] != "pass":
            failure_info = inspect_failure(bootstrap_result, strip_markers=_hide_markers())
            run_fix_patch_cycle(
                task_id,
                "bootstrap",
                failure_info,
                run_patch_dir,
                iteration=0,
                seed=seed,
                max_patch_size=max_patch_size,
            )

    # Read once per run rather than per iteration, so a settings file edited
    # mid-run cannot change the rung halfway and make the transaction log
    # describe two different experiments.
    feedback_mode = diagnostic_feedback()
    if feedback_mode != "full":
        print(
            f"[{task_id}] diagnostic feedback: {feedback_mode}. The coding agent "
            f"starts at pytest's '{run_tests_mod.TB_LADDER[0]}' traceback and is "
            f"shown more only after a patch leaves the failure unchanged."
        )

    # Modules this task imports from outside the one directory it may write.
    # Read once, before any stage: a patch can change the implementation but
    # only inside that directory, so an import reaching outside it is a
    # property of the task rather than of any one attempt. Empty for every
    # bundled task, and empty is the normal answer.
    owned = agent_src_dir.replace(os.sep, "/")
    unwritable = unwritable_imports(agent_src_dir)
    if unwritable:
        print(
            f"[{task_id}] this task imports {', '.join(unwritable)} from outside "
            f"{owned}. Those import normally at run time; it is repairs that "
            f"are limited to the files this task owns.",
            flush=True,
        )
        log_transaction({"action": "unwritable_imports", "files": unwritable, "code_dir": owned})
    # Files a failure was actually traced into, accumulated over the whole run
    # so that a stage which recovered still leaves the evidence behind.
    blocked_files = []

    for stage_number, stage in enumerate(stages, start=1):
        if stage == "unit" and stage not in seed_tests and stage not in reusable["tests"]:
            # Only generated now, from the code that just cleared the
            # integration/system stages -- this is the one point in the
            # pipeline where test generation is allowed to see the
            # implementation it's testing. A seeded unit stage was already
            # installed before the run started, and is skipped here.
            generate_and_write_tests("unit", tests_dir, task_id, seed=seed)
            criteria.suite_receipt(tests_dir, text, save=True)

        attempts = 0
        previous_patch = None
        previous_patch_error = None
        previous_patch_too_large = False
        # Signature of the failure that the most recently *applied* patch was
        # trying to fix, and that patch's content -- used to detect when a
        # patch applies cleanly but doesn't actually change the test outcome.
        pending_fix_signature = None
        pending_fix_patch = None
        # Hashes of the diffs applied on this stage, oldest first. A model
        # that has run out of ideas does not fail in new ways: it proposes the
        # same diff again, or alternates between two. Every further attempt
        # after that costs a call and cannot succeed.
        applied_patch_hashes = []
        # Consecutive patches that applied cleanly and left the failure
        # unchanged. This is the counter that catches a real stall; the hashes
        # above only catch a model repeating itself word for word.
        ineffective_streak = 0
        # (suite, failing test names) per attempt, so a stop can say when two
        # tests are pulling in opposite directions rather than only that the
        # patches repeated.
        failure_trail = []

        while True:
            attempts += 1

            # Run tests for this stage. Under the default "full" this is
            # pytest's usual traceback; under "staged" the rung comes from how
            # many patches in a row have left the failure unchanged, so the
            # agent is shown more only once less has demonstrably not worked.
            tb_mode = traceback_mode_for(ineffective_streak, feedback_mode, attempts)
            result = run_tests(
                stage,
                tests_dir,
                task_id=task_id,
                iteration=attempts,
                run_timestamp=run_timestamp,
                stage_number=stage_number,
                total_stages=len(stages),
                junit_path=junit.stage_path(task_id, run_timestamp, stage),
                traceback_mode=tb_mode,
                import_roots=import_roots,
            )
            log_transaction(
                {
                    "action": "test_run",
                    "stage": stage,
                    "iteration": attempts,
                    "stage_number": stage_number,
                    "status": result["status"],
                    "counts": result.get("counts"),
                    "tests": result.get("tests"),
                    "failed_tests": result.get("failed_tests"),
                    "is_regression_check": False,
                    # Recorded on every run, not only staged ones, so a comparison
                    # of two runs can tell which rung each attempt was shown.
                    "traceback_mode": tb_mode,
                }
            )

            # A stage passing isn't enough on its own: a patch made to reach
            # this point could have silently broken an earlier stage, since
            # nothing else re-runs a stage once it's been left behind.
            regressed_stage, regressed_result = None, None
            if result["status"] == "pass" and stage_number > 1:
                regressed_stage, regressed_result = check_for_regressions(
                    stages[: stage_number - 1],
                    tests_dir,
                    task_id,
                    run_timestamp,
                    len(stages),
                    attempt_label=f"{attempts}-regcheck",
                    import_roots=import_roots,
                )

            if result["status"] == "pass" and regressed_stage is None:
                break  # move to next stage

            if result["status"] != "pass":
                failure_trail.append((stage, tuple(result.get("failed_tests") or ())))
            else:
                failure_trail.append(
                    (regressed_stage, tuple((regressed_result or {}).get("failed_tests") or ()))
                )
            hint = _disagreement_hint(failure_trail) or _unit_stall_hint(
                stage, failure_trail, tests_dir
            )
            hint_text = f" {hint}" if hint else ""

            # Which project file this failure actually points into. Only an
            # exception propagating out of a helper puts one here: a helper
            # that quietly returns the wrong value leaves no frame of its own
            # at any traceback rung, which is why `unwritable` above exists as
            # well. Accumulated rather than tested, because nothing here stops
            # a run: a task that imports a helper is normal, and refusing work
            # that would have succeeded is the worse failure.
            failing = result if result["status"] != "pass" else (regressed_result or {})
            for path in implicated_files(failing.get("raw_output", ""), agent_src_dir, tests_dir):
                if path in blocked_files:
                    continue
                blocked_files.append(path)
                print(
                    f"[{task_id}] this failure was traced into {path}, which this "
                    f"task may not write",
                    flush=True,
                )
                log_transaction(
                    {
                        "action": "fault_outside_write_scope",
                        "stage": stage,
                        "iteration": attempts,
                        "file": path,
                        "code_dir": owned,
                    }
                )

            # Evidence first, then the weaker static signal, then neither.
            scope_text = blocked_fault_message(
                blocked_files, agent_src_dir
            ) or unreachable_import_hint(unwritable, agent_src_dir)

            if attempts > max_attempts_per_stage:
                if regressed_stage is not None:
                    raise RuntimeError(
                        f"Exceeded {max_attempts_per_stage} attempts on stage '{stage}': "
                        f"stage '{regressed_stage}', which previously passed, keeps "
                        f"regressing after each fix.{hint_text}{scope_text}"
                    )
                raise RuntimeError(
                    f"Exceeded {max_attempts_per_stage} attempts on stage '{stage}' "
                    f"without passing tests.{hint_text}{scope_text}"
                )

            stuck = _stuck_reason(applied_patch_hashes)
            if stuck:
                log_transaction(
                    {
                        "action": "stopped_stuck",
                        "stage": stage,
                        "iteration": attempts,
                        "reason": stuck,
                        "hint": hint,
                    }
                )
                raise RuntimeError(
                    f"Stopped on stage '{stage}' after {attempts - 1} attempts: {stuck}. "
                    f"Every further attempt would cost a model call and produce the same "
                    f"diff. The report names the tests that never passed."
                    f"{hint_text}{scope_text}"
                )

            # Capture failure -- either this stage's own, or a regression in
            # a stage that already passed earlier in this run.
            if result["status"] != "pass":
                failure_info = inspect_failure(result, strip_markers=_hide_markers())
                current_signature = failure_signature(result)
            else:
                failure_info = (
                    f"REGRESSION: stage '{regressed_stage}' previously passed, but the "
                    f"latest change to outputs/agent_src/code/ broke it again.\n\n"
                    + inspect_failure(regressed_result, strip_markers=_hide_markers())
                )
                current_signature = (
                    f"regression:{regressed_stage}:{failure_signature(regressed_result)}"
                )

            previous_ineffective_patch = None
            if pending_fix_patch is not None and current_signature == pending_fix_signature:
                # The last patch applied cleanly, but the failure is unchanged.
                previous_ineffective_patch = pending_fix_patch
                ineffective_streak += 1
            else:
                ineffective_streak = 0

            # A repeated failure is NOT a stall, and this must not become an
            # abort again. It was one, briefly, stopping the stage after three
            # patches that left the same tests failing. The very next recorded
            # run disproved it: unit iterations 2 through 7 all reported 11/12
            # with the identical signature, and iteration 8 passed. Aborting at
            # three would have thrown away a run that converged.
            #
            # A model grinding at one failing test for six attempts is what
            # working on a hard case looks like from outside. Only a byte
            # identical diff proves nothing can change, which is what
            # _stuck_reason above tests. So this counter only narrates.
            if ineffective_streak == 3:
                print(
                    f"[{task_id}] same failure for {ineffective_streak + 1} "
                    f"attempts now, still trying",
                    flush=True,
                )

            success, fix_id, patch_path, error, failure_kind = run_fix_patch_cycle(
                task_id,
                stage,
                failure_info,
                run_patch_dir,
                iteration=attempts,
                seed=seed,
                previous_patch=previous_patch,
                previous_patch_error=previous_patch_error,
                previous_ineffective_patch=previous_ineffective_patch,
                previous_patch_too_large=previous_patch_too_large,
                max_patch_size=max_patch_size,
            )
            if not success:
                previous_patch_error = error
                previous_patch_too_large = failure_kind == "too_large"
                if patch_path is not None:
                    # errors="replace", for the same reason the code loader
                    # and apply_patch use it: this is a diff the model wrote,
                    # and a cp1252 byte in it (0x97, an em dash, is the one
                    # that actually happened) must reach the next prompt as a
                    # replacement character rather than end the run. Bad model
                    # output is what this loop exists to fix.
                    with open(patch_path, "r", encoding="utf-8", errors="replace") as f:
                        previous_patch = f.read()
                else:
                    # FIX or PATCH generation itself failed before any diff
                    # was produced (e.g. a truncated LLM response) -- there's
                    # no previous diff content to show the model.
                    previous_patch = None
                pending_fix_signature = None
                pending_fix_patch = None
                continue  # ask the agent for a fresh FIX/PATCH

            previous_patch = None
            previous_patch_error = None
            previous_patch_too_large = False
            pending_fix_signature = current_signature
            with open(patch_path, "r", encoding="utf-8", errors="replace") as f:
                pending_fix_patch = f.read()
            applied_patch_hashes.append(
                hashlib.sha256(pending_fix_patch.encode("utf-8", "replace")).hexdigest()
            )

    # All stages passed
    log_transaction({"action": "all_tests_passed"})

    # The quiet case, and the only one here worth a warning. A run that went
    # green *after* a failure was traced into a file it could not write may be
    # green because the implementation was bent around a defect that is still
    # there, which is worse than not converging because nothing else says so.
    if blocked_files:
        warning = workaround_warning(blocked_files, agent_src_dir)
        print(f"[{task_id}] {warning}", flush=True)
        log_transaction(
            {
                "action": "converged_with_fault_outside_write_scope",
                "files": blocked_files,
                "code_dir": owned,
            }
        )
