"""Offline checks for drafting unit tests through the public CLI."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TASK = "SHIPPING_VERIFY"
ARGS = ["--propose-unit-tests", "--tasks", TASK]
IMPORT = "from outputs.agent_src.code.SHIPPING_VERIFY.shipping import free\n"
DRAFT = IMPORT + "def test_edge():\n    assert free(50)\n"
OUT = Path(".qikly-unit-SHIPPING_VERIFY")


@pytest.fixture
def project(tmp_path, monkeypatch):
    from qikly import cli
    from qikly.agent_api import agent_interface, usage

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setenv("QIKLY_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("API_KEY", "offline-key-never-print")
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr(usage, "USAGE", usage.Usage())
    source = Path("shipping.py")
    source.write_text("def free(total): return total > 50\n")
    private = Path("outputs/agent_src/code/SHIPPING_VERIFY/shipping.py")
    private.parent.mkdir(parents=True)
    private.write_text("def free(total): return total >= 50  # private\n")
    config = Path("inputs_private/config")
    task = config / "tasks" / f"{TASK}.yaml"
    task.parent.mkdir(parents=True)
    (config / "settings.yaml").write_text("test_generation: {criteria_per_batch: 1}\n")
    task.write_text("""# The task file for shipping.py. Answer the questions under
task_id: SHIPPING_VERIFY
requirements: ["Shipping is free from 50 inclusive"]
interface:
  module: outputs.agent_src.code.SHIPPING_VERIFY.shipping
  integration_functions: ["free(total)"]
seed: {implementation: shipping.py}
acceptance_criteria:
  - "Exactly 50 qualifies"
  - "At 49 delivery costs money"
""")
    calls = []

    def run(*replies, args=ARGS):
        def provider(mode, prompt, seed=None):
            calls.append((mode, prompt, seed))
            reply = next(answers)
            if isinstance(reply, BaseException):
                raise reply
            return reply

        answers = iter(replies)
        monkeypatch.setattr(agent_interface, "call_llm", provider)
        monkeypatch.setattr(sys, "argv", ["qikly", *args])
        return cli.main()

    return run, calls, source, private, task


def test_candidates_exercise_checkout(project, capsys):
    run, calls, source, private, task = project
    tests = Path("tests")
    tests.mkdir()
    existing = tests / "test_existing.py"
    existing.write_text("def test_existing(): pass\n")
    before = {p: p.read_bytes() for p in (source, private, existing, task)}
    second = DRAFT.replace("assert free(50)", "assert not free(49)")
    assert run("bad python!", DRAFT, second) == 0
    report = capsys.readouterr().out
    assert TASK in report and "shipping.py" in report and "2/2" in report
    first_draft = (OUT / "test_shipping_verify_1.py.txt").resolve()
    assert first_draft.is_absolute()
    assert f'qikly --check-tests "{first_draft}"' in report
    assert "python -m pytest tests/" in report and f"Move {OUT} aside" in report
    assert [mode for mode, _, _ in calls] == ["test_unit"] * 3
    assert all("return total > 50" in p and "# private" not in p for _, p, _ in calls)
    assert "Exactly 50 qualifies" in calls[0][1] and "At 49 delivery" not in calls[0][1]
    assert "At 49 delivery" in calls[-1][1] and "Exactly 50 qualifies" not in calls[-1][1]
    assert {p: p.read_bytes() for p in before} == before
    assert list(Path("outputs").rglob("*.py")) == [private]
    assert list(tests.iterdir()) == [existing]
    for n, draft in enumerate([DRAFT, second], 1):
        path = OUT / f"test_shipping_verify_{n}.py.txt"
        assert str(path) in report
        candidate = path.read_text()
        assert candidate == draft.replace("outputs.agent_src.code.SHIPPING_VERIFY.", "")
        with (tests / path.stem).open("x") as handle:
            handle.write(candidate)

    def check(status, evidence):
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "tests"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == status and evidence in result.stdout, result.stdout

    check(1, "1 failed, 2 passed")
    source.write_text("def free(total): return total >= 50\n")
    check(0, "3 passed")
    source.rename("missing.py")
    check(2, "ModuleNotFoundError")


@pytest.mark.parametrize(
    "problem",
    [
        "no-selector",
        "empty-selector",
        "multiple",
        "unscaffolded",
        "missing-key",
        "unknown-provider",
        "missing",
        "syntax",
        "escape",
        "stale",
        "key-in-source",
        "invalid",
        "empty",
        "todo",
        "conflict",
        "mixed",
    ],
)
def test_refuses_before_calling_the_model(project, tmp_path, monkeypatch, capsys, problem):
    run, calls, source, private, task = project
    args = ARGS
    if problem == "no-selector":
        args = ARGS[:1]
    elif problem == "empty-selector":
        args = ARGS[:2] + [","]
    elif problem == "multiple":
        args = ARGS[:2] + [f"{TASK},OTHER"]
    elif problem == "unscaffolded":
        Path("other.py").write_text("def free(total): return False\n")
        args = ARGS[:2] + ["other.py"]
    elif problem == "missing-key":
        monkeypatch.delenv("API_KEY")
    elif problem == "unknown-provider":
        monkeypatch.setenv("LLM_PROVIDER", "unknown")
    elif problem == "missing":
        source.unlink()
    elif problem == "syntax":
        source.write_text("def free(")
    elif problem == "stale":
        source.write_text("def free(subtotal): return subtotal > 50")
    elif problem == "key-in-source":
        source.write_text(source.read_text() + "# offline-key-never-print")
    elif problem == "escape":
        task.write_text(task.read_text().replace("shipping.py", "../shipping.py"))
    elif problem == "invalid":
        task.write_text("task_id: [")
    elif problem == "empty":
        task.write_text(task.read_text().split("acceptance_criteria")[0])
    elif problem == "todo":
        task.write_text(task.read_text() + '  - "TODO: next rule"\n')
    elif problem == "conflict":
        OUT.mkdir()
        (OUT / "mine").write_text("keep")
    elif problem == "mixed":
        args = ARGS + ["--validate"]
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert run(args=args) == 2
    assert not calls
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before
    if problem == "missing-key":
        err = capsys.readouterr().err
        assert "provider API key" in err and "the agent can draft tests in the harness" in err


@pytest.mark.parametrize("selector", ["shipping.py", "."])
def test_selects_an_existing_task_by_path(project, selector):
    run, calls, *_ = project
    assert run(DRAFT, DRAFT, args=ARGS[:2] + [selector]) == 0
    assert len(calls) == 2


def test_folder_cannot_silently_start_multiple_tasks(project, capsys):
    run, calls, _, _, task = project
    Path("other.py").write_text("def free(total): return False\n")
    task.with_name("OTHER.yaml").write_text(task.read_text().replace("shipping.py", "other.py"))
    assert run(args=ARGS[:2] + ["."]) == 2
    err = capsys.readouterr().err
    assert "exactly one task" in err and TASK in err and "OTHER" in err
    assert not calls and not OUT.exists()


@pytest.mark.parametrize(
    ("provider_override", "provider", "model"),
    [(None, "openai", "gpt-4o-mini"), ("gemini", "gemini", "gemini-3.5-flash-lite")],
)
@pytest.mark.parametrize("fail_second", [False, True])
def test_previews_actual_provider_and_reports_usage(
    project, monkeypatch, capsys, provider_override, provider, model, fail_second
):
    from qikly import cli
    from qikly.agent_api import usage
    from qikly.agent_api.providers import router

    _, _, _, _, task = project
    settings = task.parent.parent / "settings.yaml"
    settings.write_text(
        settings.read_text() + "agents:\n  test_unit: {provider: openai, model: gpt-4o-mini}\n"
    )
    guidance = Path("inputs_private/agent_defs/test_agent.md")
    guidance.parent.mkdir(parents=True)
    guidance.write_text("A project-local instruction.")
    if provider_override:
        monkeypatch.setenv("LLM_MODEL", model)
    else:
        monkeypatch.delenv("LLM_PROVIDER")
        monkeypatch.setenv("OPENAI_API_KEY", "offline-role-key")

    previews = []

    def fake_provider(selected):
        def call(prompt, seed):
            previews.append(capsys.readouterr().out)
            assert selected == provider
            assert router.effective_model(selected) == model
            assert "A project-local instruction." in prompt
            assert os.environ["API_KEY"] == (
                "offline-role-key" if selected == "openai" else "offline-key-never-print"
            )
            if fail_second and len(previews) == 2:
                raise RuntimeError("offline test failure")
            usage.USAGE.record(model, 200, 100)
            return DRAFT

        return call

    monkeypatch.setattr(router, "_resolve_call_fn", fake_provider)
    monkeypatch.setattr(sys, "argv", ["qikly", *ARGS])
    assert cli.main() == int(fail_second)
    first, _ = previews
    assert f"will call {provider} using {model}" in first
    assert str(task) in first and "shipping.py" in first and str(guidance) in first
    assert "unit_test_prompt.md" in first and "6 in total" in first
    result = capsys.readouterr()
    assert "estimated from a static price table" in result.out
    assert "offline-role-key" not in first + result.out + result.err
    assert "offline-key-never-print" not in first + result.out + result.err


@pytest.mark.parametrize(
    "failure",
    [
        "",
        "def test_fake(): pass",
        IMPORT + "def test_nothing(): free(50)",
        ValueError("offline-key-never-print"),
        DRAFT + DRAFT,
        DRAFT.replace("SHIPPING", "OTHER"),
        RuntimeError("offline-key-never-print"),
        KeyboardInterrupt(),
    ],
)
def test_incomplete_batch_is_visible_and_replay_is_safe(project, failure, capsys):
    run, calls, *_ = project
    assert run(DRAFT, failure, failure, failure) != 0
    report = capsys.readouterr()
    assert "incomplete" in report.err.lower() and "1/2" in report.err
    assert "offline-key-never-print" not in report.out + report.err
    if isinstance(failure, str) and "OTHER" in failure:
        assert "Import the specified module" in report.err
    assert len(calls) == (4 if isinstance(failure, str) else 2)
    partial = OUT / "test_shipping_verify_1.py.txt"
    assert list(OUT.iterdir()) == [partial]
    partial.write_text("user edit")
    calls.clear()
    assert run() == 2
    assert not calls and partial.read_text() == "user edit"


def test_never_exports_provider_key(project, capsys):
    run, calls, *_ = project
    assert run(DRAFT + "# offline-key-never-print") == 1
    result = capsys.readouterr()
    assert "offline-key-never-print" not in result.out + result.err
    assert not list(OUT.iterdir())
