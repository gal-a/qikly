# Changelog

Versions follow [semantic versioning](https://semver.org). Version strings are
PEP 440 normalised, so they are written `1.0.1` rather than `1.01`, which
packaging tools would read as `1.1`.

## Unreleased

### Changed
- **Unconfirmed answers no longer drive tests or repairs.** Answers marked `#? CHECK`, flagged documentation examples and unreviewed `--generate-criteria` proposals are left out of test generation; the settled items are still tested and repaired in the same task. Each run lists the open items (guesses, saved proposals, skipped TODOs) in the console, the HTML report and the JSON summary. To accept an answer, keep or correct it and remove its `#? CHECK` lines. Automation impact: a selected task with no eligible items exits 2 without running checks (through MCP, `qikly_status` shows it as a stalled run), and `--generate-criteria` now saves its proposals and stops for review, so a workflow that drafted and ran in one command needs a review step. The acceptance-criteria refinement rounds now run on a copy of the original task, with the proposals going only to the reviewer. Contributed by @Dev-iL in #265.

### Added
- **The security review guide suggests an optional call-graph check.** Before choosing test targets for a finding in a shared operation, a reviewer may use a call-graph tool such as Graphify to list other callers and inheritors. The guide says to build the graph fresh from the revision under review, to treat a graph already in the checkout as untrusted, and to take requirements and expected results from the project's contract, not from the graph. Contributed by @Dev-iL in #261.
- **`--audit` lists static candidates for security review.** Run `qikly --audit [PROJECT] [sink=ID] [--json]` to see Python call sites, skipped files and optional Bandit and Semgrep findings without importing the project or calling a model. The built-in scan skips symlinked Python files. It recognizes direct calls such as `Path(p).write_text(t)` but does not track objects through assignments or context managers (`with ... as`). Use `output=faults` instead of `--json` to export changes for eligible single-line calls. Review them before running `--score PATH --extra-faults FILE`. Scoring runs project code with your permissions. Relative paths use the working directory at the call and network clients may still contact configured proxies. A missed fault means the selected tests still passed with the change. Contributed by @Dev-iL in #256.
- **An example shows how to catch silent value changes during an import.** Reproduce a lost customer ID with `--extra-faults`, add one assertion against the original IDs, and check the same fault again. Contributed by @Dev-iL in #258.
- **`--check-tests` replays a regression test on two local checkouts.** Instead of a test file, give it a reviewed passing control and a trigger (`control`, `trigger`), the module and the two checkout paths (`base`, `patch`) as `key=value` words or one `.yaml`, `.yml` or `.json` config file. The first word decides: a `.yaml`, `.yml` or `.json` name is a config, otherwise an existing file is a test file to check (even if its name contains `=`), otherwise a word such as `base=DIR` starts a replay, and anything else is read as a test file. Mixing the two forms exits 2, and `--check-tests` with no words lists both forms and the replay keys. It runs each twice on each side (`repeats` changes that) and prints JSON evidence: that the test file matches, that pytest collects both cases, that the module loads from the intended root, and what setup, call and teardown did. A repeatable change from failure to success is a candidate, to be reviewed before crediting the fix; `both_pass` and `both_fail` are said apart. It runs code from both checkouts, including `conftest.py`, in temporary copies with a filtered environment, so only run trusted code. A config can choose the Python interpreter and pytest plugins, so write your own and never use one from the checkout under review. No model calls. Contributed by @Dev-iL in #242.
- **Check a regression against two Git commits in CI.** Use `--check-tests base=commit:SHA patch=commit:SHA` in one repository. Only a match for the expected exception and test line succeeds. Supply a new test with `test_source=FILE`. Contributed by @Dev-iL in #247.
- **The replay shows how the trigger failed on each side.** Compare `observed_patch_failure` with the existing `observed_failure` on the base to see whether the exception or test line changed. Verdicts and exit codes stay the same. Contributed by @Dev-iL in #254.
- **`--check-tests` points out two ways a test file can hide an example.** A later test with the same name replaces an earlier one, and a failing loop iteration stops the next example from running. Both are advisory hints with line numbers, capped at ten with an "N more" line, and the exit codes do not change. Contributed by @Dev-iL in #243.
- **One report from your own tests and `--bad-inputs`: `--find-candidates`.** `qikly --find-candidates [PROJECT] target=M:F seeds=PATH reference=M:F` runs your project's pytest and `--bad-inputs`, and prints both in one report. The candidate rows are grouped by the kind of edit (what was done, where in the input, and what kind of characters), so a parser that ignores trailing text shows one line, not one per control character; each group has an example input saved as a file and a command that calls your code and the reference on it. Failing tests list a command to run each one, with the exact ids read from pytest itself and a rerun file for the rest. It reports candidates, never bugs. The exit code says whether the run worked (0), a run failed (1) or the words were wrong (2), never what it found. Free, no model call. The Skill's command table has the new row.
- **`--find-candidates` takes two keys for the pytest run, and shows it is alive.** `pytest_timeout=SECONDS` sets the limit for the whole pytest run (default 900); `timeout=` stays the limit for one edited input. `pytest_args="..."` adds arguments to the pytest command, such as `pytest_args="tests/unit -k parse"`, and refuses the few that would turn off the result file qikly reads. Both also go at the top level of a config file. While pytest runs, a line on stderr every 30 seconds says how long it has run and how many tests have finished and failed. A run that reaches its limit is stopped with everything it started, and the report says it did not finish, how many tests had finished, the failures seen so far (marked partial) and what to change; the `--bad-inputs` part still runs and the exit code is 1. The Skill routes `--find-candidates` and lists the keys (Skill 0.4.10).
- **The score now says what ran and what timed out.** The console, the report and `--score --json` give how many tests passed and were skipped before any fault was planted, and, when some faults timed out, the caught count without them (`caught_without_timeouts` in the JSON). A score is about the tests that ran, and a timeout counts as caught, so neither has to be worked out by hand.
- **The questions section sends you to the neighbours of a miss.** One paragraph under the questions suggests checking another form of the same input, the other branch of the same condition, and the field the next caller reads. It does not say a bug is there.
- **`--score-coverage` and `--check-tests` are in the README and the GUIDE.** They were only in this changelog and the Skill.
- **Check a test file or a draft locally.** `--check-tests FILE` runs Qikly's generated-test checks and offers advisory findings when ty is installed. For ambiguous rejections, the test prompts ask for a working control before changing the input that should trigger the error.
- **The Skill checks why a regression test fails.** For a bug fix, it starts with the submitted test and compares the same input before and after the patch. If setup hides the reported problem, the agent explains what stopped the test. The CLI and pull request check are unchanged.
- **`--score-recheck` names the catches that did not repeat.** Until now the console, the report and `--json` gave only a count, so finding the flaky test meant running the score again. The report has a "Catches that did not repeat" section with the file, the change and the test that failed the first time, and `--score --json` has a new `unstable_catches` list in the same shape as `misses`, plus `test`. The console line says the report names them. The pull request comment is unchanged. Suggested by a reader in a LinkedIn comment.
- **See which tests were active when the original lines ran.** With coverage.py installed, the experimental `--score-coverage` flag adds a trace of the original code to the Markdown and JSON reports. It runs after scoring and preserves the verdicts.
- **The Skill guides reviewers through a private security report.** The standalone `tools/disclosure_kit.py` checks GitHub reporting options, previews redactions and drafts an email for review. It sends no mail. The guide covers caches and bundles: who can change stored state and when, checking content against the expected source before reuse, and keeping each project's evidence separate across reviews. Contributed by @Dev-iL in #257.
- **`--check-draft` can check which pytest cases a draft collects.** Add `expect=ID` words, for example `expect='test_size[decimal-small]'`, and the command lists the missing, extra and duplicate case IDs, so you can see when a fixture and a second set of parameters quietly turn two examples into four. Plain `--check-draft FILE` stays static. With `expect=` pytest imports the file and runs project hooks and plugins, so collect only code you trust. An exact match exits 0, a mismatch or a collection error exits 1, and invalid arguments exit 2. Contributed by @Dev-iL in #246.
- **`--max-missed extra=0` checks only the faults you supplied.** A regression test can catch the original bug and still accept an incomplete fix. `--max-missed extra=0` requires every fault from `--extra-faults FILE` to be caught, and `--max-missed 2,extra=0` also allows two built-in misses. A plain number keeps its meaning. Exit 3 now names the failed limits under `failed_limits` in the JSON (`built_in`, `extra` or both). For each supplied fault pytest stops at the first failure, so test order matters, and a setup or teardown error disqualifies the fault. Contributed by @Dev-iL in #249.
- **The OpenAI adapter warns when a response stops at the token limit.** If the provider reports `finish_reason="length"`, qikly names the model on stderr and asks you to check the end of the response, because a generated test can pass when the model stopped before its assertion. Stdout, the returned text and the usage accounting do not change, and the warning includes neither the prompt nor the generated code. Contributed by @Dev-iL in #253.
- **A worked example shows how to receive a pytest draft from a headless coding agent.** `docs/examples/agent_draft/` has a standard-library script that asks Codex, Claude Code, Antigravity or Qwen Code for a single `source` string and reads the right field after a successful exit. It gives a predictable handoff for unattended scripts and does not claim better tests: a valid string can still contain broken Python or wrong assertions, so the example shows how to review the draft and check it with qikly. Nothing in qikly's defaults changes. Contributed by @Dev-iL in #252.
- **The checkout walkthrough continues after a fix.** `docs/LOCAL_WORKFLOWS.md` now picks up where the investigation guide ends: use your existing tests to check a fix, try an overly strict alternative, and review the difference between the original and corrected code. No model or API key is needed. Contributed by @Dev-iL in #244.

### Changed
- **`--find-candidates` checks its words before pytest starts, and says more about the target.** The project folder, the seeds, the catalog, and whether the target and the reference load are checked first, so a mistake costs seconds, not a whole test run; a first word that is neither a folder nor a config file says `folder not found`, and a name that will not load is reported with its role ("Could not load the reference ..."), in `--bad-inputs` too. Each seed is run unedited through your code and the reference, and a seed either one does not accept gets a warning before the run and a mark on any candidate group that comes only from such seeds. After the groups, the report lists the edited inputs your code neither accepted nor rejected, by exception type, with a count, an example and a script to run it; the results file records the exception type on those rows. When the project folder is below the project root (a pytest configuration or `.git`, found below your home folder), pytest starts in the root with the folder as its path, so tests that open files from the root pass and the commands say where to run them. Printed commands use the Python qikly runs on, not a bare `python`. Exit codes are unchanged.
- **Quoted examples no longer count as tests.** Generated and seeded suites need a real test definition. If Python cannot parse or compile a generated draft, Qikly can request another attempt. Contributed by @Dev-iL in #251.
- **Generated tests may use named pytest parameters for independent examples, and the stall hint finds each failing case's criterion.** The test-writing agent is offered `pytest.mark.parametrize` for examples that share setup, assertions and requirements, and keeps dependent steps together. Separately, when the unit stage stalls, the hint now reads the file and test id from pytest's output and looks each case up in its own file, so a failing parameter keeps its criterion and a same-named test in another file cannot take it. Before, the hint could omit the criterion even for a plain failing test. Contributed by @Dev-iL in #239.
- **The "suite never ran the code being scored" message names a `pythonpath` setting in your pytest configuration.** On a large project the original folders can come ahead of the copy qikly scores through `pythonpath`, and the message used to talk only about an installed copy. While it watches the suite once, qikly now asks pytest itself whether the configuration it read in the copy (any file or form pytest reads, including `pytest.toml`, dotted `pyproject.toml` keys, `-c` and `-o`) gave `pythonpath` a value. If so, both versions of the message add one sentence: clear it for the score by adding `-o pythonpath=` to `PYTEST_ADDOPTS` for that run, after any options already there, so a selection such as `-k fast` is kept. Only a yes or no is recorded, never a path. Without such a setting the message is unchanged. Reported in a usage report, and corrected after a review.
- **General test drafts start with a real caller.** The coding-agent skill follows a requirement through the smallest workflow that exercises it and checks what reaches the next component or user. The integration prompt follows the producer’s output into the consumer. The system prompt checks the saved result against expectations derived from the inputs at run time. Contributed by @Dev-iL in #222.

### Fixed
- **`--find-candidates` replay scripts keep the result when a parser prints or raises a multiline error.** A replay could show just the last line of an error, or a message printed at shutdown, beside the recorded result. New scripts show the live outcome on one line and report a failed child process by exit code. If a child fails or returns no result, the script tells you how to rerun that side by hand for diagnostics. Contributed by @Dev-iL in #255.
- **A rejected rewrite or refresh keeps your previous tests.** qikly now validates every batch in a stage before it replaces the first file, and `--take-tests` checks the rewritten files before it writes or deletes anything. A rejected refresh names the file, exits with code 2 and leaves the earlier copies in place, so `--resume` no longer picks up a mix of old and new tests, and `--take-tests` no longer reports a passing run on what is left after dropping a file as stale. Contributed by @Dev-iL in #245.

## 0.7.3

> New `--score-recheck` reports a catch that does not repeat as unstable, `--score --json` gains `escape_rate`, `baseline_tests` and `pytest_addopts_set`, the bound on a sampled score is now exact, and the qikly plugin has a second Skill for usage reports.

### Added
- **A passing run says what a pass shows.** After "All tests passed." the console, and under the "ALL STAGES PASSED" banner the run report and the metrics report, add one line: the tests check chosen examples, so a pass shows the code passed those checks, does not bound the failure rate on other inputs, and does not show the code is correct. qikly prints no number, because it cannot know how a generated test chose its inputs. The FAQ has a new entry on what "N tests passed" proves, with the rule of three for readers who draw their own random inputs. Counts, exit codes and the JSON are unchanged.
- **`--score --json` gives the rate the tests missed, with an interval.** A new `escape_rate` field, present whenever `missed_bound` is, holds the share of the planted faults the tests missed and a two-sided 95% interval for the share of all possible faults (exact, for a draw without replacement). It is in the JSON only; the console, report and pull request comment keep the one sentence. The schema stays `1`. It speaks only for the faults qikly plants: a timeout or an import break counts as caught, a flaky test can move the count, and a change no test could notice counts as missed. Like the bound, it holds only until tests are written against this sample: after adding tests for the missed faults, score again with a new `--score-seed`.
- **`--score --json` reports what pytest ran on the untouched copy.** The new `baseline_tests` block gives the tests passed and skipped, with the skip reasons grouped, so a score taken on a reduced suite is not mistaken for a score on all your tests. It is `null` for a task or when no baseline was recorded, and `schema` stays `1`. Contributed by @Dev-iL in #200. Thank you!
- **`--score` says when `PYTEST_ADDOPTS` may change which tests ran.** `--score --json` has a new `pytest_addopts_set` field: true for non-blank options, false for blank or absent ones, and `null` when no scoring result recorded the environment. When options are set, the console, the report and the pull request comment say that test selection may differ from the recorded command. The notice leaves out the option values, which can hold private paths. Scoring rules, the replay command and `schema` are unchanged. Contributed by @Dev-iL in #209, from a usage report. Thank you!
- **The qikly plugin has a second Skill, `qikly:usage-report`.** It helps you share a run or an installation problem in the Usage reports discussions. It uses output you already have or offers to run qikly on a target you choose, asks which findings mattered, removes private details even from collapsed output, and leaves posting to you. The marketplace manifest lists both Skills. `qikly --install-skill` and the GitHub form are unchanged. Contributed by @Dev-iL in #206. Thank you!
- **`--score-recheck` checks that a catch repeats.** For each fault the tests caught by failing a test, qikly runs the failing test again with the same fault still planted, and all the tests again if that test passes alone. A catch that does not repeat (a test failed once and then passed) is `unstable`: it leaves the caught count and is not listed as missed. The limit on what the tests miss, and `escape_rate`, count unstable catches as missed, so they can only be higher than without them; `escape_rate.basis` says `missed_or_unstable` when that applies. The report, the console and the pull request comment say how many catches did not repeat, and `--json` has `unstable` and `recheck`; `planted` is then `caught` plus `missed` plus `unstable`. It adds up to two more runs of the tests for each caught fault (about twice the time when every fault is caught), and faults supplied with `--extra-faults` are not rechecked. A fault that really shows only some of the time can also read as unstable. `schema` stays `1`.

### Changed
- **The bound on a sampled `--score` is now exact for a draw without replacement.** `--score` plants a random sample of the possible faults, so the limit that says the most the tests miss is now the hypergeometric one, not the Clopper-Pearson one, which treated every fault as an independent draw. It is never more than one fault above the old limit and is lower when the sample is a large part of the possible faults: 0 missed of 60 from 180 now reads "at most 3.9%" (was 4.9%), and 21 missed of 60 reads 44% (was 47%). The sentence, the counts and the exit codes are unchanged; `missed_bound.method` is now `"exact (hypergeometric)"`. Scores quoted before this release used the higher limit.
- **`--extra-faults` works with `--changed-since` and `--json`.** A pull request score can now include faults of your own, and `--json` returns them in a separate `extra` block, with the faults it refused and why. The top-level counts and `--max-missed` still cover the built-in faults only. A fault outside the diff is refused, and the built-in faults on the diff are still scored. Contributed by @Dev-iL in #196. Thank you!
- **The Skill is split into a standalone guide and a scoring guide.** `SKILL.md` now points to `references/STANDALONE.md` for writing tests from a spec and `references/SCORE.md` for scoring, and the Skill reached version 0.3.22. When scaffolding it sets `QIKLY_NO_DRAFT=1` unless you authorize model drafting, and it asks you to confirm the provider, inputs and cost before any separate model call. The task file reference now says what scaffold drafting reads, what the `CHECK` marks mean, that drafting is a paid call and how to skip it, and shows `qikly --install-skill` with host detection. Contributed by @Dev-iL in #173. Thank you!
- **The Skill has a guide for drafting unit tests for one module.** `SKILL.md` now points to `references/GENERATE.md`, and the Skill is at version 0.4.0. The guide tells an agent to draft the tests in the current session from agreed requirements, reviewing them before they run. For a script or terminal it covers `qikly --propose-unit-tests --tasks`, which needs qikly 0.7.2 or later: running it from the project root, confirming the provider, model, cost and inputs first, and what to do with partial drafts. The task reference and troubleshooting guide cover the same workflow. Contributed by @Dev-iL in #190. Thank you!
- **The score report, the pull request comment and the Skill say what a failing test means.** With the questions, the report and the comment (when it has questions) now say that if the documentation answers one and a test written from that answer fails on your current code, it may be a bug: check it by hand, look for an existing report and have someone else confirm it before reporting. `references/SCORE.md` has the same steps for an agent, including checking that a mock returns what the real dependency returns, and the Skill is at version 0.4.1.
- **The Skill and the missing-import hint explain uv project environments.** When your tests pass in a uv project but an isolated qikly cannot import a package they need, the hint now names the Python that failed, says it is a setup problem and not a fault in qikly, and suggests `uv run --no-sync --with qikly qikly ...` from the project root, `uvx --with PACKAGE qikly ...` for one run, or `uv tool install --with PACKAGE qikly` for a new tool installation. The Skill, now at version 0.4.2, checks `--version` with the same command it will use to score. The guide covers editable checkouts and running qikly inside a container such as Breeze, and the FAQ no longer suggests `--force`. Contributed by @Dev-iL in #208. Thank you!
- **Tests pin `upper_bound` for a single planted fault and for small counts.** They check `upper_bound(0, 1)` and `upper_bound(1, 1)`, and six small counts against exact binomial sums, so a change to the `n < 1` guard or to the start of the search that `--score` had reported as missed now fails a test. Closes #166.

### Fixed
- **`# qikly: skip` no longer reaches past the code it marks.** On the decorator of a method that is the first statement in its class it skipped the whole class, and inside one `case`, or on the `match` line, it skipped the whole `match`. The first now skips only that method, the second only the marked statement, and the third only the header. Contributed by @ziv-shapira in #193. Thank you!

## 0.7.2

> New `--propose-unit-tests` drafts pytest tests for one module (a paid call on your own key), the Skill installs from a plugin marketplace, and `--score --json` counts skipped faults for a whole module.

### Added
- **`--propose-unit-tests` drafts pytest tests for one scaffolded task.** `qikly --propose-unit-tests --tasks shipping.py` sends the task, the module source and the test instructions to the configured provider and saves the drafts as `.py.txt` files in `.qikly-unit-TASK/` for review. It prints the provider, model, files, and the most draft attempts before the first call, and the usage and estimated cost at the end. These are separate provider API calls that may cost money. Contributed by @Dev-iL in #170. Thank you!
- **The Skill can be installed from a plugin marketplace in Codex and Claude Code.** `/plugin marketplace add gal-a/qikly` and `/plugin install qikly@qikly` in Claude Code, or `codex plugin marketplace add gal-a/qikly` and `codex plugin add qikly@qikly` in Codex, install the same Skill as `qikly --install-skill`, once for the machine instead of once per project. A marketplace install follows the `main` branch, not the latest release: `docs/skill.md` says how to stay on a release and how to update. A test now fails if any file is added to the plugin folder. Contributed by @Dev-iL in #162. Thank you!
- **A try-it list entry can name the Python version it needs.** An entry in `tools/try_libraries.yaml` can set `min_python`, a quoted version such as `"3.11"`. `--list` shows it, and the run stops with a plain message before anything is downloaded when the running Python is older. Versions are compared as numbers, so "3.9" sorts below "3.10". Contributed by @jay23606 in #129, closing #106. Thank you!

### Changed
- **The plain-text `--score` report and docs state what the score does not show.** The report and the terminal output now state "This score covers only the kinds of change qikly plants. It does not show that the code is correct or that error paths are tested." With `--json`, stdout is unchanged and the sentence goes to stderr with the other console lines. Contributed by @DevByPurva in #164, closing #148. Thank you!
- **A test pins the edges of the bound maths.** New tests check `_mass` at a share of exactly 0 and exactly 1, and `percent_down` at a full share, so three changes that `--score` reported as missed now fail a test. Contributed by @hunkyukang in #169, closing #168. Thank you!
- **A test checks that `enrich` sets a mutant that differs from the source.** It fails if the mutant is left unset, which `--score` had reported as missed. Contributed by @Vinianonymous in #176, closing #145. Thank you!
- **A test pins the two-sided interval at its exact limits.** New tests check `bounds.interval` at `n = 1`, at `k = 0` and `k = n`, and at a middle `k`, against values computed with scipy, so a change to the `n < 1` guard that `--score` had reported as missed now fails a test. Contributed by @Sang0424 in #180, closing #167. Thank you!

### Fixed
- **`--score --json` reports the skipped faults for a whole module.** When every fault in a module is marked `# qikly: skip`, `skipped` now gives the count instead of 0, and the reason text is unchanged. Contributed by @chithambarammaha8 in #183, closing #88. Thank you!
- **The pull request comment no longer says "Scored commit" when nothing was scored.** For a run with status `not_scored` or `nothing_changed` the comment now leaves the sentence out; a scored run still names the commit. Contributed by @Souravpandere in #160, closing #87. Thank you!
- **Skill installs can no longer be led outside the project through a directory link.** A path that resolves outside the project through a symlink is refused. Contributed by @Dev-iL in #172. Thank you!
- **Model retries stop as soon as the usage budget runs out.** An error message that contained a number resembling a retryable HTTP status used to keep the retries going. Contributed by @Dev-iL in #172. Thank you!
- **Scaffolded signatures keep positional-only and keyword-only parameters.** Their annotations survive too, in scaffolded functions, methods and constructors. Contributed by @Dev-iL in #172. Thank you!
- **`--score` no longer copies its own scratch folder when `TMPDIR` is inside the project.** The score timeout tests also get their own project root, so test discovery stays inside the fixture. Contributed by @Dev-iL in #172. Thank you!

## 0.7.1

> A bound on what a sampled score misses, a `loops` kind of fault, and fixes to how a score is counted.

### Added
- **A sampled `--score` says the most the tests miss of all possible faults.** With a random sample, the score now adds one sentence such as "Of all 180 possible faults of these kinds in parser.py, these tests miss at most 4.9%, at 95% confidence": an exact one-sided upper bound (Clopper-Pearson) from the planted and missed counts. It is in the console, the report, the pull request comment, and `--json` (a new `missed_bound` field, schema still 1). The MCP score result does not carry it yet: `qikly_score` cannot take a new seed, which the sentence tells a reader to use. It is left out when every possible fault was planted, when a fault could not be run, and when every fault was missed, and it never changes an exit code or a count. After adding tests for the missed faults, score again with a new `--score-seed` before quoting it.
- **`--score-kinds loops` plants a `break` swapped for a `continue`, and the reverse.** A pull request that changes only such a line used to read as "nothing to score". It is opt-in like `arguments`, `none` and `strings`, so a score taken without it is unchanged. `--score-kinds all` now chooses all four, so on code with a `break` or `continue` an `all` score is not comparable with one taken before; the JSON `kinds` field now lists `loops`. A `break` that becomes `continue` can make a loop run forever: the run stops it at the per-fault time limit (at least 60 seconds) and counts it as caught, as it does any fault that hangs the tests. Contributed by @jay23606 in #154, closing #147. Thank you!

### Fixed
- **`--bad-inputs` no longer fails at the end when your code leaves a process running.** On Windows that process kept the temporary folder in use, so the run raised `PermissionError` after it had all its results. The folder is now removed with a few retries and otherwise left for the system to clean.
- **`--score` no longer counts a pytest failure as a caught fault without checking that the planted change caused it.** Any pytest exit code of 2 or more, such as no tests collected (5) or an internal error (3), was read as "the fault broke the import", and a signal kill was read as a failing test; both counted as caught. Now an exit code other than 0 or 1 counts as caught when pytest's output names the planted file (by its full path, its path relative to the project with either slash, or its module name), or when qikly runs the suite once more on the untouched file and that run passes. If the untouched run fails too, nothing shows the change caused it: the fault is left out of both counts, with a line in the report ("N faults were left out because pytest failed for a reason unrelated to the change") and two new JSON fields, `unrelated_failures` and `unrelated_exit_codes`; `schema` stays `1`. A built-in score taken before this could only be too high, and only when such a failure happened with the untouched code also failing, which is rare. `--extra-faults` is the other way round: it used to count a fault that stopped the tests from loading as neither caught nor missed, and now counts it as caught, as the built-in faults are, so an earlier `--extra-faults` result could be too low (for example 2 of 3 becomes 3 of 4). The left-out faults are listed under their own heading.
- **"Your tests did not finish" always goes to standard error.** The timing step already sent it there; the scoring run printed the same message to standard output, so a script that reads one stream saw it in one case and not the other. Contributed by @Beehtrix in #141, closing #105. Thank you!
- **A failed `git` call under `--changed-since` always says what failed.** `--changed-since v0.6.1` once printed `git diff failed:` and nothing after the colon, because git exited with an error and wrote no message. Every such message now gives the exit code and what git printed on stderr, or the first line of stdout when stderr is empty. The `git diff` and `git ls-files` messages also give the command that was run and the folder it ran in. Reported in a usage report.
- **`--score` now scores a project whose tests read files beside the package.** jsonschema's tests read a `json/` folder next to `jsonschema/`, so they failed in qikly's copy and nothing was scored. When that happens and you ran qikly from the project's root folder, it now copies the whole project and says so. A run that already gave a score is unchanged.

- **A Jira field with a null name no longer crashes the import.** Jira can send `"name": null` for a field; `parse_issue` then failed on it. Such a field is now skipped and the description is read instead. Contributed by @haseemajaz in #150, closing #146. Thank you!

### Changed
- **A page lists what `pip install qikly` installs.** `docs/DEPENDENCIES.md` names the four required packages, the optional extras for OpenAI, Anthropic and the MCP server, and what leaves your machine; the README links to it.
- **Six more modules are typed.** `approval.py`, `code_identity.py`, `console.py`, `criteria_compare.py`, `forecast.py` and `pr_comment.py` have annotations and are checked with ty (#131 and #133, closing #107). Contributed by @Beehtrix. Thank you!
- **Four more small modules are typed, and three have better tests.** `criteria_import.py`, `from_doc.py`, `jira.py` and `version_check.py` have annotations and are checked with ty (#136, part of #107). New tests in `from_doc.py`, `approval.py` and `criteria_compare.py` catch faults that `--score` reported as missed (#137, #138, #139, closing #109). Contributed by @md1qamar. Thank you!

## 0.7.0

> Plant faults of your own, and correct scores for modules not saved as UTF-8.

### Fixed
- **A module not saved as UTF-8 no longer scores as if its tests caught everything.** A Latin-1 module, with its coding line, was read as UTF-8, so each planted copy had its non-ASCII text damaged, and a test of that text failed whatever the fault was. Each module is now read in the encoding Python would use. A score taken on such a module before this was too high.
- **The progress line says how many of its faults are your own,** since the final result counts `--extra-faults` apart.
- **The pricing example has a fault file for `--extra-faults`.** `docs/examples/pricing/faults.jsonl` holds six faults the built-in ones cannot make.

### Changed
- **Packaging and CI moved to uv and the astral-sh actions.** Contributed by @mir-ashiq in #85. Thank you!
- **The same change twice on one line now says which is which.** A report listed `int 12 -> 13, line 2` twice for `a % 12 + b % 12`; those two, and only such twins, now add their column. Contributed by @Beehtrix in #124, closing #118. Thank you!
- **More tests for how qikly records its own version and git commit.** Contributed by @Beehtrix in #123. Thank you!
- **When there is nothing to score, the message gives examples of what qikly does change.** Comparisons, `and`/`or`, whole numbers and the like, for a whole module and for a pull request's changed lines. Contributed by @Beehtrix in #120, closing #117. Thank you!
- **The README suggests a virtual environment, and Troubleshooting covers an older qikly that still runs.** Contributed by @Beehtrix in #121, closing #116. Thank you!
- **`--score` without `--with-tests` runs only the test files that import the module, so its score is not always comparable with one taken before.** When some of a folder's test files import the module, the others are no longer run for every fault, which made one small module take 329 seconds instead of 18. A test that reaches the module only through other code is no longer counted; the message says how many files were left out and how to run them with `--with-tests`. Contributed by @jseiden12 in #115, closing #112. Thank you!
- **`--validate` names a UTF-32 task file correctly.** A UTF-32 file in either byte order was called UTF-16 or fell through to a YAML error; both orders now get a UTF-32 message with the same save-as-UTF-8 advice. Contributed by @haseemajaz in #99, closing #86. Thank you!
- **The pull request score docs cover the `import_broken` and `kinds` fields, the `behaviour` faults and `--score-exhaustive`.** `docs/SCORE_PULL_REQUESTS.md` now says what each one means and what the behaviour faults leave alone. Contributed by @jseiden12 in #81, closing #73. Thank you!
- **The `--json` `skipped` field says how many faults skip comments left out when nothing could be planted.** With `--changed-since`, when every fault on the changed lines is marked `# qikly: skip`, the document reported `skipped: 0` although `reason` gave the count; `skipped` now carries it, and it is read only when the status is `nothing_changed`. Contributed by @kavitaa30 in #83, closing #79. Thank you!
- **A pull request score says when skip comments left nothing to plant.** When every fault on the changed lines is marked to skip, the message now gives how many were left out, instead of saying nothing could be changed. Contributed by @jseiden12 in #78, closing #71. Thank you!
- **`--score-kinds strings` plants fewer faults, so a strings score taken before this is not comparable with one taken after.** It now leaves out three kinds of string no test can catch: string type annotations (a `Literal[...]` choice and the notes of `Annotated[...]` are still changed), the `"__main__"` compared with `__name__`, and the entries of `__all__`. The default kinds of fault are unchanged. Contributed by @jseiden12 in #75, closing #72. Thank you!
- **`tools/release_check.py` accepts an annotated tag.** It compared the tag object, not the commit it points at, so `--after` failed on a correct annotated tag; it now resolves the tag to its commit. Contributed by @Aadithya-kl in #76, closing #74. Thank you!

### Added
- **`--extra-faults FILE`: run faults that you or your coding agent wrote.** One JSON object per line (`file`, `original`, `replacement`, `why`) adds faults the mechanical ones cannot make, such as the wrong variable or the wrong unit. They are scored apart, so the built-in score does not move, and a line that cannot be planted is listed with its reason. The replacements are code that gets run. qikly calls no model for it. See `docs/EXISTING_CODE_AND_HELPERS.md`. It does not yet combine with `--changed-since` or `--json`.
- **`python tools/try_library.py NAME --mutmut` runs mutmut next to qikly on the same module and tests.** It installs mutmut 3.10.0 into the library's own environment, runs it on a copy of the project with two workers and a 40-minute cap, prints both tools' counts, and writes `items.md`: up to six misses from each tool, shuffled, with neither tool named, and `key.json` to open afterwards. A qikly miss whose line has two places with the same description is left out of the items, because qikly's result does not say which one was missed.
- **Two more pairs run for the `--bad-inputs` pair task (issue #35).** @Tejas3545 ran `base64` against `pybase64`, and `binascii.a2b_base64` in strict mode against `pybase64`, on 326 edited Base64 inputs each (the same inputs), and all agreed on every one. Thank you!
- **`tools/try_library.py` runs qikly on one pinned library from a short list and prints a block for the Usage reports discussion.** `python tools/try_library.py xmltodict` fetches the library at a pinned commit into its own folder and virtual environment, runs its own tests, scores one module with `--score`, and prints the result with the source line of each miss. `--vet REPO --module PATH --tests PATH` checks a library for the list and prints the entry to add to `tools/try_libraries.yaml`. It passes on no API key but is not a sandbox: it runs the library's install and tests as you. CONTRIBUTING describes it and asks new contributors to run it once; a library proposal form is added.
- **`changed_lines.py` is typed, and the ty check covers it.** The seven helpers that read what a branch changed have parameter and return types, and the provenance record is a `TypedDict`. No behaviour changes. Contributed by @jaden2dev in #84, closing #68. Thank you!
- `docs/bad_input_catalogs/toml.yaml`: 44 `--bad-inputs` families for TOML documents (duplicate keys and tables, broken headers, bad escapes, misplaced underscores, out-of-range dates and more), contributed by @jseiden12 in #64 and tightened in a follow-up so more of the edits are invalid TOML. Thank you!
- **The command-line entry points and the MCP tools are typed, and CI checks them with ty.** The functions behind the `qikly` options and the six MCP tools have annotations, and a `types` job runs ty 1.2.0 over the modules listed under `[tool.ty.src]` in `pyproject.toml`. Findings show as annotations on the run and do not fail it. The MCP tools' published schemas are unchanged. Contributed by @jseiden12 in #62, closing #12. Thank you!

## 0.6.9

> More kinds of fault on request, and a score that says what it planted and skipped.

### Changed
- **A fault that breaks the import now counts as caught, and the score says so.** A fault in code that runs as the package is imported, such as a metaclass, stops pytest before it collects a test. Such a fault was in neither the caught nor the missed count and was not mentioned, so a run could plant 708 faults and count 616 (92 of them, on marshmallow). They are now counted as caught, the way a timeout is, and the report, the console, the pull request comment and `--json` (`import_broken`) say how many broke the import, because no assertion noticed them. Scores on libraries with import-time logic rise. A fault that could not be run at all is reported as in neither count.
- **`--score` no longer leaves `__pycache__` folders in your code and test folders.** The run that times your suite before planting, and the one that shows why a suite fails, ran pytest in place and wrote bytecode, which the report's "nothing of yours was modified" did not allow. They now switch bytecode off, as the baseline run already did.
- **The README is much shorter.** The section map and the stub sections are gone, replaced by a list of links into the guide. "What makes this different" is now three sentences with a link to the design page, and "Where it fits today" is a short paragraph with every limit on its own page, `docs/WHERE_IT_FITS.md`. The step-by-step task file text, the bad-inputs key table and where the Skill has been seen to load moved to the guide. Some older section headings are gone, so a link from elsewhere to one of them now lands at the top of the page.
- **`--score` starts planting sooner.** With several workers, the control runs of the suite and the run that checks the scored files were run one after another before the first fault: about three runs of your suite. They now run together, so the wait is about one run; a suite that fails or hangs on the untouched code is still reported as before. On a test suite that takes minutes this saves minutes; the verdicts are unchanged.
- **A long pull request comment shows the questions about disabled checks, swallowed errors and dropped normalising calls first.** When there are more than ten, the comment picks those before the rest, and still lists them in file order; the report keeps every question. In a small judged sample, 1 of 10 such misses was a change no test could catch, against 20 of 69 of the others, not a significant difference, so this is a heuristic. The JSON output gains a `family` field on each question.
- **The README is shorter, and the full text moved to `docs/GUIDE.md`.** The README now has a table of the commands at a glance (what to run, whether it needs a model key, what you get), and the long sections on running, output, configuration, CI and the feature list are in the guide, unchanged.
- **The code is formatted with `ruff format`, and CI checks it.** The `lint` job and the pre-commit configuration now also run `ruff format --check`, at 100 characters a line. One commit reformats 220 files; it changes layout only, and the full test suite gives the same result. The task fixtures that ship with the package (`src/qikly/inputs_public`) are left as written, because other tests read and hash them. `.git-blame-ignore-revs` lists the formatting commit, so `git blame` can skip it. Suggested by @Goldziher (#10).
- **The pull request workflow template and guide say what it needs.** `docs/SCORE_PULL_REQUESTS.md` and the header of `docs/examples/qikly-score-pr.yml` now state that it needs no secret or API key, the two permissions it asks for and why, and that a fork's run gets a read-only token. A cancelled run no longer posts a "could not run" comment. Prompted by a maintainer's questions before adding it.

### Added
- `docs/bad_input_catalogs/phone_numbers.yaml`: 21 `--bad-inputs` families for phone numbers in international form (a doubled or missing plus, a trunk zero after the country code, more digits than E.164 allows, an Arabic-Indic digit and more), started by @yogeshchoudhary555 in #38 and extended in review. Thank you!
- **`--score-kinds` plants three more kinds of fault: arguments, `None` and strings.** `qikly --score code.py --with-tests tests/ --score-kinds arguments,none` (or `all`) also removes an argument from a call, replaces a value with `None`, or changes a string's text, which mutmut plants and qikly did not. They are opt-in because adding them to the default would change which faults a seed picks and move every score taken before; the report and console say when they were planted and that the score is not comparable with a default one. Each leaves out what a blind judging of mutmut's survivors found to be noise: an argument equal to the parameter's default, `print` and `warn` calls, any method call named like a logging call or `format` (so `math.log` is left out too), calls on `super()`, anything inside `raise`, an assert's message, a string of three or more words (a message for a reader), f-strings, docstrings, `__repr__` and `__str__`, and a positional argument whose removal would be a plain `TypeError`. Judged blind by two readers on 120 faults the suites missed, 40 of each kind, drawn from four libraries, the readers agreeing on 112 (kappa 0.84), both called the change real, one a good test could catch, for 29 of 40 argument removals (73%, 95% interval 57 to 84), 31 of 40 `None` replacements (78%, 62 to 88) and 24 of 40 string changes (60%, 45 to 74); before these rules the shares were 71%, 41% and 15%. The judging showed that every string of three or more words was an error message, so those and assert messages are now left out; on the same 40, that removes 7, all judged cosmetic, and leaves 24 of 33 real (73%), a figure from the sample the rule was drawn from. Strings stay the noisiest kind. The readers read the code and ran nothing, so "real" means a test could catch it, not that the suite has a bug.
- **The score says when it planted every possible fault, and `--score-exhaustive` plants them all.** A small module with fewer possible faults than the default limit has them all planted whatever the seed, so a second seed gave the same result and read as a second check. The report and the console now say "Every possible fault was planted (9 of 9), so another seed would plant the same ones". `qikly --score code.py --with-tests tests/ --score-exhaustive` lifts the 60 and 150 limits and plants every fault qikly can find, after saying how long that will take; a slow suite is not given a smaller sample. It cannot be combined with `--score-mutants`. Suggested by a reader who scored two files separately.
- **A folder score shows the counts for each file.** The report gets a `By file` table (faults planted, caught, missed, most missed first) and `--json` gets a `files` list, so an improvement in the few files that matter is not lost in one total.
- **`# qikly: skip` leaves a line out of `--score`.** A comment on a line skips the faults on it; on a `def` or `class` line it skips the whole definition; mutmut's `# pragma: no mutate` works too, and `@overload` signatures are skipped automatically. The report, the pull request comment and the JSON say how many faults were left out.
- **The score says when it planted a sample.** When the run planted fewer faults than it could, because of a default limit, a time limit or `--score-mutants`, the report, the console and the pull request comment now say "2 of 40 possible faults were planted" and how to plant them all, so a short list is not read as the whole picture.
- **A lint check in CI and a pre-commit configuration.** A `lint` job runs Ruff (pinned to one version) on `src`, `tests` and `tools` and fails on new errors; the rules are the ones that catch real mistakes, not formatting. `.pre-commit-config.yaml` runs the same check before each commit, with pre-commit or prek, and a test keeps its Ruff version equal to CI's. The 33 findings Ruff fixes safely were applied (unused imports, f-strings with no placeholder and one line of two imports), and seven were fixed by hand. Suggested by @Goldziher (#10).
- **`--score --changed-since` plants more kinds of fault.** A third family, `behaviour`, adds: `not` removed from a condition, `+` and `-` swapped (also `+=` and `-=`), `*` and `/` swapped, and a returned value replaced by `None`. Until now a change that touched only such lines, a fix to a negated test for example, read as "nothing to score". The family is planted only on the changed lines: a whole-module score, its sample and `--max-missed` on it are exactly as in 0.6.8. With `--changed-since` there are now more faults on a pull request's lines, so a `--max-missed N` gate can exit 3 where it did not. A file git does not track yet counts in full, this family included. A returned constant or bare name is left alone, so is a swap on a string or list operand (it would only raise), and so are changed strings and dropped `break` and `continue`: most of those change nothing a test could be expected to pin and would bury the real misses.
- **The pull request score names the commit it scored and the tests the branch changed.** `--score --changed-since REF --json` gains `commit`, `base_commit` and `tests_changed`, and the comment says "Scored commit abc1234" and, when the pull request also edits or deletes tests under the scored folder, names them. `docs/SCORE_PULL_REQUESTS.md` has a new section on who controls the check on a pull request, and what to protect when the score is required to merge.

## 0.6.8

> Score just the lines a pull request changes, and comment the questions on it.

### Added: scoring pull requests
- **`--score --changed-since REF` plants faults only on the lines a branch changed**, including uncommitted work, so the questions are about the new code. When nothing qikly can change was touched, it says so and runs no tests.
- **`--score --json`** prints the score, the missed faults, the questions and a ready-made pull request comment.
- **`--score --max-missed N`** exits with code 3 when more than N planted faults are missed. Without it, misses never change the exit code.
- A copy-paste GitHub workflow in `docs/examples/qikly-score-pr.yml` comments the questions on a pull request, with no model call and no API key. See `docs/SCORE_PULL_REQUESTS.md`.

### Changed
- **The example workflows install the current qikly.** The copy-paste workflows installed 0.3.0; they now pin the release they ship with, and a test fails when a pin drifts.
- **`qikly --install-mcp` keeps Claude Code's file tools out of your generated tests.** For Claude Code it adds `Read(/outputs/tests/**)` and `Read(/outputs/reports/acceptance_criteria/**)` to `permissions.deny` in the project's `.claude/settings.json`, keeping everything already there and backing the file up first. The new `--lock-task-files` also locks the task files, which hold the criteria; Claude Code can then no longer read or edit them. It is not the default because the guided setup has the assistant write your answers into them. The rules do not stop a program the assistant runs from opening these files; [docs/mcp.md](https://github.com/gal-a/qikly/blob/main/docs/mcp.md) says what they cover. Suggested by Gaurav Pandey (#15).

### Added
- **A security policy.** `SECURITY.md` says how to report a vulnerability privately, what is covered and how long a reply takes (#46).
- Two example catalogs for `--bad-inputs` in `docs/bad_input_catalogs/`: `dates_and_times.yaml` and `urls.yaml`, to show what a family for one kind of data looks like.
- `docs/bad_input_catalogs/semver.yaml`: ten `--bad-inputs` families for SemVer 2.0.0 version strings (leading `v`, missing patch, empty prerelease, a non-ASCII digit and more), contributed by @md1qamar in #29, the first outside contribution. Thank you!
- `docs/bad_input_catalogs/indian_numbers_and_currency.yaml`: eight `--bad-inputs` families for amounts in Indian notation (lakh and crore digit grouping, the rupee sign, a Devanagari digit and more), contributed by @anuragb-gif in #33. Thank you!
- `docs/bad_input_catalogs/uuid.yaml`: ten `--bad-inputs` families for canonical UUID text (a stray character beside a hyphen, a group one digit short or long, an underscore or plus sign, a reserved version nibble and more), contributed by @azmifauzan in #37. Thank you!
- `docs/bad_input_catalogs/email.yaml`: twelve `--bad-inputs` families for plain `local@domain` email addresses (a doubled or missing `@`, a dot beside it, a space inside a domain label, a non-ASCII letter and more), contributed by @Tejas3545 in #42. Thank you!
- `docs/bad_input_seeds/indian_numbers_and_currency/`: seed amounts for the Indian numbers catalog, in lakh and crore grouping, with the rupee sign, paise and the `Rs. 500/-` form, contributed by @Tejas3545 in #43. Thank you!
- `docs/bad_input_catalogs/ip_addresses.yaml`: 38 `--bad-inputs` families for IPv4 and IPv6 addresses, with prefix lengths, zone ids and ports, started by @Tejas3545 in #44 and extended in review, with seeds in the identifiers pack to match. Thank you!
- `docs/bad_input_catalogs/json_numbers.yaml`: eleven `--bad-inputs` families for numbers inside JSON text (a plus sign, no digit beside the decimal point, an empty exponent, `NaN` and more), with a seed of numbers in the JSON seed pack.
- A `README.md` in `docs/bad_input_catalogs/` lists every catalog, the standard it covers and who contributed it.
- Seed packs for `--bad-inputs` in `docs/bad_input_seeds/`: valid inputs for dates and times, URLs, SemVer versions, identifiers and JSON, ready to use as `seeds=` and to pair with a catalog of the same theme. A `.gitattributes` rule keeps Git from changing the seed bytes.
- Four parser pairs to compare, ready to run, in `docs/bad_input_pairs/`: `json` and `orjson`, the two ijson backends, PyYAML's two safe loaders, and `tomli` and `tomlkit`, each with a wrapper and a config that runs both directions. TOML and YAML seed packs to go with them.

## 0.6.7

> Score planted faults in parallel, see which broken inputs your code still accepts, and a clearer name for the flag that picks the tests.

### Added
- **`--bad-inputs` shows which broken inputs your code still accepts.** One flag: `qikly --bad-inputs target=parser:parse seeds=samples/`, or the path of a YAML config file with the same keys (`reference`, `reject`, `after`, `catalog`, `timeout`; several runs can sit under `runs:`). It makes small mechanical edits to each valid input (insert, replace, delete or duplicate something, from 121 built-in families plus any you add with `catalog`), runs your code on every edited input, and reports the ones it accepts, grouped by kind of edit. Accepting is not a bug by itself, so the report calls nothing a bug unless you also give a `reference`, a trusted implementation of the same rules, and it rejects the input; those are listed as candidates to check by hand. A target that accepts almost everything gets a notice instead of a long list. A hang or a crash costs one input and is reported as such, never as accepted. Free, no model call, nothing of yours modified.
- **`--score-workers N` plants several faults at once.** Each fault runs in its own copy of your code, up to four at a time by default (fewer on a machine with fewer processors), so a slow suite scores in a fraction of the time. `--score-workers 1` plants one at a time. For a given number of faults (`--score-mutants`), the same seed gives the same faults, verdicts and order whatever the count. Without `--score-mutants` a slow suite may be given a smaller sample, and more workers can afford a larger one. A suite that fails when several copies run together but passes alone is noticed before anything is planted, and is then scored one fault at a time with a line saying so.

### Changed
- **`--score-tests` is now `--with-tests`.** The flag that names the suite to run against the planted faults has a clearer name beside `--score`. `--score-tests` still works as an alias, `--score` stays the main name and `--score-code` remains an alias. Help text, error messages, the README, the docs and both copies of the agent Skill use the new name. The MCP tools and their arguments are unchanged.
- **The docs lead with tests written from the spec, or from the code, and describe the coding agent as the check that the tests can fail.** README, landing page and the three design documents. No behaviour changes.
- **Patch fingerprints use SHA-256, not SHA-1.** The hash only tests whether two applied patches are identical (the stuck-loop check), so behaviour is unchanged. SHA-1 is deprecated and refused by some locked-down systems.
- **`qikly_scaffold`'s MCP description no longer contradicts itself.** It said both "Save it under inputs_private/..." and "Writes nothing to disk". It now says it is read-only and that the caller saves the text, when to use it, how it differs from `qikly_validate`, `qikly_run` and `qikly_score`, and that the file must exist and be a `.py` file. No tool, argument or result changed, only the text a host's agent reads.

## 0.6.6

> An agent can now score a test suite it already has, through two new MCP tools.

### Added
- **Two MCP tools score a test suite you already have.** `qikly_score` starts
  `--score` in the background and returns an id; `qikly_score_result` reports
  the headline (for example `3 of 12 planted faults missed (25%), 9 caught`),
  the missed faults, how many open questions the tests leave and the report
  path, or why nothing was scored. Free, no model call, none of your files
  modified. Neither tool reads a task, and `qikly_score` refuses any path
  inside or holding `outputs/`, where the generated tests are kept, so neither
  can return acceptance criteria. The check compares files by identity, so
  long-path, network, short-name, link, junction and hard-link spellings are
  refused too, and a score's result never carries pytest's own failure text.

### Changed
- **Every MCP tool parameter has a description, and every tool says what it
  returns**, so a host's agent can call them without guessing.
- **A missing package no longer sends a `uv tool install` user to a pip that
  is not there.** The setup advice said `python -m pip install <package>`, but a
  uv tool environment has no pip. Without pip it now says
  `uv tool install --force --with <package> qikly`, or install qikly into the
  project.

## 0.6.5

> Quick-pick questions are now neutral: shuffled options, no yes or no, and "doesn't matter" is always a choice.

### Changed
- **Quick-pick options no longer say which one your code does now.** The
  options are shuffled by the question, never sorted by their content, and
  nothing marks the current behaviour. `keep` is no longer offered: in a new
  file it is a problem that names the numbers to pick from. A task file
  written by 0.6.4, with the "(as your code does now)" mark, still expands
  `keep`.
- **Every question ends with two reserved options.** "doesn't matter" drops
  the item (typed out, `doesn't matter`, `don't care`, `either` and
  `no preference` do the same); `--validate` counts it as decided and stops a
  file where everything is "doesn't matter". "other" takes your own sentence
  as `N: <sentence>`. A question with no behaviour to pick, such as the value
  of a constant, is not numbered at all: it asks for a sentence that names the
  value, or the words `doesn't matter`, and a bare number there is refused
  with a message, because it could be your value or an option.
- **A run needs something to test.** It is refused when every question is
  answered "doesn't matter" (also `either`, `no preference` and the like), or
  when those are mixed with TODOs, since there is nothing to test.
- **Reserved wording never reaches the test agent as a criterion.** The pasted
  option text, `Either is fine`, `Both are fine`, `I don't care`, `whatever
  you like`, `4: either`, `4: 3` and the pasted "other" template are read as
  "doesn't matter" or refused, and a curly apostrophe works. A longer real
  sentence that merely contains these words is still a criterion.
- `--validate` numbers every item by its position in the file, counting an
  item answered "doesn't matter", so "criterion 2" is always the second item.
- `--criteria-from`, `--explain` and `--generate-criteria` read a file
  answered "doesn't matter" the way a run does: none of them writes over those
  decisions or says the file has no criteria. `--criteria-from` also stops, and
  leaves the file as it is, when an answer in it could not be read.
- `--take-tests` does not label your own pick "check" when the note above it
  belongs to a question you answered "doesn't matter".
- **No yes/no questions.** A dropped normalisation or a moved regex anchor is
  asked as "How should...". Where qikly can run your code beside the question
  (as it can for `.strip()` and `.lower()` in the pricing example), the options
  are the values it found by running it. Only when it could not run the code
  does the question get two neutral behaviour options built from the change
  alone. The options survive the saved score, and a 0.6.4 score file gets
  them from the kind of change.
- The example task files under `docs/examples/` are regenerated in the new
  format, and the answer guidance in the Skill (0.3.12, needs qikly 0.6.5)
  and the docs describes the new answers.

### Added
- Python 3.13 and 3.14 are declared and tested (closes #8, suggested by
  @Goldziher in discussion #7).

### Fixed
- The timeout docstring: only Google's SDK waits indefinitely by default.

## 0.6.4

> Drafted answers now use your docs folder and top-level guides, and a generated test that can never fail is refused

### Added
- **`--scaffold` reads your docs folder too.** Besides the README and the
  docstrings, the spec agent now reads the pages of `docs/` (or `doc/`) that
  name the module's functions, most mentions first, never a source file, a
  file outside the project, or the module's code. A page that is a copy of
  the code saved as text is left out whole. From the other pages and the
  README, a line of the module's code, or of a module of the same package
  it imports, is taken out; in a code block or a doctest also when
  reformatted or behind a comment. A code block that defines something and
  gives a body to one of the module's functions or classes, or holds two of
  its lines or a third of its lines, goes whole; in any other block only the
  module's lines go. An example defining your own handler, a list of the
  module's signatures and a page restating a docstring are kept. Some body
  lines can still pass outside such a block: lines under 12 characters
  (`return 0`), and lines any code has (`except KeyError:`, `limit=None,`). On
  jambo, the rule behind a question `--score` asked ("passing `None` clears
  every namespace") was only in `docs/source/usage.ref_cache.rst`, so the
  agent could not answer it. A quote from those pages now counts as docs.
- **It reads your top-level doc files too,** with the same rules as the docs
  folder: any `.md`, `.rst` or `.markdown` file beside the README that names
  the module's functions, `CLAUDE.md` and `AGENTS.md` included. Not `.txt`
  files there, which are as often a diff or a test log. Skipped: README
  translations, licences, and the contribution, conduct and security policy
  files. A changelog is read after every other page, so it never crowds one
  out. On ydnatl, `pop(index=-1)`, "Remove last child", is documented only in
  `LLM_GUIDE.md`, so the agent could not see it.
- **`--seed N`** sets the seed for `--scaffold`, `--tasks`, `--demo`,
  `--propose-fixtures` and `--compare-criteria`. Three
  runs of one task under the default seed wrote byte-identical tests. On Gemini
  and OpenAI another seed writes different tests (a seed also sets temperature
  to 0, so they are different runs, not fully random ones); Anthropic ignores it.

### Fixed
- **A question's values and code reach the spec agent as intended again.** A
  second pattern of the same name, added in this release, replaced the one
  that tells a question's values from its code: `True`, `False`, `None` and
  negative numbers were dropped from questions, and code that starts with a
  quoted string, such as `'(' in sys.version`, was shown to the agent. Not in
  0.6.3.
- **A question about a keyword-only default names its parameter.** On a
  signature line such as `*, include_packages: bool = True, include_pip: bool =
  True`, the question reached the agent saying only "What behaviour depends on
  it?". It is named only when the change points at one default; when several
  on the line are exactly the flipped value, all are named.
- **A generated test that can never fail is refused and written again.** A
  test whose only check was `assert True` passed whatever the code did; on
  jambo it hid a planted fault in the exact behaviour it was meant to test. Of
  13,111 generated test files on disk, 22 were like that, and none of the 22
  checked through a helper. A check inside a helper of the same file counts,
  and if the last attempt still has an always-true assert, that assert alone
  is removed, any call inside it is kept, and the run goes on.
- **A drafted criterion that names no expected value is marked `CHECK`,** with
  the reason beside it. "`clear_ref_cache()` runs without error" gave a test
  that could not tell a cache that cleared from one that did not. None of the
  141 distinct acceptance criteria in qikly's bundled, example and private
  task files is flagged.
- **`--score` no longer blames your environment for a suite that passes.**
  When your tests read a file outside the folder that holds both the code and
  the tests, they fail in qikly's copy and pass at home. It said "a problem in
  your project's environment" beside a pytest run that said "passed". It now
  says the copy is the cause, and how to score them.
- **`--score` leaves no `__pycache__` in your folder** when it shows what
  pytest said about a suite that fails.
- **`--propose-fixtures` handles binary fixtures,** such as audio clips and
  images: they are named to the agent, never shown, and never take a proposed
  row. A criterion only a non-text input could reach gets the answer `no row`
  and its own section, instead of being listed as already reachable.
  UTF-16 and UTF-32 text with a byte order mark is read as text.

### Docs
- **Accepting a proposed fixture row:** add it to `.accepted_proposals`. The
  reference said to mark the row with `# proposed`, which puts the comment
  inside the row's last field.

## 0.6.3

> Clearer first steps: `--validate` reads hand-typed answers, `--score` never hangs, and the MCP tools check their arguments

### Changed
- **`--score` exits 1 when your tests fail before any fault is planted.** It
  printed the right advice but exited 0, which told a script or CI that the
  score had been taken. If your CI runs `qikly --score` on a suite that does
  not pass on its own, it now goes red.
- **A run prints what `--validate` finds before it starts,** so an answer
  it cannot read is no longer left out without a word. The run still goes
  ahead as before.
- **Six agents, not five,** in the docs: the spec agent that drafts answers
  from your docs is in the mechanism table, and the headline describes the
  three agents the same way.
- **Skill 0.3.10:** the `--validate` row lists answers it cannot read and
  fields of the wrong kind.

### Fixed
- **Hand-typed answers in the task file.** `--validate` now gives one
  message that names the fix for answers it cannot read, where it used to
  send them to test generation as written or crash: `- -1`, `1)`, `option 1`,
  `1,2`, `2 = 99`, `2: <the value>`, a pasted option line, words such as
  `first` or `keep it`, an answer at the left edge that YAML would join with
  the next line, and an answer line deleted or commented out. Answers in
  typographic quotes are read. Sentences that start with a number or
  compare values, such as `1.5 is returned for f(100)` or `MAX_RATE=100`,
  are still criteria.
- **Fields of the wrong kind** (`interface: text`, `inputs: 1.5`, an
  unquoted signature with a colon in it) are named instead of ending
  `--validate` in a traceback. A criterion with an unquoted colon gets the
  quotes advice, with your text as you typed it.
- **Files saved in the local Windows encoding or with a BOM** are read by
  `--validate` and by a run as they are by test generation; a UTF-16 file
  is named. YAML errors quote the lines and name tabs, indents and unclosed
  quotes.
- **One requirement written as a string** is no longer checked letter by
  letter by the restatement and leak checks.
- **`--score` never hangs on a test that hangs.** The untouched suite has a
  15-minute limit, then one message; `QIKLY_SUITE_TIMEOUT=<seconds>` gives a
  slow suite more time.
- **`--score` names the real problem** for a missing file, a non-Python
  file, a name in the wrong case, a syntax error in the module, and a path
  past Windows' 260-character limit.
- **A run's output can no longer fail on a character the console cannot
  print,** when output goes to a file, CI or an MCP host.
- **MCP:** `qikly_run` checks `provider` and `model` before starting
  anything, so an unknown provider no longer starts a run. Missing or
  unknown arguments, folders and non-Python files get plain messages, and
  `qikly_validate` no longer passes on an error message that could quote a
  criterion.
- **Keys:** when the chosen provider has no key but another provider's key
  is set, the message names it and the `LLM_PROVIDER` that would use it.

## 0.6.2

> Fix: on Windows, a zero time budget could still run one question; the README shows a real --score run

### Fixed
- **A time budget of 0 skips every question, on Windows too.** When
  `--scaffold` runs your code beside each question, it stops once its time
  budget is spent. The check was "more time than the budget has passed", and
  Windows' clock ticks about every 15.6 ms, so with a budget of 0 a fast start
  measured no time at all and still ran one question. The check is now
  "at least the budget".

### Changed
- **Skill 0.3.9.** The README and the Skill say a suite that goes green
  "can mean nothing", not that it does: a green suite may be hollow, and
  scoring it is how you find out.
- **The README shows a real `--score` run** on the bundled pricing example,
  starts with the one free command to try, and lists the four problems qikly
  surfaced in other libraries, with their upstream status. The picture is
  drawn from a real run by `tools/render_score_screenshot.py`.

### For contributors
- **The suite runs in a few minutes.** Two test files scored the same project
  before every test; each now scores it once. With `pytest-xdist` the suite
  runs in parallel (`pytest -q -n auto --dist loadgroup`), as CI now does; the
  tests that work in the project folder stay on one worker. pytest 9.2 with
  pytest-xdist 3.8.0 ignores `xdist_group` marks, so `tests/conftest.py`
  tags them itself until xdist releases its fix.

## 0.6.1

### Added
- **A spec agent drafts the task file in step 2.** With a key set, `--scaffold`
  has a third agent write the `requirements` line and an answer to each of
  step 1's questions, ready to run. It reads the project's README, the
  module's docstrings and its function signatures, and each question with
  the code it quotes taken out; it never reads a function body, so it
  writes what the code should do, not what it does, and a test written from
  its draft can disagree with the code. Each answer says where it came from:
  a quote from the documentation, checked word for word and dropped if it is
  not there, or `CHECK` where it was judged from the module's purpose. What
  the documentation cannot decide stays a TODO. Run the draft as it is or
  change it. Without a key, or with `QIKLY_NO_DRAFT=1`, the file has TODOs
  as before. The agent has its own role, `spec`, so the settings file can
  point it at another model. `--take-tests` names the criterion behind each
  failing test and who wrote it.
- The worked examples gain READMEs, which are what the spec agent reads, and
  a `.drafted.yaml` beside each task file.

### Fixed
- **Fixes to this release's fixes, from a second audit.** A project that
  imports itself as `src.app` and keeps a `src/logging.py` scores again
  (the extra `src` root is added only when its tests import the package by
  its own name). A generated test file with any `async def test_`, not only
  a file of them, is sent back. A test file with no `def test`, such as
  `test_one = _make(1)`, still counts when nothing else imports the code.
  `--score` names the copied tests it leaves out. An async context manager
  is not also marked `async`; an async property is; and `X: TypeAlias = _Y`,
  `A = B = _f` and a name defined twice are each listed once, as Python
  binds them.
- **`--score` after `--take-tests` still scores your own tests.** The tests
  `--take-tests` copies in import the module by name, so they always looked
  more specific than a suite that imports the package, and the next `--score`
  ran only qikly's tests, dropping yours without saying so. Copied tests are
  now added to your own, never chosen instead of them.
- **A context manager is marked as one in the task file.** A function
  decorated with `@contextmanager` runs nothing until `with` enters it, and
  the interface listed it as a plain call, so a test of the error it raises
  called it, saw no error, and failed on code that was right. Its signature
  now says to use it in a `with` (or `async with`) statement.
- **A generated file of `async def test_` functions is sent back with the
  way to write it.** pytest skips an async test unless a plugin runs it, so
  such a file is still refused, but the reason given to the test agent was
  "contains no test_ functions", and it wrote the same file three times. It
  is now told to write `def test_` and call the function with
  `asyncio.run(...)`.
- **A public alias of a private class or function is part of the
  interface.** A module that defines `class _EmailStr` and exports
  `EmailStr = _EmailStr` was refused by `--scaffold` for having no public
  functions or classes, right after `--score` raised questions about it. The
  alias is now listed under its public name, and its docstring reaches the
  spec agent.
- **A project with an empty `src/__init__.py` can be scored.** The import
  name was found by climbing `__init__.py` files, which went past the real
  package to `src`. The copy under test was then never put on the path, the
  suite imported the original, and `--score` refused with a message blaming
  an installed copy.
- **An `async` function is marked `async` in the task file.** The interface
  listed `async def take_snapshot(...)` as `take_snapshot(...) -> str`, and
  the test agent, which never sees the code, called it without awaiting it.
  Every generated test for an async function then failed on code that was
  right. Methods of a class are marked the same way.
- **`--score` without `--score-tests` no longer picks a folder of demo
  scripts.** A file counts as a test file only if it defines a test (a
  `test` function or a `Test` class). A project whose `examples/` held three
  `*_test.py` scripts importing the module, and no tests, had step 1 pointed
  at `examples/`, where it ran no tests at all.
- **Generated tests are written as UTF-8 on Windows.** They were written in the
  locale's encoding, cp1252, so a test holding a `€` became a file pytest could
  not parse, and one holding a `μ` could not be written at all. On
  price-parser every attempt of every run then reported "the module could not
  be imported", and the coding agent spent its attempts on a file it may not
  touch. Task files and the run's logs and reports are now read and written
  as UTF-8 too, and each generated file is read back and compiled after it is
  written.
- **A refused test draft is retried with the reason.** A generated test file
  that was not valid Python, or had no tests, was regenerated with a new seed
  and nothing else; inflect's run ended after three such files. The retry is
  now told what was wrong with its own draft, which says nothing of the code
  under test.
- **`--score` stops each faulted suite at its first failing test.** One
  failure is enough to count a fault caught. packaging's suite runs for two
  minutes, and a fault that broke its `Version` class failed thousands of
  tests before the run ended: a sample estimated at 24 minutes ran past an
  hour. No score changes, since the verdict reads only pass or fail.
- **The spec agent follows a README that is a symbolic link.** A Windows
  checkout without symlink support writes the link as a file holding only
  its target's path, so tenacity's README read as "doc/source/index.rst" and
  nothing was drafted.
- **A drafted answer calling another function than its quote is marked
  `CHECK`.** python-slugify's README example `slugify(...) == 'one-two-four'`
  was quoted word for word and given to `smart_truncate`, whose separator is a
  space; the quote check passed it. The task file now says which function the
  quote's example calls, beside the answer.
- **The notes beside each answer in a task file say what to do.** "Answer
  below drafted by qikly from your README or docstrings: ... Keep it, or change
  it", and for a guess, "CHECK: your docs don't say. The answer below is
  qikly's guess from what the module is for. Read it before you run." A
  numbered option that needs a value now reads `write "1: <the value>"; today
  rate 99 returns 1.0`. The old wording assumed you knew what a spec agent was.
- **The spec agent's questions are better aimed.** Each answer must use the
  input its question is about (asked whether inputs that differ by
  surrounding spaces are the same, it had answered with an input with none),
  and a question about a default names its parameter, on a one-line `def`
  too.
- **A drafted requirements line that gives away a criterion is not used.** The
  coding agent reads that line, and the spec agent sees every question, so it
  could write an answer into it. Checked with the measure `--validate` uses,
  and for any call a criterion makes; `--scaffold` says so and leaves the
  line for you.
- **A quote has to say something to count as documentation.** At least four
  words, two in every piece an ellipsis joins, and from the README or a
  public docstring, not a signature: "slug" and `def f(x, strict=False):`
  both passed. An answer whose quoted example gives another result, or which
  the agent itself flagged, is marked `CHECK` in the file as well as on
  screen. The documentation minimum counts only docstrings the agent is shown.
- **Numbered options keep their spaces.** An option for padded output was
  written squeezed, so `keep` saved a criterion the code does not meet. Every
  character YAML reads as a line break (a lone carriage return, U+0085,
  U+2028, U+2029) is now escaped in criteria, where one split a criterion and
  shifted every later one.
- **`--take-tests` names the right criterion** for a failing test when an
  earlier criterion spans several lines or ends in a backslash.
- **A dataclass is described by its fields**, `Point(x, y)` rather than
  `Point()`, and a signature holding a double quote no longer makes invalid
  task YAML.
- **A README that is a one-line link is followed only to documentation inside
  the project**, never to a source file or outside it.
- **A syntax error in a project's tests is reported as one**, with the Python
  version offered as the second explanation, not the first.
- **A drafted answer that changes its quoted example is marked `CHECK`.** When
  the quote shows a call and the answer calls the same function with other
  arguments, the expected result is the agent's, not the documentation's:
  price-parser's docstring showed `parse_number("12,34")` and the answer asked
  about `"12€34"`, and tabulate's README showed `"colon_grid"` and the answer
  asked for `"plain"` and wrote its own table.
- **A drafted criterion keeps its spaces.** Runs of spaces were squeezed to one,
  as in prose, which rewrote any expected output aligned with spaces, such as
  a tabulate table. A line break in a criterion is written as a visible `\n`.
- **`--scaffold` accepts a module made only of classes.** iniconfig and
  bidict were refused for having "no public top level functions", after
  `--score` had raised questions about them. A public class is now part of
  the interface as its constructor, `Name(args)`, and its public methods,
  `Name.method(args)`: `self` and `cls` dropped, as are `@overload` stubs,
  other dunders and arguments starting with an underscore. A property is
  listed as `Name.attr`, and a constructor inherited from a base class as
  `Name(...)`. With only classes, the guessed entrypoint is the class named
  as the module, else the one with the most methods. Questions about a
  method now name its class, `IniConfig.parse` rather than `parse`, in the
  task file and for the spec agent. A module of private helpers only is
  still refused, and the reason now names the module that imports it.
- **`--scaffold` on a large module no longer takes minutes.** Where faults can be
  planted was worked out again for every question: on tabulate's 3,000 lines
  the step took 15 minutes with nothing on screen. It is now worked out once
  per file (38 seconds), and running the code beside the questions stops
  after 60 seconds, writing the rest without numbered options and saying so.

## 0.6.0

> Three steps on one path: --score, --scaffold and --tasks, answered by number

### Changed
- **Three steps, each taking the same module or folder:** `qikly --score
  my_module.py` scores your tests (`--score-code` still works), `qikly
  --scaffold my_module.py` writes the task file with the score's questions in
  it to answer, and `qikly --tasks my_module.py` runs it. `--validate`,
  `--explain` and `--take-tests` take the same path, so nobody has to learn
  that `my_module.py`'s task is called `MY_MODULE_VERIFY`; task ids still
  work as before.
- **`--scaffold` leaves only the questions to answer**, for code you already
  have. Everything it can read from the code is filled in: the task name,
  the description, the interface without a TODO per function, the
  entrypoint. `requirements` starts as the module's docstring or a line to
  keep what the code does, marked `TODO: MODIFY THIS:` for you to replace in
  your own words, which `--validate` reminds you of. Left in place, the line
  goes to the agents without the mark. Each section sits under
  a dividing line with a short note on what it is for, with an example of
  the answer for `requirements` and `acceptance_criteria`, and the seed, the file under test, comes first. A module inside a
  package is seeded as its whole top-level package and named by its dotted
  path (`acme.scoring`), so a relative import such as `from .util import
  clamp` works in qikly's copy.
- **Each question in the task file says what your code does there now**,
  found by running it in a separate process in an empty folder, and its TODO
  names the call: `TODO: what apply_discount(100, 100) should do`. A
  boundary is only ever run on either side of the value in question, never
  at it: "raise ValueError, as rate 101 does now" and "return a value, as
  rate 99 does now (it returns 1.0)". Other questions show what the code
  returns now and what the changed code would, labelled. The values come in
  an order fixed by the values, not with "as your code does now" first, and
  a function qikly sees reading or writing files is never run; the code runs
  in an empty folder, so only an absolute path it builds itself could reach
  your files. Questions about the
  same call with the same values are asked once. Those lines start with
  `#?`, so neither agent reads them.
- **Answer a question with its number.** Each option qikly found is
  numbered with the criterion it becomes, and a TODO line can be answered
  `2`, `1: 0.0` for an option that asks for a value, `keep` for the option
  that is what the code does now, or a sentence, with or without quotes.
  Both agents and `--validate` read the answer as the full criterion, the
  file keeps what you typed, and `--validate` prints each short answer as
  the criterion it becomes and stops on a number that names no option.
- **A criterion left as TODO is skipped**, not sent to test generation or
  any other model call as written: one that starts with `TODO`, followed by
  a colon, a space or nothing. A TODO inside a one-line list, `[...]`, or
  on an anchored item is left as written, since removing it would break the
  file. `--validate` counts with the same rule, says
  how many are answered and that a run skips the rest, and `--validate` and
  `--tasks` both stop a file with none answered before a paid run.
- **`--scaffold` fills the data file with the values your tests already call
  the code with**, so it is never only a header, and says to add any your
  answers name.
- **`--scaffold` takes a folder**: one task file per module that the
  folder's last `--score` asked about. With no score yet, it says to score
  the folder first and names a module to scaffold instead. A package's
  `__init__.py` is named for the package, and a second module of the same
  name in another folder gets its folder's name too (`SUB_UTIL_VERIFY`),
  never another module's task file. Each task file names its module on its
  first line, which is how a path finds it, `--task-id` tasks included.
- **A run of a task about your own code ends with the step after it**,
  `qikly --take-tests my_module.py`, which runs the new tests on your code.
- **`--score` plants every fault it can**, up to 60 in one module or 150 in a
  folder, and a sample only when the suite is slow, where it used to plant a
  sample of 12. The demo module is now scored 10 of 13 missed where it was 9
  of 12.
- **`--score` finds your tests when you do not name them**: the `test_*.py`
  and `*_test.py` files that import the code, searched from the project
  root, and it says which it used. `--score-tests` still names them, and is
  still needed with nothing to break.
- **`--score` and `--score-suite` lead with what was missed:** "5 of 12
  planted faults missed (42%), 7 caught" rather than "7 of 12 caught". The
  misses are the finding, and a caught count read as a pass mark. Scripts
  that parsed the old line need the new form.
- **The saved report gives both counts on their own lines**, caught then
  missed, and numbers the misses, the questions and the catches. The note
  that a score is a floor rather than a verdict moved to the end, after the
  lists it qualifies.
- **`--scaffold`'s next steps name each file in full** and put the free check
  before the paid run.
- **A run that passes says where the new tests are**, that they add to the
  ones you have, and that `qikly --score-suite --tasks <TASK>` shows how many
  planted faults they catch.

### Added
- **`qikly --take-tests my_module.py`: tests you can take home.** The tests a
  run wrote import qikly's copy of your code; this copies each stage's files
  into `qikly_generated/<task>/<stage>/` beside your tests, keeping their
  names, rewrites every import of qikly's copy to yours, writes a
  `conftest.py` that makes your code importable from wherever it lives, and
  runs them on your code. Failures are classified from pytest's own XML: tests
  written from your criteria, to compare with each criterion; tests no
  criterion is behind, the test writer's own reading, to check; calls to a
  helper only qikly's copy has; copies that could not import your module; and
  files that could not be collected. It never says to apply qikly's change. A
  file it did not write is never overwritten, a rerun removes its own stale
  copies, the folder is remembered, and `outputs/conftest.py` keeps a plain
  `pytest` from running qikly's own copies as well.
- **`--score` asks a question about every fault your tests missed, and
  `--scaffold` puts the questions where the answers belong.** The report ends
  with a plain question for each miss, naming the file, line and function,
  and the comparison itself when it is the only one of its kind on the line,
  such as "your tests pass whether this is `rate > 100` or `rate >= 100`...
  what should happen at exactly `100`?". Misses that ask the same thing share
  one question. Question lines start with `#?` and are removed from
  everything either agent receives, wherever they end up in the file,
  because they quote the code; the answers are withheld from the coding
  agent like any criterion. A question whose line has since changed is
  dropped, and a newer score that asks nothing replaces an older one that
  did. Nothing guesses an answer and no model is called; the answers are
  yours, because tests read off the code can only agree with it.
- **Skill 0.3.7** walks an assistant through the three steps, and says the
  questions are the user's to answer, word for word, never its own.
- Two guided flows were built and shelved before release: one question at a
  time in the terminal, and a separate file of numbered answers. On real
  libraries only 1 question in 63 had choices to pick from, so the task file,
  answered in sentences, stays the one place answers live.

### Fixed
- **A failing test no answer is behind is never called a disagreement.**
  `--take-tests` told the user to apply qikly's change to code that was
  right, when the failing tests were the test writer's own misreading of the
  API. Such failures are now listed as tests to check before changing
  anything, and the run report says the same. A failure written from an
  answer is no longer called a disagreement either: the test can assert
  more than the answer said, and qikly's change to its copy, which on one
  library altered a documented default, is offered to read, not to apply.
- **Scoring no longer hangs on a fault that loops forever.** Each fault gets
  ten times the untouched suite's time, and at least a minute; one that runs
  past it is stopped and counted as caught, and the report says how many.
  cachetools' scoring had stopped for good on one.
- **A function defined under an `if` or `try` is not "missing".** Such a test
  was set aside as an import failure, which hid a real disagreement.
- **Two different checks in one function are two questions.** Grouping now
  also needs the same code on each line, not only the same question.
- **No anchor fault is skipped where it matters:** `.match(s, pos)` and a
  public module-level pattern keep the `^` fault; an escaped `\$` is no
  longer stripped into a pattern that does not compile.
- **Test calls are read only where the value is certain**: a name changed by
  `+=`, a loop, a `with`, a tuple unpacking or a later assignment is left
  out, and so is `indirect` parametrize. Rows in a table that also holds
  objects, such as `date(...)`, are read value by value, and a function
  imported through its package (`from isodate import parse_date`) is found.
- **`--score` on a folder with its tests inside** says to score one
  module, instead of refusing a `--score-tests` you never typed; tests on
  another drive no longer crash it, and the path it prints can be pasted.
- **`import os.path` no longer counts as importing a project's `path.py`.**
- **Smaller:** a timed sample is never bigger than the whole set; `__main__.py`
  is not a module to test; a package run from inside its own folder is told
  to run from the folder above.
- **No fault is planted by removing an anchor that changes nothing.** A `^`
  on a pattern only given to `match`, which anchors at the start already, and
  a `$` too for `fullmatch`. Those faults could never be caught, and counted
  as misses: validators' card module was scored 6 of 41 missed and is 1 of 36.
  Scores on code without such patterns do not change.
- **`--score` asks one question where the same gap repeats.** A table of 37
  rules missing the same anchor asked the same thing 37 times; it is now one
  question naming the other lines. Questions about public functions come
  first, private helpers last.
- **Values beside each question from parametrized tests**, including rows
  kept in a module-level table, annotated or not. Real suites pass inputs
  that way, and no concrete call was found for them.
- **A test that imports a name your module lacks is no longer a
  disagreement.** It failed before checking anything, and `--take-tests`
  said your code disagreed with a criterion it met. It is now listed apart.
- **A folder holding one module is scored as that module.**
- **Real libraries, found by running the three steps on python-slugify,
  inflection, tabulate, validators and humanize:**
  - a package's `__init__.py` is scored and asked about when it holds code;
    tabulate and inflection keep the whole library there, and it was skipped;
  - tests are found when they import the package by name (`import humanize`)
    or a module's functions from it (`from validators import card_number`),
    and a single module gets its own test files before the whole suite;
  - an input passed through a variable (`txt = "..."; slugify(txt)`) counts
    for the values beside a question, as a literal does;
  - the suite is timed once, the scoring time is said, and above five minutes
    `--score` offers a smaller sample of faults, or takes one without a terminal;
  - when a suite fails on the untouched code, `--score` shows what pytest
    said, such as a module generated at build time.
- **A run's log reads plainly.** Lines no longer carry the task id twice
  (`[TASK] [TASK] ...`), and three research-flavoured lines say what they mean:
  a seeded run "uses your own implementation ... so its results are not
  comparable with runs where qikly writes them", the git check says it
  "cannot show whether the acceptance criteria were written before the
  code", and the seed line says what the seed is for.
- **`--validate` no longer warns that a criterion written as a call restates
  the interface.** A signature qikly wrote, such as
  `delivery_days(country_code, express=False)`, shares every word with a
  criterion like `delivery_days('DE') returns 10`, and the warning told a
  first-time user they had handed over the answers.
- **Score percentages round instead of rounding down**, so "2 of 3 caught"
  reads 67% rather than 66%, and the report's caught and missed lines sum to
  100.
- **`--validate` warns about a data file with only its header line**, the
  state `--scaffold` leaves it in; skipping the rows used to pass silently.
- **Scoring qikly's generated suite against your own file now says what
  happened.** Those tests import qikly's copy of the code, so the file is
  never run, and the message blamed an installed package. It now names
  `qikly --score-suite --tasks <TASK>`.
- **`--score` no longer prints a request for feedback.** It came straight
  after the result, in project jargon, and read as part of it. The request is
  now a short, optional last section of the report, below the misses it asks
  about, and `QIKLY_NO_INVITE` is no longer needed.
- **A `--score-tests` path that does not exist now says where the tests are.**
  With `test_pricing.py` beside `pricing.py` and `--score-tests tests/` typed
  as the docs show, the message was only `no suite at ...\tests`. It now names
  the test files it finds beside the code and the flag that would work, for
  example `try --score-tests test_pricing.py`.
- **`--criteria-from --task-id` on a freshly scaffolded task wrote invalid
  YAML.** `--scaffold`'s placeholder criterion wraps onto a second line, and
  only its first line was removed, so the second was left behind as a stray
  scalar and every later command reported the task file as unparseable. The
  documented sequence, scaffold and then import criteria, failed on every
  scaffolded task. The whole placeholder block is now removed.
- **A task file with a non-ASCII character could not be read on Windows.**
  The prompt builder opened it without an encoding, so Windows read it as
  cp1252, and one accented letter stopped `--explain` and the run while
  `--validate`, which reads UTF-8, said nothing. Task files are now read as
  UTF-8, and a file saved in the old local encoding is still read.
- **`--scaffold` on a file whose name is not a Python name wrote a task no
  test could import.** `my-calc.py` gave `module: "...MY_CALC_VERIFY.my-calc"`.
  The module path now uses an importable name (`my_calc`), and a run copies
  the seeded file in under that name and says so. Your own file keeps its
  name.

## 0.5.9

> Fix: --score-code results from earlier versions could be wrong; re-measure them

### Fixed
- **`--score-code` and `--score-suite` could print a wrong score, in either
  direction, on any project.** Each planted fault rewrites a file, and many
  rewrites, such as `==` to `!=`, leave it the same size. Python reuses a
  cached .pyc when a file's size and whole-second modification time match,
  so two such faults written within one second ran the first one's bytecode,
  and the second was given the first one's verdict. The same suite scored 2,
  3 or 4 of 8 depending on timing, including with a fixed `--score-seed`;
  with the fix, ten runs of it score 3 of 8 every time. Every `__pycache__`
  in the workspace is now deleted before each suite run, so no run can read
  a cache an earlier one wrote.
  **Scores printed by earlier versions should be re-measured before they are
  quoted.**
- **A score is refused when the suite never ran the code being scored.**
  When the suite imported an installed copy of the package rather than the
  workspace copy, every planted fault ran against untouched code and the
  score read near 0%. That happened with a `src/` layout and an editable
  install, a plain `pip install .`, a namespace package, and a suite living
  inside its own package. The suite is now run once with a marker in each
  scored file and with the files it loaded recorded. A scored file counts as
  never run when its marker did not fire, or when the suite loaded the
  original or an identical copy of it instead, and the score is refused when
  that is true of every scored file. Files the suite never ran are named in
  the report. When the check itself cannot complete, the report says so above
  the score, and a run in which nothing was caught is refused.
- **A suite inside the code directory is no longer mutated itself.** Its
  broken tests were counted as faults caught.

### Added
- **`--compare-prompts TASK`** groups a task's run summaries by the prompts
  that produced them and compares the arms, without a model call. `--repeats
  N` runs N more of each arm first, alternating. It refuses to compare arms
  with fewer than three runs, arms that converged differently, or arms that
  differ in model or settings, and it judges noise by the interquartile range.
  To make that possible, a run summary now records which prompts were
  overridden and a digest of each (schema 7), and `QIKLY_PROMPT_OVERRIDES=0`
  makes one process use the shipped prompts while overrides stay on disk.
- **`--install-mcp cursor`** writes `.cursor/mcp.json`, and a bare
  `--install-mcp` now writes it alongside the Claude Code and VS Code files.
  The file is checked; Cursor loading it has not been, which `docs/mcp.md`
  says.
- **Skill 0.3.6.** The Skill now also sits at `.claude/skills/qikly/SKILL.md`,
  the path Skill directories crawl, and its mutation-score caution no longer
  quotes a count measured before the bytecode fix.

### Changed
- **The landing page says what qikly is for**, functional tests for backend
  Python, and what it does not test: interfaces, performance, load, security
  or other non-functional properties. It is about a third of its former
  length; the command table moved to `TASK_FILE_REFERENCE.md`.
- **A failing test was described as returning only its error text**, on the
  landing page and in `docs/FINDINGS.md`. The coding agent also sees the
  failing test's source, and both now say so.
- **`docs/FINDINGS.md` is published**, which the README already linked to,
  with the pricing example re-measured on the fixed scorer: 3 of 8, where it
  had said 4 of 8.

## 0.5.8

> The registry listing publishes itself, and a task named for code you already have says so when there is none

### Added
- **`--validate` warns when a `_VERIFY` task has nothing seeded.** The suffix
  means "test the code I already have", and `seed.implementation` is what
  makes that true. Without it a run writes a fresh implementation and tests
  that, which passes, so a green suite reads as a statement about your module
  when it describes code qikly wrote a minute earlier. Such a task used to
  validate clean with no warnings at all. It is a warning rather than an
  error, because generating from the requirements is a legitimate job and the
  name is the only thing suggesting otherwise.

### Changed
- **The MCP registry listing is published by the release workflow, with no
  human in it.** Publishing needed an interactive device login, so nothing in
  CI did it or could. It was missed in 0.5.5 and 0.5.6, leaving the listing
  two versions behind, and on 0.5.7 the login itself failed repeatedly and the
  listing stayed behind again. A new `mcp-registry` job authenticates with a
  GitHub OIDC token instead, checks `server.json` against the tag, and
  publishes after the PyPI upload. The listing installs by pin, so a stale
  entry hands people old software rather than merely looking out of date.

  **The grant is per account, not per repository.** The registry reads
  `repository_owner` from the token and grants `io.github.<owner>/*`, which is
  wider than the PyPI publisher above it. That is written in the workflow
  beside the permission rather than left to be discovered.

- **`release_check` fails on the cheap things first**, so a wrong version or a
  dirty tree is reported in about a second rather than after a four minute
  suite. Nothing is skipped and nothing short-circuits; only the order
  changed.

- **The printed release steps can be pasted on Windows.** They are run line by
  line in PowerShell, which carries on past an error, and the "wait for CI"
  lines were prose at the same indent as the commands. Pasting the block ran
  straight past the wait into `git tag`, which is how 0.5.5 published over two
  red Windows legs. The tag commands now sit under their own heading, and the
  manual registry steps are gone, because following them now races the job
  above and whichever publishes second fails on a duplicate version.

### Fixed
- **A malformed `seed:` ended `--validate` with a traceback.** `seed:` written
  as a string or a list, rather than a mapping, raised `AttributeError` out of
  the new `_VERIFY` check, and nothing caught it, so one bad task killed the
  whole command instead of being named by it. It now reports the same message
  the orchestrator raises at load time. Found by an audit before the tag, so
  no release carried it.

## 0.5.7

> A question asked at the one moment a user has just learned something, and the Skill's central rule moved to where an agent will meet it

### Added
- **`--score-code ... --score-tests ...` now asks for the faults your tests did not notice**, and
  only when there were some. The generated suites are measured against what
  real suites miss, and there is no public corpus of that, so it is the one
  thing nobody outside this project can supply any other way. It is silent
  when the suite caught everything, because an invitation printed after good
  news is an advertisement, and `QIKLY_NO_INVITE=1` turns it off. This is the
  second place in the tool that asks a user for anything, and the first that
  does it when they have something to say.

### Changed
- **The Skill states its central rule where an agent will actually meet it.**
  Asked for tests with no specification, an agent read `SKILL.md` from the
  middle, never reached the routing instruction in the second section, and
  wrote a suite whose expected values it had obtained by executing the module.
  The rule was not missing, so more rules were not the answer: it is now a
  blockquote above everything, and restated in full at the head of the
  free-checks table, naming the four things that look settled and are not.
  Whether a threshold is inclusive, whether the discount applies before or
  after tax, where a floor lands, which way a half-cent rounds: an
  implementation answers all four and none of those answers is a
  specification.

  **Recorded as an improvement rather than a fix**, because it could not be
  shown to work. Eight benches, including controls carrying the previous
  Skill, did not separate the two versions: a capable model avoids this
  unaided, and under time pressure a weaker one declines to open the file at
  all, which no wording inside it can reach. The measurements are in the
  research log, including the description rewrite that also changed nothing,
  so neither is retried as though it were new.

### Fixed
- **A Skill version that no longer moves when the instructions do.** The
  number is bumped by hand, in a file edited for reasons unrelated to
  releasing. A pinned hash of the body now fails the suite when the text
  changes without it, and `release_check` prints which Skill a release
  carries, so "0.5.7 ships Skill 0.3.2" is stated on the day rather than
  discovered later.

## 0.5.6

> The `patch` a machine happens to have is now checked for being new enough, not just for being GNU

### Fixed
- **An old `patch` on PATH aborted on every repair inside a package, and
  nothing said why.** GNU patch 2.5.9 fails an internal assertion when a hunk
  writes into a subdirectory, which is what a package-seeded implementation is
  made of. It is from 2002, and Strawberry Perl, the usual Perl distribution
  for Windows, installs it ahead of Git's copy on PATH. The existing guard
  only asks whether a `patch` is GNU, which this one is: it takes `--fuzz` and
  `--dry-run` without complaint and then dies with a dialog naming a line in
  patch's own C source, so a Windows user saw every FIX fail for a reason no
  message connected to the binary they never chose. qikly now asks each
  candidate for its version and steps over anything below 2.7, which finds the
  current GNU patch that Git for Windows ships under `usr\bin` even when
  another one comes first. A `patch` whose version cannot be read is still
  used, so nothing that works today stops working. The version is a
  preference rather than a veto: where no candidate is new enough, the first
  is still used, because an older `patch` refuses these flags outright and
  says so, and on macOS without `gpatch` that is Apple's own. The one refusal
  is a `patch` between 2.5 and 2.7, which accepts the flags and then aborts;
  there the error names each binary, its version, and the fix for the
  platform, since nothing else would connect the crash to the cause. Found on
  GitHub's own Windows runners, which preinstall Strawberry Perl.

## 0.5.5

> A Skill for GitHub Copilot, an implementation that can be a whole package, and a fault outside one that says so instead of being worked around

### Added
- **`qikly --install-skill copilot`.** GitHub Copilot reads none of the four
  skill directories, so every VS Code user working in Copilot rather than in
  an agent CLI had no way in except the MCP server. It reads instruction files
  out of `.github/instructions/`, so this writes the Skill folder there and a
  `qikly.instructions.md` beside it, which is the file Copilot actually opens.
  Copying the folder alone would have put files on disk that nothing ever
  reads. `--install-skill auto` picks it up when a project already has
  `.github/instructions/` or a `copilot-instructions.md`, and not merely
  because it has a `.github/`, which almost every repository does.
- **`seed.implementation` pointing at a directory now seeds a package.** It is
  copied in under its own name and the task's code directory goes on the path
  for the test run, so `from mypkg.money import to_cents`, the way most real
  packages refer to themselves, resolves exactly as it does in your own tree.
  Every module in the package is visible to the coding agent, every one can be
  repaired, and a single patch may change several at once. `interface.module`
  becomes the real import path, `mypkg.pricing`. Before this a directory seed
  was flattened, which dropped the package's name and broke every
  self-referencing import inside it, so this is the shape that makes an
  implementation of more than one file work at all. A file seed and an
  unseeded run are untouched: they get no import root and an unmodified
  environment. `docs/TASK_FILE_REFERENCE.md` has the limits, and the full
  matrix of import shapes, including the ones that do not work, is pinned in
  `tests/test_multi_module_seed.py`.
- **A run says when a fault is somewhere it may not write.** A task owns one
  directory. Until now a defect in a helper module outside it was found by the
  tests and silently unfixable, so the run either stopped with a generic
  "exceeded 10 attempts" or, worse, changed a module it did own to work around
  a defect still sitting there. Three messages replace that: the imports it
  cannot repair are named at the start, a stall names the file rather than the
  count, and **a run that goes green after a failure was traced into such a
  file says so**, because that green may be a workaround. Nothing here stops,
  shortens or alters a run; a project with shared helpers is normal and the
  guard only speaks up.

### Fixed
- **A package-seeded implementation was shadowed by the user's own copy of it,
  so the tests never ran the code the agent was repairing.** `python -m pytest`
  puts the working directory at the front of `sys.path`, ahead of anything
  `PYTHONPATH` adds, and the working directory is the project root where the
  original package sits. The suite imported that, every patch applied cleanly,
  and no test outcome ever changed. A pytest plugin loaded only for a
  package-seeded run now puts the task's own directory first. Nothing is
  written into your tests directory, so a `seed.tests` `conftest.py` of your
  own cannot be touched by it.
- **A diff naming a file that does not exist is now matched, by unique path
  suffix, against the files that do.** Small models drop a directory from a
  path they were asked to copy, and a package gives them one more to drop:
  every patch in a run came back with the task's own directory missing and all
  ten were rejected. The same repair runs when a FIX names such a path, which
  previously skipped the file in silence and left PATCH generation with no code
  in its prompt at all. Only ever reached from the state where the patch was
  about to be discarded, so a diff whose paths resolve is untouched.
- **The `# FILE:` headers the coding agent copies into its diffs mixed `\` and
  `/` on Windows.** Forward slashes throughout now, which is the convention
  diffs use anyway.
- **`--install-skill copilot` destroyed a file somebody else had written.**
  The Copilot target writes two things, the Skill folder and the pointer file
  Copilot opens, and only the folder was covered by the promise this module
  makes about not overwriting. An existing
  `.github/instructions/qikly.instructions.md` was replaced by a bare
  `open(path, "w")`: no `--force`, no backup, no message. That directory is
  one people write their own instruction files into. The pointer is now moved
  to a timestamped copy first, and the install says where it went.
- **A blocked pointer left the Skill folder on disk and reported that nothing
  was written.** Something that is not a file sitting at the pointer's path
  raised after `copytree` had already run, so the state was partial and the
  message said total failure, and every re-run then said "already exists".
  It is found before anything is copied and named in the message.
- **A Copilot folder with no pointer beside it reported as fine.** Copilot
  reads the pointer, so that install cannot load, and "already exists, so
  nothing was changed" was true of the folder and false of the installation.
  The missing pointer is now written and said so.
- **`--score-suite` scored nothing for an implementation of more than one
  file.** It listed one directory level, so a package's modules were invisible
  to it and the report read exactly like a trivial implementation rather than
  like a failure. It now walks the tree, which is what the coding agent's own
  view of the code has always done.
- **A `seed.implementation` resolving to `..` installed outside the task's own
  directory**, into the one every task shares, and the copy then recursed into
  what it had just written. Refused now, with a message naming the fix. A
  package whose name is also a standard-library module's is refused for the
  same reason: seeding a `json/` would shadow the real one for everything the
  run imports.

### Changed
- **The Skill now sets the model rather than only warning about it** (Skill
  0.3.1). Before the first paid command it sets `LLM_MODEL=claude-haiku-4-5`
  when `ANTHROPIC_API_KEY` is the key in play, and says so. That is the only
  provider whose default thinks before every answer, and a first run that
  takes twenty minutes gets blamed on qikly rather than on the key that
  happened to be set. A model chosen deliberately is left alone.
- **The demo's folder is named `demo/throwaway_<timestamp>/`.** The timestamp
  alone said when, not what, and somebody who has just watched the demo work
  is standing in something that looks exactly like a working project. The
  guard that refuses `--init`, `--example` and `--demo` inside one still
  recognises folders made by earlier versions.
- **What `--install-skill` prints, in four ways.** "No agent directory here
  yet" read as "your agent is not supported" to somebody sitting in one; it
  now says nothing here says which agent you use. The alternatives for Cursor
  and Copilot moved below the result, because advice about tools you do not
  use is a strange thing to read before finding out what happened. Copilot
  "reads neither" became "reads none of these", there being more than two. And
  it now says what to do when the agent does not pick it up: name it once, and
  it is usually found on its own next time, because the listing is ranked by
  how often each skill has been used and one never invoked sorts below every
  one that has.
- **A suite score now says what it cannot tell you**, under the number: it
  reports how much of the code that is there your tests would notice being
  changed, and nothing about a rule nobody implemented, because there is
  nothing there to break. A seventeen-test suite caught 8 of 8 planted faults
  in a real session while a suite written from the specification found four
  genuine bugs in the same file. The Skill says the same to an agent before it
  hands somebody a percentage.

---
- The README test badge floor moves to **1,700+ tests**. It is a floor rather
  than a count, so it is deliberately behind what the suite actually runs.

## 0.5.4

> Score a suite qikly did not write, and say which qikly, when, and where it is standing

### Added
- **`qikly --install-skill` now installs where your project says your agent
  is.** It wrote `.claude/skills/` and nothing else, so somebody working in
  Cursor got a directory their editor does not read, no error, and no hint
  that three other conventions existed. It now looks for `.claude/`,
  `.agents/`, `.cursor/` and `.gemini/`, writes to whichever are there, says
  which it chose, and falls back to Claude Code's path plus the cross-agent
  one when a project shows no sign either way. Never both Gemini paths at
  once, which is what makes Gemini CLI warn about every skill overriding
  itself.
- **`qikly --score-code PATH --score-tests PATH` scores a suite qikly did not
  write.** It needed a task file and a converged run, which is the least likely
  thing a newcomer has: everyone has a suite before they have anything else.
  Point it at code and tests you already have and it plants faults and reports
  what your tests would not have noticed. Free, no model call, nothing of yours
  modified, and the report is written beside your code rather than into qikly's
  project. Found by watching an agent that had read `--help`, could not use the
  flag, and wrote its own mutation harness instead.
- **Every command that does work now opens with a stamp**: the version, the
  date and time, and the directory it was run in. A user reports a problem by
  sending a photograph of their terminal, and until now 0.4.6 and 0.5.3 printed
  identically, so the first reply was always a round trip asking which version.
  `--validate --json` is unchanged, because that output is parsed.
- **It says when the project root is somewhere else.** qikly moves to a
  resolved project root at startup, so a command run in one directory can
  operate on files in another, and nothing said so. That has now caused a sweep
  that wrote into the wrong tree, a test that scored the wrong project, and a
  first-time user who could not find files the tool had just reported creating.
- **`--init`, `--example` and `--demo` refuse to run inside `demo/<timestamp>/`**
  and say where to go instead. The demo runs there so it touches nothing of
  yours, which also means everything in it is thrown away; someone who has just
  watched it work is standing in something that looks exactly like a working
  project. Reported by a first-time user.

### Changed
- **The agent Skill now says what to do when there is no specification**, which
  is how the request almost always arrives. Asked to write tests for a module,
  an agent was writing them from the code and explaining the limitation
  afterwards, which is the failure the tool exists to prevent, done in the
  right order of honesty and the wrong order of work. It now declines to open
  with tests, offers `--score-code` for a suite that exists and `--scaffold`
  for one that should, and if the user still wants tests now, names every line
  of the implementation it had to treat as correct.
- **And says to ask economically.** The first version of that change produced
  four modal questions for a ten-line module, which is how you lose somebody.
  The decisions cannot be skipped, so the cost comes out of the shape: propose
  a complete draft of the assumptions and invite corrections, rather than
  asking one at a time, and only raise a decision the tests actually turn on.
- **The missing-key error says where to get one.** It named what was absent and
  nothing about how to fix it, so the answer lived only on a page the reader
  had already left.

### Fixed
- **Two identical rows in a suite-score report now say which line each is on.**
  A module with two `100`s in it produced two rows reading `int 100 -> 101`,
  indistinguishable, and a reader handed that report cannot tell which is the
  bound and which the divisor. Two rows that look the same look like a bug in
  the tool, which is the worst thing a report you give to somebody else's team
  can do.
- **`--score-code` refused a Python file with a byte-order mark**, which is
  normal on Windows: PowerShell's `Set-Content -Encoding utf8` writes one, as
  did older Notepad, and Python itself runs such a file happily. Read as plain
  utf-8 the mark arrives as `U+FEFF` on line one and the parse fails.
  `--scaffold` has read these correctly for months, with a comment explaining
  why; the new reader did not.
- **`tools/release_check.py` reported the Skill missing** when run from
  anywhere but the repository root. One check used a bare relative path where
  every other resolves against the repository, so a release could fail for a
  reason that was not true.
- **An installed Skill never updated itself and nothing said so.** `pip install
  --upgrade qikly` replaces the package and cannot touch a folder copied into
  your project, so an upgrade left you following instructions that name a
  different set of commands. Any qikly command now says when the Skill it finds
  in the directory you are standing in is older than the one it ships, and what
  to run about it. Silent when it is current.
- **`--init` and `--example` now say so before filling your home directory.**
  A first-time user ran `--example` in his home folder and finished with
  `inputs_private/`, `outputs/`, a module and a `demo/` tree sitting beside
  Documents, Downloads and Dropbox, then could not tell which of two
  identical-looking trees was his project. Warned rather than refused, since
  nothing there overwrites anything.
- **The upgrade notice stopped repeating itself after instant commands.** It
  prints once at the start and again at the end, because a run takes minutes
  and the first line scrolls away. On `--validate`, which returns in under a
  second, that put the same sentence twice in a four-line output.
- **Upgrading left you with the previous release's Skill, silently.**
  `pip install --upgrade qikly` replaces the package and cannot touch a Skill
  already copied into your project, so an upgrade left you following
  instructions that name a different set of commands. `--install-skill` said
  "already exists, nothing was changed" whether your copy was identical or
  three releases behind. It now says when yours is older and what to do.
- **`qikly --by week` on its own started a real, billed run**, the fourth flag
  with this defect. It was left out of the guard on purpose, because it carried
  an argparse default and a value the user typed was indistinguishable from the
  one argparse supplied. That reasoning was right about the symptom and wrong
  about the fix: the default now lives in the handler and the flag is guarded
  like every other. The test written to catch this class missed it, because it
  probed every value-taking option with the string "x" and argparse rejects
  that before the code under test is reached. It now probes with a value each
  option accepts.
- **`qikly --json` on its own started a real, billed run**, the third flag with
  this defect and the one three separate audits walked past. `--html` has had
  this check since it shipped; `--json` sits beside it and never did.
- **A directory link that loops back on itself hung the workspace copy** and
  produced a wall of nested OS errors. The cycle guard added for this covered
  the file count and not the copy, which protects nothing. It now refuses, and
  names the link.
- **`qikly --artifacts-url ...` on its own started a real, billed run**, the
  same unguarded fallthrough as the one below, in the sibling flag nobody
  thought to check. Found by auditing the fix for the first one.
- **`qikly --score-mutants 5` on its own started a real, billed run.** Neither
  `--score-mutants` nor `--score-seed` triggers the scoring path by itself, and
  neither was listed in the guard that refuses an option with nothing to attach
  to, so control fell through to the ordinary run. Found by an audit that
  reproduced it by accident and spent money doing so.
- **A demo directory made with `--demo-dir` was invisible to the guard** that
  stops you building a real project inside a throwaway copy. That guard matched
  on the path's shape, and `--demo-dir ./try-it` produces `try-it/<timestamp>/`
  with no `demo` component anywhere, which is the combination the help text
  itself recommends. Every demo directory now carries a marker file saying what
  it is.
- **The saved report still told you to converge a run you never started.** The
  console message was made mode-aware and the report file was not, and the
  report is the artefact people keep and paste into a pull request.
- **`--install-skill gemini` implied that path had been watched loading.** It
  has not: Gemini CLI also reads `.agents/skills/`, and that is the one that
  was observed. The message now names what was tested per path rather than per
  tool.
- **The demo marker had no way out.** A kept demo folder blocked `--init`,
  `--example` and `--demo` for every directory beneath it, with a message that
  never named the hidden file responsible. The refusal now says how to undo it,
  and a marker that cannot be written says so rather than failing silently.
- **A symlinked subdirectory slipped past the size ceiling** on the workspace
  copy: the count did not descend into it and the copy dereferenced it, so a
  project with a linked virtualenv was counted as a handful of files and then
  copied whole.
- **`--install-skill all` printed "That is the path all documents for skills"**,
  substituting the target name where an agent name belongs, and implying one
  path when it writes four.

## 0.5.3

> Two free checks that tell you what your tests are not measuring, and an agent Skill

### Added
- **`qikly --validate` now names the criteria your data cannot reach.** A
  criterion naming a value no input row holds produces a test that passes
  whatever the code does, and nothing said so. The check is free, makes no
  model call, and names the field and the command that drafts the missing
  rows. It is deliberately narrow: it reports only when a criterion names a
  field your data has, names a value for it, and that field holds none of
  them. Looser rules were measured against the thirteen bundled tasks first
  and each one drowned the real findings, at 49 and then 11 false reports out
  of 134 criteria. This one reports none of them, which is the right answer
  for fixtures audited for exactly this.

- **`qikly --score-suite` plants faults in your code and reports what your
  suite missed.** A suite that tests nothing passes everything, and a run
  cannot tell you the difference. This breaks the converged implementation in
  one known place at a time, re-runs the suite against each, and lists what
  went unnoticed. Free, because every fault is an edit to the syntax tree and
  no model is asked anything; slow, because each fault means running your
  suite again. It refuses to score a suite that already fails on untouched
  code, and it prints the reachability warning above the number, because a
  suite cannot catch a fault in behaviour no input row exercises.

- **An agent Skill, with `qikly --install-skill`.** A folder your coding agent
  reads: when to reach for qikly, which line of a specification is a decision
  the coder needs and which is a consequence to withhold, what a repeating
  identical patch means, and which commands cost nothing. It installs where
  Claude Code looks by default, and `--install-skill agents`, `cursor` or
  `gemini` write where those tools document their own. **A Skill is
  instructions and enforces nothing**: the withholding is enforced in qikly's
  code whether or not the Skill is installed, and the Skill says so itself.

- **A run says when it is waiting.** A model call printed nothing until it
  answered, which on a reasoning model is minutes of silence that looks
  exactly like a hang. After ten seconds it now says so, one line every
  fifteen. `QIKLY_NO_PROGRESS=1` turns it off.

### Fixed
- **`--score-suite` crashed on its first line**, reading an `args.seed` that no
  flag defined. Found by running the command rather than the function, which
  is now how the command line is tested: 25 free commands, each run for real,
  each asserted not to produce a traceback.
- **A NUL byte in any input file crashed `--validate` for every task in the
  run.** `csv.reader` raises outside the read that was guarded, and
  `--validate` is recommended as a pre-commit hook, so one misencoded export
  stopped it reporting on anything.
- **The README's test-count badge is now a floor rather than a count.** It
  claimed an exact number that only CI can observe, so every update was a
  guess below an invisible figure, and its own check had stopped running.

## 0.5.2

> The withheld criteria could reach the coding agent six more ways, all closed, and a run that stops when you stop it

### Fixed
- **Six further ways the acceptance criteria could reach the coding agent, all
  found by audit and all confirmed by running before being believed.** A YAML
  merge key (`<<:`) pulling criteria in from an anchor, which left the file
  entirely unstripped. An alias whose anchor lives under another key, so the
  reference went and the content stayed. Two `acceptance_criteria:` keys, where
  the parser takes the last and the strip removed the first. A second copy
  nested under an unrelated key. Criteria written as a mapping rather than a
  list, which the verification collected as nothing at all. And a requirement
  short enough to blind the check meant to exempt it.

  One cause behind all of them: `yaml.safe_load` decides what the criteria are,
  because it is what test generation reads, and every other idea of where they
  live is a second opinion that can differ. The strip now removes the span YAML
  itself assigns the key, then verifies by collecting every criterion the
  parser sees, at any depth and whatever shape holds it, parsing the handed-over
  text back, and comparing values to values with whitespace and Unicode
  normalised. **A file it cannot prove clean is refused rather than handed
  over**, naming the construction so its author can fix it. No bundled task,
  and no file the scaffolder writes, is affected.

- **Ctrl+C now stops the run it says it stopped.** `terminate()` reaches the
  task process and not the pytest it is blocked inside, so a test runner
  supervised by nobody kept writing to the iteration log after the console said
  "Stopped". The whole tree goes now, and the ordering is the fix: taken after
  the task exits, its children have been reparented and there is nothing left
  to walk from.

- **A generated test that reads a name before assigning it is regenerated
  rather than run.** `records = transform(records)` raises NameError every
  time, so the coding agent sees an identical failure each iteration with
  nothing to act on and spends its whole budget on a file whose problem is not
  in its code. Measured on the worked example: every failure in 50 runs was a
  test of this shape, and the check flags 4 files in 1426 real generated ones.

- **The repeated sweep only ever ran from a git clone**, so a sweep started
  from an installed copy failed once per task per repetition with no model
  call. Its own accounting is what caught it, refusing to quote a rate computed
  over zero runs.

### Changed
- **The update notice says how to upgrade.** `pip install qikly` on an existing
  install prints "Requirement already satisfied" and changes nothing, so a
  reader could follow the notice, type the obvious command, and stay where they
  were. It now names `pip install --upgrade qikly`.
- **An aggregate says when the runs it pooled were not the same experiment**,
  comparing the model, the provider, both budgets, the feedback settings, the
  version and the commit that produced each one, and saying when a field is
  missing from some of them rather than treating absent as agreeing.
- **`PRIVACY.md`** now names the Jira fetch and the `User-Agent` the version
  check sends.

### Measured
- **Convergence held while the bar was tightened**, which is the claim worth
  making: 80% of runs pass every integration and system test and 60% pass
  everything, over 130 runs on this release and 520 across 0.5.x, unchanged
  from the 967 runs measured before any of this hardening existed.

## 0.5.1

> The withheld section stops being found by a regex, a worked example that arrives worked, and a run that says why it is quiet

### Fixed
- **The acceptance criteria could reach the coding agent, twice over, and both
  routes are closed.** Two separate defects in the same strip, found a week
  apart, neither triggered by any bundled task:

  A comment written between two criteria ended the match, because the lookahead
  stopped at any line beginning with a non-space character and `#` is one.
  Every criterion below that comment was handed over word for word. Nobody had
  put a comment there, which is why nothing caught it.

  Then, with that fixed, a wrapped criterion did the same thing. A double
  quoted YAML scalar may continue on a line starting at column 0, so a long
  criterion wrapped without indenting its second line reads as one list item to
  YAML and as the end of the section to a lookahead for the next key.

  Both come from the same mistake, so the fix is to stop making it: the strip
  no longer re-derives where the section ends. `yaml.compose` returns the node
  tree with source offsets, the span YAML itself assigned to the key is cut out
  of the raw text, and the strip and `yaml.safe_load` now agree by
  construction. A task file that does not parse raises instead of falling back
  to something looser. This also fixes a quieter bug in the same lookahead,
  which silently deleted any top level key containing a dot.

- **`qikly --scaffold X --from-doc Y` wrote a task file that did not parse,**
  then died inside its own `yaml.safe_load`. Scaffold's placeholder criterion
  wraps, and the merge that replaces it matched only lines opening with a dash,
  so the wrapped half was stranded below the replacement. It is step 3 of the
  quick start, so it was reachable by following the documentation.

- **`--example` handed over two tasks,** its own and `--init`'s blank
  `MY_FIRST_TASK` starter, because it made the layout by calling `init_project`.
  One of them was documented nowhere, and a later bare `qikly` with no `--tasks`
  would have run both.

- **Ctrl+C during a run left the task processes running** and printing, so the
  console looked like it had ignored the interrupt. Reported from a Windows
  shell, where it is worst. It now waits for each process to actually go, kills
  anything still up after fifteen seconds, and names whatever survives instead
  of promising nothing more will be written: `terminate()` reaches the task
  process and not the pytest it is blocked on.

- **The repeated sweep only ever ran from a git clone.** `run_all` shelled out
  to `run.py` by bare relative path while its two sibling stages used `-m`, so
  a sweep started from an installed copy failed once per task per repetition,
  instantly, with no model call. The accounting is the only reason it did not
  read as a convergence collapse: every repetition reported 0 summaries of 13
  and the aggregate refused to quote a rate over 0 runs.

- **A generated test could call the function under test twice**, as in
  `transform(transform(rows))`, which hands a function its own output. No
  implementation satisfies that, so the run stalls with an identical failure
  every iteration and nothing to learn from. Test generation is now told to
  call the function under test once per scenario, and to feed one function's
  output to the next one rather than to itself.

### Changed
- **The `# Criteria: 2` markers no longer reach the coding agent.** Test
  generation writes them into each test's docstring for the reviewer and the
  coverage report, and pytest prints a failing test's whole docstring, so they
  went over too: how many criteria exist, which one was just failed, and across
  iterations a partial map of the bar. Unlike the prose around them they carry
  nothing a repair can use, which makes this the only one of the three channels
  that closes for free. `traceability_markers_visible: true` under `agent:`
  restores the old behaviour. The suite on disk keeps its markers.

  The other two channels stay open and are now written down in the README
  rather than implied. A failing test's docstring paraphrases its criterion and
  is load bearing for the repair, so it stays under `diagnostic_feedback`, off
  by default. Test names travel for passing tests as well, and closing that
  would cost the per-test statuses the reports are built from.

- **The worked example arrives finished.** `qikly --example` used to lay down
  task files with `TODO` in the two sections the agents read, while printing
  the paid `qikly --tasks` line as a next step and `--validate` warning but
  exiting 0. Both files now carry written requirements and criteria, every
  criterion names a boundary some row in the sample data reaches, and two tests
  hold it there.

- **`qikly --validate` and `qikly --explain` look at the rest of the handover,**
  not only at `requirements`. Everything in a task file except the criteria
  block goes to the coding agent, comments included, so a note explaining an
  answer is the answer. `--explain`'s verdict compares text, which reads wider
  than it is, and it now says so when a line restates a criterion without
  copying it. Read both as a prompt to look rather than as a guarantee: the
  measure is word overlap, and a paraphrase can score below the threshold.

- **The run says when every call will think.** Anthropic's default is
  `claude-sonnet-5` and the Messages API reasons whenever no thinking parameter
  is sent, which is what this project sends, so a demo that takes under a
  minute on the Gemini default has taken about sixteen on that one with nothing
  printed throughout. The banner now names the effective model and what it
  implies, a line follows any call over 45 seconds, and
  `docs/TROUBLESHOOTING.md#provider-defaults` has the table.

- **Integration tests are named after the seam they cross**,
  `test_<first>_to_<second>_<what>`, so a failure says where the pipeline came
  apart rather than only what was wrong.

- **CALC_TAX lost half its commentary.** It carried a tutorial that restated
  the quick start almost point for point, and comments are not stripped, so
  every FIX and PATCH prompt of every run paid to read it.

- **The worked example pins the shape of the record it produces.** Its
  specification named no output fields, so test generation invented
  `station_id`, `day`, `min_temp_c` and `mean_humidity_pct` from the prose and
  the coding agent had to arrive at the same four names from the same prose
  without seeing the tests. Nine times in ten they agreed. A field name is a
  decision somebody made rather than a consequence of one, so it belongs where
  both agents read it, which is where CALC_TAX has always put its own. Nothing
  withheld moved: the six criteria are unchanged.

- **The convergence figures were re-measured on this release**, over 390 runs:
  **80% [76-84] pass every integration and system test and 60% [55-65] pass
  everything**, the same 8 in 10 and 6 in 10 measured before the hardening
  above. The rate held while the bar was tightened, which is the claim worth
  making, rather than merely holding while things changed. Both sit inside the spread of the three August sweeps, so none of
  this moved convergence by anything a sample that size can detect, and the
  numbers held while the bar was tightened rather than loosened. They are
  reported beside the earlier sweeps rather than pooled with them, for the
  reason the new aggregate guard exists.

### Added
- **`qikly --propose-fixtures --tasks X`.** It was reachable only as `python -m
  qikly.orchestrator.tuning.propose_fixtures`, shelved with the scripts that
  measure this project, while it is a step in preparing your own task: it
  reports which acceptance criteria no row of your data reaches and proposes a
  row for each, and never edits your fixtures. One model call per task, and it
  reports usage like every other command that spends money.
- **`tools/release_check.py`**, which performs every check in
  `RELEASE_CHECKLIST.md` that a machine can perform. `--after` confirms the
  three places a release lands agree once the workflow finishes.
- **The README says where test data comes from:** invented by the test-writing
  agent for the unit and integration stages, yours for the system stage. The
  agent never sees your fixture data, which is why a criterion no row reaches
  is checked by an invented row and never on the path the code will take.

- **An aggregate says when the runs it pooled were not the same experiment.**
  Every run summary already recorded the model, the provider, the two budgets
  that decide how many attempts a task gets, the version, the commit and
  whether the tree was dirty, and nothing compared them. A sweep taken before a
  change and a sweep taken after it aggregated into one number with no sign it
  spanned two systems, which is the failure mode every withdrawn result in this
  project shares. Warnings rather than a refusal, printed to the terminal as
  well as rendered.

- **`PRIVACY.md`**, linked from the README and the landing page footer. A run
  sends your specification and the code under test to the model provider you
  configured, with your own key, from your machine; there is no qikly server to
  send anything else to; and the only other network call is the version check
  against two public indexes, which `QIKLY_NO_VERSION_CHECK=1` turns off. It
  also says, before installation rather than after, that if your code may not
  leave your network at all then this tool is not usable as it stands.

## 0.5.0

> A worked example that arrives finished rather than as a form to fill in, one flag to get it, and the criteria import that wrote a file it could not read back

### Added
- **`qikly --example`** copies a worked scaffold example into your
  project, at the paths its own task files name: `my_metrics.py` at the root,
  `MY_METRICS.yaml` and `MY_METRICS_VERIFY.yaml` in
  `inputs_private/config/tasks/`, and two sample CSVs in
  `inputs_private/data/MY_METRICS/`. Its `requirements` and
  `acceptance_criteria` are written in, so `qikly --validate --tasks
  MY_METRICS_VERIFY` reports it clean and `qikly --tasks MY_METRICS_VERIFY`
  runs it without you writing anything first. Never overwrites, so a second
  run keeps your edits.

  Filling those two sections in is the point rather than a convenience. They
  are the only part of a scaffolded task a person has to write, and while the
  example shipped with scaffold's `TODO` placeholders in them, the command
  printed the paid `qikly --tasks` line as a next step and `--validate` warned
  and exited 0, so the documented first run went out with a specification that
  read, literally, "TODO: describe what this module must do". The pair is now
  a worked example in both halves, and a test holds it to having nothing left
  to fill in.

  It makes the `inputs_private/` layout first, and no longer writes `--init`'s
  blank `MY_FIRST_TASK` starter alongside it, so the example is the only task
  in your project. Handing over two unrelated tasks, one of them documented
  nowhere, also meant a later bare `qikly` with no `--tasks` would have run
  both.

  The example files ship under `inputs_public/examples/`, laid out the way a
  real project is. They are deliberately not bundled tasks: a scaffolded pair
  ends in the `_VERIFY` suffix reserved for scaffolding, and shares one data
  folder where bundled ids map one to one. Until this flag existed there was
  no way to get them into a project at all, which the documentation did not
  admit.

- **`tools/release_check.py`**, which performs every check in
  `RELEASE_CHECKLIST.md` that a machine can perform, and refuses to pass on a
  failure that has actually happened to this project before. `--after`
  confirms the three places a release lands agree once the workflow finishes.

- **The demo says which build produced it, and separates its own housekeeping
  from the task's inputs.** `INPUTS` now opens with `Code version qikly X.Y.Z`,
  because a demo transcript outlives the session it came from and the version
  was otherwise only findable by grepping the console log. Where the demo
  writes, and the promise that nothing outside it is touched, moved into their
  own `DEMO FILES` block above `INPUTS`: that is a fact about the demo, not an
  input to the task, and it is the first thing a cautious reader looks for.

- **A modifier flag used on its own no longer starts a run.** `--fresh`,
  `--from-doc`, `--task-id`, `--force` and `--demo-dir` are each read inside
  their partner's dispatch branch, so alone they were never looked at and the
  chain fell through to a normal run: `qikly --fresh`, meaning `qikly --scaffold
  X --fresh` with the target forgotten, ran every task in the project and spent
  real money on a typo. Each now prints what it goes with and exits 2, the check
  `--html` has carried since it shipped. `--by` is deliberately exempt, since it
  has a default and cannot be told apart from the one argparse supplies.

### Fixed
- **`qikly --scaffold X --from-doc Y` wrote a task file that did not parse.**
  Scaffold's placeholder criterion wraps onto a second line, and the merge that
  puts a document's criteria in its place matched only lines opening with a
  dash, so the wrapped half was left stranded below the replacement block. The
  command printed its whole success message, wrote the broken file, and then
  died in the traceback of its own `yaml.safe_load`, exit 1. It is step 3 of
  the quick start, so it was reachable by following the documentation. The
  merge now takes the whole section, wrapped items and all, and a test runs it
  against real scaffold output rather than the hand written stand-in whose
  placeholder happened to fit on one line.

## 0.4.9

> Two new ceilings, a narrower failure channel you can opt into, one feature withdrawn, and documentation that now matches what the coding agent actually receives

### Added
- **`diagnostic_feedback: staged`**, under `agent:` in `settings.yaml`, and
  **off by default.** With it on, a failing stage starts the coding agent at
  pytest's `line` traceback, which gives the file, the line and the error but
  not the test's source or its docstring, and escalates to `short` and then to
  the full traceback only after a patch has applied cleanly and left the
  failure unchanged. Two such attempts reach the full traceback, so staged can
  cost extra iterations and cannot strand a run on too little information.
  Frames inside your own implementation are printed at every rung, so a
  `ValueError` raised in the module under test still names that file and line.

  Escalation is driven by two signals, not one. The first is a patch that
  applied cleanly and changed nothing. The second is simply how many attempts
  the stage has taken, added after an audit found the first signal blind in the
  two stall patterns this codebase already has names for: oscillation, where
  two tests disagree and each patch fixes one by breaking the other, and
  patches that repeatedly fail to apply. Both change the failure signature
  every iteration, so both reset the streak, and without the second signal they
  would have pinned the agent at the narrowest rung for a whole stage, which is
  the opposite of what either needs.

  Staged narrows ordinary stage failures only. The bootstrap attempt against an
  empty source tree and the regression re-checks always use the full traceback.

  It is off by default and will stay off until it is measured. Every
  convergence figure this project publishes was produced under the full
  traceback, and a ten-run comparison cannot separate a small change from
  noise, so the honest position is that the effect on convergence is unknown
  rather than neutral.

- **`QIKLY_MAX_TOKENS`**, a per-process ceiling on input plus output tokens,
  alongside the existing `QIKLY_MAX_CALLS`. A call ceiling bounds how many
  times the loop goes round, not what one trip costs, and the two come apart
  exactly where the money does: a long task file and a thirty-test suite make
  one call an order of magnitude dearer than the call the limit was chosen
  against. Enforced on tokens rather than on the estimated dollars, because
  the price table drifts and a limit that depends on a stale table fails
  quietly.

- **`QIKLY_MAX_SWEEP_TOKENS`**, a ceiling for a whole `run_all` sweep. The
  per-process ceilings cannot see a sweep, because each task it spawns starts
  its own count at zero, and a sweep is where the money actually goes: one run
  is about half a cent, ten seeds across three tasks is not. Checked between
  repetitions, so the tasks already running finish rather than losing work
  already paid for, and the sweep says how many repetitions it completed so a
  rate is not read as though it covered all of them.

- **Behaviour annotations on all four MCP tools**: `readOnlyHint`,
  `destructiveHint`, `idempotentHint` and `openWorldHint`. Only `qikly_run`
  writes anything, spends anything or touches the network; `qikly_status`,
  `qikly_validate` and `qikly_scaffold` read this machine and return text.
  Without the hints a host has to assume the worst of all four, so an agent
  either refuses to call the safe ones unattended or calls the expensive one
  when it should have asked. Registered through a fallback, because the
  argument arrived with the 2.x SDK and an older one must still get a working
  server.

### Changed
- **`--start` is now `--run`**, matching the MCP tool it shares its machinery
  with, `qikly_run`. Two names for one action was the kind of thing nobody
  notices until they have to explain it. `--start` still works and will keep
  working, so nothing scripted breaks.

  One behaviour change worth knowing, found by audit. `--runs`, plural, lists
  past runs and starts nothing, and before this rename bare `--run` was an
  unambiguous abbreviation of it, so typing `--run` listed your runs. It now
  requires a task, so `qikly --run` fails with "expected one argument" and
  `qikly --run FOO` starts a real run for `FOO` rather than erroring. Both fail
  loudly or do the documented thing, but anyone with `--run` in muscle memory
  as "list my runs" should know it now means "spend money". `--ru` is refused
  as ambiguous for the same reason. `tests/test_cli_run_flag.py` pins all of
  it; there was no test over this wiring before.

- **`docs/mcp.md`'s tool table says what each tool achieves**, not just what it
  does, and folds "safe to call unattended" and "what it costs" into one
  column, because for these four they are the same judgement: three are
  read-only, free and local, and one writes, spends and reaches the network.

- **The landing page now describes the current tool.** It was three releases
  behind: no `--install-mcp`, no `--validate`, no mention of the three driver
  assistance tasks, and nothing about the independence evidence a run reads out
  of git. That last row said "every run" on the first pass and an audit caught
  it: the check runs only for a seeded run, meaning one pointed at code you
  already had. A run that writes its own implementation does not need the
  evidence, because there the withholding is enforced rather than evidenced.

### Removed
- **Sampled test generation is withdrawn.** The `samples` setting and its
  orchestrator wiring are gone, and `consensus.py` has moved out of the
  installed package into `research/`. It was never advertised in
  `settings.yaml`, so no documented behaviour changes.

  It is withdrawn because it was measured and it did not work. With
  `samples: 5` on `CALC_TAX`, every criterion in every stage came back
  contested and the split was even on almost all of them, so nothing was
  outvoted anywhere: four times the price, 27 model calls against 7, and no
  decision. Comparing whole test bodies makes drafts that differ only in
  fixture rows read as disagreeing, and comparing only assertions was blind to
  the inputs those assertions ran on. The useful setting is somewhere between
  and has not been found. The harness and its tests are kept so the comparison
  can be retuned rather than rewritten blind.

### Fixed
- **A spend ceiling never actually stopped a repair loop.** `BudgetExceeded`
  is a `RuntimeError`, and the FIX and PATCH calls in `run_fix_patch_cycle`
  were wrapped in bare `except Exception`, so a ceiling firing mid-loop was
  logged as an ordinary `fix_generation_failed`, the loop asked for a fresh
  attempt, and every one of those attempts spent real tokens before raising
  again. The run burned its whole attempt budget past the ceiling and then
  stopped with "Exceeded N attempts without passing tests", naming the wrong
  cause. Both calls now re-raise it.

  This is not new in 0.4.9. `QIKLY_MAX_CALLS` has shipped since it was added
  and has had this defect the whole time, which is why it is filed as a fix
  rather than as part of the new ceilings above. Found by audit.

- **The documentation overstated what is withheld from the coding agent.**
  Four places said it receives only a test name and an assertion error, and one
  said it never sees tests it has not failed. Neither was true. pytest runs at
  its default traceback, so a failing test hands over its name, its source down
  to the failing line, its docstring and the assertion, and `-v` lists every
  collected test by name. The acceptance criteria themselves were never in the
  prompt and still are not, which is the claim that matters, but a failing
  test's docstring routinely paraphrases the criterion it came from, so assume
  a failing test gives its own criterion away.

  Seven places carried the claim, in four files, and the first sweep found
  four of them. An audit found the rest: the landing page's own objections
  section, the flow diagram's `FAIL` node and the alt text rendered from it,
  and two statements in `docs/design_3_mechanism.md` that said in as many words
  that the agent never reads the test source. `README.md`,
  `docs/design_1_case_study.md`, `docs/design_3_mechanism.md`,
  `docs/index.html` and `docs/QUICK_START_ON_YOUR_OWN_DATA.md` now describe the
  channel as it is, and
  `tests/test_withholding.py` pins it in both directions against captured
  pytest output rather than against a hand-written one-line string, which is
  what let the tests and the documentation agree with each other and not with
  pytest.

- **The worked example in the case study printed a test no run ever produced.**
  It showed a `test_integration_tax_rate_bounds` with a second loop over the
  rejected rows, and built a paragraph on that loop. The name appears in no run
  artifact; the real test is `test_tax_rate_validation_rules`, it is eight
  lines, and it checks the rule in one direction only. The document now prints
  the real one and says what that does not cover, and
  `tests/test_documented_use_cases.py` pins the body line by line, since
  pinning only the name is what let it drift.

## 0.4.8

> Repairs the package description: 0.4.7 published with terminal output pasted into its README

### Fixed
- **The README PyPI serves.** A terminal session was pasted into `README.md`
  while it was open in an editor, staged without the diff being read, and
  published as the package's front page in 0.4.7, with the CI badge URL cut in
  half and an error trace inside it. The code in 0.4.7 is unaffected and needs
  no upgrade for its own sake; PyPI does not allow replacing a release, so the
  description could only be corrected by publishing again.

  Two guards now run over the README and every published document: one rejects
  lines only a shell produces, the other rejects a markdown link or image whose
  target does not close on its own line, which is what a paste into the middle
  of one produces. The second is the general case and would have caught this
  without recognising the text. Neither existed, and the badge test passed
  throughout, because its regex matched the surviving fragment of the label.

## 0.4.7

> Register the MCP server with one command, and every generated test names the criterion it came from


### Added
- **Each generated test names the acceptance criterion it came from.** Test
  generation is asked to end every test's docstring with `Criteria: 3`, or
  `Criteria: none` for a test written from the requirements, with requirement
  indices on their own `Requirements:` line. `qikly.traceability` reads those
  back out of the suite source with `ast`, the run summary carries
  `criteria_coverage` (schema 6, additive, still pools with 3, 4 and 5), the
  HTML report gains a Criteria coverage section, and
  `python -m qikly.orchestrator.tuning.trace_criteria` reports the same for
  suites already on disk, offline and free.

  It exists because six refinement experiments compared two suites in
  aggregate and found nothing, and an aggregate cannot tell a bar that adds
  nothing from a bar the generator ignores; the measured 54%-more-criteria,
  6%-smaller-suite result says the second happens. Per-criterion counts make
  it direct: delete a criterion, regenerate, and the change in its row prices
  that criterion with no fault model in between.

  The label is self-reported. A test naming criterion 3 is evidence the
  generator intended to cover it, not proof that it did, so read an uncovered
  criterion as a lower bound and never a coverage guarantee. Three real runs
  shaped the parser: models write the line in the function body as well as
  the docstring, and they will put a requirement's index on the `Criteria:`
  line unless requirements have a line of their own. A label that could mean
  two things, `Criteria: 3-5`, is reported rather than guessed, and a test in
  a class or inside another function, which the reader does not see, is named
  rather than left out of the counts in silence. The marker is a comment,
  `# Criteria: 3`, because the model writes it in the function body as well as
  the docstring and `Criteria: 1, 2` there is a Python syntax error that stops
  the file importing: on CALC_TAX, eleven criteria, that failed test
  generation three times in a row and ended the run. Measured at
  8/10 convergence on `ADAS_HEADWAY` against 9/10 for a matched control arm
  on the same ten seeds, which is one run apart and not a detectable cost.

- **`qikly --install-mcp` registers the server instead of printing a block to
  paste.** Registering qikly with Claude Code on this machine meant finding
  that `claude mcp add` is not on `PATH`, because the CLI is bundled inside the
  VS Code extension, then reading `~/.claude.json` by hand to see whether the
  server was already there. That was the author, on the machine the tool was
  built on, with the documentation open.

  It writes project-local files only, `.mcp.json` and `.vscode/mcp.json`, never
  a global config, and the project file is also where the setting that actually
  goes wrong belongs: which folder the server treats as the project. It merges
  rather than overwrites, keeps every other server and key in the file, and
  backs the file up first. Running it twice changes nothing.

  It refuses three cases and prints the block instead: a file holding comments,
  because VS Code's `mcp.json` is JSONC and a JSON round-trip would delete
  them; an existing `qikly` entry that differs, because somebody changed it on
  purpose, with `--force` to say otherwise; and a file that is not valid JSON.
  It writes into the directory you are standing in, and says so when
  `QIKLY_PROJECT_ROOT` is set to somewhere else rather than quietly using it:
  on the first real use of the command that variable was left in a shell from
  an earlier session and the files landed two directories away.

  `--dry-run` shows the plan, and it exits non-zero when it refused everything,
  so a provisioning step can tell that apart from nothing to do. The write is
  atomic, built beside the file and moved onto it, because opening the target
  truncates it and a crash in that window would leave a config holding every
  other server you have empty. It also refuses a symlinked config rather than
  following it out of the project, and tolerates the byte order mark
  PowerShell writes by default. Cursor and Codex CLI are not covered yet;
  Codex needs a TOML writer the standard library does not have.

  One thing to know: the file is re-serialised with two-space indentation, so a
  file checked into a repository may show a whitespace diff beyond the key that
  changed.

### Changed
- **`--version` says which qikly you are running.** It printed a number, and
  the number answered the wrong question. A flag reported as unrecognised, a
  suite exercising the released package instead of the branch, an MCP server
  that would not start: each came down to which install was on `PATH` and
  which Python ran it, and a second install shadowing the one you are editing
  looks identical until the path is printed. It now prints the version, the
  package directory and the interpreter, stacked.
- **`--explain --html` puts the verdict where the evidence is.** The coding
  agent's column now leads, since the withheld-from side is the one a reader
  came to see, and "No criterion text reaches the coding agent" sits in that
  column's header rather than as a banner above both. As a banner it was a
  claim the reader had to carry down to the evidence. A FAILED verdict stays
  at the top, because a leak is not a caption. The lede drops the character
  count, which is still in the terminal output: it sat at the end of the one
  sentence that has to land, and a reader who has just been told what was cut
  does not also need to know how many bytes it was.

## 0.4.6

> Ask it anything: docs/FAQ.md, and --explain now counts criteria rather than lines

### Added
- **A FAQ, from questions people actually asked.** `docs/FAQ.md` answers
  whether qikly can use classes you already have, such as hardware drivers and
  protocol parsers, and whether anything runs anywhere but your own machine.
  The import answer is the one worth knowing before you start: each stage runs
  as `python -m pytest` from the project root, so a package at the project root
  or installed in the same virtualenv imports from generated tests and
  generated code alike, and one in a subdirectory that is not on the path stops
  the run with a collection error that no amount of iterating can fix.
- **An opt-in check that the generated suites can be passed at all.** With
  `test_generation.check_suites: true`, after the integration and system tests
  are generated one model call reads every limit the acceptance criteria state,
  then every test's comparison at that limit, and reports a test no correct
  implementation could pass, whether it contradicts a criterion or another
  test. A suite with a finding is written once more and checked again. Found on
  a following-distance task whose criterion said exactly 2.00 seconds of
  headway raises no warning: in seven of ten runs a generated test warned at
  2.00 anyway, and all seven failed, because the coding agent sees only failure
  output and cannot tell a wrong test from a right one. On those saved suites
  the check flagged all seven, but a ten-run sweep with it on converged 4 in 10
  against 3 without, and one wrong finding led a correct suite to be rewritten
  wrong, so it is off by default. To check suites already on disk:
  `python -m qikly.orchestrator.tuning.check_suites --tasks <TASK>`.
- **A stall names two tests that disagree.** When the failing tests alternate
  between two sets, each fix breaking the other, the stop message says so and
  names both, which points at the tests instead of at a correct spec.
- **Three example tasks from vehicle sensor data**, the first bundled family
  outside business data pipelines. `ADAS_HEADWAY` checks following distance
  from forward-radar samples, `ADAS_TTC` computes time to collision from radar
  tracks whose closing speed may be zero or negative, and `ADAS_SPEED_LIMIT`
  checks speed against a posted limit through a unit conversion and an
  enforcement tolerance. Each states its decisions in the requirements and
  withholds what follows from them, including what happens exactly at every
  limit, and what type each output field carries. They are not part of the
  published convergence figures: on ten seeds each they converged 10, 10 and 8
  times out of 10 on `gemini-3.5-flash-lite`, which is a first look at one task
  apiece, not a rate.
- **A seeded run says whether the criteria predate the code.** Withholding is a
  property of a run qikly performed: when it writes the implementation, the
  coding agent provably never saw the acceptance criteria, because one process
  controlled both sides. A run seeded with `seed.implementation`, which is what
  `qikly --scaffold` writes for code you already have, cannot enforce that,
  since it did not write the code and cannot know what its author read. It can
  evidence it, within bounds it states rather than hides. If the task file was
  last changed before the implementation's first commit, the criteria were not
  written against code that was already in the repository. That is all it
  means, and the finding is printed with its limit attached: git witnesses when
  each side was committed, not when either was written, so code that sat
  uncommitted in a working tree could still have shaped the criteria, and
  criteria committed first say nothing about whether the code's author read
  them, that order being exactly what reading them would require. The verdict
  is therefore worth most when it comes out badly, in the same way a failing
  test is worth more than a passing one. The run also reports whether the two
  sides were committed by the same person, which is the part of separation of
  duties version control really does know. Git is asked at
  the start of the run, the verdict
  opens the run on the console and sits under the result banner in the HTML
  report, and the run summary carries it as `criteria_independence`
  (`schema_version` 5, additive, still pools with 3 and 4). The conservative
  reading is deliberate: the *last* change to the whole task file is compared
  with the implementation's *first* commit, so a criterion revised after the
  code existed loses the claim. Outside a repository, or for a file git does
  not track, the run says the order could not be evidenced either way rather
  than claiming anything, and no failure here can fail a run.

### Changed
- **TROUBLESHOOTING.md is ordered by triage priority.** Its eleven sections now
  run in the order to work through a stall: a stronger model first, then read
  the report, rule out an import error or a forgotten setting, fix the task
  file, and only then give it more attempts. The triage table lists all eleven
  in that order, including the contradiction, adjective and fixture checks it
  used to leave out, and a new section for two generated tests that disagree.

### Fixed
- **`--explain` counts criteria, not lines.** It reported "12 lines removed" one
  sentence after "declares 11 acceptance criteria", and the two numbers are both
  right: the twelfth line is the `acceptance_criteria:` key the list hangs off.
  A reader who stops to reconcile two numbers is a reader who distrusts them,
  which is the wrong reaction to the one screen that exists to demonstrate the
  claim. The terminal and the shareable page now both lead with the criteria,
  and the hole in the coding agent's column reads "11 acceptance criteria
  removed here".
- **The MCP `qikly_validate` reply says it is not a contradiction check.**
  Asked to validate CALC_TAX, GitHub Copilot relayed the counts correctly and
  then summarised them as "no contradictions", which the tool never checks. The
  reply's note now says it is the free offline check of the task file and that
  contradictions are `qikly --check-criteria`. It still quotes no criterion.

## 0.4.5

> See what each agent receives as a shareable page: qikly --explain CALC_TAX --html

Most of this changes the repository and test.qikly.com rather than the installed
tool. `--explain --html` and the README that PyPI shows ship in the package.

### Changed
- **test.qikly.com counts visits with GoatCounter**, which sets no cookies and
  stores no personal data: page views, the source a visitor came from, and
  clicks on the page's outbound links. The counter loads only after the page has
  finished, so a network that blocks it cannot slow the page down.
- **The README and the landing page read in a clearer order**: what each agent
  sees comes before the comparison of code-derived and spec-derived suites,
  both under their own headings, and the README's tables are lists so they fit a
  phone.

### Added
- **`qikly --explain TASK --html` writes the withholding as a page to share.**
  Both views side by side, the task file as test generation receives it with
  every withheld line highlighted, and the same file as the coding agent
  receives it, in one HTML file that loads nothing from anywhere. The terminal
  output was the most persuasive thing the tool printed and the hardest to pass
  on. It defaults to `qikly_explain_<TASK>.html` where you ran the command, and
  marks exactly the lines the terminal output counts.
- **A badge for projects that use qikly**, "tested with qikly", with the
  Markdown to paste in the README and the quick start.
- **`CONTRIBUTING.md` and a task proposal form** for contributing example
  tasks, since users are encouraged to contribute their own: what makes a good
  task, how to name it, the files it needs, the checks to run before sending
  it, and how it is credited. `tests/test_bundled_task_names.py` fails the build
  when a task id breaks the `FAMILY_SUBJECT` convention, ends in `_VERIFY`,
  differs from another only in case, or leaves a data folder behind.

### Fixed
- **The diagram shows on PyPI.** PyPI prints a mermaid block as source, so the
  project page showed forty lines of flowchart code where the README's diagram
  should be. The README now shows an image of the diagram, rendered from the
  one in `docs/design_1_case_study.md` by `tools/render_flow_diagram.py`, and a
  test fails when the image falls behind that source. GitHub shows the same
  image.
- **The README's example of an exact pin named `@v0.3.4`,** three releases
  old. The check for stale pins only looked for the full `gal-a/qikly@v...`
  form, so a bare `@v0.3.4` in a sentence slipped past it. It now catches both.

## 0.4.4

> Scaffolded tasks can now fix the code they test: upgrade before verifying your own module

### Added
- **`--validate` warns about scaffold placeholders left in a task.** A file
  still carrying `TODO` in its requirements, criteria or interface passed every
  other check, and a run would have sent the placeholders to the agents as the
  specification.
- **The refinement loop proposes fixture rows for the criteria it adds.**
  Refinement reads converged code and adds criteria about what that code could
  still get wrong, which is often an input the fixtures do not contain, and a
  criterion no row reaches yields a test that passes whatever the code does.
  `refine_acceptance_criteria` now runs the fixture proposer over the refined
  bar when it finishes, lists the added criteria first, and logs how many have
  no data behind them. Like `propose_fixtures` itself, it writes a report for
  review and never a fixture.

### Fixed
- **A scaffolded task could never fix the code it was testing.** `--scaffold`
  wrote `interface.module` as the file's path relative to the project, such as
  `billing`, but a run installs the code into `outputs/agent_src/code/<task>/`
  and runs pytest from the project root. So the tests imported the original
  file, the coding agent patched the copy, and no fix ever reached a test. The
  module is now `outputs.agent_src.code.<task>.<file>`, the path the bundled
  tasks already used. Found by an audit and reproduced end to end: a patched
  copy returning `PATCHED` against tests that saw `ORIGINAL`. A regression test
  now runs that same check. Affects every task scaffolded with 0.4.3 or earlier;
  change the `module:` line of one by hand to fix it.
- **The MCP `qikly_scaffold` tool and `--scaffold` named the same task
  differently**, `BILLING` against `BILLING_VERIFY`. The suffix is now added in
  one place, so they agree.
- **Scaffold's next step now runs `--validate --tasks <task>`.** Unscoped, it
  also checked every bundled example, which buried the one result that mattered.
- **The `TODO` warning matches only scaffold's own placeholders**, so a
  requirement that mentions TODO comments is no longer flagged.
- **Scaffolding a module on a different drive from the project failed on
  Windows.** `os.path.relpath` has no answer across drives and raises, so
  `--scaffold` and the MCP `qikly_scaffold` tool stopped with "path is on
  mount 'D:', start on mount 'C:'". A module on another drive is now named
  by its file, with its seed path written absolute. Found because GitHub's
  Windows runners are laid out that way, the checkout on D: and temporary
  folders on C:, and reproduced locally on a mapped drive.

### Changed
- **The VS Code install button and the Claude Code line use `uvx`.** The
  button wrote a bare `qikly-mcp`, which pip on Windows often installs off
  `PATH`, so the first click frequently produced a server that would not
  start. It now writes `uvx --from qikly[mcp] qikly-mcp`, the command the MCP
  Registry listing already uses, which needs uv and no separate pip install.
  In Claude Code the one line is `claude mcp add qikly -- uvx --from "qikly[mcp]" qikly-mcp`.
  The pip route stays documented in `docs/mcp.md`.
- **Fewer places saying the same thing.** The README's MCP section is a short
  pointer to `docs/mcp.md` rather than a second copy of it, the troubleshooting
  page links the explanation of why runs stall at the unit stage instead of
  repeating it, and `design_3_mechanism.md` defines the task file's three parts
  once. The README also gains a free first step near the top,
  `qikly --explain CALC_TAX`, which needs no API key.
- **A place to say how trying it went.** The README and the quick start link a
  Discussions thread for reports, whether a run worked, stalled or never got
  past install. The MCP docs now say what has been verified: the server is
  tested in VS Code and in Claude Code, and the setup for other hosts follows
  the standard but has not been checked end to end.
- **`--scaffold` writes one task file, not two.** By default it writes
  `<NAME>_VERIFY.yaml`, the task that tests the code you already have, and
  `--fresh` writes the task for a new implementation of the same interface
  instead. It used to write both and ask you to delete one. It now ends with
  numbered next steps that name the input file to add and put `--validate`
  before the run: the old `Then: qikly --tasks X` failed straight away, because
  scaffold never creates input data. Its comments use the decisions versus
  consequences rule, and the landing page links the quick start on your own
  data beside the install commands. The MCP `qikly_scaffold` tool returns the
  same default task and names the file to save it as, so step 1 of the quick
  start also works from inside VS Code.
- **Quick start is its own page, `docs/QUICK_START_ON_YOUR_OWN_DATA.md`.**
  The README kept its three-command demo, but everything needed to try qikly
  on your own module sat after about 2,600 words of explanation. The new page
  starts with the demo and five steps from `--scaffold` to a first run,
  including the one scaffold leaves to you, adding input data, and then keeps
  the command table and everything the old `USING_YOUR_OWN_DATA.md` had. That
  page is removed rather than left behind as a pointer.
- **The split between `requirements` and `acceptance_criteria` now has a rule
  you can apply.** The docs said spec-level statements go in one and checkable
  edge cases in the other. That sends a measurement convention or an exemption
  into the withheld half, where it produces the stuck loop the very next
  paragraph warned about. The rule is now decisions versus consequences, with
  one test for any line: could two competent developers, given only the
  requirements, legitimately disagree about it? The authoring guide, the
  mechanism write-up, the starter task and the `--scaffold` output all say so.
  The starter task had followed the old rule: its criterion that a quantity of
  0 is rejected was a decision its requirements never stated, and the
  requirement is now there.
- **"Doesn't a failing test give the criteria away?" is answered where the
  objection is raised**, in the README and on the landing page, rather than
  only in the case study.
- **The stale-name guard matches whole words**, so a test named after the
  package, such as `test_qikly_run`, no longer fails CI. It still catches a
  path that names the old project.

## 0.4.3

> Listed in the MCP Registry, so VS Code's own gallery can find it

### Added
- **qikly has a listing for the MCP Registry, `server.json`.** That registry
  is what VS Code's own gallery reads: searching `@mcp` in the Extensions view
  shows servers from it, and only servers listed there can be added that way.
  The listing carries the icon in four forms, PNG and SVG for a light and a
  dark background, served from the landing page, because clients are only
  required to support PNG and merely encouraged to support SVG.

  **The install block carries the `[mcp]` extra, and that is the part worth
  writing down.** A bare `uvx qikly` would install without the extra and
  produce exactly the server-that-will-not-start of 0.4.1 and 0.4.2, for every
  stranger who clicked install, and the console script is named `qikly-mcp`
  while the package is named `qikly`. Both facts live in the arguments:
  `--from qikly[mcp]==<version>` as a runtime argument, and `qikly-mcp` as a
  positional, both inside `runtimeArguments`. Verified with uv 0.12.13, and it
  is the shape the live `ai.gateco/gateco` listing uses, read from the registry
  on 2026-09-12. The placement is not cosmetic: with the script name in
  `packageArguments` instead, a client composing runtime arguments, then the
  package, then package arguments produces `uvx --from qikly[mcp]==X qikly
  qikly-mcp`, which fails with "unrecognized arguments: qikly-mcp". The
  version therefore appears three times in `server.json`, and a test holds
  them together.

  **It was nearly built the hard way, and that is the useful part.** A first
  pass sampled four pages of the registry, concluded that no entry can express
  an extra, and added a second, code-free distribution whose only job was to
  depend on `qikly[mcp]`. It worked. It also cost a second PyPI project, a
  second pending publisher, the version pinned in a fourth file, a workflow
  check to hold the pair together, and a shared console script that
  `pip uninstall` could take away from the package still needing it. Reading
  the whole registry rather than four pages of it found 1,513 package entries
  using runtime arguments, out of 21,240, by full pagination on 2026-09-12. So
  the extra had been expressible all along. The measurement was wrong before
  the design was, and the registry keeps growing, so that count is a reading
  on a date rather than a fact about the ecosystem.

  The other alternative, making `mcp` a hard dependency, was rejected on
  measurement too: 18 extra packages and about 19.5 MB on a 48 MB base, some
  40% more, paid by every command line and every CI run that never starts a
  server. Measured 2026-09-12 as the on-disk size of `site-packages`,
  excluding `__pycache__`, for `qikly==0.4.2` against `qikly[mcp]==0.4.2` in
  two fresh venvs, CPython 3.10 on Windows, where `pywin32` is the largest
  single item and installs on Windows only. An earlier figure of 26 MB in a
  draft of this entry counted `__pycache__`, which is bigger in the bigger
  venv and inflated the difference. The extra resolves through `mcp>=2.0,<3`,
  so this number drifts with its dependencies and is a measurement on a date,
  not a property of the package.

  Publishing needs the package on PyPI first, because the registry proves
  ownership by finding `mcp-name: io.github.gal-a/qikly` in the README that
  PyPI serves. That marker ships here as an HTML comment, so the listing can
  only be published after this release, never before.
- **A run records which code produced it, not just which release.** Every run
  summary already carried `qikly_version`, which is exact for an install from
  PyPI and misleading from a source checkout: the version only moves on
  release day, so 420 runs in this project's own history are stamped `0.1.0`
  across weeks of changing code. When qikly runs out of its own git checkout,
  the provenance now also carries the commit, whether the tree had
  uncommitted changes, whether that commit is a tag, and the Python version.
  The same line opens the run in the console and appears in both HTML report
  headers, because a console capture or a saved report is often all anyone
  keeps.

  The guard is the part worth reading. A virtual environment commonly sits
  inside the user's own repository, so asking git about the package directory
  would record *their* commit as qikly's: not a gap but a confident wrong
  answer. A git root is believed only when it actually contains `src/qikly`.

### Fixed
- **A third test stopped writing into the live project.** `tests/test_runs.py`
  had a `project` fixture that redirects to a temp directory, and tests that
  did not ask for it wrote to the real one: a CALC_TAX run summary and
  transaction log from the file's fixed timestamp were sitting in the live
  outputs tree, describing a run that never happened, the log saying every
  test passed while the summary said it failed. Redirecting is now automatic
  for every test in the file rather than something each test has to remember.

- **Four warnings pointed at a heading that was never written.** `cli.py` and
  `orchestrator.py` sent anyone running without acceptance criteria to
  `README.md#auto-generating-acceptance-criteria`, an anchor that has never
  existed in any version of that file, so the one message a person sees at the
  moment they need the explanation led nowhere. The section now exists, in
  `docs/USING_YOUR_OWN_DATA.md`, and the four messages point at it.
- **A docstring escaped nothing and warned about it.** `_demo_root` documents
  `cd C:\Temp\scratch` in a plain string, where `\T` is not a valid escape, so
  Python raised a DeprecationWarning whenever `cli.py` was compiled fresh. The
  docstring is now raw. Invisible from a warm `__pycache__`, which is why it
  survived this long.
### Changed
- **The MCP tool `qikly_check_criteria` is now `qikly_validate`.** It always
  ran the offline check that `qikly --validate` runs, while the command line
  has a separate `--check-criteria` that asks a model whether the
  specification contradicts itself. Same name, different check, one of them
  paid. It misled the first host that used it: asked to check CALC_TAX's
  criteria, GitHub Copilot read `cli.py`, found `--check-criteria`, and tried
  to run the paid checker in a terminal; and when finally pointed at the tool,
  it reported "no contradictions found", which the tool never looks for. The
  new name says what it does, and the description now says in as many words
  that it is not the contradiction check. The old name is not kept as an
  alias: the server shipped a day earlier, and a fifth tool listed under the
  misleading name would keep misleading.

- **The README is 751 lines instead of 1,099, and nothing was deleted.** It had
  become two documents interleaved: the case for reading further, and the
  reference you consult once you have. The reference half moved out whole, to
  `docs/USING_YOUR_OWN_DATA.md` (the task file field by field, criteria from a
  ticket, seeding your own code or tests, where files are read from, fixture
  proposals) and `docs/CONFIGURATION.md` (settings, environment variables,
  provider setup and determinism). Both are linked from where they used to sit.
  The prose was moved as text rather than rewritten, so the two pages inherited
  the documentation guards automatically: they are matched by the same
  `docs/*.md` globs, and the suite grew by six cases without a test being
  written.
- **The comparison table on the landing page stacks on a phone.** Two prose
  columns at 600px left a couple of words per line; each row is now its own
  card, carrying the column name that the dropped header row used to supply.
  The table also described its two sides as qikly's "unit stage" and
  "integration and system stages", a word neither document defines until well
  below it. They are tests, and now say so.

## 0.4.2

> One command prints an MCP config that starts on Windows

### Fixed
- **The Windows install failure has a fix now, not only an explanation.**
  0.4.1 documented why the one-click VS Code button produced a server that
  would not start and made the tools say where they had looked; the button
  itself still wrote a bare `qikly-mcp`. `python -m qikly --mcp-config` prints
  a config naming the full path of the Python that has qikly, run as
  `python -m qikly.mcp_server`, and the folder it was run from as
  `QIKLY_PROJECT_ROOT`. That removes both failures: nothing depends on `PATH`,
  and the editor's open folder no longer matters. `--mcp-config claude` prints
  the `mcpServers` shape for Claude Code, Cursor and most other hosts. It
  prints and never writes, because a host's config file holds the user's other
  servers, and VS Code's allows comments a JSON round-trip would delete. The
  JSON alone goes to stdout, and it runs before the update check, so a pasted
  "qikly X is available" line cannot end up inside mcp.json. A test runs the
  printed command and env for real and completes an MCP handshake with it.
  The README says so directly under the badge, where someone who just clicked
  it will look.
- **A Python file starting with a byte-order mark could not be scaffolded.**
  Python runs such a file happily and Windows tools write the mark routinely,
  PowerShell 5.1's `Set-Content -Encoding utf8` among them. qikly read Python
  sources as plain UTF-8, so the mark arrived as U+FEFF and `ast.parse`
  refused a file Python accepts. Scaffold and the code loader now read with
  `utf-8-sig`. Task YAML and `--criteria-from` were checked and already
  handled it. Found by writing a throwaway test module in PowerShell.
- **The test suite stopped writing into the project it tests.** Two tests
  left their output in the live `outputs/` tree on every run: 1,862 junit
  files from the end-to-end smoke test, and 311 empty `run_all` reports from a
  fake task, against 30 real sweeps. The smoke test already cleaned up five
  report directories and checked that it had; `reports/junit` was missing from
  both lists, so the check passed while the files piled up. It is now one list
  used by both. The `run_all` tests now write to a temporary directory, as the
  robustness test already did.

### Added
- **`python -m qikly`** runs the CLI. It exists for the users the `qikly`
  command fails for: when `qikly-mcp` is not on `PATH`, neither is `qikly`,
  so `--mcp-config` was unreachable by exactly the people who needed it.
- **`mcp` and `model-context-protocol` in the PyPI keywords.** 0.4.0 shipped an
  MCP server and neither the package metadata nor the repository said so.

## 0.4.1

> The MCP tools now say where they looked

### Fixed
- **The one-click install button produced a server that could not start.** It
  writes `"command": "qikly-mcp"`, and on Windows pip routinely installs
  console scripts into a `Scripts` directory that is not on `PATH`, so the host
  reported only that the command was not found. Shipped in 0.4.0 and found by
  the first person to click it. Both the README and
  [`docs/mcp.md`](docs/mcp.md) now say the command has to be on `PATH`, how to
  check, and what to write instead when it is not.
- **A server pointed at the wrong folder said the task was missing and not
  where it had looked.** An MCP host starts the server in the directory the
  editor has open, which is routinely the parent of the qikly project rather
  than the project. "No such task" is then true, useless, and reads as qikly
  being broken rather than misdirected. `qikly_check_criteria` and `qikly_run`
  now name the directory they resolved and the variable that changes it, and
  `qikly_run` refuses instead of starting a run that will spend minutes to
  reach the same answer.

  **Keyed on whether the task resolves, not on whether `inputs_private/`
  exists.** The first attempt used the directory, which declared every fresh
  install broken: bundled tasks ship inside the package and need no
  `inputs_private/` at all. That is the same false alarm
  `validate._input_exists` was written to undo, reintroduced through a
  different door and caught before release. The shape check on the task id
  still runs first, so a traversing id is refused as a security answer rather
  than softened into a lookup one.

### Added
- **The MCP server carries an icon, a title and a link.** Hosts that render
  MCP server icons show a mark rather than a bare command. The icon is the `q` lifted
  out of `docs/images/qikly_wordmark.svg`, the same subpath and the same
  gradient, so it cannot drift from the wordmark. It ships inside the package
  and is embedded as a `data:` URI at runtime, because `docs/` is not in the
  wheel and a `file://` path is a promise about the reader's filesystem that a
  sandbox, a container or a remote window will not keep. A missing icon is not
  an error: a server that refused to start over a picture would be a poor
  trade.

  **Two variants, because one gradient cannot serve both grounds.** Rendered
  at 16 px against VS Code's Light Modern background colours, the wordmark's
  pale-to-teal gradient all but vanished, and measuring it explained why: 1.22:1 and 2.33:1
  against white, where WCAG asks 3:1 of a graphic. On dark grounds the same
  stops measure 7 to 14:1 and are kept. The light variant swaps only the two
  stops, to `#112f2e` and `#2b8f95`, both already in the palette, and measures
  14.29:1 and 3.84:1. Each is tagged with the spec's `theme` field, and a test
  now holds every stop of every variant to 3:1 against the backgrounds it is
  tagged for, so a palette change cannot quietly undo this.

  **VS Code does not show it, and that was measured rather than assumed.** Its
  MCP Servers list and the server's details page kept the generic MCP mark for
  a locally configured server, sent SVG and then PNG, each confirmed on the
  wire and each after a window reload. The PNGs were removed rather than
  shipped for no effect. The icons stay for hosts that draw them, and nothing
  here should be read as a claim about VS Code.
- **`docs/mcp.md` lists the other editors' install schemes** for Visual Studio,
  Cursor, Goose and LM Studio, and says plainly that qikly ships no buttons for
  them because none has been tested here. They differ in how the config is
  encoded, and a button that writes a malformed config is worse than no button,
  because the reader blames the tool rather than the link.

### Changed
- **The update notice is printed again on the way out.** It was the first line
  of the run, and a run prints for minutes, so by the time there is a result to
  look at the line announcing a new release has scrolled off the top. The
  closing line repeats what the opening one computed: no second request, and
  nothing at all when there was no update to announce.

  It goes to **stderr**, and that is what makes it safe to add rather than a
  breaking change. `--json` exists so a caller can parse stdout, and a line
  appended after the JSON would break exactly the callers most likely to be
  parsing it. The opening line is unchanged.

## 0.4.0

> Your document is the input, and qikly speaks MCP

### Added
- **qikly speaks MCP.** `pip install "qikly[mcp]"` and `qikly-mcp` expose four
  tools to any MCP host, so an agent in Claude Code, Codex CLI or Cursor can
  start a run and read the result without leaving the conversation:
  `qikly_run`, `qikly_status`, `qikly_check_criteria`, `qikly_scaffold`.

  A run takes minutes to hours, which is longer than any host will hold a tool
  call open, so `qikly_run` starts a detached run and returns an id and
  `qikly_status` reports on it. The run outlives the terminal that started it.

  The withholding property is the reason this needed care rather than a
  wrapper. An MCP host is usually running its own coding agent, and whatever a
  tool returns becomes that agent's context, so no response carries acceptance
  criteria on any path including the error paths.
  `tests/test_mcp_withholding.py` asserts that on the serialised JSON rather
  than on the dict, because a dict holding criteria under a key nobody prints
  is still a leak the moment anything serialises it. Documented in
  [`docs/mcp.md`](docs/mcp.md), including the part qikly cannot enforce: the
  generated tests are on your disk, so keep them out of your agent's reach.

  `tests/test_mcp_end_to_end.py` spawns the real server as a subprocess and
  speaks the real protocol to it, because every other test here calls the
  functions directly and a server that crashed on startup or registered its
  tools under the wrong names would pass all of them. It skips when the extra
  is not installed, so the base suite stays dependency-free. The withholding
  test was written before the server existed and was checked by making a tool
  leak on purpose, and a redaction pass strips the forbidden keys anyway.

- **`--scaffold module.py --from-doc feature.md` builds the whole task file.**
  Two of the first three people to try qikly asked for the same thing from
  different angles: the artefact they already have should be the input. Both
  halves already existed and nobody had joined them. `--criteria-from` reads a
  markdown page, a ticket export or a `.feature` file, and `--scaffold` reads
  the real signatures out of the module. This is the join: criteria from the
  document, interface from the code.

  **What it deliberately does not fill is `requirements`.** That is the section
  the coding agent reads, and a feature page almost always restates its own
  acceptance criteria in the prose above them, so lifting requirements out of
  the document would hand the criteria to the one agent that must never see
  them, by a route none of the withholding tests watch. It is the same refusal
  as `--scaffold` declining to derive criteria from an implementation.
- **`qikly --check-criteria` now reads the whole specification, and catches a
  criterion that contradicts another criterion.** It looked only for a
  criterion against a requirement, so the fault that is entirely inside the
  criteria block was not merely missed, it was unrepresentable: the finding it
  returns names the requirement a criterion conflicts with, and there was no
  requirement involved. Two criteria that disagree make the suite
  unsatisfiable on their own, whatever the requirements say.

  **Numeric thresholds are no longer exempted as "merely stricter".** The
  prompt tells the model not to report a criterion that is stricter than the
  requirements, because that is the normal and intended relationship between
  the two and without the instruction it reports every criterion in the task.
  On numbers that instruction suppressed real faults: "fails below 2 m" and
  "fails below 2.5 m" read as one rule and a tighter version of it while
  actually disagreeing about every value in between, which is a typo, not a
  design. Different numeric bounds on the same quantity are now always
  reportable, and the finding names the disputed range.

  **The `description` reaches the check.** It carries what the task is for,
  and a criterion measuring something else is wrong in a way the requirements
  alone cannot show.

  Raised by a reader working on vehicle proximity metrics, whose example was a
  requirement failing below 2 m against criteria failing below 2.5 m and
  passing above 2 m. Before these changes the check reported one finding and it
  was neither of the two real faults. It now reports both, naming 2.2 m as a
  distance the suite demands be a pass and a failure at once.

  It remains advisory, one model call, and it never edits a task or blocks a
  run. It also has to sit here, before the run: everything inside the loop is
  bound by the rule the tool exists for, so the one agent placed to notice that
  a spec disagrees with itself is the one forbidden from seeing half of it. A
  specification fault is not a bug the loop can find.
- **`qikly --validate` now catches a requirement that restates a criterion.**
  The refusal above is only worth anything if the leak is caught when somebody
  pastes it in by hand, which is the obvious next move. Word overlap scored
  against the criterion rather than the requirement, so a criterion buried in a
  long pasted paragraph is caught rather than diluted. A warning, not an error,
  because the measure is blunt and a false positive must not stop a run.
- **A one-click install button for VS Code, and a live PyPI version badge.**
  The install button writes the MCP configuration into VS Code, which is the
  step that otherwise means finding out that your host spells the config key
  `servers` where another spells it `mcpServers`. It sets no
  `QIKLY_PROJECT_ROOT`, because VS Code starts the server in the workspace
  folder and that is already where qikly looks. The version badge reads PyPI
  rather than repeating a number written in the README, which is the kind of
  number that goes stale the release after someone stops checking it.
- **`--start`, `--status` and `--runs`.** The mechanism underneath the MCP
  server, useful on its own: start a run, close the terminal, ask later. State
  is derived from what the run writes rather than stored, so it is right even
  after a crash, and `stalled` is reported separately from `failed` because a
  crash and a failing suite are different things.

### Fixed
- **The restatement check counted a task's own field names as evidence.** Word
  overlap treated every word alike, so a criterion built mostly from field
  names scored against any requirement naming those fields. `end_date must not
  be earlier than start_date` reduces to three scoring words, two of them field
  names, and it produced three warnings on one shipped task, none of them a
  restatement: the word carrying the whole criterion is "earlier" and it
  appeared in no requirement. A word appearing in 40% or more of a task's own
  criteria is now discounted as that task's vocabulary. Below three criteria
  the measure is undefined rather than weak and nothing is discounted, and a
  criterion made entirely of common vocabulary falls back to the raw score, so
  a verbatim paste is still caught at 100%.
- **One finding repeated across every task drowned the findings that were
  not.** Nine of the bundled tasks carry the same output-contract restatement,
  one per file, and it is real every time: the coding agent cannot write the
  code without being told the JSON shape, so the contract belongs in
  `requirements`, and the suite should still check it. Printing it nine times
  buried the one task that had no acceptance criteria at all. A finding
  appearing in three or more tasks is now printed once with the list of tasks
  it applies to. The warning count is unchanged and says how many were
  collapsed, because the check is advisory and quietly reporting fewer problems
  than it found would be the wrong kind of quiet. Across the bundled tasks this
  is 23 warnings on 23 lines before, 18 warnings on 8 lines after.
- **A contradiction finding quoted the prompt's own bullet back at you.** The
  statements reach the model as `- <statement>`, so a reply quoting one
  faithfully carried the list marker into the report, where it read as part of
  the requirement rather than as formatting qikly had added.
- **Two documents described the diagram in colours it is not.** The landing
  page called the repair cycle "the dashed orange one" long after that arrow
  became purple, and the README called the same arrows red while
  `design_1_case_study.md` called them purple. Found by a reader. A test now
  checks the prose against the tokens and the mermaid `linkStyle` values, in
  both files, because a palette change silently invalidates a sentence a
  hundred lines away.
- **The MCP redaction pass could not see criteria inside a text blob.** It
  strips forbidden dict *keys*, and `qikly_scaffold` returns a whole task file
  as one string, so the same criteria removed as a key travelled through
  untouched as YAML. Nothing leaked: scaffold writes `TODO` placeholders and
  refuses to derive criteria from an implementation. It is fixed because
  `--from-doc`, added in this same release, merges real criteria into exactly
  that YAML, which puts the two features one plausible wiring change apart from
  a leak the guard would never have seen. Criteria in a YAML string are now
  replaced with a `[withheld]` marker, `TODO` placeholders survive because a
  scaffold with an empty criteria section would be useless, and
  `qikly_scaffold` goes through the guard like every other tool.
- **A task id can no longer escape the output tree.** It arrives straight from
  an MCP tool call and became part of several file paths unchecked, so
  `../../evil` normalised two levels above the project and wrote there. Task
  ids are now matched against `[A-Za-z0-9_.-]+` before any path is built.
- **Two runs started in the same second no longer collide.** A run id is the
  task plus a one-second timestamp, so two starts inside one second produced
  one id: the second record overwrote the first, both children were handed the
  same `QIKLY_RUN_TIMESTAMP` and appended to a single transaction log, and they
  raced to overwrite one summary. A host retrying a slow tool call was enough
  to trigger it. Ids are now claimed with `O_CREAT|O_EXCL`, which is a real
  reservation rather than a check followed by a write.
- **A run that was starting is no longer reported as a crash.** The run record
  was written only after the child process launched, so between claiming the id
  and that write there was a window where `status` found no pid, no summary,
  and called a perfectly healthy run `stalled`. Narrow on a local disk, wider
  on a synced folder, and permanent if the record write itself failed. The
  record is now written before the launch and gains its pid afterwards, through
  `os.replace` so a reader never sees half a file.
- **A broken process lookup no longer invents a crash either.** `_alive` shells
  out to `tasklist` on Windows and let the exception escape when it was missing
  or restricted, and it matched the pid as a substring of the whole line, so pid
  42 matched the `42,168 K` memory column of an unrelated process. It now asks
  for CSV and compares the pid as a field, and an unanswerable lookup means
  "believed alive" rather than "dead", because a wrong "alive" is corrected by
  the silence rule fifteen minutes later while a wrong "dead" is a false crash
  report that nothing takes back.
- **A reused process id no longer hides a crash.** `status` called a run
  `running` on the strength of the pid being live, and operating systems recycle
  pids. A crashed run whose pid had been taken by something unrelated reported
  `running` forever. A run that has written nothing for fifteen minutes is now
  reported `stalled` with an explanation, measured from its last transaction so
  a long legitimate model call is not mistaken for a crash.

### Changed
- **The update notice quotes a release headline instead of the version twice.**
  It read `qikly 0.3.5 is available + v0.3.5 (you have 0.3.4)`: the suffix is
  the GitHub release name, and `release.yml` titled every release with the bare
  tag, so the one line every existing user sees repeated the number it had
  already said. A version section in this file may now open with a
  `> one line` headline; the workflow lifts it out, titles the release
  `vX.Y.Z: that headline`, and keeps it out of the notes body. The notice
  strips the version prefix, drops a title that is only a version, and cuts
  anything past 64 characters, because it prints on every invocation and the
  title comes from a remote API. Twelve tests pin it, including that the line
  stays ASCII: it goes to a Windows console, which has cost this project a
  debugging session before.

## 0.3.5

### Changed
- **The provenance line is first person and carries a byline.** "This library's
  author worked in that setting" named nobody while speaking about them in the
  third person, which reads oddly for a claim about the writer's own
  experience. It now says "I worked in that setting", with
  `Built by Gal Arav` under it, and the landing page footer carries the same.
  For a tool whose whole argument is a methodological claim about test
  validity, a named person standing behind it is evidence rather than
  decoration.
- **The one-line summary no longer calls qikly a coding agent.** PyPI, the
  package docstring and the README's opening all described the whole tool as
  "an autonomous coding agent", while everywhere else in the project "coding
  agent" names the half that is deliberately denied the acceptance criteria.
  The summary therefore introduced the product as the exact thing the product
  argues you should not trust on its own. It now reads "Generates a test suite
  from acceptance criteria, then converges code against it with an agent that
  never sees those criteria", which keeps the mechanism and uses "agent" the
  way the other 106 occurrences do.
- **The Action can be pinned to a moving major tag.** Everything told a user
  `uses: gal-a/qikly@v0.3.4`, an exact patch, so nobody who copied a template
  ever received a fix: five patch releases shipped in two days and reached no
  existing user. `release.yml` now repoints `v0` after a successful publish,
  the two copyable templates use it, and the README explains both forms and
  why you would choose each. Exact pins remain supported.
- **The Marketplace listing is linked** from a README badge, the CI section and
  the landing page footer. Being listed and not saying so is a credibility
  signal left on the floor.
- **`qikly --explain` no longer prints a release title that repeats the
  version.** Releases here are titled `v0.3.4`, so the update notice rendered
  as "qikly 0.3.4 is available + v0.3.4".
- **The GitHub Release is now built by the workflow, with the artefacts
  attached.** The wheel and the sdist were only ever a workflow artifact, which
  expires, so the release page offered no way to install the exact thing that
  was published. They are now attached to the release, and the notes are read
  out of this file instead of pasted: three releases were written by hand and
  one of them was copied from GitHub's rendered page rather than the raw file,
  which silently dropped 22 bold markers and 64 code spans. The job creates the
  release if it is absent and updates it if it is not, so re-running is safe.
  Ticking the Marketplace box stays manual.
- **The release workflow no longer fires on the major alias it pushes.** It
  triggered on `v*`, which matches `v0` as well as `v0.3.5`, so moving the
  alias re-ran the release and failed four seconds later comparing tag `v0`
  against version `0.3.5`. Nothing could have been published, the guard is the
  step that stopped it, but it put a red X on the repository for something that
  had worked. The filter is now `v*.*.*`.

## 0.3.4

### Fixed
- **Every Gemini run printed a warning about a feature qikly does not use.**
  The SDK enables automatic function calling by default and warns, once per
  process, that using it through `generate_content` is not recommended. qikly
  passes no tools, so AFC had nothing to call and the warning reached every
  user's console and any recorded demo. It is now switched off in the request
  rather than filtered out of the log, since silencing a logger hides a message
  instead of answering it. Guarded on the config type, which is not present
  across the whole supported SDK range.

### Added
- **An offline request-shape test for Gemini.** OpenAI and Anthropic were
  covered against fake SDKs and Gemini was not, because its SDK is a hard
  dependency rather than an optional one. The effect was that the default
  provider, the one every first run uses, had nothing checking what it
  actually sent. Seven tests now pin the model, the output budget, the seed and
  temperature pairing, the refusal when no key is set, and that AFC stays off.

### Changed
- **The Action's Marketplace name and description.** GitHub rejects a name
  matching any existing action, user or organisation, and a dormant
  organisation already holds `qikly`. The Action is now `Qikly Test
  Generation`, which is also what someone browsing the Actions picker searches
  for; the mechanism stays in the description, which was over the 125
  character limit and is now 108. Nothing about `uses: gal-a/qikly@v0.3.4`
  changes.

## 0.3.3

### Fixed
- **A run summary recorded the wrong model whenever the provider was
  overridden.** `settings.yaml` pairs a provider with a model, and the
  provenance block read the two independently: environment first, settings
  second. Running with `LLM_PROVIDER=anthropic` and no `LLM_MODEL` therefore
  recorded `provider: anthropic` with `model: gemini-3.5-flash-lite`, a
  configuration that cannot exist, while the usage report for the same run
  correctly showed `claude-sonnet-5`. This mattered more than a cosmetic slip:
  every stored figure here carries its model, because a convergence rate
  belongs to a model and a configuration as much as to the tool, and the
  research harnesses read these files. It failed silently, attributing one
  model's numbers to another. The model now follows the provider that actually
  ran, `router.default_model_for()` exposes each provider's own default, and a
  test asserts provider and model can never come from different providers.
  Found on 2026-09-08 by running the demo against OpenAI and Anthropic, and
  reproduced twice.
- **The auth message read as broken English for two of the three providers.**
  0.3.1 phrased the expected key shape to sit after "normally 39 characters",
  which is true for Gemini alone, producing "a openai key is normally starting
  sk- or sk-proj-". The clause is now plural, so no article has to agree with a
  provider name nobody can predict, and each shape supplies its own verb. A
  provider with no known shape still gets no clause rather than a guessed one.

## 0.3.2

### Fixed
- **The variable named in an auth failure survives the process boundary.**
  0.3.1 made that message name the variable the key came from, and then named
  the wrong one for every real run. A run is a parent process and one child per
  task; the parent normalises `GEMINI_API_KEY` into `API_KEY` before spawning,
  so the child inherits an `API_KEY` that is already set and reported that as
  the source. Users were sent back to a variable they had never touched, which
  is the exact bug 0.3.1 set out to fix, one level down. The provenance now
  travels to the child alongside the key. A key the user really did set in
  `API_KEY` is still reported as `API_KEY`, and a test pins both directions.

### Changed
- The README's answer to "why not just add a reviewer agent?" is shorter. The
  passage explaining why a reviewer cannot reach this took fifty-one words to
  say what thirty-seven say, and stated the same point twice in the abstract.
  No claim changed.

## 0.3.1

### Fixed
- **An auth failure now names the variable the key came from.** Every provider
  hardcoded "check `API_KEY` for typos", which is the wrong advice for the
  common case: a key set in `GEMINI_API_KEY`, `OPENAI_API_KEY` or
  `ANTHROPIC_API_KEY` and normalised into `API_KEY` internally. A user who had
  never set `API_KEY`, and for whom it was not set, was told to go and check
  it. The message now gives the variable actually read, that key's length, and
  the shape the provider normally uses, so a key that is one character too long
  is visible at a glance. Found on release day against a real key.
- **A key that cannot be a key is refused before a model call is made.**
  Leading or trailing whitespace, wrapping quotes the shell did not strip, a
  byte order mark, a control character, an embedded space or a non-ASCII
  character all now fail immediately, naming the variable at fault, rather than
  being spent on a request the provider will reject. Length and prefix are
  deliberately **not** grounds for refusal: providers add formats without
  notice, and a stale refusal costs a user their whole run while a stale hint
  costs a sentence.

### Changed
- The license badge and the remaining relative links in `README.md` are
  absolute, so they resolve on the PyPI project page. Relative links render
  only on GitHub, and the 0.3.0 page shipped with fourteen of them dead.
- `project.urls` now points at the landing page and adds Issues and Changelog,
  so the PyPI sidebar links somewhere other than the repository.


### Released in 0.3.0, undocumented there

These shipped inside the `v0.3.0` tag but the changelog still filed them under
Unreleased, so the published 0.3.0 release notes omit them. `git ls-tree
v0.3.0` shows the three design documents present and `azure.py` absent. They
are recorded here rather than moved up into 0.3.0, because that release's notes
are already published and PyPI freezes a release's description at upload, so
0.3.0 can never be made to tell the whole story. This is where a reader will
now find it.

- **`docs/DESIGN.md` is now three documents**, because one 7,500-word article
  asked a reader to finish the argument, the evidence and the architecture in
  one sitting to get any of them. Nothing was cut.
  - [`design_1_case_study.md`](docs/design_1_case_study.md), the argument and
    one `CALC_TAX` repair followed end to end.
  - [`design_2_performance.md`](docs/design_2_performance.md), three sweeps,
    the benchmark defect corrected between them, and the withdrawn results.
  - [`design_3_mechanism.md`](docs/design_3_mechanism.md), the five agents, the
    FIX and PATCH separation, and the reference appendix.

- **The Azure OpenAI provider was removed.** Three providers ship: Gemini, OpenAI, Anthropic.
  Azure was a near-duplicate of the OpenAI path with an extra endpoint variable,
  and every SDK carried is somebody else's release schedule to track. It is in
  the git history and can come back when someone asks for it.

- **The Anthropic provider was broken.** `anthropic` SDK 1.x removed
  `temperature` from `messages.create()`, so any run with `LLM_PROVIDER=anthropic`
  raised `TypeError` before a request was sent. Anthropic now has no determinism
  lever at all, and the docs say so.
- **A non-GNU `patch` is now told apart from a failed hunk.** Apple and BSD ship
  an implementation that rejects `--fuzz`, without which no generated diff can
  apply; the run used to spend its whole budget regenerating patches that could
  never land.
- The missing-`patch` error now names how to install one, per platform.

## 0.3.0

First public release, and the first version number that will ever appear on
PyPI. This project was developed privately for months, and 0.3.0 as its first
public version says the tool has been well exercised: 871 offline tests in the
tree you clone, a seven-environment CI matrix, and end-to-end runs on Ubuntu,
Windows and macOS. Some bugs will still be there, so feedback on this first
public release is very welcome.

It goes backwards from the 1.1.0 in the private repository on purpose.

**On the `research/` files named below.** Five ship and eight do not, and the
entries here describe what a measurement found rather than what you can rerun.
`research/README.md` labels every harness public or private and says why; if a
file mentioned in this changelog is not in your copy, that is the reason and
not a packaging fault. The ones that ship are `backanalysis.py`,
`mutation_test.py`, `stage_breakdown.py`, `stats_helpers.py` and the README.

`1.x` promises a stable public API. `--init`, `--scaffold`, `--resume`,
`--check-criteria` and `--version` were all added in the two days before this
release, and the command surface is going to keep moving. Under semantic
versioning `0.y.z` says exactly that: anything may change. Nothing had been
published, so no version number was ever claimed and this costs nobody an
upgrade.

The tags `v1.0.1` and `v1.0.2` stay in the private history. What follows is
everything in them.


A fresh `pip install qikly` is now runnable on its own, a run that dies can be
continued instead of paid for twice, and there is a measurement that can tell
a stricter suite from a wrong one.

**A new project takes one command.** `qikly --init` creates the layout, a
starter task and a fixture in whatever directory you are standing in, and
never overwrites an existing file. Before this, an installed copy had nowhere
to put a task, so PyPI was only useful to someone who had already cloned a
project layout from somewhere.

**Code you did not write takes one more.** `qikly --scaffold module.py` reads
the file and writes the task for it: module path, the real signatures of every
public function with their annotations, private helpers left out, and a
guessed entrypoint labelled as guessed. It writes `TODO` for `requirements`
and `acceptance_criteria` and will not fill them in, because criteria derived
from an implementation can only describe what that implementation already
does. A test asserts it stays that way.

**A dead run can be continued.** `--resume` keeps the suites and
implementation a previous attempt left on disk rather than regenerating them.
It reads the disk rather than trusting the flag, so resuming with nothing
there behaves exactly like a fresh run.

**A run says what it cost.** Calls and tokens per model are printed at the
end. Money is an estimate from a static price table and is labelled as one
everywhere; a model missing from the table contributes nothing rather than a
guess. `QIKLY_MAX_CALLS` caps a run by counting calls, not the estimate, so
the limit still holds when the price table goes stale.

**A rate limit no longer ends a run.** Transport failures retry with jittered
backoff and honour a provider's own requested delay. Refusals that retrying
cannot fix are raised at once, which matters because a spending cap and
depleted prepayment credits both arrive wearing a 429.

**Specifications can be checked before they are run.** `qikly --check-criteria`
asks in one model call whether any implementation could satisfy both the
requirements and the acceptance criteria. It is advisory and changes nothing,
and it exits non-zero on a contradiction so a pipeline can gate on it.

**Wrong rejections are measurable.** A task config may now name a
`reference:` implementation, written by hand and never shown to any agent.
`research/false_rejection.py` asks whether a generated suite refuses it.
Everything measured before this could say a suite was stricter; nothing could
say it was better. `MERGE_STOCK` ships a reference.

**Strictness is measured by verdict direction.** The previous cross-arm check
counted a looser suite rejecting stricter code as evidence the looser bar was
strict, so it recorded symmetry even when refinement worked. Its replacement,
`research/strictness.py`, runs the same fixture rows through both
implementations one row at a time and compares verdicts, which no difference
in suite size can influence.

**Fixes.** A project `addopts = "-q"` combined with the tool's own `-q`
suppressed pytest's count line entirely, silently zeroing a whole run's
measurement; all four pytest invocations now pass `-o addopts=`. A tree-wide
punctuation substitution had corrupted static text in all three report
modules, which now have guards. Experiment leftovers could reach the bundled
tasks directory and ship in the wheel; they are ignored and CI checks for
them. `load_target_files` failed on cross-drive paths.

**Tests.** 315 to 500, still offline, still no credentials needed.

## 1.0.2

Everything between 1.0.1 and here is collapsed into one release, because none
of it was ever published. There is no installed copy anywhere running an
intermediate version, so squashing three unreleased entries into the one that
ships is tidying rather than rewriting history.

**Renamed to qikly.** The distribution on PyPI is `qikly`, the import package
is `qikly`, and the console scripts are `qikly`, `qikly-all`, `qikly-report`,
`qikly-metrics` and `qikly-diff-criteria`. Environment variables are
`QIKLY_PROJECT_ROOT`, `QIKLY_NO_VERSION_CHECK` and `QIKLY_TRACEBACK`. A landing
page lives in `docs/` and is published at test.qikly.com.

**The package has tests.** It had none: 5,764 lines and nothing watching, which
is why every spot check turned up a bug. Now 315, all offline, about eleven
seconds. `tests/test_withholding.py` is the one that matters: no acceptance
criterion reaches the coding agent's FIX or PATCH prompt, and a new call site
cannot bypass the strip.

**Three silent bugs, each found by writing those tests.** All of the kind that
produce a plausible wrong answer rather than an error.

`_parse_counts` read the literal last line of pytest's output to find the
summary. Output is stdout and stderr concatenated, so anything a plugin wrote
to stderr landed after the summary and every count silently became 0/0. Every
number this project reports passes through that function.

`load_target_files` called `os.path.commonpath` on a path the model chose. On
Windows that raises for a path on another drive, so a FIX naming one ended the
run with a traceback instead of having its suggestion ignored. A containment
check has to fail closed.

A tree-wide replacement of em dashes turned the missing-value placeholder in
all three report modules into a bare comma and rewrote report titles and
sentences, including in the README's own limitations section. Missing values
now render as `n/a`. Static guards in `tests/test_no_text_artefacts.py` scan
every source file and every published document so it cannot happen quietly
again.

**Per-agent model routing.** The four agents and the three test stages can each
run on their own provider and model, configured under `agents:` in
settings.yaml. Fixed while building it: switching provider left `API_KEY` on
the previous provider's key.

**Test generation can scale with the bar.** `test_generation.criteria_per_batch`
splits the acceptance criteria into batches and makes one generation call per
batch, writing one file per batch. It exists because of a measurement: across
67 archived suites, refinement raised the criteria count 54% while the
generated suite got 6% smaller, so tests per criterion fell from 2.21 to 1.32.
One call appears to produce roughly a fixed amount of test code however much
bar it is handed. Default is 0, the single-call behaviour every published
number was measured under.

**Research.** `research/escaped_faults.py` measures escaped faults rather than
a detection rate, converges one implementation per arm, and checks whether each
arm's suite accepts the other arm's code. At 16 pairs across 5 seeds it still
finds no effect from criteria refinement, and two premises died on the way:
refined criteria do not reliably produce more code, and the suite does not grow
when the bar does. Documented in the README, the research index and
`docs/DESIGN.md` rather than buried.

**CI** runs the suite on Ubuntu and Windows across Python 3.10 and 3.12, builds
the wheel, installs it into a clean environment, and checks the packaged data
actually ships.

## 1.0.1

First tagged release, and the baseline the measurements in
[docs/design_2_performance.md](docs/design_2_performance.md) were taken against: 427 runs across 10 tasks in
4 problem domains, 45,261 test executions. Pin this version to reproduce them.

**Added**

- `--demo`: runs one task end to end in a throwaway `demo/<timestamp>/` project
  root and prints what it built. Writes nothing outside that directory, so a
  first run leaves the working tree untouched. Console output is saved
  alongside the run's other logs.
- `seed:` block in a task config, supplying a starting implementation or
  per-stage test suites instead of generating them. Seeded artefacts are
  installed after the workspace reset rather than instead of it, so repeated
  runs stay comparable. Seeded suites are validated before the run starts.
- Provider-conventional API key variables are accepted alongside `API_KEY`:
  `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `AZURE_OPENAI_API_KEY`.
- `docs/DESIGN.md`: the reasoning behind the tool, the measurements, and where
  it falls short.

**Fixed**

- Patch application derived its strip level from a fixed assumption that every
  diff carries `a/` and `b/` prefixes. A diff with bare destination paths had
  its first real path component stripped instead, so the patch landed in a
  parallel tree, applied cleanly, and left the implementation untouched while
  consuming an attempt. The strip level is now derived from the diff's own
  headers, and a modification resolving outside the task's code directory is
  rejected.
- Transport failures reached the user as a full traceback through several
  library layers. A dropped connection, an unresolvable host or a timeout now
  produces one actionable sentence. `QIKLY_TRACEBACK=1` restores the full stack.
- Reports are no longer attempted for a run that never wrote a log, which
  previously buried the real error under three "no transaction log found"
  messages.

**Documentation**

- README rewritten as a fast-start guide with a worked walkthrough for running
  against your own data and fixtures; the long-form material moved to
  `docs/DESIGN.md`.
- Corrected task counts and per-stage failure figures throughout. Earlier text
  described a single run of nine tasks; the figures are now from the 427-run
  sweep and the tenth task is included.
