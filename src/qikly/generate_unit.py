"""Draft reviewable pytest files without a run, a working copy or a test process."""

import ast
import contextlib
import keyword
import os
import sys
from pathlib import Path

import yaml

from qikly import scaffold, start_probe, take_tests, validate
from qikly.agent_api import agent_interface, usage
from qikly.agent_api.providers.router import effective_model, model_selection, validate_config
from qikly.agent_tools import vacuous_tests
from qikly.orchestrator import orchestrator
from qikly.paths import resolve_input
from qikly.score_questions import expand_answers, is_todo


def _local(path: Path) -> Path:
    if path.is_absolute() or path.resolve() != Path.cwd() / path:
        raise ValueError("Use project-relative paths without links or '..'.")
    return path


def _inputs(task_id: str) -> tuple[dict, str, str, list[Path]]:
    if not orchestrator.TASK_ID_RE.fullmatch(task_id) or keyword.iskeyword(task_id):
        raise ValueError("Use one task ID that is a Python identifier.")
    config = _local(Path("inputs_private/config"))
    path = _local(config / "tasks" / f"{task_id}.yaml")
    prompts = []
    for name in ("unit_test_prompt.md", "test_agent.md"):
        _local(Path("inputs_private/agent_defs") / name)
        prompts.append(Path(resolve_input(f"agent_defs/{name}")))

    from qikly.criteria import PENDING, items

    raw = path.read_text(encoding="utf-8-sig")
    if any(item.status in PENDING for item in items(raw)):
        raise ValueError("Review each answer and remove its #? CHECK lines before proposing tests.")
    text, _, _ = expand_answers(raw)
    task = yaml.safe_load(text)
    if not isinstance(task, dict):
        raise ValueError("Expected a YAML task mapping.")
    for item in task.get("inputs") or []:
        if isinstance(item, str) and not _local(Path(item)).is_file():
            raise ValueError("Provide all declared fixtures in this project.")
    errors, _ = validate.check_task(str(path))
    if errors:
        raise ValueError(f"Fix the task errors shown by qikly --validate --tasks {task_id}.")
    criteria = task.get("acceptance_criteria")
    if not criteria or any(not isinstance(c, str) or is_todo(c) for c in criteria):
        raise ValueError("Supply a complete list of acceptance criteria without TODOs.")
    requirements = task["requirements"]
    if isinstance(requirements, str):
        requirements = [requirements]
    if any(not r.strip() or is_todo(r) for r in requirements):
        raise ValueError("Replace the placeholder requirements with product decisions.")

    source = _local(Path((task.get("seed") or {}).get("implementation") or ""))
    if not source.is_file() or source.suffix != ".py" or source.parts[0] == "outputs":
        raise ValueError("Set seed.implementation to one existing project .py file.")
    module = start_probe.dotted_name(str(source), str(Path.cwd()))
    if source.stem == "__init__" or any(
        not part.isidentifier() or keyword.iskeyword(part) for part in module.split(".")
    ):
        raise ValueError("Choose one importable Python module.")
    interface = task["interface"]
    if interface.get("module") != scaffold.module_path(str(source), task_id):
        raise ValueError("Refresh interface.module with --scaffold for this file.")
    code = source.read_text(encoding="utf-8-sig")
    compile(code, str(source), "exec")
    signatures = {scaffold._signature(fn) for fn in scaffold.read_interface(code)}
    declared = interface.get("integration_functions")
    if isinstance(declared, str):
        declared = [declared]
    if not declared or not signatures.issuperset(declared):
        raise ValueError("Refresh the task signatures with --scaffold for this module.")
    return task, module, f"# FILE: {source.as_posix()}\n{code}", [path, source, *prompts]


def _check(source: str, module: str) -> str | None:
    if take_tests._still_reaches_outputs(source):
        return "Import the specified module directly, without other outputs references."
    tree = ast.parse(source)
    if not any(
        (isinstance(n, ast.ImportFrom) and not n.level and n.module == module)
        or (isinstance(n, ast.Import) and any(a.name == module for a in n.names))
        for n in ast.walk(tree)
    ):
        return "Import the specified module directly."
    tests = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    if not tests or len({t.name for t in tests}) != len(tests):
        return "Write distinct top-level test functions."
    helpers = vacuous_tests._helpers_that_check(tree)
    for test in tests:
        if not any(
            isinstance(n, ast.Assert) for n in ast.walk(test)
        ) and not vacuous_tests._has_other_check(test, helpers):
            return "Include an explicit check in each test."
    return None


def generate(task_id: str, seed: int | None) -> int:
    try:
        _local(Path("inputs_private/config/settings.yaml"))
        with model_selection("test_unit"):
            return _generate(task_id, seed)
    except (OSError, ValueError) as exc:
        print(f"Cannot propose unit tests: {exc}", file=sys.stderr)
    except (AttributeError, TypeError):
        print("Check the agent settings for the test_unit role.", file=sys.stderr)
    return 2


def _generate(task_id: str, seed: int | None) -> int:
    folder = Path(f".qikly-unit-{task_id}")
    try:
        task, module, code, files = _inputs(task_id)
        size = orchestrator.criteria_per_batch() or len(task["acceptance_criteria"])
        if size < 1:
            raise ValueError("Use a nonnegative criteria_per_batch setting.")
        try:
            provider = validate_config()
        except RuntimeError as exc:
            print(f"LLM configuration error: {exc}", file=sys.stderr)
            print(
                "Direct generation needs a provider API key. In Codex or Claude Code, "
                "the agent can draft tests in the harness and run Qikly's local checks.",
                file=sys.stderr,
            )
            return 2
        model = effective_model(provider)
        key = os.environ["API_KEY"]
        if (
            key in code
            or key in yaml.safe_dump(task)
            or any(key in path.read_text(encoding="utf-8") for path in files[2:])
        ):
            raise ValueError("Remove the provider key from project inputs before generation.")
        folder.mkdir(mode=0o700)
    except FileExistsError:
        print(
            f"Review and move {folder} aside before another run. Nothing overwritten.",
            file=sys.stderr,
        )
        return 2
    except (OSError, ValueError) as exc:
        print(f"Cannot generate unit tests: {exc}", file=sys.stderr)
        return 2
    except (yaml.YAMLError, TypeError, AttributeError, SyntaxError, RuntimeError):
        print(
            "Check task YAML, module syntax, settings and provider configuration.", file=sys.stderr
        )
        return 2

    criteria = task["acceptance_criteria"]
    total = (len(criteria) + size - 1) // size
    attempts = orchestrator.GENERATE_TESTS_MAX_ATTEMPTS
    print(
        f"Qikly will call {provider} using {model}.\n"
        f"The prompt includes these files for {task_id} ({module}).",
    )
    for path in files:
        shown = path.relative_to(Path.cwd()) if path.is_relative_to(Path.cwd()) else path
        print(f"  {shown}")
    print(
        f"{total} batch(es) in {folder}. One initial model call per batch, "
        f"up to {attempts} draft attempts per batch and {total * attempts} in total. "
        "Transport retries may add requests. Fixture data stays local.",
        flush=True,
    )

    def draft(
        task_id: str, seed: int | None, criteria: list[str], guidance: str | None = None
    ) -> str:
        spec = yaml.safe_dump(dict(task, acceptance_criteria=criteria), sort_keys=False)
        # Transport retry diagnostics can quote provider responses.
        with contextlib.redirect_stdout(None):
            raw = agent_interface.generate_unit_source(spec, code, seed, guidance)
        if key in raw:
            raise ValueError("Provider returned credentials")
        return take_tests.rewrite(raw, task["interface"]["module"], module, task_id)

    def report(event: dict) -> None:
        # Validator details after the colon can quote untrusted source.
        category = event["error"].partition(":")[0]
        print(f"{event['action']} ({category})", file=sys.stderr)

    written = 0
    try:
        for start in range(0, len(criteria), size):
            batch = criteria[start : start + size]
            candidate = orchestrator._generate_one(
                "unit",
                draft,
                task_id,
                seed,
                batch,
                written + 1,
                check=lambda text: _check(text, module),
                # Never log unreviewed replies in a full run's transaction log.
                record=report,
            )
            path = folder / f"test_{task_id.lower()}_{written + 1}.py.txt"
            compile(candidate.encode("utf-8"), str(path), "exec")
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(candidate)
            written += 1
            print(
                f"{written}/{total} {path} (criteria {start + 1}-{start + len(batch)})", flush=True
            )
    except (Exception, KeyboardInterrupt) as exc:
        reason = "budget reached" if isinstance(exc, usage.BudgetExceeded) else type(exc).__name__
        print(
            f"Incomplete: {written}/{total} batches in {folder} ({reason}). "
            "Review any partial drafts and move the folder aside before retrying.",
            file=sys.stderr,
        )
        return 1
    finally:
        if usage.USAGE.calls:
            print(usage.USAGE.summary())
            if not usage.USAGE.priced_fraction():
                print("Cost estimate unavailable for the recorded model.")
        else:
            print("No provider usage was recorded.")
    # Absolute, because qikly runs from the project root while --check-tests
    # reads a relative name from the folder the user is in, so a relative path
    # printed here fails when the command is pasted in a subfolder.
    first_draft = (folder / f"test_{task_id.lower()}_1.py.txt").resolve()
    print(
        f'Check drafts locally, starting with\n  qikly --check-tests "{first_draft}"\n'
        "Review each .py.txt draft, then save accepted drafts under tests/ as new test_*.py "
        "files. Run python -m pytest tests/ or your project's pytest command. "
        f"Move {folder} aside before proposing tests for this task again."
    )
    return 0
