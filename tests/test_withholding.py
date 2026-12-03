"""
The central claim.

Everything else this project asserts rests on one property: the agent that
writes the code never receives the acceptance criteria it will be judged
against. If that leaks, a passing run stops being evidence of anything, because
the same model that wrote the bug also read the answer key.

Nothing guarded that property until these tests existed. It is one regex and
four call sites, and any of them could be changed by someone who did not know
what the regex was load-bearing for.
"""

import re

import pytest
import yaml

from qikly.agent_api import agent_interface as ai
from qikly.agent_api.prompts.fix_prompt import build_fix_prompt
from qikly.agent_api.prompts.patch_prompt import build_patch_prompt
from qikly.agent_tools.inspect_code import inspect_failure
from qikly.agent_tools.inspect_code import inspect_failure as ai_inspect

SENTINEL_A = "ZZSENTINELCRITERIONALPHA"
SENTINEL_B = "ZZSENTINELCRITERIONBRAVO"

TASK_YAML = f"""task_id: "SENTINEL_TASK"

requirements: |
  Read rows from the input CSVs and write results to the output path.
  This line must survive stripping.

interface:
  module: "outputs.agent_src.code.SENTINEL_TASK.calc"
  system_entrypoint: "run(input_paths, output_path) -> None"

acceptance_criteria:
  - "{SENTINEL_A} must be rejected with a reason."
  - "{SENTINEL_B} must be rounded to two decimal places."

inputs:
  - "inputs_private/data/SENTINEL_TASK/input_01.csv"
"""


# Captured from a real `python -m pytest ... --tb` default run against a
# replica of CALC_TAX's failing integration test, with trailing whitespace on
# blank lines removed. Hand-written failure text is what let the documentation
# and this file drift apart, so it is worth keeping this shaped by pytest.
REAL_PYTEST_OUTPUT = '''============================= test session starts =============================
collected 2 items

tests/test_integration.py::test_tax_rate_validation_rules FAILED         [ 50%]
tests/test_integration.py::test_tax_exempt_zero_rate PASSED              [100%]

================================== FAILURES ===================================
_______________________ test_tax_rate_validation_rules ________________________

    def test_tax_rate_validation_rules():
        """Accepted rows carry a tax rate between 0 and 100.

        # Criteria: 7
        """
        rows_1 = extract(INPUT_01)
        rows_2 = extract(INPUT_02)
        result = transform(rows_1 + rows_2)

        for row in result["accepted"]:
            rate = float(row["tax_rate"])
>           assert 0 <= rate <= 100
E           assert 150.0 <= 100

tests/test_integration.py:18: AssertionError
========================= 1 failed, 1 passed in 0.08s =========================
'''


# The same failing test at the two narrow rungs, captured the same way. Note
# what is absent from both: the docstring. That is the whole point of the
# ladder, and asserting it against pytest's real output rather than against a
# belief about pytest is what makes the assertion worth anything.
TB_LINE_OUTPUT = """================================== FAILURES ===================================
E   assert 150.0 <= 100
/tmp/calcrep/tests/test_integration.py:18: assert 150.0 <= 100
=========================== short test summary info ===========================
FAILED tests/test_integration.py::test_tax_rate_validation_rules - assert 150...
========================= 1 failed, 1 passed in 0.02s =========================
"""

TB_SHORT_OUTPUT = """================================== FAILURES ===================================
_______________________ test_tax_rate_validation_rules ________________________
tests/test_integration.py:18: in test_tax_rate_validation_rules
    assert 0 <= rate <= 100
E   assert 150.0 <= 100
=========================== short test summary info ===========================
FAILED tests/test_integration.py::test_tax_rate_validation_rules - assert 150...
========================= 1 failed, 1 passed in 0.09s =========================
"""

# An exception raised inside the implementation, at the same two rungs. Both
# name `calc.py` and the line, which is the evidence that starting narrow does
# not blind the agent to its own code.
TB_LINE_IMPL_ERROR = """================================== FAILURES ===================================
E   ValueError: invalid literal for int() with base 10: '150.0'
/tmp/calcrep/calc.py:7: ValueError: invalid literal for int() with base 10: '150.0'
=========================== short test summary info ===========================
FAILED tests/test_integration.py::test_tax_rate_validation_rules - ValueError...
============================== 1 failed in 0.02s ==============================
"""

TB_SHORT_IMPL_ERROR = """================================== FAILURES ===================================
_______________________ test_tax_rate_validation_rules ________________________
tests/test_integration.py:14: in test_tax_rate_validation_rules
    result = transform(rows_1 + rows_2)
calc.py:7: in transform
    total += int(r["tax_rate"])
E   ValueError: invalid literal for int() with base 10: '150.0'
=========================== short test summary info ===========================
FAILED tests/test_integration.py::test_tax_rate_validation_rules - ValueError...
============================== 1 failed in 0.06s ==============================
"""


_FAILED_LINE = "FAILED tests/test_integration.py::test_tax_rate_validation_rules"


def real_failure_text():
    """The FIX input, built the way the orchestrator builds it."""
    return inspect_failure(
        {
            "raw_output": REAL_PYTEST_OUTPUT,
            "failed_tests": ["FAILED tests/test_integration.py::test_tax_rate_validation_rules"],
        }
    )


@pytest.fixture
def stub_task(monkeypatch):
    monkeypatch.setattr(ai, "_read_task", lambda task_id: TASK_YAML)
    return "SENTINEL_TASK"


def test_criteria_are_removed_from_the_coding_agents_view(stub_task):
    stripped = ai._task_without_acceptance_criteria(stub_task)
    assert SENTINEL_A not in stripped
    assert SENTINEL_B not in stripped
    assert "acceptance_criteria" not in stripped


def test_everything_else_survives_stripping(stub_task):
    """A strip that ate the requirements would also pass the test above."""
    stripped = ai._task_without_acceptance_criteria(stub_task)
    assert "This line must survive stripping." in stripped
    assert "SENTINEL_TASK" in stripped
    assert "system_entrypoint" in stripped
    assert "input_01.csv" in stripped


def test_fix_prompt_contains_no_criterion(stub_task):
    task = ai._task_without_acceptance_criteria(stub_task)
    prompt = build_fix_prompt("AGENT_MD_STUB", task, real_failure_text())
    assert SENTINEL_A not in prompt
    assert SENTINEL_B not in prompt


def test_patch_prompt_contains_no_criterion(stub_task):
    task = ai._task_without_acceptance_criteria(stub_task)
    prompt = build_patch_prompt(
        "AGENT_MD_STUB", task, "FIX: change the rounding", "def run(): pass"
    )
    assert SENTINEL_A not in prompt
    assert SENTINEL_B not in prompt


def test_the_failure_text_is_pytests_own_output_including_the_test_source():
    """
    What the coding agent receives on a failure, pinned as it actually is.

    The earlier version of the test above passed `inspect_failure` a one-line
    string, "test_x failed: expected 3 got 4". That is what the documentation
    used to claim the agent gets, and the test agreed with the documentation
    rather than with pytest, so neither could catch the difference.

    Pytest runs at its default `--tb=auto` (see `agent_tools/run_tests.py`),
    and `inspect_failure` passes `raw_output` through untouched. So the real
    payload carries, for every currently failing test, its name, its source
    from `def` down to the failing statement, its docstring, and the values
    pytest prints under the assertion.

    That is deliberate: a traceback whose frames are in the implementation is
    exactly what makes a repair possible. This test exists so that anyone who
    changes the traceback mode, in either direction, does it knowing what the
    channel carries rather than discovering it later.
    """
    text = real_failure_text()

    # Present, and load-bearing for the repair.
    assert "def test_tax_rate_validation_rules" in text
    assert "assert 0 <= rate <= 100" in text
    assert "assert 150.0 <= 100" in text

    # Present, and the reason the README no longer says "only an assertion
    # error": a docstring restates the rule in the test author's words.
    assert "Accepted rows carry a tax rate between 0 and 100" in text

    # Absent, which is the property that actually matters.
    assert SENTINEL_A not in text
    assert SENTINEL_B not in text


def test_a_passing_test_gives_up_its_name_but_not_its_body():
    """
    How much of the rest of the bar a single failure reveals.

    Written expecting passing tests to be invisible, and it failed on the
    first run, which is why it is worth having. `run_tests.py` passes `-v`, so
    pytest lists every collected test by name with its status. A passing test
    therefore contributes its *name* to the agent's view, and test names are
    not nothing: `test_tax_exempt_zero_rate` announces that a tax-exempt rule
    exists and is being checked.

    What a passing test does not contribute is its body, its docstring or its
    assertions. Pytest prints a traceback only for failures. So the boundary
    is: names of everything, substance of what is currently red.

    Dropping `-v` would close this, at the cost of the per-test status lines
    that `_parse_test_results` reads to build the counts and the reports. That
    is a trade, not a bug, and this test names it so the trade stays visible.
    """
    text = real_failure_text()

    assert "test_tax_exempt_zero_rate" in text, (
        "-v lists passing tests by name; if that stops being true, the "
        "docstring above and the README both need updating"
    )

    # The passing test's own docstring restates its criterion, and that must
    # not travel. Only the failing test's body is printed.
    assert "tax-exempt row is accepted" not in text
    assert "# Criteria: 8" not in text


@pytest.mark.parametrize(
    "yaml_shape",
    [
        # trailing key after the block
        f'acceptance_criteria:\n  - "{SENTINEL_A}"\ninputs:\n  - "a.csv"\n',
        # block is last in the file
        f'requirements: |\n  do the thing\nacceptance_criteria:\n  - "{SENTINEL_A}"\n',
        # no trailing newline
        f'requirements: |\n  do the thing\nacceptance_criteria:\n  - "{SENTINEL_A}"',
        # blank lines inside the block
        f'acceptance_criteria:\n\n  - "{SENTINEL_A}"\n\n  - "b"\n\ninputs:\n  - "a.csv"\n',
        # indented continuation of a long criterion
        f'acceptance_criteria:\n  - "{SENTINEL_A}\n    continued on the next line"\ninputs:\n  - "a.csv"\n',
    ],
)
def test_stripping_holds_across_yaml_shapes(monkeypatch, yaml_shape):
    """
    The regex is anchored and non-greedy, so its behaviour depends on what
    follows the block. Each shape below is one a real task file can take.
    """
    monkeypatch.setattr(ai, "_read_task", lambda task_id: yaml_shape)
    assert SENTINEL_A not in ai._task_without_acceptance_criteria("T")


def test_every_coding_agent_call_site_uses_the_stripped_task():
    """
    Guards the wiring, not the regex. A new prompt builder that read the task
    directly would pass every test above and still leak.
    """
    source = open(ai.__file__, encoding="utf-8").read()
    body = source[source.index("def agent_generate_fix") :]
    for fn in ("agent_generate_fix", "agent_generate_patch"):
        start = body.index(f"def {fn}")
        chunk = body[
            start : body.index("\ndef ", start + 1) if "\ndef " in body[start + 1 :] else len(body)
        ]
        assert "_task_without_acceptance_criteria" in chunk, (
            f"{fn} does not strip the acceptance criteria"
        )
        assert not re.search(r"\b_read_task\(", chunk), (
            f"{fn} reads the task directly, bypassing the strip"
        )


# ------------------------------- what the TEST side is not given either ------


def test_integration_and_system_generation_are_told_they_have_no_implementation():
    """
    The docs say test generation never reads the code except for the unit
    stage. That claim rests on two prompts saying so, and nothing else, so a
    reworded prompt would quietly make three documents wrong.

    It matters because "the test agent sees all three parts of the task file"
    reads, to someone skimming, as "the test agent sees everything". It does
    not: when integration and system tests are written there is no
    implementation to see.
    """
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("integration_test_prompt.md", "system_test_prompt.md"):
        path = os.path.join(root, "src", "qikly", "inputs_public", "agent_defs", name)
        with open(path, encoding="utf-8") as handle:
            text = handle.read().lower()
        assert "do not have access to the implementation" in text, (
            f"{name} no longer tells the model it cannot see the implementation"
        )


def test_the_unit_prompt_is_the_one_place_the_implementation_is_handed_over():
    """
    The stated exception, and the reason the unit stage runs last. If this
    stopped being an exception the docs would be describing a separation that
    no longer exists.
    """
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "src", "qikly", "inputs_public", "agent_defs", "unit_test_prompt.md")
    import re

    with open(path, encoding="utf-8") as handle:
        # Whitespace-normalised: the phrase wraps across lines in the file, so
        # a plain substring check silently fails on a reflow.
        text = re.sub(r"\s+", " ", handle.read().lower())
    assert "one exception" in text
    assert "see the implementation" in text
    assert "{codebase_text}" in text, "the code is no longer actually passed in"


def test_the_interface_names_a_path_and_signatures_not_source():
    """
    interface.module is an address, not code: the dotted path where the
    implementation will be written. Both agents need it, the coder to know
    where to write and test generation to know what to import. It is the one
    field that looks like it might smuggle the implementation across, and it
    does not.
    """
    import yaml

    from qikly.agent_api.agent_interface import task_config_path

    with open(task_config_path("CALC_TAX"), encoding="utf-8") as handle:
        interface = yaml.safe_load(handle)["interface"]
    assert set(interface) == {"module", "integration_functions", "system_entrypoint"}
    assert isinstance(interface["module"], str)
    assert "\n" not in interface["module"], "a module path, not a body of code"
    assert all(isinstance(f, str) for f in interface["integration_functions"])


# --- staged diagnostic feedback -------------------------------------------
#
# The rung scheme narrows the channel above rather than widening it, which is
# the only reason it is allowed near this mechanism at all. These pin both
# halves: that the default is unchanged, and that the narrow rungs really do
# withhold the test's prose.


def test_the_default_is_the_full_traceback_and_nothing_reads_settings_to_get_it():
    """
    Every published convergence figure was measured at the full traceback, so
    the default has to stay there even if the settings file is missing, empty
    or holds a value nobody recognises.
    """
    from qikly.agent_tools import run_tests as rt
    from qikly.orchestrator import orchestrator as orch

    assert rt.TB_FULL == "auto"
    assert orch.traceback_mode_for(0, "full") == rt.TB_FULL

    # Passed straight through, not pre-resolved with `or`. A falsy mode takes a
    # different branch inside traceback_mode_for: it falls back to reading
    # settings. An earlier version of this test wrote `junk or "full"`, which
    # resolved "" and None before the call and so never reached that branch.
    for junk in ("", None, "STAGED_BUT_MISSPELLED", "off", "Full", "  full  "):
        assert orch.traceback_mode_for(0, junk) == rt.TB_FULL

    # And the settings fallback itself, with the bundled yaml out of the
    # picture, so this asserts the code rather than the shipped default.
    import pytest as _pytest

    for settings in (
        {},
        {"agent": {}},
        {"agent": {"diagnostic_feedback": None}},
        {"agent": {"diagnostic_feedback": "nonsense"}},
    ):
        with _pytest.MonkeyPatch.context() as patch:
            patch.setattr(orch, "load_settings", lambda s=settings: s)
            assert orch.diagnostic_feedback() == "full"
            assert orch.traceback_mode_for(0, None) == rt.TB_FULL


def test_staged_starts_narrow_and_reaches_the_full_traceback():
    """
    Staged must converge on the full traceback, or a run could stall at a rung
    that will never carry enough to repair the fault. Two ineffective patches
    is the whole ladder.
    """
    from qikly.agent_tools import run_tests as rt
    from qikly.orchestrator import orchestrator as orch

    seen = [orch.traceback_mode_for(streak, "staged") for streak in range(6)]
    assert seen[0] == "line", "the first attempt is shown the least"
    assert seen[-1] == rt.TB_FULL, "staged must end where full begins"
    assert seen.count(rt.TB_FULL) >= 3, "it stays at full once it gets there"


def test_the_narrow_rungs_withhold_the_docstring_that_paraphrases_the_criterion():
    """
    The reason the ladder exists.

    A generated test's docstring restates the rule it was written from, and
    pytest's default traceback prints it. `line` and `short` do not. This
    asserts against real pytest output rather than a belief about pytest: the
    three fixtures below were captured by running the same failing test at
    each mode.
    """
    from qikly.agent_tools.inspect_code import inspect_failure

    prose = "Accepted rows carry a tax rate between 0 and 100"

    auto = inspect_failure({"raw_output": REAL_PYTEST_OUTPUT, "failed_tests": [_FAILED_LINE]})
    assert prose in auto, "the captured default output should contain the docstring"

    line_mode = inspect_failure({"raw_output": TB_LINE_OUTPUT, "failed_tests": [_FAILED_LINE]})
    assert prose not in line_mode
    assert "assert 150.0 <= 100" in line_mode, "the fault is still locatable"

    short_mode = inspect_failure({"raw_output": TB_SHORT_OUTPUT, "failed_tests": [_FAILED_LINE]})
    assert prose not in short_mode
    assert "assert 150.0 <= 100" in short_mode


def test_every_rung_still_names_a_fault_inside_the_implementation():
    """
    The narrow rungs must not blind the agent to its own code. An exception
    raised in the implementation names that file and line at every rung, which
    is what makes starting narrow defensible rather than merely quieter.
    """
    from qikly.agent_tools.inspect_code import inspect_failure

    for raw in (TB_LINE_IMPL_ERROR, TB_SHORT_IMPL_ERROR):
        text = inspect_failure({"raw_output": raw, "failed_tests": [_FAILED_LINE]})
        assert "calc.py" in text
        assert "ValueError" in text


def test_a_collection_error_is_still_legible_at_the_narrow_rungs():
    """
    The narrow rungs must not break the one message that matters most.

    When the module will not import, no test runs and the counts say nothing a
    reader can use. `_collection_summary` exists to turn that into a first line
    worth reading, and it finds the exception by matching pytest's `E   `
    prefix on an `ERROR collecting` block. If a narrow traceback dropped that
    prefix, a run against a broken import would tell the agent nothing, every
    iteration, until the budget ran out.

    The fixture below is one capture, not three. Running the same broken import
    under `--tb=auto`, `--tb=line` and `--tb=short` on pytest 9.1.1 produced
    byte-identical output in the part this parses, because a collector formats
    its own failure before the traceback style applies. Asserting the same
    string three times would only have looked like more coverage, so this
    records the finding instead and checks the parse once.

    What is NOT covered here, and is worth knowing: this pins our parser
    against a captured string, not against pytest. If a future pytest changes
    how a collector renders, this test keeps passing and real runs degrade.
    `tests/test_run_tests.py` has the live subprocess check, at the default
    mode only.
    """
    from qikly.agent_tools.inspect_code import inspect_failure

    captured = "\n".join(
        [
            "______________________ ERROR collecting tests/test_x.py ______________",
            "E   ModuleNotFoundError: No module named 'nonexistent_module'",
        ]
    )

    text = inspect_failure({"raw_output": captured, "failed_tests": []})
    assert "COLLECTION ERROR" in text
    assert "ModuleNotFoundError" in text
    assert "Unknown failure" not in text


# --------------------------------------------- the comment that broke it ----

COMMENTED_TASK_YAML = f"""task_id: "SENTINEL_TASK"

requirements:
  - "Read rows from the input CSVs and write results to the output path."

acceptance_criteria:
  - "{SENTINEL_A} must be rejected with a reason."
# Reviewer: check this one against the ticket before the next release.
  - "{SENTINEL_B} must be rounded to two decimal places."

# About the interface, not the criteria.
interface:
  module: "outputs.agent_src.code.SENTINEL_TASK.calc"
  system_entrypoint: "run(input_paths, output_path) -> None"
"""


def test_a_comment_between_two_criteria_does_not_leak_the_rest():
    """
    The strip stops at the next top level key, not at the next `#`.

    With the old lookahead of `^\\S` it stopped at any line opening with a
    non-space character, and a comment is one. Everything below that comment
    went to the coding agent word for word. No bundled task had a comment
    there, and the sentinel task in this file did not either, so every test
    here passed while the property was one keystroke from being lost in
    anybody's own task file.
    """
    stripped = ai.without_acceptance_criteria(COMMENTED_TASK_YAML)

    assert SENTINEL_A not in stripped, "the criterion above the comment leaked"
    assert SENTINEL_B not in stripped, (
        "the criterion BELOW the comment leaked: the strip stopped at the "
        "comment instead of at the next top level key"
    )
    assert "rounded to two decimal places" not in stripped
    assert "check this one against the ticket" not in stripped, (
        "a comment sitting inside the criteria block is about the criteria, so it goes with them"
    )

    # The rest of the file must survive, or the coding agent has no task.
    assert "interface:" in stripped
    assert "system_entrypoint" in stripped
    assert "Read rows from the input CSVs" in stripped


def test_every_bundled_task_hands_over_none_of_its_own_criteria():
    """
    The property, asserted against the files that ship rather than a fixture.

    A sentinel task proves the regex. This proves the thirteen real ones, which
    is where a criterion actually written by a person could survive.
    """
    import os

    import yaml

    from qikly.paths import PUBLIC_INPUTS_DIR

    tasks = os.path.join(PUBLIC_INPUTS_DIR, "config", "tasks")
    checked = 0
    for name in sorted(os.listdir(tasks)):
        if not name.endswith(".yaml"):
            continue
        with open(os.path.join(tasks, name), encoding="utf-8") as handle:
            raw = handle.read()
        criteria = (yaml.safe_load(raw) or {}).get("acceptance_criteria") or []
        if not criteria:
            continue
        stripped = ai.without_acceptance_criteria(raw)
        for criterion in criteria:
            assert str(criterion) not in stripped, (
                "%s hands the coding agent one of its own acceptance criteria: "
                "%r" % (name, str(criterion)[:80])
            )
        # The parsed key, not the word. A comment naming the section (CALC_TAX
        # explains the file's three parts to whoever opens it) says only that a
        # withheld section exists, which this project states everywhere anyway.
        reparsed = yaml.safe_load(stripped) or {}
        assert "acceptance_criteria" not in reparsed, (
            "%s still carries an acceptance_criteria key after stripping" % name
        )
        checked += 1

    assert checked >= 13, "expected to check every bundled task, checked %d" % checked


# ------------------------------------------- the markers, and what remains ---

MARKED_FAILURE = """
    def test_quantity_boundary_zero_and_negative():
        \"\"\"Verify that a quantity of 0 is rejected and 1 is accepted.
        # Requirements: 2, 4
        # Criteria: 2
        \"\"\"
        result = transform(rows)
>       assert len(result["rejected"]) == 1
E       assert 0 == 1

tests/unit/test_unit.py:14: AssertionError
"""


def test_the_criteria_markers_do_not_reach_the_coding_agent():
    """
    The one narrowing that costs nothing.

    Test generation writes `# Criteria: 2` into a docstring so a reviewer can
    see which line of the specification a test enforces, and pytest's default
    traceback printed the whole docstring, markers included. So the agent
    learned how many criteria exist and which one it had just failed, and
    across iterations that is a partial map of the bar.

    A criterion's number is not a rule, so unlike the prose around it this
    carries nothing a repair can use. That is why it is off by default while
    the docstring itself stays under `diagnostic_feedback`.
    """
    text = ai_inspect(
        {"raw_output": MARKED_FAILURE, "failed_tests": ["test_quantity_boundary_zero_and_negative"]}
    )

    assert "# Criteria" not in text, "the criterion number reached the agent"
    assert "# Requirements" not in text, "the requirement numbers reached the agent"


def test_everything_a_repair_needs_survives_the_strip():
    """
    The other half, and the reason this is not done with a bigger hammer.

    Removing the markers must not remove the traceback. A repair turns on the
    failing line, the values pytest printed and the frames in the
    implementation; take those away and the agent is guessing.
    """
    text = ai_inspect(
        {"raw_output": MARKED_FAILURE, "failed_tests": ["test_quantity_boundary_zero_and_negative"]}
    )

    assert "assert 0 == 1" in text
    assert 'assert len(result["rejected"]) == 1' in text
    assert "test_quantity_boundary_zero_and_negative" in text
    assert "AssertionError" in text
    # The docstring prose is a separate decision, under diagnostic_feedback,
    # and stays on at the default rung. Asserted here so that changing one of
    # these two by accident fails rather than passes quietly.
    assert "quantity of 0 is rejected" in text


def test_the_markers_stay_in_the_file_on_disk():
    """
    Only the agent's copy loses them.

    `traceability.py` reads the markers back out of the suite source to say
    which criteria no test names, and the report prints that. Stripping them
    at the source would have made this narrowing cost the coverage report,
    which is a trade nobody asked for.
    """
    from qikly.traceability import coverage

    source = (
        'def test_a():\n    """Checks the boundary.\n    # Criteria: 2\n    """\n    assert True\n'
    )
    result = coverage({"unit/test_unit.py": source}, 2)
    assert result["per_criterion"][2], (
        "traceability still has to read criterion 2's marker from the file"
    )


def test_restoring_the_old_behaviour_is_one_setting(monkeypatch):
    """Escape hatch, named, so the default is a choice rather than a corner."""
    text = ai_inspect({"raw_output": MARKED_FAILURE, "failed_tests": []}, strip_markers=False)
    assert "# Criteria: 2" in text, (
        "traceability_markers_visible: true must restore the old channel"
    )


WRAPPED_TASK_YAML = f"""task_id: "SENTINEL_TASK"

requirements:
  - "Read rows from the input CSVs and write results to the output path."

acceptance_criteria:
  - "{SENTINEL_A} is rejected, and the reason
note: names the field that caused it"
  - "{SENTINEL_B} must be rounded to two decimal places."

interface:
  module: "outputs.agent_src.code.SENTINEL_TASK.calc"
  system_entrypoint: "run(input_paths, output_path) -> None"
"""


def test_a_criterion_wrapped_onto_column_zero_does_not_end_the_strip():
    """
    The case a regex could not be taught, and the reason this uses the parser.

    A double-quoted YAML scalar may continue on a line beginning at column 0.
    To every YAML parser the block above is two criteria. To a lookahead for
    the next top level key, `note:` was the next section, so the strip stopped
    there and handed over the rest of that criterion and all of the one below.

    Nothing exotic produced it: wrapping a long quoted criterion without
    indenting the continuation is all it takes.
    """
    import yaml

    parsed = yaml.safe_load(WRAPPED_TASK_YAML)
    assert len(parsed["acceptance_criteria"]) == 2, (
        "if YAML stops reading this as two criteria the test no longer covers "
        "the case it was written for"
    )

    stripped = ai.without_acceptance_criteria(WRAPPED_TASK_YAML)

    assert SENTINEL_A not in stripped
    assert SENTINEL_B not in stripped, (
        "the criterion after the wrapped one leaked: the strip ended at a "
        "continuation line it mistook for the next key"
    )
    assert "names the field that caused it" not in stripped
    assert "rounded to two decimal places" not in stripped

    assert "interface:" in stripped
    assert "Read rows from the input CSVs" in stripped


def test_a_task_file_that_does_not_parse_fails_closed():
    """
    No fallback to a looser method. A run cannot use a file YAML rejects, so
    the choice is between an error and handing over unverified text.
    """
    import pytest as _pytest

    broken = 'task_id: "T"\nacceptance_criteria:\n  - "unclosed quote\n'
    with _pytest.raises(RuntimeError, match="does not parse"):
        ai.without_acceptance_criteria(broken)


# ------------------------------ the four that beat the node-mark version ----

# Each of these hands the coding agent real criteria on the released 0.5.1,
# confirmed by running. They share one cause: `yaml.safe_load`, which is what
# test generation reads and therefore what the criteria ARE, resolves merge
# keys, follows aliases and lets the last of two duplicate keys win, while the
# strip looked for the first literal `acceptance_criteria` key of the top level
# mapping. Two parsers, two answers, and every disagreement is a leak.
#
# The lesson is in the shape of the fix rather than in any one of these: the
# previous version replaced a regex with a parser for exactly this reason and
# then reasoned about where the text sits instead of what it says. So the strip
# now verifies the property afterwards and refuses what it cannot prove clean.

_ATTACKS = {
    "merge key pulling criteria in from an anchor": """defaults: &base
  acceptance_criteria:
    - "%(s)s must be rejected with a reason"
task_id: "SENTINEL_TASK"
<<: *base
interface:
  module: "m"
""",
    "alias whose anchor lives under another key": """shared: &crit
  - "%(s)s must be rejected with a reason"
task_id: "SENTINEL_TASK"
acceptance_criteria: *crit
interface:
  module: "m"
""",
    "two acceptance_criteria keys, last wins": """task_id: "SENTINEL_TASK"
acceptance_criteria:
  - "a stale decoy criterion left after a reorder"
interface:
  module: "m"
acceptance_criteria:
  - "%(s)s must be rejected with a reason"
""",
    "a second copy nested under another key": """task_id: "SENTINEL_TASK"
metadata:
  acceptance_criteria:
    - "%(s)s must be rejected with a reason"
acceptance_criteria:
  - "the real top level criterion, which is fine"
interface:
  module: "m"
""",
}


@pytest.mark.parametrize("shape", sorted(_ATTACKS))
def test_a_task_the_strip_cannot_clean_is_refused_rather_than_handed_over(shape):
    """
    Fail closed. A file that cannot be stripped safely is one nobody should
    run, and an error naming the construction costs its author a minute.
    """
    task = _ATTACKS[shape] % {"s": SENTINEL_A}

    with pytest.raises(RuntimeError) as raised:
        ai.without_acceptance_criteria(task)

    message = str(raised.value)
    assert "cannot be stripped safely" in message
    # This used to read `SENTINEL_A not in message or "starting with" in
    # message`, and the message template always contains "starting with", so
    # the assertion could not fail whatever it was given. Assert the thing
    # instead: the error names the criterion so its author can find it, and
    # says how many there were.
    assert SENTINEL_A in message, "the error should name what it found"
    assert "acceptance criterion" in message


@pytest.mark.parametrize("shape", sorted(_ATTACKS))
def test_none_of_them_reaches_the_coding_agent_by_any_path(shape):
    """
    The property itself, asserted separately from how it is enforced.

    If a later version learns to strip these rather than refuse them, this
    test should still pass and the one above should be the one that changes.
    """
    task = _ATTACKS[shape] % {"s": SENTINEL_A}
    try:
        handed_over = ai.without_acceptance_criteria(task)
    except RuntimeError:
        return
    assert SENTINEL_A not in handed_over, "%s: the criterion reached the coding agent" % shape


def test_a_requirement_repeating_a_criterion_still_runs():
    """
    The line between a leak and a specification mistake.

    An author who writes the same sentence into `requirements` has handed it
    over themselves, and `--validate` says so by name. Refusing would turn a
    warning somebody chose to live with into a hard stop, so the check looks
    only for a criterion surviving by a route the author did not choose.
    """
    same = "A quantity of 0 is rejected and a quantity of 1 is accepted"
    task = (
        'task_id: "SENTINEL_TASK"\n'
        'requirements:\n  - "%s"\n'
        'acceptance_criteria:\n  - "%s"\n'
        'interface:\n  module: "m"\n' % (same, same)
    )

    handed_over = ai.without_acceptance_criteria(task)
    assert same in handed_over, "the requirement is the author's to write"
    assert "acceptance_criteria" not in (yaml.safe_load(handed_over) or {})


# --------------------- and the ways its verification could be walked past ----

# The span cut is sound. These are attacks on the check that follows it, which
# exists precisely because a cut cannot be trusted on its own. Each one handed
# a criterion to the coding agent while the function returned normally: no
# error, no warning, and `--explain` reporting a clean bill of health.

_VERIFICATION_ATTACKS = {
    "criteria written as a mapping rather than a list": """task_id: "SENTINEL_TASK"
acceptance_criteria:
  first: "%(s)s must be rejected with a reason"
notes: "%(s)s must be rejected with a reason"
interface:
  module: "m"
""",
    "a criterion that is not a string": """task_id: "SENTINEL_TASK"
acceptance_criteria:
  - 4242424242
notes: "4242424242"
interface:
  module: "m"
""",
    "a criterion spanning two requirements": """task_id: "SENTINEL_TASK"
requirements:
  - "%(s)s must be"
  - "rejected with a reason"
notes: "%(s)s must be rejected with a reason"
acceptance_criteria:
  - "%(s)s must be rejected with a reason"
interface:
  module: "m"
""",
    "the same sentence in different YAML quoting": """task_id: "SENTINEL_TASK"
acceptance_criteria:
  - "%(s)s can't exceed the stated limit"
notes: '%(s)s can''t exceed the stated limit'
interface:
  module: "m"
""",
    "a criterion shorter than the old length floor": """task_id: "SENTINEL_TASK"
acceptance_criteria:
  - "reject nil"
notes: "reject nil"
interface:
  module: "m"
""",
}


@pytest.mark.parametrize("shape", sorted(_VERIFICATION_ATTACKS))
def test_the_verification_cannot_be_walked_past(shape):
    task = _VERIFICATION_ATTACKS[shape] % {"s": SENTINEL_A}

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


def test_a_criterion_inside_a_requirement_is_exempt_and_that_is_correct():
    """
    The one case that looks like a hole and is not.

    A requirement containing the criterion, padded or otherwise, hands it to
    the coding agent by itself. Refusing the run would prevent nothing: the
    text is in a section the agent reads, and only rewriting that requirement
    changes it. The right response is the warning `--validate` already gives,
    measured at 100% of the criterion's words on exactly this shape.

    Asserted here so that a later attempt to "close" this does not quietly
    turn a warning somebody chose to live with into a hard stop.
    """
    criterion = "a humidity of 100 is accepted and 101 is rejected"
    task = (
        'task_id: "SENTINEL_TASK"\n'
        'requirements:\n  - "Background note: %s, which is context"\n'
        'acceptance_criteria:\n  - "%s"\n'
        'interface:\n  module: "m"\n' % (criterion, criterion)
    )

    handed_over = ai.without_acceptance_criteria(task)
    assert criterion in handed_over, "the requirement is the author's to write"
    assert "acceptance_criteria" not in (yaml.safe_load(handed_over) or {})


def test_whitespace_and_wrapping_do_not_hide_a_criterion():
    """
    Values are compared as values. A criterion wrapped across lines by YAML,
    or indented differently, is the same criterion, and comparing a parsed
    string against raw bytes said otherwise.
    """
    task = (
        'task_id: "SENTINEL_TASK"\n'
        "acceptance_criteria:\n"
        '  - "%s must be rejected\n    with a specific reason"\n'
        'notes: "%s must be rejected with a specific reason"\n'
        'interface:\n  module: "m"\n' % (SENTINEL_A, SENTINEL_A)
    )

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


# ------------------------- the exemption, and what it must not excuse --------


def test_the_requirements_exemption_does_not_excuse_a_copy_elsewhere():
    """
    The tenth defeat of this strip, and the subtlest.

    The exemption asked whether a criterion's text appears inside some
    requirement and waved it through if so, whatever the surviving copy
    actually was. So a criterion duplicated into a `notes:` field went over
    untouched whenever an unrelated requirement happened to contain the same
    sentence: the copy-under-another-key leak, routed through the one door
    deliberately left open.

    The question asked now is narrower. The requirements' own text is removed
    from what is searched, so a criterion that survives ONLY there is the
    author's doing and anything else is a leak.
    """
    criterion = "bankers rounding applied to ties"
    task = (
        'task_id: "SENTINEL_TASK"\n'
        'requirements:\n  - "Context: %s, as discussed"\n'
        'notes: "%s"\n'
        'acceptance_criteria:\n  - "%s"\n'
        'interface:\n  module: "m"\n' % (criterion, criterion, criterion)
    )

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


def test_metadata_beside_a_criterion_does_not_refuse_an_ordinary_file():
    """
    A false refusal blocks a run outright, which is why this direction matters.

    Collecting every string under a dict-shaped criterion made `severity: high`
    a value that must appear nowhere else, so a file with an unrelated
    `default_priority: high` was refused with no leak in it at all. A label
    beside a criterion is not the bar.
    """
    task = (
        'task_id: "SENTINEL_TASK"\n'
        "default_priority: high\n"
        'requirements:\n  - "log every request"\n'
        "acceptance_criteria:\n"
        '  - text: "must reject malformed payloads"\n'
        "    severity: high\n"
        'interface:\n  module: "m"\n'
    )

    handed_over = ai.without_acceptance_criteria(task)
    assert "must reject malformed payloads" not in handed_over
    assert "default_priority" in handed_over


def test_the_prose_of_a_dict_shaped_criterion_is_still_checked():
    """The other half: dropping labels must not drop the criterion."""
    task = (
        'task_id: "SENTINEL_TASK"\n'
        'notes: "must reject malformed payloads"\n'
        "acceptance_criteria:\n"
        '  - text: "must reject malformed payloads"\n'
        "    severity: high\n"
        'interface:\n  module: "m"\n'
    )

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


def test_the_same_sentence_in_two_unicode_forms_is_one_sentence():
    """
    A combining accent and a precomposed one look identical and are different
    strings. Copying between tools produces both, so the comparison normalises.
    """
    import unicodedata

    text = "cafe\u0301 readings are rejected"
    task = (
        'task_id: "SENTINEL_TASK"\n'
        'acceptance_criteria:\n  - "%s"\n'
        'notes: "%s"\n'
        'interface:\n  module: "m"\n'
        % (unicodedata.normalize("NFD", text), unicodedata.normalize("NFC", text))
    )

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


@pytest.mark.parametrize("document", ['- "a"\n- "b"\n', "just a string\n"])
def test_a_document_that_is_not_a_mapping_is_refused_not_crashed(document):
    """
    It blocked the run either way, by raising AttributeError from a line that
    assumed a dict. A refusal naming the problem costs the same and reads as
    intended rather than as a bug.
    """
    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(document)


# ------------------ the raw scan is the only one that sees a comment ---------

_COMMENT_LEAK = (
    'task_id: "SENTINEL_TASK"\n'
    "requirements:\n%s"
    "# NOTE TO SELF: remember that %s\n"
    'acceptance_criteria:\n  - "%s"\n'
    'interface:\n  module: "m"\n'
)


@pytest.mark.parametrize(
    "requirements",
    [
        ['"read the widget rows carefully"'],
        ['""', '"read the widget rows carefully"'],  # empty
        ['"row"', '"read the widget rows carefully"'],  # one word
    ],
)
def test_a_short_requirement_does_not_blind_the_scan(requirements):
    """
    The sixth defeat of this exemption, and the same lesson as the fifth: the
    narrowing became the hole.

    To stop a requirement excusing a criterion everywhere, each requirement's
    text was deleted from what gets searched. An empty one turns that into
    `"".replace`, which inserts a space between every character of the document
    and leaves no multi-character string in it to find. A one-word one
    fragments every word containing it. Either blinds the raw scan, and the raw
    scan is the only pass that can see a YAML comment, because `safe_load`
    drops comments entirely. A criterion copied into a comment then went over
    in silence.

    Only a requirement long enough to contain a criterion is removed now, and
    nothing shorter could contain one anyway.
    """
    body = "".join("  - %s\n" % r for r in requirements)
    task = _COMMENT_LEAK % (body, SENTINEL_A, SENTINEL_A)

    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(task)


def test_cutting_the_requirements_block_by_its_span_would_hide_the_comment():
    """
    Why this is done by text removal rather than by the tidier looking span.

    A sequence node's end_mark runs past a trailing comment to the next token,
    so cutting `requirements` by its YAML span takes any comment under it as
    well, which hides exactly the leak above. Asserted here because the span
    approach is the obvious refactor and this is the reason not to make it.
    """
    task = _COMMENT_LEAK % ('  - "read the widget rows carefully"\n', SENTINEL_A, SENTINEL_A)
    span = ai._key_span(task, "requirements", to_next_key=False)
    assert span, "requirements should have a span"
    assert "NOTE TO SELF" in task[span[0] : span[1]], (
        "if end_mark no longer swallows the comment, the simpler span-based "
        "cut becomes safe and this test is the one to revisit"
    )


def test_a_single_word_criterion_in_a_mapping_is_still_a_criterion():
    """
    A label is only a label when prose sits beside it.

    Dropping every single-word value inside a mapping stopped
    `severity: high` being treated as the bar, and also dropped a genuine
    one-word criterion authored as a mapping value, leaving it unchecked.
    """
    leaky = (
        'task_id: "SENTINEL_TASK"\n'
        'acceptance_criteria:\n  strictness: "Exact"\n'
        'notes: "Matching policy: Exact"\n'
        'interface:\n  module: "m"\n'
    )
    with pytest.raises(RuntimeError, match="cannot be stripped safely"):
        ai.without_acceptance_criteria(leaky)

    labelled = (
        'task_id: "SENTINEL_TASK"\n'
        "default_priority: high\n"
        "acceptance_criteria:\n"
        '  - text: "must reject malformed payloads"\n'
        "    severity: high\n"
        'interface:\n  module: "m"\n'
    )
    handed_over = ai.without_acceptance_criteria(labelled)
    assert "default_priority" in handed_over
