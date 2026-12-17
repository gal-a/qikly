# Use Qikly with your coding agent

Ask your agent to use the Qikly skill for a Python specification, unit tests
or a check of a passing pytest suite. A skill is a folder of instructions
the agent reads on demand. Installation starts no work.

## Install the skill

### From the marketplace

In a terminal with Codex installed, run

```bash
codex plugin marketplace add gal-a/qikly
codex plugin add qikly@qikly
```

In a Claude Code session, run

```text
/plugin marketplace add gal-a/qikly
/plugin install qikly@qikly
```

Start a new agent session and ask it to use the Qikly skill on a Python module.
For a local checkout, use its absolute path in place of `gal-a/qikly`.
Claude Code lists the marketplace skill as `qikly:qikly`. Use one installation
per host to avoid duplicate copies.

Marketplace installs follow this repository's `main` branch by default. For
a pinned release from 0.7.2 onward, use `gal-a/qikly#vX.Y.Z` in Claude Code
or `--ref vX.Y.Z` in Codex. To run commands, install the Python package in
your project environment. Compare the skill's `requires` metadata with
`qikly --version` and check `qikly --help` for the flags your request needs.

### From the Qikly package

Use Python 3.10 or later and the environment that runs your project's tests.
Install the wheel built from this checkout or a release that lists
`--propose-unit-tests` in its help. Check the actual options because older
builds can have the same package version.

```bash
qikly --version
qikly --help
qikly --install-skill agents
```

Open a fresh session in that project. The [installer](../src/qikly/skill_install.py)
uses `.agents/skills/qikly/` for `agents`. Use `--install-skill claude` for
`.claude/skills/qikly/`. The bare flag detects existing host directories and
defaults to both in an empty project. For Cursor, Gemini or Copilot, see
`qikly --help`. Check the printed files and start your agent in the project
where you installed them. If a marketplace skill is missing, check that
`qikly@qikly` is enabled in the host's plugin list. Name the skill explicitly
if discovery fails. For definition alone, you can copy the
[whole skill folder](../src/qikly/skills/qikly) to that location without
installing the command line tool.

## Choose the work

| Request | Result |
| --- | --- |
| “Use the qikly skill to check whether this rule is testable.” | Decisions still needed and examples that distinguish them |
| “Have Qikly write the unit tests for this module.” | Candidate pytest files for review |
| “Use Qikly to score shipping.py with tests/.” | Changes the passing suite missed, or why measurement was unavailable |
| “Generate and score.” | Review and run the generated tests in the project before scoring them |

Standalone users can also ask for [the full Qikly run](design_3_mechanism.md).
It executes generated tests automatically and can repair a private copy. The [unit command](../src/qikly/generate_unit.py)
uses one existing Python module with public functions or classes. It leaves
both copies alone. Check the scaffold's
`seed.implementation`, the path to the source under test. If it names
a package directory (for example, to support sibling imports) or
`__init__.py`, generation is unsupported. Scoring can still cover packages.

## Use Qikly from Codex or Claude Code

Tell the agent which module to test and which requirements it must satisfy.
The skill starts with local validation and scores an existing passing suite
when that helps identify gaps. If tests are still needed, the coding agent
drafts them through its own harness, reviews them and uses project pytest
and local scoring to check them. An isolated test author can handle the
drafts when a fresh context helps. This workflow requires no Qikly
provider API key.

For direct generation from a script or terminal, use the command below with
a provider API key configured for Qikly.

## Generate candidates

For example, from a project root containing `shipping.py`, use a POSIX shell
with the project environment active. Check for existing task files and
links first. Scaffolding can execute the module for hints from a prior score.
Use a trusted or isolated environment with permission to run it.

```bash
export QIKLY_PROJECT_ROOT="$PWD"
export QIKLY_NO_DRAFT=1
qikly --scaffold shipping.py
```

Use the printed task ID. Fill in the [task file](TASK_FILE_REFERENCE.md)
and fixture rows. Keep the real signatures in `interface`, the inclusive
rule in `requirements` and the outcomes at 49, 50 and 51 in
`acceptance_criteria`. The
[unit prompt](../src/qikly/inputs_public/agent_defs/unit_test_prompt.md)
receives the source and task, including criteria and fixture paths.
Put needed values in the task. The generator does not load fixture rows.
[Withholding](../tests/test_withholding.py) applies to the criteria
section in Qikly's internal coding prompts.

```bash
qikly --validate --tasks SHIPPING_VERIFY
```

Resolve errors, warnings and missing decisions. Confirm permission for the
provider, model, disclosed inputs including prompt overrides, and cost
before any model call. A configured key alone grants nothing.
`QIKLY_NO_DRAFT=1` disables [automatic drafting](../src/qikly/spec_draft.py).
Direct generation uses a [provider API key](PROVIDER_KEY_SETUP.md) in the
environment that runs Qikly. The shipped configuration uses Gemini.
Set `LLM_PROVIDER` and `LLM_MODEL` if you need to select a specific approved
provider and model.

```bash
qikly --propose-unit-tests --tasks shipping.py
```

You can also select one task ID or a folder with exactly one matching task.
The command prints the provider, model, inputs and call counts before the
first request and reports usage after the run.

The [generator](../src/qikly/orchestrator/orchestrator.py) allows three
draft attempts per batch. The default is one batch. A positive
`test_generation.criteria_per_batch` in `inputs_private/config/settings.yaml`
splits the criteria. Allow for [transport retries](../src/qikly/agent_api/retry.py)
and SDK retries. Use provider controls for a hard spending limit.

Review every `.py.txt` in `.qikly-unit-SHIPPING_VERIFY/` before execution.
Check imports, side effects, assertions and coverage against the requirements.
Copy approved drafts to new names such as
`tests/test_shipping_verify_1.py` and verify the imported module's
`__file__` points at the intended checkout. Use the project test command,
for example `python -m pytest -q tests`. An export only writes files.
An import or collection error gives no behavior verdict. For an assertion
failure compare the expectation with the rule. Return a wrong test to its
author or a real defect to the developer. Repeat the failing case after repair.
Once generation starts, the draft folder stays after success or failure.
Review it and move it aside before proposing drafts for the same task again.

## Score existing or generated tests

Scoring runs locally with no model or API key. It executes tests against
copies with small changes called mutations. Confirm the selected tests pass
first. For an offline run, use an offline test suite and set
`QIKLY_NO_VERSION_CHECK=1` to skip Qikly's version check.

```bash
qikly --score shipping.py --with-tests tests --json
```

For changed source lines add `--changed-since origin/main` if that is the
correct base. For a tests-only change score the module to measure the suite.
Read the [JSON fields](../src/qikly/score_output.py) and the linked report.
`scored` covers only measured mutations. `nothing_changed` means no eligible
change. `not_scored` gives the reason measurement failed. A command error
may produce no JSON. Check missed, skipped and unmeasured cases even on
exit zero.

For example, testing only 75 can miss a change from `>= 50` to `> 50`.
Request a test at 50 and check the same fault again with
`--score-exhaustive` on this small module. Explain equivalent changes.
A score cannot prove a missing rule was implemented or decide acceptance.

## Resume, refresh or roll back

Keep commands, versions, revisions and local edits, results, report paths,
unresolved findings, attempted repairs and budget in the caller's checkpoint.
After interruption inspect the drafts and reconcile calls before any retry.
Move a conflicting folder aside after review. Reuse valid evidence and
target only outstanding work. Remove only disposable files you own.
Return an unmet required check with its blocker to the caller. See
[troubleshooting](TROUBLESHOOTING.md) for failures.

For a marketplace install, run `/plugin marketplace update qikly` in
Claude Code or `codex plugin marketplace upgrade qikly` in Codex.
Claude Code also offers auto-update under `/plugin`.

A package upgrade leaves installed skill folders in place. Inspect the
destination with `qikly --install-skill agents --dry-run`. With permission
use `qikly --install-skill agents --force` to refresh, then reopen the
session. To roll back, preserve local edits, move the replacement aside
and restore the printed backup with its matching package.
