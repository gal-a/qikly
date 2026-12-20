# When a run does not converge

For `--propose-unit-tests`, there is no repair loop. Check the task with
`--validate --tasks TASK`, the project file and its signatures, the provider
and the remaining budget. An existing `.qikly-unit-TASK` folder protects
earlier work. Review any partial drafts before moving it aside. A successful
export still needs review and pytest in the project. See the
[skill guide](https://github.com/gal-a/qikly/blob/main/docs/skill.md#generate-candidates).
The rest of this page covers full runs.

**If a run has not started yet, skip to [Before a run: where did my files
go?](#before-a-run-where-did-my-files-go) at the end.** Everything above that
section assumes a run has already failed, and the commonest reports this
project receives are not about runs at all.

A stall is a normal outcome, not a broken tool. The run exits non-zero, names
the tests that blocked it, keeps the whole record, and ships nothing. Across
every measurement this project has taken, roughly four runs in ten stop this
way, and no run has ever reported success on code its own tests rejected.

So the question is never "why is it broken". It is which of a short list of
things is happening, and the list is short.

---

## Triage

Match what you saw to where to look. The rows are in the order to work through
them: the one change that moves convergence most, then the checks that settle
what happened, then fixes to the task file, and only then more attempts.

| What you saw | Section | What to do |
|---|---|---|
| Poor results on a provider you just set up, or on the default model | [1. Try a stronger model](#1-try-a-stronger-model) | Set `LLM_MODEL` to a mid-tier or larger model and run again |
| Any stall, before changing the task file | [2. Read what actually blocked it](#2-read-what-actually-blocked-it) | Change nothing yet: this step decides what to change. In the run's `_report.html` timeline, byte-identical patches go to [5](#5-the-same-patch-appearing-over-and-over), an import or syntax error to [3](#3-a-collection-error-means-nothing-ran), steady progress to [10](#10-give-it-more-attempts), and different patches that never fix the same test to [1](#1-try-a-stronger-model) |
| `0 passed, 0 failed, 1 error` | [3. A collection error means nothing ran](#3-a-collection-error-means-nothing-ran) | Make `interface.module` and the declared signatures match what the tests import |
| Everything suddenly worse than last week | [4. Check nothing is set that you have forgotten](#4-check-nothing-is-set-that-you-have-forgotten) | Run `qikly --trends --by week` and look for a setting that changed, such as `criteria_per_batch` |
| The same test failing every iteration, no progress | [5. The same patch appearing over and over](#5-the-same-patch-appearing-over-and-over) | Move the restriction into `requirements`, or widen the criterion to match reality |
| Stopped with a message naming two tests, each fix for one breaking the other | [6. Two generated tests disagree](#6-two-generated-tests-disagree) | Compare the two tests with the acceptance criteria. If one contradicts a criterion, run again without `--resume` so the suites are written and checked again, and leave a correct spec alone |
| A stage spends its whole budget and never gets closer | [7. Check the criteria and requirements do not contradict each other](#7-check-the-criteria-and-requirements-do-not-contradict-each-other) | Run `qikly --check-criteria --tasks <MY_TASKS>` and correct whichever statement is wrong |
| Tests check arbitrary values rather than the boundary | [8. Check the criteria name values, not adjectives](#8-check-the-criteria-name-values-not-adjectives) | Run `qikly --validate` and rewrite each flagged criterion as a value: "100 is accepted and 101 is rejected" |
| A test passes whatever the code does | [9. Check your fixtures can reach every criterion](#9-check-your-fixtures-can-reach-every-criterion) | Run `propose_fixtures` and add the input rows it suggests |
| Steady progress, then the budget ran out | [10. Give it more attempts](#10-give-it-more-attempts) | Raise `orchestrator.max_retries_per_stage` (default 10), only when the report shows progress |
| **Nothing has run yet, and files you were told about are missing** | [Before a run](#before-a-run-where-did-my-files-go) | Read the first line of the command's output: it names the directory it worked in, and says when the project root is somewhere else |
| **You are in a `demo/throwaway_<timestamp>/` folder** | [Before a run](#before-a-run-where-did-my-files-go) | That is a throwaway copy. Start your own project somewhere else |
| `--score` says the suite does not pass | [Before a run](#before-a-run-where-did-my-files-go) | Usually pytest collected no tests at the path given to `--with-tests` |
| **A flag is "unrecognized" after installing a newer qikly** | [An older qikly still runs](#an-older-qikly-still-runs) | `qikly --version`, then `hash -r` in bash or zsh |
| **On macOS, no patch ever applies, on any task** | [12. On macOS, no patch ever applies](#12-on-macos-no-patch-ever-applies) | `brew install gpatch`. The system `patch` is BSD and rejects the options qikly sends |
| Integration and system pass, unit does not | [11. Expect the unit stage to be where it fails](#11-expect-the-unit-stage-to-be-where-it-fails) | Expected. Accept it, or leave the unit stage out with `orchestrator.test_order` |

---

## 1. Try a stronger model

This moves convergence more than anything else here, and it is one environment
variable.

```bash
export LLM_MODEL=gpt-4o          # or a larger model on your provider
qikly --tasks <MY_TASKS>         # e.g. --tasks CALC_TAX,MERGE_SALES
```

Every convergence figure in this project was measured on
`gemini-3.5-flash-lite`, a deliberately small and cheap model chosen so that
sweeps of hundreds of runs were affordable. Treat those figures as a floor.

An entry-level model on any provider may stall on a task a mid-tier one clears
comfortably. If you are evaluating qikly, evaluate it on a model you would
actually ship behind.

**What a bigger model buys, and what it costs.** On one CALC_TAX run,
`claude-sonnet-5` generated 44 tests against `gemini-3.5-flash-lite`'s 24, and
its suite rejected code that Gemini's suite accepted, on five tests, while
Gemini's suite accepted its code entirely. A stricter bar, in other words. It
also took 403 seconds against 31, and cost \$0.81 against \$0.005.

That trade is worth making deliberately rather than by default. A reasoning
model produces thinking tokens you are billed for and wait on, which is why the
cheapest model is the default here and why every published figure was measured
on it: a 400-run sweep costs about \$3 on the default and roughly \$320 on a
reasoning model.

**Use the cheap model to measure and the expensive one to work.** If you need a
convergence rate, take it on the default. If you need the strictest bar for one
important specification, pay for it once. One run of each is an anecdote, not a
comparison; the figures above are a single run per model.

### The default model is not the same size on every provider

<a id="provider-defaults"></a>Set no `LLM_MODEL` and each provider gets its own
default, and they are not the same class of model. This is the first thing to
check when a run takes far longer on one provider than another:

| Provider | Default model | What that means for a run |
|---|---|---|
| Gemini | `gemini-3.5-flash-lite` | Small, cheap, no reasoning step. Every published figure here was measured on it. A demo task runs in well under a minute |
| OpenAI | `gpt-4o` | Mid-tier. Slower and dearer than the Gemini default |
| Anthropic | `claude-sonnet-5` | A reasoning model. qikly sends no thinking configuration, and on this model that means adaptive thinking runs by default, so every call thinks before it answers |

The Anthropic default is the one that surprises people. The same demo task that
finishes in under a minute on the Gemini default has taken around sixteen
minutes on it, for the same seven or so model calls. Nothing is wrong when that
happens: you are watching a reasoning model think, and it produces a stricter
suite for it.

**For a like-for-like comparison with the Gemini default, name the model:**

```bash
export LLM_MODEL=claude-haiku-4-5    # Windows PowerShell: $env:LLM_MODEL = "claude-haiku-4-5"
```

Haiku is the closest Anthropic analogue to a flash-lite class model, and qikly
sends no thinking budget, which that model needs before it will think at all.
So a run on it spends no time or tokens on reasoning.

Keep `claude-sonnet-5` when you want the stricter bar, and expect the run to
take minutes rather than seconds. What qikly does not yet expose is the middle
setting: the API takes a reasoning effort level, and a way to ask for less of
it without changing model would make this a dial rather than a switch.

**If it looks stuck**, it probably is not. A single call can legitimately run
for minutes on a reasoning model. After ten seconds of silence a run starts
saying so, one line every fifteen: `[patch] still waiting on the model, 45s`.
Those lines are the difference between slow and stalled, and
`QIKLY_NO_PROGRESS=1` turns them off. One
call is abandoned after `QIKLY_REQUEST_TIMEOUT` seconds, 300 by default, which
was chosen when the slowest observed call was well under a minute; on a
reasoning model consider raising it, or a slow-but-working call is thrown away
and retried from scratch.

## 2. Read what actually blocked it

Every run writes a timeline:

```
outputs/reports/iterations/<task>_<timestamp>_report.html
```

Open it in a browser. It shows every iteration, the FIX reasoning and the PATCH
diff for each failure, and, most usefully, **which patches applied cleanly and
changed nothing.** A run full of those is not a run that needs more attempts.
It is [3](#3-a-collection-error-means-nothing-ran) or
[5](#5-the-same-patch-appearing-over-and-over).

## 3. A collection error means nothing ran

```
[MY_TASK] [stage 1/3] [iteration 3] 0 passed, 0 failed, 1 error, 0 skipped
```

No test failed, because no test ran. The module could not be imported. This is
a different problem from a wrong answer, and until it is fixed nothing else can
be assessed.

The FIX prompt is told this explicitly, and the report carries the underlying
`ImportError` or `SyntaxError`. The usual cause is a mismatch between what
`interface` declares and what the agent wrote, so check that
`interface.module` and the declared function signatures are exactly what the
tests should be importing.

## 4. Check nothing is set that you have forgotten

```bash
qikly --trends --by week
```

Convergence per task over time, from the run summaries already on disk. Every
period names the model and settings behind it, and a period where those changed
is marked.

This exists because of a specific, expensive mistake. `criteria_per_batch` in a
settings file controls how many acceptance criteria a single test-generation
call is shown. At `0` one call sees the whole bar. At `4` the bar is split into
batches and each gets its own call, so a long bar produces roughly three times
as many tests, and every run has three times as much to satisfy.

Left set from an earlier experiment, it made convergence appear to collapse
across nine tasks at once. Half a day went into diffing prompts, specs and
provider parameters before anyone looked at the override.

**A rate belongs to a tool, a model and a configuration together.** A rate that
moved when the configuration moved is not a finding.

## 5. The same patch appearing over and over

Identical diffs, not merely a repeated failure, is a specific signature: the
model is fighting something it correctly knows about the world.

Restrict a real-world field to an artificial subset, say three valid street
suffixes, and the model will keep widening the restriction back. Not out of
disobedience. Every piece of its training agrees that "Boulevard" is a street
suffix, and your criterion is the outlier. At temperature zero this does not
converge slowly; it does not converge at all.

**Fix:** widen the criterion to match reality, or move the restriction into
`requirements`, where the coding agent can read it and treat it as a given
rather than as an error to correct.

To confirm it, compare successive diffs under
`outputs/logs/patches/<task>/<timestamp>/`. Byte-identical patches mean this.
Different patches that never resolve the same test mean something else: a bug
that needs more than the failure text to fix, which is [1](#1-try-a-stronger-model).

## 6. Two generated tests disagree

```
Stopped on stage 'system' after 4 attempts: the last three patches alternated
between the same two diffs. [...] The failing tests alternate between
test_run_headway_two_second_rule_warning and test_integration_pipeline_flow in
the 'system' and 'integration' suites: each fix for one breaks the other [...]
```

Each patch makes one test pass and the other fail, because the two tests expect
different results for the same input. No code can pass both, so more attempts
cannot help, and the fault is in the tests rather than the specification. In
the run behind this section, an integration test warned at exactly 2.00 seconds
of headway and a system test did not, against a criterion saying exactly 2.00
seconds raises no warning.

The same mistake can also be made identically in both suites. Then they agree
with each other and still contradict the criterion, the run fails without this
message, and the place to look is the same: each test's comparison at every
limit the criteria state.

An opt-in check, `check_suites: true` under `test_generation` in settings,
looks for these before any code is written and rewrites a suite once. Measured
on one task it found every wrong suite but did not raise convergence, and a
wrong finding once led a correct suite to be rewritten wrong, so it is off by
default.

**Fix:** compare the two named tests with the acceptance criteria. If one
contradicts a criterion, run again without `--resume`, so the suites are written
and checked again. Do not change a specification that is already right: this is
the one stall where the spec is not the problem.

To check suites already on disk without a run, one model call per task:

```bash
python -m qikly.orchestrator.tuning.check_suites --tasks <MY_TASKS>
```

## 7. Check the criteria and requirements do not contradict each other

```bash
qikly --check-criteria --tasks <MY_TASKS>
```

One model call per task, and it changes nothing. A criterion that no
implementation could satisfy alongside the requirements produces a stage that
spends its entire budget discovering that the slow way. It exits non-zero on a
contradiction, so a pipeline can gate on it.

## 8. Check the criteria name values, not adjectives

```bash
qikly --validate
```

Free, offline, and it flags criteria written as adjectives.

> "Reject large amounts" invites a test at some arbitrary large number.
> "100 is accepted and 101 is rejected" forces a test at the boundary.

This is the highest-leverage habit in writing a bar. A suite that never tests a
boundary cannot catch an error at that boundary, no matter how many other cases
it covers, and off-by-one at a boundary is among the oldest defect classes in
software.

`--validate` also catches the quiet structural mistakes: `acceptance_criteria`
written as one long string instead of a list, a `task_id` that disagrees with
its filename, and fixture paths that do not resolve. Each of those otherwise
surfaces twenty minutes and several dollars into a run.

## 9. Check your fixtures can reach every criterion

```bash
qikly --propose-fixtures --tasks <MY_TASKS>
```

A criterion that no input row can trigger produces a test that passes whatever
the code does. The bar is not lower; part of it is absent.

Eight of the ten tasks bundled with qikly had at least one before this was run
on them, from one in `CALC_CALENDAR` to seven of thirteen in `MERGE_CONTACTS`.
Assume yours do too.

It writes proposals to a file and never edits your data.

## 10. Give it more attempts

`orchestrator.max_retries_per_stage` in `config/settings.yaml`, default 10.

Worth raising when the report shows steady progress that simply ran out of
room. Not worth raising when it shows the same patch repeating: that run will
fail identically with a hundred attempts, and cost ten times as much doing it.

## 11. Expect the unit stage to be where it fails

About twenty points of the gap between "passes integration and system" and
"passes everything" is the unit stage, consistently, across every sweep this
project has run.

The reason is structural rather than mysterious: the unit suite is the largest,
runs last, and is the only one written with sight of the implementation.
[design_2_performance.md](https://github.com/gal-a/qikly/blob/main/docs/design_2_performance.md#nearly-the-whole-gap-between-those-two-numbers-is-the-unit-stage)
has the full explanation.

If behavioural verification is what you need, read the integration and system
results: those two stages are written from the spec without sight of the code.
There is no setting that skips the unit stage (`orchestrator.test_order` must
name all three stages, and a list without `unit` is ignored).

## 12. On macOS, no patch ever applies

Every generated diff fails, on every task, from the first iteration, for a
reason that reads like the model's fault and is not.

The system `patch` on macOS is BSD, and it rejects the options qikly sends.
Install GNU patch and the same run goes through:

```bash
brew install gpatch
```

Nothing else changes. If patches apply on one machine and fail on all of them
on another, this is the first thing to check.

---

---

## One run is an artifact, not a rate

The same task with the same seed converges on some runs and not others. Before
concluding anything about a task, a model or a setting:

```bash
python -m qikly.orchestrator.run_all --tasks <MY_TASKS> --repeat 10 \
    --skip-eval --skip-refine
```

That writes an aggregate with a confidence interval instead of a pass count.
Ten runs shows roughly how often a task converges, but at n=10 the intervals
are wide: this project has measured the same unchanged task at 72% and then
90% on consecutive sweeps. Telling two versions apart takes far more runs.

If a change looks like an improvement after one run, it is not yet evidence of
anything.

---

## Before a run: where did my files go?

None of the sections above apply if nothing has run yet, and this is the
question that arrives most often.

### It said it created files and they are not there

They almost certainly are, somewhere you did not look. qikly moves to a
resolved **project root** when it starts, which can be a different directory
from the one you are standing in, and `--init`, `--example` and `--scaffold`
write relative to one of those two.

Every command now opens with a line that settles it:

```
qikly 0.5.4  2026-09-27 11:27:18  run in C:\Users\you\my-project
  project root is elsewhere: C:\some\other\place
  (set QIKLY_PROJECT_ROOT to choose it, or cd there)
```

The second and third lines appear only when the two differ. If you see them,
that is your answer. If you are on an older version that does not print them,
upgrade, or search for one of the files by name:

```powershell
Get-ChildItem $HOME -Recurse -Filter "MY_METRICS*" -ErrorAction SilentlyContinue | Select-Object FullName
```

To pin the project explicitly rather than let it be inferred, set
`QIKLY_PROJECT_ROOT` to the directory you mean.

### You are standing in the demo's folder

`qikly --demo` runs in a throwaway `demo/throwaway_<timestamp>/` directory so it cannot
touch anything of yours, which also means **everything in it goes when you
delete the folder, and nothing in it is yours**. Somebody who has just watched
the demo work is standing in something that looks exactly like a working
project, and the obvious next move is to start theirs there.

qikly now refuses, names the folder, and says where to go instead. If you
deliberately kept that directory and want to work in it, delete the
`.qikly-demo` marker inside it and the refusal stops.

### The version you are running is not the version you installed

Two things can disagree. `qikly --version` reports what actually runs;
`pip show qikly` reports metadata that an interrupted or repeated upgrade can
leave stale. Trust `--version`. If they disagree, clean it:

```powershell
pip uninstall qikly -y
pip install qikly
```

`qikly --version` also prints the package directory and the interpreter, which
is what to check when a flag the documentation describes does not exist.

### An older qikly still runs

A shell remembers where it found each command. If you run `qikly` and only then
install a newer one earlier on `PATH`, for example into a virtual environment you
activated before installing, the shell keeps running the old one, so a flag the
new version has comes back as `unrecognized`.

Ask which one runs:

```bash
qikly --version
```

The `package` and `python` lines show which install ran. If it is not the one you
meant, clear the shell's memory and ask again:

```bash
hash -r            # bash and zsh
qikly --version    # now the one on PATH
```

### `--score` says your suite does not pass

It refuses to score a suite that does not pass your untouched code, because
every planted fault would then fail for the reason the original does and the
number would mean nothing. Two causes, likeliest first:

- **pytest collected nothing.** The path given to `--with-tests` holds no
  tests, or none that match its discovery rules. Run pytest on that path
  yourself and read what it says.
- **Your suite genuinely fails.** Fix that first, then score it.

There is no reachability warning in this mode, unlike `--score-suite`: there is
no task file, so there are no criteria to be unreachable. A fault that survives
may still sit on a line no test executes at all, which is a gap in what your
tests reach rather than in what they assert.

---

## Still stuck

The run kept everything. `outputs/logs/transactions_<task>_<timestamp>.jsonl`
is an append-only record of every test run, every FIX, every PATCH and every
apply outcome, and it is the source of truth that the reports are rendered
from.

Issues and results are welcome:
[github.com/gal-a/qikly/issues](https://github.com/gal-a/qikly/issues).
