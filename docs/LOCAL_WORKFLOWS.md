# After you find it, fix and review

Start with [the checkout example](UNFAMILIAR_PROJECT.md#try-it-on-a-checkout-rule).
Keep the directory where you saved `tests/test_checkout.py`. At 100% off,
the shop allows a free order without approval. The 99% and 101% cases
already behave as the shop requires. If your own code meets the rule
and you found only a test gap, report it separately.

## Set up two copies

In Bash (Git Bash on Windows), run `example=$PWD` in that example directory.
Then change to the root of a qikly source checkout in the same shell.
You’ll need Git, [uv](https://docs.astral.sh/uv/), Python 3.10 or newer and
package access. No model or API key is needed.

Run the blocks in order. Stop if setup fails. This creates a temporary
environment and leaves the original example untouched.

```bash
lab=$(mktemp -d) &&
uv venv "$lab/venv" &&
{ source "$lab/venv/bin/activate" 2>/dev/null || source "$lab/venv/Scripts/activate"; } &&
uv pip install --python "$lab/venv" . "pytest>=8,<10" &&
mkdir "$lab/base" "$lab/change" &&
cp -R "$example"/{pricing.py,tests} "$lab/base/" &&
cp -R "$lab/base/." "$lab/change/" &&
cd "$lab/change" &&
git init -q &&
git add pricing.py tests/test_pricing.py &&
git -c user.name=Demo -c user.email=demo@example.org -c commit.gpgsign=false commit -qm baseline
```

## Author a fix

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
The built-in percentage excludes these custom faults.
If a fault was refused, check that its original text occurs exactly once
and overlaps a changed line. An import error or timeout needs investigation
before you credit an assertion. See [custom faults](EXISTING_CODE_AND_HELPERS.md#faults-of-your-own---extra-faults).

Here `HEAD` is the local baseline and the edit is uncommitted. On a
committed feature branch, use the PR base ref, for example
`--changed-since origin/main`. If no faults were planted, check the ref and
run the regression test directly. Include the public test and the before
and after evidence in the PR.

## Review a PR

Scoring changed lines runs tests on the proposed code. To learn which
behavior the PR introduced, run **the same tests** on the base and the
proposal. Use matching dependencies and check the import paths.

```bash
git diff -- pricing.py
qikly --score pricing.py --with-tests tests --changed-since HEAD --score-recheck
(cd ../base && python -c 'import pricing; print(pricing.__file__)')
python -c 'import pricing; print(pricing.__file__)'
(cd ../base && python -m pytest -v tests/test_checkout.py)
python -m pytest -v tests/test_checkout.py
```

The recheck repeats caught mutations to flag unstable results. A missed
mutation alone is a question for the author. Expect the paths to end in
`base/pricing.py` and `change/pricing.py`.
The base run exits 1 as before. The proposal passes all three cases.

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
qikly --compare-checkouts base=../base patch=. \
  module=pricing \
  'control=tests/test_checkout.py::test_paid_order' \
  'trigger=tests/test_checkout.py::test_free_order_needs_approval[at-limit]' > ../comparison.json
python -m json.tool ../comparison.json
```

Look for `candidate` in the JSON. The control passed throughout, and the
trigger consistently failed on the base and passed on the proposal.
The report omits exception messages, so `observed_failure.exception`
shows `Failed` for pytest’s `DID NOT RAISE ValueError`.
When the trigger fails on both sides, `observed_patch_failure` shows how the patch run failed, so you can see whether it got past the original failure.
Check the original pytest failure against the report before accepting
the fix. If the result is `inconclusive`, read `reason` before blaming the PR.

For this PR, the boundary is repaired and 99% still works. For a real
review, choose a nearby workflow the author might have overlooked.
If a comparison requires an unavailable backend, find one that works on
both revisions before drawing a conclusion. See [PR scoring](SCORE_PULL_REQUESTS.md)
for CI setup and cases where no faults were planted.

When you finish the example, run `cd "$lab"` and `deactivate`. The two copies
and the comparison report stay in this temporary directory for inspection.
