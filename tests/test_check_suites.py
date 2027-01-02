"""
Tests for the check that generated suites can be passed at all.

Measured on a following-distance task, 2026-09-15: in seven of ten runs the
test-writing agent generated a test that warned at exactly 2.00 seconds of
headway, against a criterion saying it does not, and all seven runs failed.
The coding agent sees only failure output, so it cannot tell a wrong test from
a right one; the check has to happen between test generation and the first
line of code.

The properties pinned here are the ones that keep an advisory check from
becoming a new way for runs to fail: it never raises, it tolerates any reply
shape, it rewrites a suite at most once, and its guidance reaches test
generation and nothing else.
"""

import os

import pytest

from qikly.orchestrator.tuning import check_suites as cs


# ---------------------------------------------------------------- parsing ---


def test_a_plain_json_array_is_read():
    out = cs.parse_findings(
        '[{"suite": "integration", "test": "test_warn", "conflicts_with": "c", "why": "w"}]'
    )
    assert out == [{"suite": "integration", "test": "test_warn", "conflicts_with": "c", "why": "w"}]


def test_a_fenced_block_and_surrounding_prose_are_tolerated():
    out = cs.parse_findings('Here:\n```json\n[{"test": "t"}]\n```\nDone.')
    assert out and out[0]["test"] == "t"


def test_an_empty_array_means_the_suites_agree():
    assert cs.parse_findings("[]") == []


def test_the_object_the_prompt_asks_for_is_read_from_its_findings():
    """The limits list comes first in the object and must not be taken for findings."""
    raw = (
        '{"limits": [{"limit": "2.00 s", "at_the_limit": "warning false"}], '
        '"findings": [{"suite": "system", "test": "test_warn", "why": "w"}]}'
    )
    out = cs.parse_findings(raw)
    assert [f["test"] for f in out] == ["test_warn"]


def test_an_object_with_no_findings_means_the_suites_agree():
    assert cs.parse_findings('{"limits": [{"limit": "250 m"}], "findings": []}') == []
    assert cs.parse_findings('```json\n{"limits": []}\n```') == []


def test_the_prompt_asks_for_the_limits_before_the_tests():
    """
    Measured: asked only to look for contradictions, the check missed three of
    seven suites where every suite made the same boundary mistake.
    """
    p = cs.build_prompt(["r"], ["c"], [])
    assert p.index("STEP 1, THE LIMITS") < p.index("STEP 2, THE TESTS")
    assert "agreement between suites proves nothing" in p


def test_unparseable_output_yields_nothing_rather_than_raising():
    for bad in ("", None, "no json here", "[oops]", '{"test": "t"}', 12):
        assert cs.parse_findings(bad) == []


def test_entries_without_a_test_are_dropped():
    assert len(cs.parse_findings('[{"why": "no test"}, {"test": "t"}]')) == 1


def test_a_test_named_as_suite_and_name_is_split():
    out = cs.parse_findings('[{"test": "system::test_two_second_rule"}]')
    assert out[0]["suite"] == "system" and out[0]["test"] == "test_two_second_rule"


def test_a_quoted_criterion_does_not_carry_the_prompts_bullet():
    out = cs.parse_findings('[{"test": "t", "conflicts_with": "- exactly 2.00 gives false"}]')
    assert out[0]["conflicts_with"] == "exactly 2.00 gives false"


# ----------------------------------------------------------------- prompt ---

SUITE = (
    "integration",
    "test_integration.py",
    "def test_warn():\n    rows = {'a': 1}\n    assert f'{rows}'\n",
)


def test_the_prompt_carries_the_spec_and_every_suite():
    p = cs.build_prompt(["req one"], ["crit one"], [SUITE], "what it is for")
    assert "req one" in p and "crit one" in p and "what it is for" in p
    assert "=== integration: test_integration.py ===" in p
    assert "def test_warn" in p


def test_braces_in_test_source_do_not_break_the_prompt():
    """Generated tests are full of dict literals and f-strings."""
    assert "{rows}" in cs.build_prompt(["r"], ["c"], [SUITE])


def test_the_prompt_makes_boundaries_explicit():
    """
    The measured failures were all at a stated limit: `<` against `<=`. Without
    naming that, a reviewer reads the comparison as a detail.
    """
    p = cs.build_prompt(["r"], ["c"], [SUITE])
    assert "BOUNDARIES" in p and "`<` against `<=`" in p
    assert "exactly at" in p


def test_the_prompt_asks_for_test_against_test():
    p = cs.build_prompt(["r"], ["c"], [SUITE])
    assert "DIFFERENT RESULTS FOR THE SAME INPUT" in p


def test_the_prompt_rules_out_coverage_complaints():
    """A checker that reports missing tests would fire on every suite."""
    p = cs.build_prompt(["r"], ["c"], [SUITE])
    assert "missing tests" in p and "NO correct implementation" in p


def test_empty_sections_still_produce_a_readable_prompt():
    assert "(none)" in cs.build_prompt([], [], [])


# ---------------------------------------------------------------- sources ---


def _write_suite(
    tests_dir, stage, name="test_x.py", source="def test_a():\n    assert 1 + 1 == 2\n"
):
    d = os.path.join(tests_dir, stage)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8") as handle:
        handle.write(source)


def test_suite_sources_reads_only_python_files_for_the_stages_asked(tmp_path):
    _write_suite(str(tmp_path), "integration")
    _write_suite(str(tmp_path), "system", "test_s.py")
    _write_suite(str(tmp_path), "unit", "test_u.py")
    (tmp_path / "integration" / "notes.txt").write_text("not a test")
    found = cs.suite_sources(str(tmp_path), ("integration", "system"))
    assert [(stage, name) for stage, name, _ in found] == [
        ("integration", "test_x.py"),
        ("system", "test_s.py"),
    ]


# ------------------------------------------------------------------ check ---


@pytest.fixture
def project_root():
    from qikly.paths import chdir_to_project_root

    chdir_to_project_root()


def test_check_sends_the_suites_under_their_own_mode(monkeypatch, tmp_path, project_root):
    seen = {}
    import qikly.agent_api.call_llm as m

    def capture(mode, prompt, **kwargs):
        seen["mode"], seen["prompt"] = mode, prompt
        return '[{"suite": "integration", "test": "test_a", "why": "w"}]'

    monkeypatch.setattr(m, "call_llm", capture)
    _write_suite(str(tmp_path), "integration")
    out = cs.check("CALC_TAX", str(tmp_path))
    assert seen["mode"] == "suite_consistency"
    assert "def test_a" in seen["prompt"]
    assert "line items" in seen["prompt"], "CALC_TAX's own description"
    assert out[0]["test"] == "test_a"


def test_a_provider_failure_returns_no_findings_rather_than_raising(
    monkeypatch, tmp_path, project_root
):
    import qikly.agent_api.call_llm as m

    def boom(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(m, "call_llm", boom)
    _write_suite(str(tmp_path), "integration")
    assert cs.check("CALC_TAX", str(tmp_path)) == []


def test_no_suites_on_disk_means_no_call(monkeypatch, tmp_path, project_root):
    called = []
    import qikly.agent_api.call_llm as m

    monkeypatch.setattr(m, "call_llm", lambda *a, **k: called.append(1))
    assert cs.check("CALC_TAX", str(tmp_path)) == []
    assert called == []


def test_a_task_with_no_criteria_is_skipped_without_a_call(monkeypatch, tmp_path):
    called = []
    import qikly.agent_api.call_llm as m

    monkeypatch.setattr(m, "call_llm", lambda *a, **k: called.append(1))
    _write_suite(str(tmp_path), "integration")
    assert cs.check("NO_SUCH_TASK_AT_ALL", str(tmp_path)) == []
    assert called == []


# ---------------------------------------------------- reporting, guidance ---

FINDING = {
    "suite": "integration",
    "test": "test_integration_pipeline_flow",
    "conflicts_with": "A time headway of exactly 2.00 seconds gives warning false",
    "why": "a 2.00 s headway is asserted to warn",
}


def test_the_report_names_the_test_the_conflict_and_the_reason(capsys):
    assert cs.report("T", [FINDING]) == 1
    out = capsys.readouterr().out
    assert "integration::test_integration_pipeline_flow" in out
    assert "exactly 2.00 seconds" in out and "asserted to warn" in out
    assert "advisory" in out


def test_a_clean_report_says_the_suites_agree(capsys):
    assert cs.report("T", []) == 0
    assert "agree" in capsys.readouterr().out


def test_guidance_names_the_test_and_the_boundary_rule():
    g = cs.guidance_for("integration", [FINDING])
    assert "test_integration_pipeline_flow" in g
    assert "exactly 2.00 seconds" in g
    assert "exactly at a stated limit" in g


def test_guidance_for_a_suite_leaves_out_another_suites_findings():
    other = dict(FINDING, suite="system", test="test_other")
    g = cs.guidance_for("integration", [FINDING, other])
    assert "test_integration_pipeline_flow" in g and "test_other" not in g


# ---------------------------------------------------- orchestrator wiring ---

import qikly.orchestrator.orchestrator as orch

# Runs in, or reads, the real project folder (its outputs/ and task folders),
# as do the other files in the "project_root" group. Under pytest-xdist the
# group runs on one worker, one test after another, as in a serial run.
# Needs --dist loadgroup; see CONTRIBUTING.md.
pytestmark = pytest.mark.xdist_group("project_root")


@pytest.fixture
def no_log(monkeypatch):
    monkeypatch.setattr(orch, "SAVE_TRANSACTIONS", False)


def test_agreeing_suites_cost_one_check_and_no_rewrite(no_log):
    calls, rewrites = [], []
    remaining = orch.check_and_repair_suites(
        "T",
        "tests",
        ["integration", "system"],
        checker=lambda *a, **k: calls.append(1) or [],
        regenerate=lambda *a, **k: rewrites.append(a),
        printer=lambda *a: None,
    )
    assert remaining == [] and len(calls) == 1 and rewrites == []


def test_a_finding_rewrites_only_the_suite_named_with_guidance_then_checks_once_more(no_log):
    results = [[FINDING], []]
    rewrites = []

    def regenerate(stage, tests_dir, task_id, seed=None, guidance=None):
        rewrites.append((stage, seed, guidance))

    remaining = orch.check_and_repair_suites(
        "T",
        "tests",
        ["integration", "system"],
        seed=42,
        checker=lambda *a, **k: results.pop(0),
        regenerate=regenerate,
        printer=lambda *a: None,
    )
    assert remaining == [] and results == []
    assert [stage for stage, _, _ in rewrites] == ["integration"]
    stage, seed, guidance = rewrites[0]
    assert seed == 42 + orch.REGENERATION_SEED_OFFSET, "a same-seed rewrite repeats the file"
    assert "test_integration_pipeline_flow" in guidance


def test_a_finding_that_names_no_suite_rewrites_every_generated_suite(no_log):
    results = [[dict(FINDING, suite="")], []]
    rewrites = []
    orch.check_and_repair_suites(
        "T",
        "tests",
        ["integration", "system"],
        checker=lambda *a, **k: results.pop(0),
        regenerate=lambda stage, *a, **k: rewrites.append(stage),
        printer=lambda *a: None,
    )
    assert rewrites == ["integration", "system"]


@pytest.mark.parametrize(
    "batches, invalid, failure",
    [
        ([None], "# coding: ascii\n# €\ndef test_new():\n    assert 1 + 1 == 2\n", SyntaxError),
        ([["first"], ["second"]], "def test_bad(:", RuntimeError),
    ],
)
def test_rejected_rewrite_keeps_the_whole_previous_suite(
    tmp_path, monkeypatch, batches, invalid, failure
):
    original = "def test_original():\n    assert 1 + 1 == 2\n"

    def generate(task_id, seed=None, criteria=None, guidance=None):
        if not guidance:
            return original
        if criteria == ["first"]:
            return original.replace("original", "replacement")
        return invalid

    events = []
    monkeypatch.setattr(orch, "criteria_batches", lambda *_: batches)
    monkeypatch.setitem(orch.TEST_GENERATORS, "integration", (generate, "test_integration.py"))
    monkeypatch.setattr(orch, "log_transaction", events.append)
    orch.generate_and_write_tests("integration", str(tmp_path), "T")
    stage = tmp_path / "integration"
    before = {p.name: p.read_bytes() for p in stage.iterdir()}
    assert len(before) == len(batches)
    assert all(data.startswith(original.encode()) for data in before.values())
    events.clear()
    with pytest.raises(failure):
        orch.check_and_repair_suites(
            "T", str(tmp_path), ["integration"], checker=lambda *a, **k: [FINDING]
        )
    assert {p.name: p.read_bytes() for p in stage.iterdir()} == before
    assert not any(e["action"] in ("tests_generated", "suite_regenerated") for e in events)
    if failure is RuntimeError:
        assert events[-1]["action"] == "tests_generation_invalid_failed"


def test_a_persisting_finding_is_reported_and_the_run_continues(no_log):
    """At most one rewrite, and never an exception: the check is advice."""
    rewrites, lines = [], []
    remaining = orch.check_and_repair_suites(
        "T",
        "tests",
        ["integration"],
        checker=lambda *a, **k: [FINDING],
        regenerate=lambda stage, *a, **k: rewrites.append(stage),
        printer=lines.append,
    )
    assert remaining == [FINDING]
    assert rewrites == ["integration"]
    assert any("still disagree" in line for line in lines)


def test_the_check_is_off_unless_settings_turn_it_on():
    """
    Off on measurement: a ten-run sweep with it on converged 4 in 10 against 3
    without, and one wrong finding led a correct suite to be rewritten wrong.
    """
    assert orch.suite_check_enabled({}) is False
    assert orch.suite_check_enabled({"test_generation": {"check_suites": True}}) is True
    assert orch.suite_check_enabled(orch.load_settings()) is False, "the bundled default"


def test_guidance_is_passed_to_a_generator_only_when_there_is_some(tmp_path, no_log, monkeypatch):
    """Stand-in generators written without a guidance parameter keep working."""
    seen = []

    def old_style(task_id, seed=None, criteria=None):
        seen.append("old")
        return "def test_a():\n    assert 1 + 1 == 2\n"

    def new_style(task_id, seed=None, criteria=None, guidance=None):
        seen.append(guidance)
        return "def test_a():\n    assert 1 + 1 == 2\n"

    monkeypatch.setattr(
        orch, "TEST_GENERATORS", {"integration": (old_style, "test_integration.py")}
    )
    orch.generate_and_write_tests("integration", str(tmp_path), "CALC_TAX", seed=1)
    monkeypatch.setattr(
        orch, "TEST_GENERATORS", {"integration": (new_style, "test_integration.py")}
    )
    orch.generate_and_write_tests(
        "integration", str(tmp_path), "CALC_TAX", seed=1, guidance="fix it"
    )
    assert seen == ["old", "fix it"]


def test_guidance_reaches_the_test_generation_prompt_and_its_mode(monkeypatch):
    import qikly.agent_api.agent_interface as ai

    seen = {}

    def capture(mode, prompt, seed=None):
        seen["mode"], seen["prompt"] = mode, prompt
        return "def test_a():\n    assert 1 + 1 == 2\n"

    monkeypatch.setattr(ai, "call_llm", capture)
    from qikly.paths import chdir_to_project_root

    chdir_to_project_root()
    ai.agent_generate_integration_tests("CALC_TAX", guidance="GUIDANCE-MARKER")
    assert seen["mode"] == "test_integration"
    assert seen["prompt"].endswith("GUIDANCE-MARKER")


# ------------------------------------------------------- the stop message ---


def test_alternating_tests_in_two_suites_are_named_in_the_hint():
    trail = [
        ("system", ("test_two_second_rule",)),
        ("integration", ("test_pipeline_flow",)),
        ("system", ("test_two_second_rule",)),
    ]
    hint = orch._disagreement_hint(trail)
    assert "test_two_second_rule" in hint and "test_pipeline_flow" in hint
    assert "'system' and 'integration' suites" in hint
    assert "two generated tests expect different results" in hint


def test_alternating_tests_in_one_suite_are_named_too():
    trail = [("integration", ("a",)), ("integration", ("b",)), ("integration", ("a",))]
    assert "in the 'integration' suite" in orch._disagreement_hint(trail)


def test_the_same_failure_repeating_is_not_a_disagreement():
    """That is a hard case or a decision in the criteria, not two tests at odds."""
    trail = [("integration", ("a",))] * 3
    assert orch._disagreement_hint(trail) is None


def test_too_short_or_empty_trails_give_no_hint():
    assert orch._disagreement_hint([("s", ("a",)), ("s", ("b",))]) is None
    assert orch._disagreement_hint([("s", ()), ("s", ("b",)), ("s", ())]) is None


# ------------------------------------------- the unit stage, stuck on one --


def test_a_unit_test_that_never_passes_is_named_as_possibly_wrong(tmp_path):
    """
    The 0.5.9 demo: a rounding test expected 0.42 where round-half-up gives
    0.41, it failed on every attempt, and the stop message pointed the reader
    at the code. It now names the test and the criterion to check it against.
    """
    unit = tmp_path / "unit"
    unit.mkdir()
    (unit / "test_calc_unit.py").write_text(
        "def test_rounding_half_up():\n"
        '    """Round half up.\n'
        "    # Criteria: 9\n"
        '    """\n'
        "    assert 1 == 2\n",
        encoding="utf-8",
    )
    trail = [("unit", ("test_rounding_half_up",))] * 3
    hint = orch._unit_stall_hint("unit", trail, str(tmp_path))
    assert "test_rounding_half_up (criterion 9)" in hint
    assert "may itself be wrong" in hint


def test_unit_stall_cites_the_criterion_for_each_failed_parameter(tmp_path, monkeypatch):
    from qikly.agent_tools.inspect_code import failure_signature
    from qikly.orchestrator import orchestrator as orch
    from qikly.traceability import coverage

    monkeypatch.chdir(tmp_path)
    unit = tmp_path / "unit"
    unit.mkdir()
    source = """\
import pytest

@pytest.mark.parametrize("value", [1, 2], ids=["first case", "second-case"])
def test_value(value):
    \"""The accepted value is zero.
    # Criteria: 1
    \"""
    assert value == 0
"""
    (unit / "test_first.py").write_text(source, encoding="utf-8")
    (unit / "test_second.py").write_text(
        source.replace("Criteria: 1", "Criteria: 2").replace("value == 0", "value > 0"),
        encoding="utf-8",
    )
    result = orch.run_tests("unit", ".")
    assert result["counts"]["failed"] == result["counts"]["passed"] == 2
    assert failure_signature(result) == (
        "test_value[first case]:failed|test_value[second-case]:failed"
    )
    assert coverage({"test_first.py": source}, 2)["per_criterion"] == {1: 1, 2: 0}

    trail = [("unit", tuple(result["failed_tests"]))] * 3
    hint = orch._unit_stall_hint("unit", trail, str(tmp_path))
    assert hint
    for failure in result["failed_tests"][:2]:
        assert f"{failure} (criterion 1)" in hint


def test_unit_stall_without_a_file_does_not_guess_between_test_functions(tmp_path):
    from qikly.orchestrator import orchestrator as orch

    unit = tmp_path / "unit"
    unit.mkdir()
    for criterion in (1, 2):
        (unit / f"test_batch_{criterion}.py").write_text(
            f'def test_value():\n    """# Criteria: {criterion}"""\n    pass\n',
            encoding="utf-8",
        )
    trail = [("unit", ("test_value[one]",))] * 3
    hint = orch._unit_stall_hint("unit", trail, str(tmp_path))
    assert "test_value[one]" in hint
    assert "(criterion " not in hint


def test_the_unit_hint_needs_the_same_failure_three_times():
    assert orch._unit_stall_hint("unit", [("unit", ("a",))] * 2) is None
    trail = [("unit", ("a",)), ("unit", ("b",)), ("unit", ("a",))]
    assert orch._unit_stall_hint("unit", trail) is None
    assert orch._unit_stall_hint("unit", [("unit", ())] * 3) is None


def test_the_unit_hint_is_only_for_the_unit_stage():
    """
    Integration and system tests are written from the criteria before any
    code exists, so a persistent failure there is the bar doing its job.
    """
    trail = [("integration", ("test_x",))] * 3
    assert orch._unit_stall_hint("integration", trail) is None


def test_the_unit_hint_works_without_a_criteria_line(tmp_path):
    trail = [("unit", ("test_y",))] * 3
    hint = orch._unit_stall_hint("unit", trail, str(tmp_path))
    assert "test_y" in hint and "criterion" in hint


def test_the_router_sends_the_check_to_the_review_agent():
    from qikly.agent_api.providers import router as R

    assert R._MODE_ROLE["suite_consistency"] == "review"
