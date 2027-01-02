"""
Writes one machine-readable summary of a run's convergence shape to
outputs/reports/run_summary/, at the end of every run.

This is a re-serialization, not a new measurement. It reuses the exact
computations orchestrator/reports/report.py and
orchestrator/reports/metrics_report.py already derive from a run's
transaction log -- pass/fail, per-stage iteration counts, FIX/PATCH outcome
buckets, regression-check counts, duration. The metrics report renders those
numbers as HTML for a person to read; this writes the same numbers as JSON so
they can be aggregated across runs by a script, which HTML can't be. If the
two ever disagree, the transaction log under outputs/logs/ is the source of
truth and both are wrong.

Nothing here transmits anything. This module writes a local file and stops:
there is no network call in it, and no collection endpoint exists.
"""

import json
import os

from qikly.orchestrator.reports.report import (
    _latest_transactions_path,
    _load_task_meta,
    _run_timestamp_from_path,
    build_blocks,
    compute_summary,
    group_by_stage,
    load_events,
)
from qikly.orchestrator.reports.metrics_report import (
    compute_duration,
    compute_patch_outcomes,
    compute_stage_details,
)

RUN_SUMMARY_DIR = "outputs/reports/run_summary"


def _criteria_coverage(task_id, stages, count):
    """
    How many tests named each acceptance criterion, from the suites on disk.

    Self-reported by test generation and read back by `qikly.traceability`,
    so it measures what the generator said it was covering rather than what
    it achieved. That is still the per-criterion number six aggregate
    experiments never had: an aggregate cannot tell a bar that adds nothing
    from a bar the generator ignored, and 54% more criteria producing a 6%
    smaller suite says the second happens.

    Never raises, for the same reason `_provenance` does not: a run that
    produced real output must not fail while recording what it produced.
    Anything unavailable is simply absent.
    """
    try:
        from qikly.orchestrator.orchestrator import GENERATED_TESTS_ROOT
        from qikly.orchestrator.tuning.check_suites import suite_sources
        from qikly.traceability import coverage

        suites = suite_sources(os.path.join(GENERATED_TESTS_ROOT, task_id), stages)
        if not suites:
            return None
        result = coverage({f"{stage}/{name}": source for stage, name, source in suites}, count)
        # The per-test lists and the criteria text are useful at the terminal
        # and only bulk here, where these files are read back by the hundred.
        return {
            "criteria_count": result["criteria_count"],
            "out_of_range": len(result["out_of_range"]),
            "tests_total": result["tests_total"],
            "tests_traced": result["tests_traced"],
            "tests_untraced": len(result["tests_untraced"]),
            "tests_requirements_only": len(result["tests_requirements_only"]),
            "per_criterion": result["per_criterion"],
            "uncovered": result["uncovered"],
            "tests_ambiguous": len(result.get("tests_ambiguous") or []),
            "tests_outside_supported_shape": len(result.get("tests_outside_supported_shape") or []),
        }
    except Exception:
        return None


def _provenance():
    """
    What produced these numbers: model, date, and the generation settings.

    A convergence rate is a property of a configuration as much as of a tool,
    and until now a summary recorded neither. When a sweep came back at 25%
    against a stored 59%, answering "what changed" meant diffing task specs,
    prompts and provider parameters against a two-week-old commit, twice,
    before finding a single line in a local override that had tripled every
    generated suite. All of that was a lookup that could not be looked up.

    Never raises. A run that produced real output must not fail while
    recording what produced it, so anything unavailable is simply absent.
    """
    import datetime
    import os

    out = {"recorded_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    try:
        from qikly.orchestrator.orchestrator import criteria_per_batch, load_settings

        settings = load_settings() or {}
        agents = settings.get("agents") or {}
        default = agents.get("default") or {}
        # settings.yaml pairs a provider with a model, so the default model
        # belongs to the default provider. Overriding only LLM_PROVIDER used to
        # record e.g. provider=openai with model=gemini-3.5-flash-lite, which
        # is not a configuration that can exist. A rate belongs to a model as
        # much as to a tool, so a summary naming the wrong one is worse than
        # one naming none.
        env_provider = os.environ.get("LLM_PROVIDER")
        out["provider"] = env_provider or default.get("provider")
        model = os.environ.get("LLM_MODEL")
        if not model:
            switched = (
                env_provider and default.get("provider") and env_provider != default.get("provider")
            )
            model = None if switched else default.get("model")
        if not model:
            from qikly.agent_api.providers.router import default_model_for

            model = default_model_for(out["provider"])
        out["model"] = model
        out["criteria_per_batch"] = criteria_per_batch()
        out["max_retries_per_stage"] = (settings.get("orchestrator") or {}).get(
            "max_retries_per_stage"
        )
        # How much of a failing test the coding agent was shown. These decide
        # what a run is measuring as directly as the model does, and leaving
        # them out meant an aggregate could pool a narrow arm with a wide one
        # and say nothing: the comparison the guard exists for was the one it
        # could not see.
        from qikly.orchestrator.orchestrator import (
            diagnostic_feedback,
            traceability_markers_visible,
        )

        out["diagnostic_feedback"] = diagnostic_feedback()
        out["traceability_markers_visible"] = traceability_markers_visible()
        # Only the agents that actually override the default are worth
        # recording; the rest are the default by definition.
        overrides = {
            name: cfg.get("model")
            for name, cfg in agents.items()
            if name != "default" and isinstance(cfg, dict) and cfg.get("model")
        }
        if overrides:
            out["agent_model_overrides"] = overrides
    except Exception:
        pass
    try:
        # Version, Python, and for a source checkout the commit: the version
        # alone only identifies the code for an install from PyPI.
        from qikly.code_identity import identity

        out.update(identity())
    except Exception:
        pass
    return out


def _prompt_fingerprint():
    """
    Which agent_defs prompts this run actually used.

    `_provenance` already records the model, the retry budget and how much of
    a failing test the agent was shown, on the principle that a rate belongs
    to a configuration and not only to a tool. The prompts were the one input
    it never recorded, which left a gap its own docstring describes: when a
    sweep came back at 25% against a stored 59%, the thing that had changed
    was a line in a local override, and no summary on disk said so.

    `{}` means the shipped prompts, which is information rather than an
    absence. A name maps to the first eight hex of the sha256 of the file
    that was read, so two runs can be told apart without the override text
    itself, which is the user's and does not belong in a report.

    Never raises, for the same reason as the rest of provenance.
    """
    import hashlib

    out = {}
    try:
        from qikly.paths import PUBLIC_INPUTS_DIR, resolve_input

        shipped_dir = os.path.join(PUBLIC_INPUTS_DIR, "agent_defs")
        for name in sorted(os.listdir(shipped_dir)):
            if not name.endswith(".md"):
                continue
            used = resolve_input("agent_defs/" + name)
            if os.path.abspath(used) == os.path.abspath(os.path.join(shipped_dir, name)):
                continue
            with open(used, "rb") as handle:
                out[name] = hashlib.sha256(handle.read()).hexdigest()[:8]
    except Exception:
        pass
    return out


def build_payload(task_id, run_timestamp=None):
    """
    Raises FileNotFoundError if no transaction log exists yet for task_id
    (mirrors orchestrator/reports/metrics_report.py's generate_metrics_report).
    """
    if run_timestamp is None:
        path = _latest_transactions_path(task_id)
        run_timestamp = _run_timestamp_from_path(task_id, path)
    else:
        path = os.path.join("outputs/logs", f"transactions_{task_id}_{run_timestamp}.jsonl")
        if not os.path.exists(path):
            raise FileNotFoundError(f"No transaction log at {path}")

    events = load_events(path)
    blocks = build_blocks(events)
    summary = compute_summary(blocks)
    outcomes = compute_patch_outcomes(blocks)
    stage_groups = group_by_stage(blocks)
    stage_details = compute_stage_details(stage_groups)
    duration_td = compute_duration(events)
    task_meta = _load_task_meta(task_id)

    # schema_version is kept because these files are meant to be read back in
    # bulk by a later script; the fields below are free to change shape, and a
    # reader needs to know which shape it got.
    return {
        "schema_version": 7,
        "provenance": _provenance(),
        # Which prompts were in force, empty when they were the shipped ones.
        # Additive, so schema 7 pools safely with 3, 4, 5 and 6: a reader that
        # wants to separate prompt arms can, and one that does not is
        # unaffected.
        "prompt_overrides": _prompt_fingerprint(),
        # How many tests named each criterion, self-reported by test
        # generation. Additive, so schema 6 pools safely with 3, 4 and 5.
        "criteria_coverage": summary["criteria_coverage"],
        "decisions": summary["decisions"],
        # Seeded runs only, and None everywhere else: whether git says the
        # criteria were settled before the supplied implementation existed.
        # Additive, so schema 5 pools safely with 3 and 4.
        "criteria_independence": summary.get("criteria_independence"),
        "task_id": task_id,
        "task_name": task_meta.get("task_name"),
        "run_timestamp": run_timestamp,
        "passed_overall": summary["passed_overall"],
        "total_fix_attempts": summary["total_fix_attempts"],
        "regression_fails": summary["regression_fails"],
        "apply_failed": summary["apply_failed"],
        "ineffective_patches": summary["ineffective_patches"],
        "stage_iterations": dict(summary["stage_iterations"]),
        "patch_outcomes": outcomes,
        "duration_seconds": int(duration_td.total_seconds()) if duration_td is not None else None,
        "stage_first_attempt_pass": {
            stage: d["first_attempt_pass"] for stage, d in stage_details.items()
        },
    }


def record(task_id, run_timestamp=None):
    """
    Writes this run's summary to outputs/reports/run_summary/ and returns the
    path, or None without writing anything if no transaction log exists yet
    for this task/run.
    """
    try:
        payload = build_payload(task_id, run_timestamp)
    except FileNotFoundError:
        return None

    os.makedirs(RUN_SUMMARY_DIR, exist_ok=True)
    out_path = os.path.join(
        RUN_SUMMARY_DIR, f"{payload['task_id']}_{payload['run_timestamp']}.json"
    )
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, indent=2)
    return out_path
