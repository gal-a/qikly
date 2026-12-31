# Score the tests on a pull request

`qikly --score` can look at just the lines a branch changed: would your tests
notice if one of them were different? Each change they miss comes back as a
question about what the code should do.

No model is called, no API key is needed, and your files are not modified.

## On your machine

From your project's root folder, on your branch:

```bash
qikly --score src --with-tests tests --changed-since origin/main
```

- **`--changed-since REF`** plants faults only on lines changed since your
  branch left `REF` (a branch, tag or commit), including work you have not
  committed. A new file git does not track yet counts in full. Every fault on
  those lines is planted, up to 150; `--score-mutants` plants fewer.
  `--score-exhaustive` plants every fault on those lines, with no cap; it
  cannot be combined with `--score-mutants`.
- **`behaviour` faults.** With `--changed-since`, and only on the changed lines,
  qikly also plants faults with `family` `behaviour`: a `not` removed, `+` and
  `-` or `*` and `/` swapped (also `+=`/`-=` and `*=`/`/=`, but not on string,
  bytes, list or tuple literals, f-strings or list comprehensions), and a
  `return` value replaced by `None` (a bare `return`, or one of a constant or a
  name, is left alone). A whole-module `--score` leaves this family out.
- If no Python line under the path changed, or the changed lines have no
  eligible built-in or extra faults, qikly runs no tests. When every fault is
  marked to skip, it says how many were left out.
- Lines you only deleted hold nothing to plant a fault in.
- To test specific regressions alongside the built-in faults, add
  [`--extra-faults faults.jsonl`](EXISTING_CODE_AND_HELPERS.md#faults-of-your-own---extra-faults).
  The original text for each fault must overlap a changed line. Check the
  replacements before running them, since they execute as code.

## On GitHub

Copy [`examples/qikly-score-pr.yml`](examples/qikly-score-pr.yml) into your
repository as `.github/workflows/qikly-score.yml` and set `CODE` and `TESTS`.
It comments on the pull request and updates that comment on each push.

- Install your tests' dependencies, but not your own package. If the tests
  import an installed copy, qikly refuses to score instead of reporting every
  fault as missed.
- Each planted fault runs your tests once, up to four at a time. A slow suite
  makes a slow check: point `--with-tests` at the fast tests.
- A pull request from a fork gets the text in the run summary, not a comment.
- It needs no secret and no API key, and no model is called. The workflow asks
  for `contents: read` and `pull-requests: write`, the second only to post or
  update one comment. It runs on `pull_request`, not `pull_request_target`, so a
  fork's run never gets a write token. It changes no file.
- Missed faults leave the check green. It turns red when qikly cannot score.

To act on a question, run the same score on your own machine, then
`qikly --scaffold` as the comment says. `--scaffold` does not rewrite a task
file that already exists: add new questions to it by hand. When there are
questions, the comment also says what to do if a test written from the
documentation fails on your current code: it may be a bug, so check it before
you report it.

## Who controls the check

On a `pull_request` run, GitHub uses the workflow file and the tests as the pull
request leaves them. So the pull request can edit the check that scores it: it
can change the workflow, including `--max-missed` and the qikly version it
installs, or weaken the tests it is scored with. As advice this is harmless. The
comment helps a reviewer with the second case:

- When it gives a score, it names the commit it scored. On a `pull_request`
  run that is GitHub's merge commit, the pull request merged into its base, as
  the run checked it out.
- It lists the test files under `--with-tests` that the pull request also
  changed, and the ones it deletes.

Both lines are written by the workflow, so they can be trusted only when the
pull request does not itself change `.github/workflows/`. They also say nothing
about tests weakened from outside the test folder.

If you make the score a required check that blocks merging, protect what it
runs, for example with a code owners file and a branch rule that requires their
review of: `.github/workflows/`, your test folder, a root `conftest.py`, the
pytest settings (`pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`) and your
requirements files, since a pytest plugin can change what a test does. Do not
move the workflow to `pull_request_target` to get around this: it runs with a
write token next to code from the pull request. qikly does not yet read its
settings from the base branch.

## Exit codes and `--max-missed`

| Code | Meaning |
|---|---|
| 0 | Scored, or nothing to score. Any requested checks passed |
| 1 | Could not score, for example the tests fail before any fault is planted |
| 2 | The command needs correcting |
| 3 | More built-in misses than `--max-missed N` allows, or a required extra fault lacked a confirmed test failure |
| 130 | Stopped from the keyboard before anything was planted |

`--max-missed 0` fails on any built-in miss. Unstable catches from `--score-recheck` are not misses, so they do not count toward it. If only extra faults were
eligible, their misses do not fail the check. Some planted faults behave
exactly like the original code, so no test can catch them. Run it as advice first.

Use [`--max-missed extra=0`](EXISTING_CODE_AND_HELPERS.md#require-every-supplied-fault-in-ci)
to score only the faults in `--extra-faults FILE` and require a confirmed test
failure for each one. Use `--max-missed N,extra=0` to check both limits.
Either form fails on an empty diff. With a numeric limit, `--score-mutants 0`
keeps the automatic built-in sample. Test order can affect confirmation
because pytest stops at the first failure or error (`-x`) for each fault.

On GitHub a failed check does not block a merge by itself. To block one, require
the `score` check in your branch rules, and delete the `paths` filter from the
workflow: a pull request the filter skips never reports the check, so it could
not be merged.

## Which tests were active when the original lines ran?

**Experimental.** Install coverage.py in the Python environment that runs
Qikly. The flag is optional.

```bash
python -m pip install "coverage>=7.6,<8"
qikly --score src/pricing.py --with-tests tests --score-coverage --json
```

For a single run with uvx, include coverage.py in the tool environment.

```bash
uvx --with "coverage>=7.6,<8" qikly --score src/pricing.py --with-tests tests --score-coverage --json
```

If any built-in changes survive, Qikly runs the untouched suite once more
in a fresh copy after scoring. It keeps the original test selection, score
and exit status. The extra run can repeat
external side effects. Use a project and test environment you trust.
The tracer runs within pytest and cannot see xdist worker processes.
With a parallel pytest run it reports coverage as unavailable. Qikly’s
own `--score-workers` can still run mutations in parallel.

If `PYTEST_ADDOPTS` starts pytest-cov with `--cov`, pytest-cov keeps
control of tracing. When there are built-in misses, the extra run still
executes. Qikly reports coverage as `unavailable` and keeps the score.
The usual timing run can write pytest-cov’s `.coverage` file in the
project even without `--score-coverage`.
To get Qikly’s trace, remove the pytest-cov options for this run only.
Keep the same test selection.

The report and JSON describe the original source lines. The top-level
`coverage.status` is `measured`, `no_misses` or `unavailable`. A failed
or incomplete trace leaves reachability unknown. When measured, each
`misses[].coverage` includes the following evidence.

| Status | What to check |
|---|---|
| `observed` | Inspect the listed tests, including fixtures, for an input that distinguishes the change and an assertion on its result. |
| `unattributed` | The lines ran outside an identified test, for example during import. |
| `not_observed` | Check selection and subprocesses before assuming a gap. Execution in another process may be invisible. |
| `unavailable` | This change has no source span to inspect. |

`span` gives the inclusive first and last lines when available. A hit on any
line counts. The `tests` array lists the tests active when those lines ran,
including fixture setup and teardown. For example, if test A starts a
background task and it resumes during test B, the resumed lines can list
test B even if B never awaits the task or checks its result. Follow the
task back to its caller before deciding where an assertion belongs.

Parameter cases are grouped by function name. Paths are relative to the
scoring workspace, so tests with the same name in different stages stay
distinct. `outside_test` flags execution outside test contexts, even if the
same lines also ran during a test. These observations cannot establish
which branch ran or whether an assertion would detect an incorrect result.
User-supplied extra faults are outside this analysis.

## `--json`

`qikly --score ... --json` prints one JSON document on stdout; everything else
goes to stderr. A command that is not valid, such as `--changed-since` without
`--score`, prints no JSON. When qikly cannot find any tests it exits 2 and still
prints a `not_scored` document with the reason.

| Field | What it holds |
|---|---|
| `status` | `scored`, `nothing_changed` or `not_scored` |
| `reason` | Why there is no score, otherwise `null` |
| `max_missed`, `failed_limits` | The numeric built-in limit or `null`. On exit 3, `failed_limits` lists `"built_in"`, `"extra"` or both. Otherwise it is `[]`. Use `exit_code` to distinguish success from a scoring error. |
| `required_extra_faults`, `extra.confirmed` | With `extra=0`, the number of supplied faults and, when scored, how many had a confirmed test failure. With `--max-missed extra=0` alone, `possible` is `null` because qikly skips counting built-in faults. |
| `planted`, `caught`, `missed` | Counts of built-in faults. Only these misses count toward the numeric limit. With `--score-recheck`, `planted` is `caught` + `missed` + `unstable`; without it, `unstable` is 0 and `caught` + `missed` equals `planted` as before |
| `extra` | Results from `--extra-faults`, when available. `caught`, `missed` and `unrelated` list faults with their source file, line and reason (`why`). `no_import` lists the caught faults that stopped the tests from loading. `timed_out` counts caught timeouts. `refused` lists pairs of fault-file line number and reason. If only extra faults were scored, `status` is `scored` and `planted` is zero. Added later; `schema` stays `1` |
| `unstable`, `recheck` | `--score-recheck` runs the tests again for each fault they caught by failing a test. `unstable` counts the catches that did not repeat (a test failed once and then passed with the same fault in): they are in neither `caught` nor `missed`, and the limit and `escape_rate` below count them as missed. The count is a floor, not a measurement: a test that fails alone for reasons of its own, or one that leaves state on its first run (a snapshot or a cache file), is not reliably told apart. `files` counts leave unstable catches out, so they add up to `caught` + `missed`, not `planted`. `recheck` is `true` when the flag was given. Without the flag both are 0 and `false`. Added later; `schema` stays `1`. A run where every catch is unstable and nothing was missed has status `not_scored` and the exit code 0, as for any other run with nothing scored, unless `--max-missed` was given (then 1) |
| `unstable_catches` | The catches counted in `unstable`, one object each, in the same shape as `misses` (`file`, `line`, `change`, `family`, and `column` and `column_line` under the same conditions), plus `test`, the id of the first test pytest reported as failed or errored on the first run, or `null` when its summary named none. An empty list without `--score-recheck` or when every catch repeated. It is filled even when `status` is `not_scored` because every catch was unstable. The report lists the same catches under "Catches that did not repeat". Added later; `schema` stays `1` |
| `import_broken` | How many of the caught faults stopped pytest from collecting the tests, so no assertion noticed them. They count as caught. qikly counts a fault here when pytest's output names the planted file, or when pytest ended in an error with the fault in and passed on the untouched code |
| `unrelated_failures`, `unrelated_exit_codes` | How many faults were left out of `caught` and `missed` because pytest ended in an error (any exit code but 0 or 1, or a signal kill) that the output did not tie to the planted file and that the untouched code showed too (qikly runs the suite once more on the untouched file), and the exit codes seen. Added later; `schema` stays `1`. They are not in `unscorable`, which still means a fault that could not be written |
| `kinds` | The extra kinds of fault chosen with `--score-kinds`: `arguments`, `none`, `strings` and `loops`, in that order (`all` chooses all four); empty without it. Compare only scores taken with the same kinds |
| `timed_out`, `caught_without_timeouts` | How many of the caught faults made the tests run past ten times their usual time (they count as caught, as in mutation testing), and the caught count without them; `caught_without_timeouts` is `null` unless the status is `scored` |
| `baseline_tests` | What pytest reported on the untouched scoring copy. `passed` and `skipped` count tests, with `skip_reasons` grouping identical reasons as `{"reason": "needs a Git checkout", "count": 2}`. Includes collection skips and excludes expected failures. Expected failures and unexpected passes are in neither count. Parallel scoring counts one copy. `null` for a task, or when no successful baseline was recorded |
| `possible`, `attempted`, `skipped` | How many faults could be planted, how many were attempted (fewer than `possible` is a sample), and how many were left out because the code marks them to skip |
| `misses` | `file`, `line`, `change` and `family` for each. When the same change is on one line more than once, also `column`: where the changed part starts (for an operator, its right-hand side), with `column_line` if that is a later line of the statement |
| `questions` | `file`, `line`, `function`, `code`, `question`, `family` and `options` |
| `files` | `file`, `planted`, `caught` and `missed` for each file, most missed first. Empty when the status is not `scored` or when the faults fell in a single file |
| `never_ran` | Scored files the tests did not run |
| `pytest_addopts_set` | `true` when the scoring environment supplied nonblank `PYTEST_ADDOPTS`, `false` when unset or blank, and `null` when no result recorded it. These options can select or exclude tests. To repeat the score, use the same options alongside `command`. The field omits their values. |
| `unverified` | `true` if qikly could not confirm the tests ran this code |
| `missed_bound` | When the planted faults were a random sample of the possible ones: `planted`, `missed`, `possible`, `upper` (the most the tests miss of all `possible` faults, as a share from 0 to 1), `unstable` (the catches that did not repeat, counted inside `missed` here), `confidence` (`0.95`), `sided` (`"one"`), `method` (`"exact (hypergeometric)"` since this change: the limit for a draw without replacement from the `possible` faults, a little lower than the earlier Clopper-Pearson one) and `statement`, the sentence the comment shows. `planted` is the number of faults planted and run, and `missed` counts the unstable catches too, so the limit can only be higher than without them. `null` when every possible fault was planted, when a fault could not be run or was left out as unrelated, when qikly could not confirm the tests ran this code, and when every planted fault was missed or unstable. It covers the kinds of fault planted, not bugs in general, and only until tests are written against this sample: after adding tests for the missed faults, score again with a new `--score-seed`. Added later; `schema` stays `1` |
| `escape_rate` | Under the same conditions as `missed_bound`: `planted`, `missed`, `possible`, `rate` (missed over planted, 0 to 1), `low` and `high` (a two-sided 95% interval for the share of all `possible` faults that the tests miss, exact for a draw without replacement), `confidence`, `sided` (`"two"`), `method`, `unstable` and `basis`: `"missed"` normally, and `"missed_or_unstable"` when any catch did not repeat, in which case `rate`, `low` and `high` count those catches as missed and speak for "missed or unstable", not for the strict miss share. `null` otherwise. It is in the JSON only; the console, report and comment keep the one-sided sentence. It speaks only for the faults qikly plants, counts a timeout or an import break as caught and an equivalent change as missed, and a flaky test can move it. Like `missed_bound`, it holds only until tests are written against this sample: after adding tests for the missed faults, score again with a new `--score-seed`. Schema stays `1` |
| `report` | The path of the full Markdown report |
| `commit`, `base_commit` | The commit that was checked out, and the commit the branch left `REF` at |
| `tests_changed`, `tests_deleted` | The test files under `--with-tests` that the branch also changed or added, and the ones it deleted; `null` when that cannot be told |
| `comment` | Markdown ready to post on a pull request |
| `schema` | `1`; it changes if a field changes meaning |

The output quotes lines of your code, so treat it as you treat the code.
