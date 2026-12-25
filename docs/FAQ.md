# FAQ

Questions people have actually asked, with the answer checked against the code
rather than remembered. Where an answer has a boundary, the boundary is stated:
a qualified yes is more use than an unqualified one.

## 1. Does it run locally or in the cloud?

Locally. It is a `pip install` and a command line tool on your machine, or in
CI through the bundled GitHub Action. There is no qikly service in the middle
and nothing to sign up for.

The only thing that leaves your machine is the prompt sent to whichever model
provider you configure, using your own API key. Gemini, OpenAI and Anthropic
are supported; see [PROVIDER_KEY_SETUP.md](PROVIDER_KEY_SETUP.md).

## 2. Does my code or my data go to you?

No. Nothing is sent to the project, and the tool collects no telemetry. What
reaches your model provider is what the prompts contain: the task file as each
agent receives it, and the test failures the loop is working through. Your
provider's own terms then govern that traffic.

## 3. Is there anything I can run before committing an API key?

Yes, three things, all offline and free:

```bash
qikly --explain MERGE_SALES          # what each agent is shown, and the difference
qikly --explain MERGE_SALES --html   # the same as one page you can share
qikly --validate                     # check your task files
qikly --score src/yours.py --with-tests tests/test_yours.py
```

`--explain` is the one worth running first: no model call, about a second.

`--score` is the one that runs on **your** code rather than on a bundled
task. It plants one fault at a time and reports which ones your existing tests
did not notice. No task file, no run, no key, and nothing of yours is modified.
Read the score as a floor: it says how much of the code that is there your
tests would notice changing, and nothing about a rule nobody implemented.

## 4. What is the difference between `--score` and `--with-tests`?

They are not alternatives. They are the two halves of one command, and it does
nothing useful without both:

```bash
qikly --score src/pricing.py --with-tests tests/test_pricing.py
```

`--score` is **the code to plant faults in**, a module or a whole package.
`--with-tests` is **the suite to run against each planted fault**, a file or a
directory of them. The report names the faults your tests did not notice.

Neither changes your files: the faults go into a temporary copy. What it
writes is a report in `qikly-suite-score/`, which ends, when your tests missed
something, with a question about each miss for you to answer. Run
`qikly --scaffold` on the same module next and it writes those questions into
the task file's `acceptance_criteria`, each above a `TODO` for your answer. No
task file is needed to score, and no run, API key or model call.

## 5. What is the difference between `--demo` and `--example`?

`--demo` is for watching, `--example` is for editing.

`qikly --demo` runs a bundled task end to end in a throwaway folder you can
delete, so you can see a real run before deciding anything. It needs an API
key, takes about thirty seconds and costs under a cent. It changes nothing in
your project.

`qikly --example` writes a finished worked example **into your project**: a
module, its two task files and sample data, at the paths the task files name.
Nothing is left for you to fill in, so `qikly --tasks MY_METRICS_VERIFY` runs
immediately, and it is the thing to copy when writing your own. It never
overwrites an existing file.

If you are deciding which to type first: `--demo` to see whether this is for
you, `--example` once you have decided it is.

## 6. Does the coding agent really never see the acceptance criteria?

That is what `--explain` exists to show, on your own task rather than on a
claim in a README: it prints the task file as test generation receives it, then
as the coding agent receives it, then the difference. It builds those strings
through the same function a real run uses, so it demonstrates the mechanism
instead of describing it.

The property is also held by the test suite: no call site in the codebase can
pass a criterion to the coding agent, so the removal cannot be undone by a
later change without a test failing.

## 7. What does one passing run prove?

That this task converged this once. A run is a loop with a variable trip count,
so one run is an artifact and never a rate. If you want a number you can quote,
repeat the run and report the spread. The project's own performance figures are
in [design_2_performance.md](design_2_performance.md), with the sample sizes
they rest on.

Zero missed faults in a sample is not zero risk. When `--score` plants a random
sample, it says how much the tests could still miss of all the possible faults,
for example "at most 3.9%, at 95% confidence" for 0 missed of 60 drawn from 180.
That is the exact upper bound for a share, for a draw without replacement from
the possible faults, and it holds only for faults of the kinds planted, drawn the
same way. Timeouts and import breaks count as caught, flaky tests can move the
count, and a change no test could notice counts as missed, which pushes the
share up. After you write tests for the missed
faults, score again with a new `--score-seed`, because the first sample is no
longer a fair one.

## 8. What will a run cost?

Every run prints a projection before it starts: the expected number of model
calls, tokens in and out, and a price from a static table rather than from your
bill. Treat it as a projection, because the trip count varies.

## 9. Can I use it commercially?

Yes. qikly is Apache 2.0, which permits commercial use, modification and
redistribution. Note that the licence grants no trademark rights, so building a
service on it is fine and naming that service after the project is a separate
conversation.

## 10. Can I drive it from an editor or an agent?

Yes, it ships an MCP server, so Claude Code, VS Code and other MCP hosts can
call it. See [mcp.md](mcp.md). The server deliberately never returns acceptance
criteria, for the same reason the coding agent never receives them.


## 11. Does qikly know about the classes I already have, such as hardware drivers or protocol parsers?

Not by discovery: it targets what your task file's `interface` block declares,
and `qikly --scaffold your_module.py` writes that block from the real
signatures. Your other classes import normally at run time as long as they are
importable from your project root.

What it may **change** is a separate question from what it can import, and the
answer is the seed: `seed.implementation` can name a single module or a whole
package, and everything inside it is visible to the coding agent and
repairable. A defect in a helper you left outside the seed is caught by the
tests, cannot be repaired, and the run now says so rather than working around
it.

The full picture, including what a run prints in each case, is in
[EXISTING_CODE_AND_HELPERS.md](EXISTING_CODE_AND_HELPERS.md).

## 12. My module is not one file. Can qikly work on a package with a nested `utils/`?

Yes, from 0.5.5. Point `seed.implementation` at the directory rather than the
file, and name the module by the import path your own code already uses:

```yaml
interface:
  module: "mypkg.pricing"

seed:
  implementation: "mypkg"
```

The package is copied in under its own name, so `from mypkg.utils.money import
to_cents` resolves exactly as it does in your tree. Relative imports work too,
at any depth: `from .utils.money import to_cents`. No `__init__.py` is
required, and one that is there is kept.

**Every module in the package can be repaired**, nested ones included, and a
single patch may change more than one of them.

Two things that will not work, and both fail loudly rather than quietly: a
package whose name is also a standard library module's, such as `json`; and
modules that import each other circularly at the top level, which plain Python
rejects too. The full matrix, including the import shapes that do not work,
is in [TASK_FILE_REFERENCE.md](TASK_FILE_REFERENCE.md#seeding-a-package-when-the-implementation-is-more-than-one-module).

## 13. Does a pass count bound the failure rate?

No. "N tests passed" says those N checks passed, and nothing about inputs nobody tried. (Item 7
is about what one passing *run* shows.) After a passing run qikly
prints one line saying so: the generated tests check chosen examples, so the count does not
bound the failure rate on other inputs.

A bound is possible when inputs are independent random draws from a distribution you can name.
If a check passes on `n` such draws with no failure, the failure rate for inputs like those is
below about `3 / n` at 95% confidence (the rule of three; the exact limit is `1 - 0.05^(1/n)`,
7.2% for 40 draws and 3.0% for 100). Three things break it: examples picked by hand, which are
nobody's random sample; draws that are not independent, such as many cases built from one seed;
and a check that is itself wrong. qikly does not print such a bound after a run, because it does
not know how the inputs of a generated test were chosen. `--score` prints a different bound, on
the share of possible faults the tests miss, when it plants a random sample (see item 7).

A green count is evidence that the examples work. It is not evidence that the code is correct.

