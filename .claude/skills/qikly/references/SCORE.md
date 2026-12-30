# Check a regression test or score a suite

## Check a bug fix

Start with the submitted test. From the issue or agreed rule, name the
input, the expected result and what went wrong.

When execution is permitted, use isolated copies of the PR head and its
merge base. Review the test and fixtures before running them. Run the same
test from the PR with the same inputs on both versions. Check which code
each run imports. As a control, run a nearby case that should pass on both.

Report the revisions, command, input, expected result, actual result on
each version and first failing assertion or exception. Omit private data.

Call the comparison inconclusive if either run is missing, skipped or
inconsistent, the control fails, or an unrelated error stops the test.
Explain what blocked it. If a fixture hides the symptom, change just that
condition and retry on both versions. Otherwise, compare the results.

- The base shows the reported symptom and the patch passes. Keep the test.
  Add another only for a different gap.
- Both pass. The test did not expose the bug.
- Both show the same failure. Flag a possible existing problem separately.
- Only the patch fails. Investigate a possible regression.

For example, a download should reject a bad option before writing a file.
If the base raises `FileNotFoundError` for a missing destination, retry on
both versions with a fresh empty directory each time. A reproduction
would show the base writing a file and the patch raising `ValueError`
without writing. If both reject the option correctly, the test passes
on both. As a control, check that a valid option writes the expected
file on both versions.

## Score passing project tests

Confirm the selected pytest suite passes against the intended checkout.
Scoring executes tests on copies with small changes (mutations). Use the
permitted environment and preserve prior reports before another run.

In a host with MCP and no shell, call `qikly_score` with the actual code and
test paths. Use its score ID with `qikly_score_result` to get the result and
report path.

From a shell, run `qikly --score shipping.py --with-tests tests --json` with the actual
paths. Add `--changed-since BASE` only for a changed-source-line obligation
with a verified base. For tests-only changes use module scope to measure
those tests. Keep a required diff result separate. Record the exact command,
working directory, revisions, local file hashes, test selection, options,
exit status and report path. Check JSON and the report together.

- `scored` describes only measured faults. Return possible, attempted,
  planted, caught, missed, skipped, unscorable and timed-out counts, import
  and unrelated failures, files that never ran, unverified results, missed
  edits and questions. Distinguish sampling from exclusions. Keep missing
  values unknown.
- `nothing_changed` means no applicable change or eligible site.
  `not_scored` means measurement was unavailable. Return the reason.
  Invalid output or invocation is a command error. Exit zero alone
  establishes no coverage. Exit 3 can still carry a score over a caller's
  missed-fault limit.

The optional `--score-coverage` flag is experimental. If the CLI lists it
and another suite run is permitted, use it to see which tests were active
when the original lines ran. It requires coverage.py in Qikly's environment.
If pytest-cov is already tracing, report coverage as unavailable. Preserve
the caller's `PYTEST_ADDOPTS` and test selection.

Inspect the listed tests and fixtures for inputs and assertions. A background
task started by one test can run during another. Trace it back to its caller
before deciding where to add a check. For unattributed execution, check
imports and fixture setup. For no observed execution, check subprocesses
and the selected suite before proposing a new test. Missing trace data
leaves reachability unknown.

For each survivor compare the changed behavior to the requirement. Explain an
equivalent or irrelevant change. Return a real gap for a focused test and
an ambiguous rule to the caller. Never weaken criteria, add skips to raise
a score or invent a passing threshold. A mutation cannot reveal an absent
rule. After a repair verify the original fault is caught, using
`--score-exhaustive` on qikly 0.6.9 or later, or replaying that edit in an
isolated copy.
A new sample that omits the fault cannot verify the repair.

Closing a survivor's gap can also expose a bug. Write the test from the requirement or
the documentation, not from the code, and run it on the unmodified code. If
it fails and the requirement is clear, treat it as a candidate bug. Reproduce
it outside the test, check that a mock is not hiding it (a test double must
return what the real dependency returns), search the project's issues and
pull requests for an existing report, and have someone else confirm it
before reporting. Say it was found while closing a gap that `--score`
reported: the score plants faults, it does not find bugs.
