# Investigate a missed rule in an unfamiliar Python project

Start with a task a user can finish. Pick one promise from the project's
docs and check what the user actually receives. If the suite passes,
qikly can point out a decision the tests leave open.

## Pick a starting point

List up to three workflows from the README, examples or existing tests.
Prefer one where a wrong result could go unnoticed and where you can
check the outcome independently. A page can have the right number of
records and still repeat one. A move can return the right path and still
delete a neighbour.

For each candidate, finish this sentence before reading the implementation.

> After ___, the caller should see ___. I know this from ___.
> I can check it by ___, and ___ should stay unchanged.

Use a documented rule, a worked example or an independent reference.
If two answers seem reasonable, record the open question. A call graph
can help you find a caller. A type or lint warning can suggest an input.
Neither establishes the expected answer.

Use a disposable checkout with the project's test dependencies. Record the
revision and check which copy Python imports. Use temporary files and local
fixtures. Review the code and tests before running them. If the existing
tests fail, understand that failure before scoring.

Choose the next step based on what you have.

- **A rule and a passing suite.** Use `--score` to find a decision the
  suite might miss. Check the rule on the original code as shown below.
- **A rule without a useful test.** Start with the public example and
  write down concrete outcomes. If a ticket already has an acceptance
  criteria list, `qikly --criteria-from ticket.md` prints it as YAML for
  review. The [task file guide](TASK_FILE_REFERENCE.md) explains how to
  keep those checks separate from the requirements given to the coding
  agent. You can also write the pytest cases directly.
- **No settled rule.** Ask which outcome is intended before treating a
  difference as a bug.

## Try it on a checkout rule

Copy `pricing.py`, `README.md` and `tests/` from the
[pricing example](examples/pricing/) into an empty directory outside this
repository. Run the commands there with qikly and pytest installed in the
same environment. These steps need no model or API key.

The [shop's rule](examples/pricing/README.md) says a free order needs
separate approval. At checkout, 99% off 100 should cost 1. A discount of
100% or more should raise `ValueError`.

```bash
python -c "import pricing; print(pricing.__file__)"
python -m pytest -q tests
qikly --score pricing.py --with-tests tests --score-exhaustive
```

Both existing tests pass. In the score report, find the change from
`> 100` to `>= 100`. The tests pass with either comparison. That tells
you the suite leaves a question open. The shop's rule answers it.

Save this as `tests/test_checkout.py` in the copy.

```python
import pytest

from pricing import apply_discount


def test_paid_order():
    assert apply_discount(100, 99) == 1


@pytest.mark.parametrize("rate", [100, 101], ids=["at-limit", "above-limit"])
def test_free_order_needs_approval(rate):
    with pytest.raises(ValueError):
        apply_discount(100, rate)
```

Run `qikly --check-tests tests/test_checkout.py` first. It checks the test file
without executing it. Now run the tests against the original code.

```bash
python -m pytest -q tests/test_checkout.py
python -m pytest -q "tests/test_checkout.py::test_free_order_needs_approval[at-limit]"
```

Expect a failure. The 99% and 101% cases pass, but exactly 100% returns
zero. The isolated rerun checks the same failure. Here the original code
violates the rule, and the planted change happens to correct it.

## Apply it to your project

Start with a passing case and change one thing. For a move, add a similarly
named file and read both files afterwards. For pagination, slice a result,
request the next page and check the first record's ID. When two forms of
an argument are supported, try both from the same starting state.

- Give independent examples of one rule separate pytest parameters. Keep
  dependent steps like saving and reopening a file together. If one input
  exposes a mistake in the draft, check the next distinct failure too.
- Use a small table for a few inputs. Consider Hypothesis when you can state
  a rule that holds across many values or compare a sequence of actions
  with a simple model. Keep a concrete example that reproduces the failure.
- For a large project, score one module with its relevant passing tests.
  Start with `--score-mutants 6 --score-seed 17` in place of
  `--score-exhaustive`. With coverage.py installed, the experimental `--score-coverage`
  can show which tests were active when a line ran. Read what those tests actually assert.

Report the revision, rule and source, exact input, expected and actual
results, passing control and command to repeat the failure. If the original
code meets the rule but the tests miss a meaningful change, report a **test
gap** separately. After a fix, rerun the same case and the full suite.
Score again only when the tests pass.

Continue with [After you find it, fix and review](LOCAL_WORKFLOWS.md)
to test the checkout fix against a plausible mistake and compare both revisions.
