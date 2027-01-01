# Draft tests from agreed requirements

## In a coding agent

You draft integration and smoke tests here with the module in view.
In a `--tasks` run, Qikly withholds the implementation from the agents
that write the integration and system tests from the specification.

1. Find the agreed behavior and the actual module. Use local checks first.
   If there is a relevant passing suite, use `qikly --score shipping.py
   --with-tests tests --json` to locate gaps. If a task needs scaffolding,
   use `QIKLY_NO_DRAFT=1 qikly --scaffold shipping.py`. Scaffolding can run
   the module for hints from an earlier score, so use an approved
   environment. For an existing task run `qikly --validate --tasks
   shipping.py`.
2. Use settled requirements to decide expected values. Use the module for
   signatures and imports. If the requested tests still need work, draft
   them through the current harness. A separate provider API key is only
   needed for Qikly's direct model commands. Continue within the existing
   assignment. Ask the caller only for missing behavior or permission.
3. If a fresh context is needed and delegation is available, give a test
   author the target module, its signatures, settled requirements, relevant
   callers, fixtures and any missed changes. Share the test selection
   guidance below. Ask the author to draft pytest cases and run Qikly's
   local checks. Keep the module and original tests intact. Ask for the
   candidate paths, the requirement each test covers and any unresolved
   choices.
4. Review imports, expected values, side effects and skips before executing
   drafts. Adopt approved tests under new names. Verify that pytest imports
   the intended checkout and that the tests collect and pass as expected.
   Return wrong expectations to the test author and verified defects to the
   caller. Recheck the same case after a fix. If scoring was requested, use
   `SCORE.md` once the suite passes.

### Choose the first test

Unless the caller requests unit tests, start with the smallest real workflow
that exercises the rule. Find a public caller in an example or existing test.
Drive the input through it and check what the next component or user receives.
For example, if an import should skip invalid rows, feed it one valid row
and one invalid row. Read the saved report and check which row survived.
A validator test alone misses an importer that discards the verdict.

Use the real components on both sides of the handoff. Replace external
services with test doubles where needed. Check that the input triggers the
specified behavior. If two causes look alike, exercise the one the
requirement names and use the other as a control when its outcome is
settled. If the trigger is unclear, flag that gap. Use a focused unit
test when the rule is local or no safe workflow is available.

### Let independent cases run separately

When several inputs check the same rule, use `pytest.mark.parametrize`
with short, descriptive IDs. Give each case fresh state. A failed assertion
in a loop can hide the next example. Keep steps that depend on each other
in one case, such as saving a page and resuming from its last record.
Give a separate rule its own test.

Run the selected cases without `-x` or a failure limit so one failure
cannot hide the rest. Rerun a failure by its exact pytest node ID. Quote it
for your shell. For example, in Bash or PowerShell, run
`python -m pytest 'tests/test_export.py::test_roundtrip[csv]'`.
Check the nearest passing control. If a draft has a wrong expectation,
inspect a second distinct failure before setting the draft aside.
Report each unresolved failure even if another case already shows the problem.

### Verify the cause of a rejection

When several errors look alike, require a passing control through the same
caller. Start both runs from equivalent, independent state. Change only the
trigger and check the promised diagnostic or downstream effect. For example,
submit a complete entry with a valid timestamp first. Keep its body and
change only the timestamp. An entry missing its body can fail before the
timestamp is read. If the control fails or the cause is unclear, report the
result as inconclusive. Recheck both cases after a repair.

If the installed CLI lists `--check-tests`, run
`qikly --check-tests tests/test_shipping.py` on a proposed module before
execution. It also accepts a generated `.py.txt` file. Treat ty findings as
repair hints. Verify a missing attribute against the actual object in the
checkout. A clean static check leaves the runtime control outstanding.

On handoff, include the commands, results, remaining budget and unresolved
checks. Reuse results only if the module, tests and requirements still match.
Score-only requests end with the score and its limits. Use the known
requirements to judge equivalent changes and return ambiguous rules.

## Direct generation from a script or terminal

Use `qikly --propose-unit-tests --tasks shipping.py` when the caller selects
Qikly's own generator. This requires qikly 0.7.2 or later. Check
`qikly --help` first. If the flag is missing, offer agent drafting.

Select one task whose seed is an importable Python file with public
functions or classes. Package directory seeds and `__init__.py` are
unsupported.

Refresh stale task details from a separate scaffold. Put callable signatures
in `interface`, product decisions in `requirements`, and concrete
consequences in `acceptance_criteria`. Keep the scaffold's `interface.module`
for import rewriting. Resolve every validation error, warning and TODO
before generation. Run from the project root.

Confirm permission for the provider, model, cost and inputs (source, task
and the two test prompts, including any overrides in
`inputs_private/agent_defs`). Use a provider API key configured for Qikly.
Set `LLM_PROVIDER` and `LLM_MODEL` as needed. Check for test role overrides.
The command previews the files and batches. Allow for up to three draft
attempts per batch plus transport and SDK retries. Fixture data rows stay local.

Apply the same review, adoption and pytest checks as in step 4. Exporting
a `.py.txt` file does not run it. Review partial drafts in `.qikly-unit-TASK/`
and reconcile interrupted calls before retrying. Move the folder aside to
preserve edits. A rerun drafts every criterion again.
