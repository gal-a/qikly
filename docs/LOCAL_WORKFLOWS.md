# From a passing suite to a verified fix

Two tests pass, yet a customer can check out for free without approval.
Use qikly and pytest to find the gap and check a fix without a model or API key.
For a hands-on run, follow all four sections in order. They use the same
[checkout rule](examples/pricing/README.md) and two disposable copies of the code.

| Your goal | First step | Evidence to keep |
|---|---|---|
| [Explore a project](#1-explore-a-project) | Score a passing suite | One missed change and the rule it might affect |
| [Report an issue](#2-report-an-issue) | Reproduce on untouched code | A failing example and a passing comparison |
| [Author a PR](#3-author-a-pr) | Test a plausible wrong fix | Proof that the tests catch it |
| [Review a PR](#4-review-a-pr) | Compare the same tests on both versions | Which behavior changed and whether it should have |

## Use your own project

Use the project’s environment with qikly and its test dependencies installed
together. Run from the project root. Substitute your module, test paths and
PR base ref in these commands.

| Starting point | What to run |
|---|---|
| One module, no PR | `qikly --score src/orders.py --with-tests tests/test_orders.py --score-mutants 6 --score-seed 17` |
| A new reproduction | `qikly --check-draft tests/test_repro.py`, then `python -m pytest -v tests/test_repro.py` on the original code |
| A proposed change | `qikly --score src --with-tests tests --changed-since origin/main` on the branch |
| A specific wrong repair | Add `--extra-faults faults.jsonl` to the previous command. Keep the source fixed and compare the old tests with the expanded suite. |
| A suspected regression | Run `python -m pytest -v tests/test_repro.py` in **both** checkouts, including the nearby case in both runs. |

Review code, tests and custom faults before running them. Use a disposable
environment for unfamiliar code. Scoring executes code in copies and can
still reach external services your tests use.

## Set up the example

Start at the root of a qikly source checkout in Bash with Git, [uv](https://docs.astral.sh/uv/) and Python
3.10 or newer. This creates a temporary project outside the checkout.
The first install needs package access. Run one block at a time in the same
interactive shell. Two pytest runs intentionally fail on the original code.

```bash
lab=$(mktemp -d)
uv venv "$lab/venv"
source "$lab/venv/bin/activate"
uv pip install . "pytest>=8,<10"
export QIKLY_NO_VERSION_CHECK=1
mkdir "$lab/base" "$lab/change"
cp -R docs/examples/pricing/{pricing.py,tests} "$lab/base/"
cp -R "$lab/base/." "$lab/change/"
cd "$lab/change"
git init -q
git add pricing.py tests/test_pricing.py
git -c user.name=Demo -c user.email=demo@example.org -c commit.gpgsign=false commit -qm baseline
```

## 1. Explore a project

The shop requires approval for free orders. Its checkout must reject
discounts of 100% or more. Do the tests protect that boundary?

```bash
python -m pytest -q tests
qikly --score pricing.py --with-tests tests --score-exhaustive
```

Both tests pass. The example run missed 10 of 13 planted faults. Open the
Markdown report at the printed path. Find the change from `> 100` to
`>= 100`. Both versions pass the suite. A 100% order distinguishes them.
Use the shop's rule to decide which answer is correct.

On a larger project, start with one module and its passing tests.
Replace `--score-exhaustive` with `--score-mutants 6 --score-seed 17`.
If all six are caught, check how many were possible before deciding to
expand the sample. With coverage.py installed, `--score-coverage` can
show which tests ran near a miss. Read their assertions.

If the baseline fails, resolve that first. If the original code meets
the rule, keep a test that catches the changed behavior to close the **test gap**.
If the intended result is unclear, ask for an example. See
[exploring an unfamiliar project](UNFAMILIAR_PROJECT.md) for ways to pick a rule.

## 2. Report an issue

Run the public call on the original code. To choose a comparison, think
of a wrong fix that would make the reported example pass. A checkout
that rejects discounts of 99% or more would reject 100% as required.
A 10% discount would still work. Test 99% separately and check that a
100-unit order costs exactly 1. This catches the wrong limit and a fix
that accepts the discount but charges the wrong amount.

```bash
cat > tests/test_limit.py <<'PY'
import pytest
from pricing import apply_discount


def test_at_limit():
    with pytest.raises(ValueError):
        apply_discount(100, 100)


def test_below_limit():
    assert apply_discount(100, 99) == 1
PY
cp tests/test_limit.py ../base/tests/
qikly --check-draft tests/test_limit.py
(cd ../base && python -m pytest -q tests/test_limit.py)
```

The static check runs no tests. Expect the last command to exit 1 with
`DID NOT RAISE` at the limit and a pass below it. Confirm the actual return
value outside pytest.

```bash
(cd ../base && python -c 'from pricing import apply_discount; print(apply_discount(100, 100))')
```

A report can now say “At 100%, checkout returns 0.0 instead of raising
ValueError as the shop requires. At 99%, it correctly returns 1.0.”
Include the revision, environment, test file and command. Check for a
duplicate and have someone repeat it before filing. If the comparison
fails or setup breaks, record the blocker and hold the report.

## 3. Author a PR

In the example, correct the limit in the change copy. Verify that the
new tests pass. Then ask whether they would notice rejecting 99% too.

```bash
python - <<'PY'
from pathlib import Path

path = Path("pricing.py")
source = path.read_text()
assert source.count("discount_rate > 100") == 1
path.write_text(source.replace("discount_rate > 100", "discount_rate >= 100"))
PY
python -m pytest -q tests
cat > faults.jsonl <<'JSON'
{"file":"pricing.py","original":"discount_rate >= 100","replacement":"discount_rate >= 99","why":"rejects the last permitted whole percentage"}
JSON
qikly --score pricing.py --with-tests tests/test_pricing.py --changed-since HEAD --extra-faults faults.jsonl
qikly --score pricing.py --with-tests tests --changed-since HEAD --extra-faults faults.jsonl
```

Read **Your extra faults** in both runs. The old tests catch 0 of 1.
The expanded suite catches 1 of 1. Both runs can exit successfully.
The built-in percentage and `--max-missed` exclude these custom faults.
If a fault was refused, check that its original text occurs exactly once
and overlaps a changed line. An import error or timeout needs investigation
before you credit an assertion. See [custom faults](EXISTING_CODE_AND_HELPERS.md#faults-of-your-own---extra-faults).

Here `HEAD` is the local baseline and the edit is uncommitted. On a
committed feature branch, use the PR base ref, for example
`--changed-since origin/main`. If no faults were planted, check the ref and
run the regression test directly. Include the public test and the before
and after evidence in the PR.

## 4. Review a PR

Scoring changed lines runs tests on the proposed code. To learn which
behavior the PR introduced, run **the same tests** on the base and the
proposal. Use matching dependencies and check the import paths.

```bash
git diff -- pricing.py
qikly --score pricing.py --with-tests tests --changed-since HEAD --score-recheck
(cd ../base && python -c 'import pricing; print(pricing.__file__)')
python -c 'import pricing; print(pricing.__file__)'
(cd ../base && python -m pytest -v tests/test_limit.py)
python -m pytest -v tests/test_limit.py
```

The recheck repeats caught mutations to flag unstable results. A missed
mutation alone is a question for the author. Expect the paths to end in
`base/pricing.py` and `change/pricing.py`.
The base run exits 1 as before. The proposal passes both cases.

| Base | Proposal | Review decision for the same case |
|---|---|---|
| Fails | Passes | Confirm the original failure matches the report |
| Passes | Fails | Flag a possible regression and cite the rule |
| Fails | Fails | Check for a pre-existing failure or an incomplete fix |
| Passes | Passes | This case shows no change |

To save evidence for the review, have qikly repeat the comparison twice
per checkout. Use the 99% case as the control and the 100% case as the
trigger. Both copies need the same test file. Only run this on trusted
code. Tests in both copies run with your permissions.

```bash
qikly --compare-checkouts --compare-base ../base --compare-patch . \
  --compare-module pricing \
  --compare-control tests/test_limit.py::test_below_limit \
  --compare-trigger tests/test_limit.py::test_at_limit > ../comparison.json
python -m json.tool ../comparison.json
```

Look for `candidate` in the JSON. The control passed throughout, and the
trigger consistently failed on the base and passed on the proposal.
Check the original pytest failure against the report before accepting
the fix. If the result is `inconclusive`, read `reason` before blaming the PR.

For this PR, the boundary is repaired and 99% still works. For a real
review, choose a nearby workflow the author might have overlooked.
If a comparison requires an unavailable backend, find one that works on
both revisions before drawing a conclusion. See [PR scoring](SCORE_PULL_REQUESTS.md)
for CI setup and cases where no faults were planted.

When you finish the example, run `cd "$lab"` and `deactivate`. The two copies
and the comparison report stay in this temporary directory for inspection.
