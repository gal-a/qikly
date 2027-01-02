"""Pending decisions keep their file positions, never a repair vote."""

from qikly.criteria import items


def test_numbers_follow_expanded_yaml_and_each_note_belongs_to_one_item():
    text = """acceptance_criteria:
  #?   1 = f(1) returns 1
  - 1
  #? Drafted from your documentation: wrong example
  #? CHECK: wrong function
  - >
    f(2) returns
    a different value
  #? CHECK: guessed
  - doesn't matter
  #?   1 = f(3) returns 3
  - 8
  - "TODO: decide later"
  #? Drafted from your documentation: example
  - "f(5) returns 5"
  #?   1 = f(6) returns 6
  - "f(6) returns zero"
"""
    rows = items(text)
    assert [(r.position, r.status, r.number) for r in rows] == [
        (1, "unmarked", 1),
        (2, "flagged_docs", None),
        (3, "unconstrained", None),
        (4, "invalid", None),
        (5, "todo", None),
        (6, "docs", 2),
        (7, "unmarked", 3),
    ]
    assert [r.value for r in rows if r.number] == [
        "f(1) returns 1",
        "f(5) returns 5",
        "f(6) returns zero",
    ]


def test_only_settled_cases_reach_generation_and_batches(tmp_path, monkeypatch):
    from qikly.agent_api import agent_interface as api
    from qikly import explain, validate

    path = tmp_path / "SHIP.yaml"
    monkeypatch.setattr(api, "task_config_path", lambda _: str(path))
    calls = []
    monkeypatch.setattr(api, "call_llm", lambda _, prompt, seed: calls.append(prompt) or "")
    for result in (True, False):
        path.write_text(
            f"""task_id: SHIP
requirements: Determine shipping eligibility
interface:
  integration_functions: [free]
acceptance_criteria:
  - "free(49) returns False"
  #? Drafted from your documentation: never send this quote
  #? CHECK: wrong example
  - "free(50) returns {result}"
  - "TODO: ask later"
  - "free(51) returns True"
""",
            encoding="utf-8",
        )
        api.agent_generate_integration_tests("SHIP")
        assert "free(50)" not in calls[-1] and "never send" not in calls[-1]
        assert api.criteria_batches("SHIP", 1) == [
            ["free(49) returns False"],
            ["free(51) returns True"],
        ]
        assert explain.build("SHIP")["criteria_count"] == 2
        assert any("CHECK" in line for line in validate.check_task(path)[1])


def test_drafting_keeps_todos_and_cannot_replace_an_edit(tmp_path, monkeypatch):
    import pytest
    from qikly.orchestrator import orchestrator as orch
    from qikly.agent_api import agent_interface as api

    path = tmp_path / "SHIP.yaml"
    text = 'task_id: SHIP\nacceptance_criteria:\n  #? original\n  - "TODO: decide"\nseed: {}\n'
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(orch, "task_config_path", lambda _: str(path))
    monkeypatch.setattr(orch, "private_input_path", lambda _: str(path))

    def edit(*a, **kw):
        path.write_text(text + "# edit", encoding="utf-8")
        return ["a proposal"]

    monkeypatch.setattr(api, "agent_generate_acceptance_criteria", edit)
    with pytest.raises(ValueError, match="changed"):
        orch.generate_and_write_acceptance_criteria_if_missing("SHIP")
    assert path.read_text(encoding="utf-8") == text + "# edit"
    monkeypatch.setattr(api, "agent_generate_acceptance_criteria", lambda *a, **kw: ["a proposal"])
    assert orch.generate_and_write_acceptance_criteria_if_missing("SHIP")
    saved = path.read_text(encoding="utf-8")
    assert '#? original\n  - "TODO: decide"' in saved
    assert [r.status for r in items(saved)] == ["todo", "proposal"]
    assert not orch.generate_and_write_acceptance_criteria_if_missing("SHIP")
    assert path.read_text(encoding="utf-8") == saved


def test_import_is_one_edit_even_if_replace_fails(tmp_path, monkeypatch):
    import pytest
    from qikly.criteria import write_criteria

    path = tmp_path / "SHIP.yaml"
    text = 'task_id: SHIP\nacceptance_criteria:\n  - "TODO: decide"\n'
    path.write_text(text, encoding="utf-8", newline="\n")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(OSError):
        write_criteria(path, text, ["replacement"])
    assert path.read_text(encoding="utf-8") == text
    assert list(tmp_path.iterdir()) == [path]


def test_reused_and_supplied_suites_are_not_generation_evidence():
    from qikly.orchestrator.reports.report import compute_summary, build_blocks

    events = [
        {"action": "task_decisions", "items": {"eligible": [2, 3], "guess": [1]}},
        {"action": "resuming", "stages": ["integration"]},
        {"action": "seed_installed", "kind": "tests", "stage": "system"},
    ]
    assert compute_summary([])["decisions"] is None
    groups = compute_summary(build_blocks(events))["decisions"]
    assert groups["generated"] == [] and groups["generation_input_count"] == 0
    assert groups["reused"] == ["integration"] and groups["supplied"] == ["system"]
    events.append({"action": "tests_generated", "stage": "unit"})
    groups = compute_summary(build_blocks(events))["decisions"]
    assert groups["generated"] == ["unit"] and groups["generation_input_count"] == 2


def test_unverified_or_changed_suites_cannot_resume_or_export(tmp_path, monkeypatch):
    import pytest
    from qikly import take_tests
    from qikly.criteria import suite_receipt
    from qikly.orchestrator import orchestrator as orch

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QIKLY_PROJECT_ROOT", str(tmp_path))
    config = tmp_path / "inputs_private/config/tasks/SHIP.yaml"
    config.parent.mkdir(parents=True)
    text = """task_id: SHIP
interface: {module: outputs.agent_src.code.SHIP.shipping}
requirements: Decide eligibility
seed: {implementation: shipping.py}
acceptance_criteria:
  - "free(51) returns True"
  #? CHECK: guess
  - "free(50) returns False"
"""
    config.write_text(text, encoding="utf-8")
    (tmp_path / "shipping.py").write_text("def free(x): return None\n", encoding="utf-8")
    root = tmp_path / "outputs/tests/SHIP"
    suite = root / "integration/test_integration.py"
    suite.parent.mkdir(parents=True)
    suite.write_text("def test_old(): assert False\n", encoding="utf-8")
    monkeypatch.setattr(orch, "TRANSACTIONS_PATH", None)
    monkeypatch.setattr(orch, "RUN_TIMESTAMP", None)
    monkeypatch.setattr(orch, "RUN_STAGES", ())
    for state in ("legacy", "changed", "edited"):
        if state != "legacy":
            suite_receipt(root, text, save=True)
            assert suite_receipt(root, text)
            if state == "changed":
                suite.write_text("def test_stale(): assert False\n", encoding="utf-8")
            else:
                config.write_text(text.replace("False", "True"), encoding="utf-8")
        with pytest.raises(RuntimeError, match="without --resume"):
            orch.orchestrate("SHIP", resume=True)
        written, reason = take_tests.take(str(tmp_path), "SHIP", str(tmp_path / "tests"))
        assert written is None and "without --resume" in reason


def test_real_failures_repair_only_the_eligible_boundary(tmp_path, monkeypatch):
    """Exercise the real pytest, retry, patch and regression loop with controlled replies."""
    import json
    from qikly.agent_api import agent_interface as api
    from qikly.orchestrator import orchestrator as orch

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QIKLY_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("QIKLY_APPROVAL", "apply")
    monkeypatch.setattr(orch, "TRANSACTIONS_PATH", None)
    monkeypatch.setattr(orch, "RUN_TIMESTAMP", None)
    monkeypatch.setattr(orch, "RUN_STAGES", ())
    config = tmp_path / "inputs_private/config/tasks/SHIP.yaml"
    config.parent.mkdir(parents=True)
    original = "def free(value):\n    return None\n"
    source = tmp_path / "shipping.py"
    source.write_text(original, encoding="utf-8")
    target = "outputs/agent_src/code/SHIP/shipping.py"
    calls = []

    def reply(role, prompt, seed=None):
        calls.append((role, prompt))
        if role.startswith("test_"):
            if len(calls) == 1:
                return "def incomplete("
            suite = (
                "from outputs.agent_src.code.SHIP.shipping import free\n"
                "def test_above():\n"
                '    """# Criteria: 99"""\n'
                "    assert free(51) is True\n"
                "def test_below():\n"
                "    assert free(49) is False\n"
            )
            for answer in ("True", "False"):
                if f"free(50) returns {answer}" in prompt:
                    suite += f"def test_boundary():\n    assert free(50) is {answer}\n"
            return suite
        if role == "fix":
            return "include_boundary" if "free(50) is True" in prompt else "exclude_boundary"
        assert role == "patch"
        limit = 50 if "include_boundary" in prompt else 51
        return (
            f"--- a/{target}\n+++ b/{target}\n@@ -1,2 +1,2 @@\n def free(value):\n"
            f"-    return None\n+    return value >= {limit}\n"
        )

    monkeypatch.setattr(api, "call_llm", reply)
    for case, (answer, marked) in enumerate(
        ((True, True), (False, True), (True, False), (False, False))
    ):
        calls.clear()
        monkeypatch.setenv("QIKLY_RUN_TIMESTAMP", f"20270102_13000{case}")
        note = "  #? CHECK: private question\n" if marked else ""
        config.write_text(
            "task_id: SHIP\nrequirements: Decide shipping eligibility\n"
            "interface: {module: outputs.agent_src.code.SHIP.shipping}\n"
            "seed: {implementation: shipping.py}\nacceptance_criteria:\n"
            '  - "free(49) returns False"\n'
            f'{note}  - "free(50) returns {answer}"\n'
            '  - "free(51) returns True"\n  - "TODO: another choice"\n',
            encoding="utf-8",
        )
        orch.orchestrate("SHIP", seed=42)
        assert [r for r, _ in calls] == [
            "test_integration",
            "test_integration",
            "test_system",
            "fix",
            "patch",
            "test_unit",
        ]
        for role, prompt in calls:
            assert "private question" not in prompt and "another choice" not in prompt
            if role != "patch":
                assert ("free(50)" in prompt) == (not marked)
        assert f">= {50 if answer and not marked else 51}" in (tmp_path / target).read_text()
        assert source.read_text() == original
        events = [
            json.loads(line)
            for line in (tmp_path / orch.TRANSACTIONS_PATH).read_text().splitlines()
        ]
        assert any(e.get("is_regression_check") and e["status"] == "pass" for e in events)
        assert events[-1]["action"] == "all_tests_passed"


def test_numbered_answer_needs_its_check_removed_but_can_keep_the_instructions(tmp_path):
    from qikly.criteria import suite_receipt
    from qikly.score_questions import yaml_block

    block = yaml_block([{"question": "Which result?", "options": ["f(1) returns 2"]}])
    assert "Remove this item's #? CHECK lines" in block
    answered = block.split('  - "TODO:')[0] + "  - 1\n"
    assert items(answered)[0].value == "f(1) returns 2"
    assert items(answered)[0].number == 1 and suite_receipt(tmp_path, answered)
    for marked in ("  #? CHECK: guess\n  - 1", "  - 1 #? CHECK: guess"):
        pending = answered.replace("  - 1", marked)
        assert items(pending)[0].status == "guess"
        assert not suite_receipt(tmp_path, pending)


def test_legacy_suite_stays_unverified_when_check_is_deferred(tmp_path):
    from qikly.criteria import suite_receipt

    for answer in ('"TODO"', '"doesn\'t matter"', '""'):
        text = f"acceptance_criteria:\n  - settled\n  #? CHECK: guessed\n  - {answer}\n"
        assert not suite_receipt(tmp_path, text)


def test_inline_check_and_flow_proposals_preserve_each_question(tmp_path):
    from qikly.criteria import write_criteria
    from qikly.score_questions import drop_question_lines

    for answer in (
        '"hidden" #? CHECK: pending',
        '#? CHECK: pending\n    "hidden"',
        "1 #? CHECK: pending",
        "| #? CHECK: pending\n    hidden",
    ):
        text = f'acceptance_criteria:\n  #?   1 = hidden\n  - {answer}\n  - "kept"\n'
        assert [r.status for r in items(text)] == ["guess", "unmarked"]
        assert "hidden" not in drop_question_lines(text)
    assert items('acceptance_criteria: ["string #? CHECK: literal"]')[0].number == 1
    path = tmp_path / "SHIP.yaml"
    for comma in ("", ","):
        text = f'acceptance_criteria: [\n  #? original\n  "TODO"{comma}\n]\n'
        path.write_bytes(text.encode())
        write_criteria(path, text, ["new", "also new"], proposals=True)
        saved = path.read_text()
        assert '#? original\n  "TODO"' in saved
        assert [r.status for r in items(saved)] == ["todo", "proposal", "proposal"]


def test_resume_keeps_completed_stage_after_interrupted_generation(tmp_path, monkeypatch):
    import pytest
    from qikly.orchestrator import orchestrator as orch
    from qikly.agent_api import agent_interface as api

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QIKLY_PROJECT_ROOT", str(tmp_path))
    for attr in ("RUN_TIMESTAMP", "RUN_STAGES", "TRANSACTIONS_PATH"):
        monkeypatch.setattr(orch, attr, None)
    path = tmp_path / "inputs_private/config/tasks/SHIP.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        "task_id: SHIP\nrequirements: Decide shipping\nacceptance_criteria:\n  - settled\n  #? CHECK: open\n  - hidden\n"
    )
    calls = []

    def reply(role, prompt, seed=None):
        assert "hidden" not in prompt
        calls.append(role)
        if role == "test_system":
            raise RuntimeError("interrupted")
        return "from outputs.agent_src.code.SHIP.shipping import free\ndef test_above(): assert free(51)\n"

    monkeypatch.setattr(api, "call_llm", reply)
    for resume in (False, True):
        with pytest.raises(RuntimeError, match="interrupted"):
            orch.orchestrate("SHIP", resume=resume)
    assert calls == ["test_integration", "test_system", "test_system"]


def test_coverage_replay_uses_original_positions_after_an_edit(monkeypatch):
    import hashlib
    from qikly.agent_api import agent_interface as api
    from qikly.orchestrator.reports.report import _coverage_section_html
    from qikly.traceability import coverage

    original = "acceptance_criteria:\n  #? CHECK: review\n  - pending\n  - settled\n"
    summary = {
        "decisions": {"eligible": [2], "guess": [1]},
        "task_digest": hashlib.sha256(original.encode()).hexdigest(),
        "criteria_coverage": coverage({"file": "def test_control(): pass"}, 1),
    }
    monkeypatch.setattr(api, "read_task_text", lambda _: original)
    assert "File item 2 · settled" in _coverage_section_html("SHIP", summary)
    monkeypatch.setattr(api, "read_task_text", lambda _: "acceptance_criteria: [changed]")
    history = _coverage_section_html("SHIP", summary)
    assert "File item 2" in history and "changed" not in history and "pending" not in history


def test_flow_check_before_or_after_a_value_stays_out_of_the_prompt():
    from qikly.score_questions import drop_question_lines

    for first in ('[ #? CHECK: pending\n  "hidden",', '[\n  "hidden", #? CHECK: pending'):
        text = f'acceptance_criteria: {first}\n  "kept"\n]\n'
        assert [r.status for r in items(text)] == ["guess", "unmarked"]
        prompt = drop_question_lines(text)
        assert "kept" in prompt and "hidden" not in prompt and "pending" not in prompt
        assert items(text.replace("hidden", "doesn't matter"))[0].status == "unconstrained"


def test_marked_alias_cannot_reintroduce_the_answer(tmp_path):
    import pytest
    from qikly.score_questions import drop_question_lines
    from qikly.validate import check_task

    text = 'task_id: SHIP\nacceptance_criteria:\n  #? CHECK: pending\n  - &a "hidden"\n  - *a\n'
    with pytest.raises(RuntimeError, match="aliases"):
        drop_question_lines(text)
    path = tmp_path / "SHIP.yaml"
    path.write_text(text)
    assert any("aliases" in error for error in check_task(path)[0])
    assert "quotation" not in drop_question_lines('acceptance_criteria:\n  - "kept" #? quotation\n')


def test_discovered_tasks_cannot_pass_if_every_task_only_drafted(monkeypatch, capsys):
    import pytest
    from types import SimpleNamespace
    from qikly import cli

    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr("sys.argv", ["qikly", "--generate-criteria"])
    monkeypatch.setattr("qikly.orchestrator.orchestrator.discover_task_ids", lambda: ["SHIP"])
    monkeypatch.setattr("qikly.agent_api.providers.router.validate_config", lambda: "gemini")
    monkeypatch.setattr(cli, "_all_todo", lambda *a, **kw: [])
    monkeypatch.setattr(
        cli.multiprocessing,
        "Process",
        lambda **kw: SimpleNamespace(
            name=kw["name"], start=lambda: None, join=lambda: None, exitcode=2
        ),
    )
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    assert "No authoritative checks ran for: SHIP" in capsys.readouterr().out
