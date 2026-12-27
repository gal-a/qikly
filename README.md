# qikly

<!-- The MCP Registry proves that whoever lists a server owns the package it
     points at, by looking for this line in the README that PyPI serves. It is
     a comment so it does not render, and it must match the `name` in
     server.json exactly. -->
<!-- mcp-name: io.github.gal-a/qikly -->

[![3,600+ tests](https://img.shields.io/github/actions/workflow/status/gal-a/qikly/ci.yml?branch=main&event=push&label=3%2C600%2B%20tests)](https://github.com/gal-a/qikly/actions/workflows/ci.yml)
[![pypi](https://img.shields.io/pypi/v/qikly?color=blue)](https://pypi.org/project/qikly/)
[![python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)](https://pypi.org/project/qikly/)
[![license](https://img.shields.io/badge/license-Apache%202.0-blue)](https://github.com/gal-a/qikly/blob/main/LICENSE)
[![gal-a/qikly MCP server](https://glama.ai/mcp/servers/gal-a/qikly/badges/score.svg)](https://glama.ai/mcp/servers/gal-a/qikly)

[Website](https://qikly.com) · [Start here](https://github.com/gal-a/qikly#start-here) · [Use it from your agent](https://github.com/gal-a/qikly#use-it-from-your-coding-agent) · [What it has caught](https://github.com/gal-a/qikly#examples-of-what-qikly-has-actually-caught) · [Where it fits today](https://github.com/gal-a/qikly#where-it-fits-today) · [Full guide](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md) · [Privacy](https://github.com/gal-a/qikly#privacy)

**Find out what your tests miss.** Free, no key, about 30 seconds, from your
project's root folder, pointed at any module of yours that has tests:

```
pip install qikly
qikly --score your_module.py
```

If your tests already run in a uv project, you can skip the install step.
Run `uv run --no-sync --with qikly qikly --score your_module.py`.
[More ways to run qikly with uv](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#installing-with-uv).

qikly is built on **Independent Spec-Driven Development (ISDD)**, a term introduced in
[this article](https://towardsdatascience.com/a-google-team-measured-half-of-my-argument-and-left-the-other-half-open/): the tests are
written from the spec, and the coding agent never sees the acceptance checks.

Install into a virtual environment when you can: qikly pulls in a provider SDK,
so a bare install can upgrade a package your project pinned. The
[quick start on your own data](https://github.com/gal-a/qikly/blob/main/docs/QUICK_START_ON_YOUR_OWN_DATA.md)
has the two-line setup, and the second reason it matters here.

[![qikly --score on the bundled pricing example: 10 of 13 planted faults missed, and three of the questions they leave open](https://raw.githubusercontent.com/gal-a/qikly/main/docs/images/qikly_score.gif)](#start-here)

It plants faults in a copy of your code, one at a time, and turns each one your tests
miss into a question about behaviour nothing checks. Nothing of yours is changed. Step 3
below writes tests for those gaps from acceptance criteria the coding agent never sees.
[Watch a 10-minute walkthrough](https://www.youtube.com/watch?v=paNIbTQPkmk), with English subtitles.

## What --score does: your code is a house, your tests are its smoke detectors

Think of your code as a house and your tests as its smoke detectors. qikly is the
inspector: it puffs fake smoke into one room at a time and notes which rooms stayed quiet.

```text
untouched code -> do your tests fail? -- yes --> stop, exit 1 (fix that test first)
                         | no
                         v
copy + fault 1 -> your tests -> a test fails   -> caught  (a detector sounded)
copy + fault 2 -> your tests -> all still pass -> missed  -> a question, not a bug
...
files your tests never ran -------------------> missed  (named in never_ran)
                                                   |
                                                   v
                      tally: 13 of 14 caught, plus a question for each miss
```

Every row in this table is what `qikly --score` does. The flags that change it are in the table after it.

| Block | In the house | In your code |
|---|---|---|
| **Setup** | 🏠 The inspector walks in with a floor plan | You name the code; qikly finds the tests that import it |
| **The test** | 💨 Smoke goes into a practice copy of the house, one room at a time | **Mutation testing**: each **mutant** (a small planted fault) goes into a copy; your files are never changed |
| | ▶️ Detectors sound or stay quiet | Your tests run against each mutant; a failing or timed-out test **kills** it |
| | 🚨 A detector already sounding before any smoke | The **baseline**: one of your existing tests fails on untouched code, so qikly scores nothing and exits 1. Fix that test first |
| **The result** | 🔔 A detector sounded | A **caught** fault, a **killed** mutant: a test failed or timed out with the fault planted |
| | 🔇 Smoke no detector noticed | A **missed** fault, a **surviving mutant**, turned into a question such as "what should happen at exactly 100?". `--scaffold` starts from these questions. A question, not a bug |
| | 🚪 A room where the smoke changes nothing | Some misses are **equivalent mutants**, changes no test could notice. qikly cannot tell which, so you decide: skip a question only when you judge the change could not be noticed. `# qikly: skip` on a line stops faults being planted there |
| | 🔌 Rooms with no detector wired in | Scored files your tests never ran, named in `never_ran`; their faults count as missed |
| | 📋 The tally | The **mutation score**: faults caught out of faults planted, for example 13 of 14. A high score shows your tests noticed most changes, not that the code is correct |
| | 📏 A reading with a margin | When only a sample is planted, the report may add an upper limit on the share of all possible faults your tests miss ("miss at most X%, at 95% confidence"). Not shown when every fault is planted |
| **The report** | 📝 The inspector's notes | The report on screen, with a question for each missed fault |
| **In CI** | 🔁 An inspection on every change to the house | No model and no key, so it can run on every pull request; see "Using --score in CI" below |

Other flags: what `--score` plants and runs, its report, and what comes next.

| Block | In the house | In your code | Flag |
|---|---|---|---|
| **Setup** | 📌 Naming the detectors yourself | The tests to run, instead of the ones qikly finds | `--with-tests PATH` |
| | 🔨 Only the rooms rebuilt this week | Only the lines changed since `REF`; every fault there is planted, up to 150 | `--changed-since REF` |
| | ➕ More kinds of smoke | Extra kinds of fault: arguments, None, strings, loops, or all. Off by default so scores compare | `--score-kinds KINDS` |
| | 🧪 Your own smoke | Your own faults, one JSON line each, scored apart and not counted by `--max-missed` | `--extra-faults FILE` |
| **Sample and speed** | 🔢 A smaller or larger sample | How many faults are planted | `--score-mutants N` |
| | 🌫️ Smoke in every room, not a sample | Plant every fault qikly can find; it says how long first. Not with `--score-mutants` | `--score-exhaustive` |
| | 🎲 The same dice every visit | The same seed plants the same faults, so two scores compare | `--score-seed N` |
| | 👷 Several inspectors at once | How many faults run at once, each in its own copy; 1 runs one at a time | `--score-workers N` |
| **The result** | 🔍 A detector that sounded by chance? | Each caught fault runs again; a catch that does not repeat is listed as unstable, left out of the caught count, and counted as missed in the upper limit on the margin row above. `--max-missed` does not count it. About twice the time when every fault is caught | `--score-recheck` |
| **The report** | 🤖 The notes, for a machine | One JSON document instead of the report, with a `comment` ready to post on a pull request | `--json` |
| | 🛑 Fail the inspection above a limit | Exit 3 when more of the faults qikly planted (not `--extra-faults`) are missed than `N` | `--max-missed N` |
| **Next** | 🛠️ Add detectors where it stayed quiet | `--scaffold` writes a task file from the questions, `--tasks` writes tests (needs a key), `--take-tests` copies them in and runs them | `--scaffold`, `--tasks`, `--take-tests` |
| | 🔥 A real fire, possibly | A new test written from the documentation (not one of your existing tests) that fails on your untouched code may be a bug: check it by hand | `--take-tests`; the `--score` report says when to check by hand |
| **A second check** | ⚡ A frayed cable in a socket: does the breaker trip? | A separate check, not part of the smoke picture: it edits valid inputs in small ways and lists broken ones your code still accepts. Runs on its own; accepting one is not a bug by itself | `--bad-inputs` |

### How passing tests can still miss a change

All your tests can pass and still miss a change. Here are four common ways. qikly shows the first
three as misses, each asked as a question; the fourth needs a test written from your spec.

| Case | In the house | What qikly shows | What it means |
|---|---|---|---|
| Blind | A test runs this code, but its checks are too weak to notice a change | The faults are missed, each asked as a question | A pass is not the same as noticing a change |
| Missing | No test runs these rooms | Those faults count as missed, and any scored file no test imports is named in `never_ran`; if no scored file is reached, qikly gives no score | Code nothing runs cannot fail |
| Switched off | Skipped or left-out tests never run | Those faults count as missed unless another test notices them; `--score --json` gives the number of skipped tests and their reasons under `baseline_tests` | A skipped test passes and notices nothing |
| Wrong expectation | A test and the code agree on a wrong answer | Usually scored as caught: a planted fault still changes the output the test checks | Scoring cannot see this. A test written from your spec can: one that fails on your untouched code is listed for you to check by hand, and it may be a real bug |

Muting or deleting a test that would sound keeps your tests green. The smoke is still there, so
qikly counts that room as missed unless another test notices it. Some misses are changes no test
could notice, so even good tests rarely score a perfect 100%; qikly cannot tell those from real misses, which is why each
miss is a question.

<details>
<summary>Using --score in CI: the flags, exit codes and statuses</summary>

`--score` needs no model and no key, so it can run on every pull request. The example workflow is
`docs/examples/qikly-score-pr.yml`, and [Score the tests on a pull request](https://github.com/gal-a/qikly/blob/main/docs/SCORE_PULL_REQUESTS.md) has the full detail.

| Flag | What it does in CI |
|---|---|
| `--changed-since REF` | Plants faults only on the lines this branch changed since `REF` (for example `origin/main`), including work not yet committed |
| `--json` | Prints one JSON document instead of the report: `status`, `planted`, `caught`, `missed`, `files`, and a `comment` ready to post |
| `--max-missed N` | Exits 3 when more built-in faults are missed than `N`; `0` fails on any miss. Run it as advice first, because some misses are equivalent mutants |

`--score-seed`, `--score-kinds` and `--score-recheck` work the same in CI; see the flags table above.

| Exit code | Meaning |
|---|---|
| 0 | Scored, or nothing to score. Misses do not change this |
| 1 | Could not score, for example the tests fail before any fault is planted |
| 2 | The command needs correcting |
| 3 | More faults were missed than `--max-missed N` allows |
| 130 | Stopped from the keyboard before anything was planted |

| `status` in the JSON | Meaning |
|---|---|
| `scored` | Faults were planted and your tests were run against each one |
| `nothing_changed` | The changed lines hold nothing the chosen kinds of fault change. Exit 0. `--score-kinds all` may find something to plant |
| `not_scored` | qikly could not score; `reason` says why |

A failed check does not block a merge by itself. To block one, require the `score` check in your branch rules, and delete the `paths` filter from the workflow: a pull request the filter skips never reports the check.

</details>

The inspector checks only the kinds of change qikly plants, and a good score does not show
the code is correct.

## Why use qikly?

Tests written from the same context as the code, or from the code itself, can
only agree with it. A student who writes the exam paper, writes the answer key
and then sits the exam will pass. That is what happens when one model is given
the acceptance criteria and asked to produce both the implementation and the
suite that checks it. Everything goes green, and the green can mean nothing.
**qikly takes the answer key away from the student: the tests come from
acceptance criteria the coding agent never sees, and they run on your code.**

[![qikly: the coder never sees the answer key, because its tests come from criteria it was never shown](https://raw.githubusercontent.com/gal-a/qikly/main/docs/images/qikly_hero.png)](https://qikly.com)

*From one logged run: the test said a rate may not exceed 100. The coding agent never saw
that rule, learned it from the failing test, and added `or rate > 100` itself.*

**Run on 50 Python libraries:** the tests of the 30 young ones missed 41% of the planted
faults, and those of the 20 mature ones 17% ([the study, on Towards Data Science](https://towardsdatascience.com/i-mutation-tested-50-python-libraries-tests-in-the-young-ones-missed-41-of-planted-faults/)).
It also surfaced 4 real problems; 2 are fixed so far.
[What it has caught](#examples-of-what-qikly-has-actually-caught).

## Start here

**Before you start**, three things:

1. **Install qikly** in your test environment with `pip install --upgrade qikly`
   or [run it with uv](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#installing-with-uv).
   [What it installs](https://github.com/gal-a/qikly/blob/main/docs/DEPENDENCIES.md): four packages.
2. **Set one API key**, for steps 2 and 3: Google Gemini (free tier, no card),
   Anthropic or OpenAI. In the terminal you will run qikly from:

   ```bash
   export GEMINI_API_KEY="..."          # macOS and Linux
   $env:GEMINI_API_KEY = "..."          # Windows PowerShell
   ```

   [Getting a key, and the other two providers](https://github.com/gal-a/qikly/blob/main/docs/PROVIDER_KEY_SETUP.md).
   Step 1 needs no key; without one, step 2 leaves every answer for you to
   write.
3. **Check your tests pass on their own**, from your project's root folder:
   `python -m pytest`. qikly runs them the same way, so a missing package or
   the wrong Python version stops step 1 too.

Then run these from that root folder. Each takes one module or a whole
folder, and the same path in every step:

```bash
qikly --score my_module.py       # 1. what your tests miss         free, no key
qikly --scaffold my_module.py    # 2. the drafted spec, to check   a fraction of a cent
qikly --tasks my_module.py       # 3. the run                      a cent or so
```

1. **`--score` scores the tests you have** and names the planted faults they did not notice,
   each as a question. It finds your tests itself, or takes `--with-tests tests/`.
   This score covers only the kinds of change qikly plants. It does not show that the
   code is correct or that error paths are tested.
2. **`--scaffold` drafts the spec** as a task file. With a key, a spec agent answers each
   question from your README, docs and docstrings, never your code, and marks what it could
   not decide as a TODO for you:

   ```yaml
   #? What should apply_discount(100, 100) do?
   #? Answer below drafted by qikly from your README, docs or docstrings: "...so a rate
   #? of 100 or more is rejected with ValueError". Keep it, or change it.
   - "apply_discount(100, 100) raises ValueError"
   ```

   `qikly --validate my_module.py` checks the file, free.
3. **`--tasks` runs it.** A test-writing agent writes tests from your criteria before any code is shown
   to it, and a separate coding agent, which never sees your criteria, repairs a copy of your
   code until the tests pass. Your files are never edited.
   `qikly --take-tests my_module.py` copies the new tests into your own tests folder.

This method is called **Independent Spec-Driven Development (ISDD)**: the tests come from the
spec, and the coding agent never sees the acceptance checks. The term was introduced in
[a Towards Data Science article](https://towardsdatascience.com/a-google-team-measured-half-of-my-argument-and-left-the-other-half-open/) and
[covered by TechGig](https://techgig.com/news/software-devops/google-research-validates-spec-driven-test-generation-benefits/134752506).

[The task file and the three steps in detail](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#the-task-file-step-by-step).

**Try it on a worked example first:** [`docs/examples/`](https://github.com/gal-a/qikly/tree/main/docs/examples)
has a one-module project and a two-module folder, each with its task files
as they look once answered, to compare yours against.

### Other ways in

| If you want to | Run | Costs |
|---|---|---|
| **Watch a real run** end to end, on a bundled task | `qikly --demo` | needs a key, about half a minute and well under a cent |
| **Start from a finished example** in a project of your own | `qikly --example` | nothing to set it up |
| **See the split for yourself**, on a bundled task | `qikly --explain CALC_TAX` | nothing, no API key |
| **Write a task from nothing** | `qikly --init` | nothing to set it up |

## qikly beside other tools

qikly does not replace a linter or a type checker. It works on the testing side: finding gaps,
trying problem inputs and writing tests.

<img src="https://raw.githubusercontent.com/gal-a/qikly/main/docs/images/where_qikly_fits.png" width="640" alt="Twelve open source Python tools and what each does. Ruff, mypy, Pyright, Bandit and Semgrep check code without running it. coverage.py and mutmut show test gaps. Hypothesis and CrossHair find problem inputs and write tests. Schemathesis finds problem inputs in web APIs. Pynguin writes tests. qikly shows test gaps, finds problem inputs and writes tests, and writing tests needs an LLM API key.">

## What it is for

Built for **self-contained Python modules that transform data**: ETL, merges, calculations,
validation. That is where a wrong answer looks like a right answer.

**Most useful when somebody or something else wrote the code:** see the
[use cases, most valuable first](https://github.com/gal-a/qikly/blob/main/docs/design_3_mechanism.md#what-you-already-have-decides-how-you-use-it).
It does not fit an existing large repository yet: see [Where it fits today](#where-it-fits-today).

## The commands at a glance

| You want to | Run | Needs a model key? | What you get |
|---|---|---|---|
| Know which of your tests would not notice a change | `qikly --score my_module.py` | No | A list of changes no test caught, each as a question about behaviour nothing checks |
| Check just a pull request | `qikly --score src --with-tests tests --changed-since origin/main` | No | The same, on the changed lines only, and as a pull request comment through the [workflow](https://github.com/gal-a/qikly/blob/main/docs/SCORE_PULL_REQUESTS.md) |
| Try mistakes your coding agent thinks of | [`qikly --score my_module.py --extra-faults faults.jsonl`](https://github.com/gal-a/qikly/blob/main/docs/EXISTING_CODE_AND_HELPERS.md#faults-of-your-own---extra-faults) | No | Whether your tests notice faults written in that file, counted apart from the score |
| See which broken inputs your parser still accepts | `qikly --bad-inputs catalog.yaml` | No | Inputs your code accepted that it may be wrong to accept |
| See what the coding agent is not shown | `qikly --explain CALC_TAX` | No | The withheld criteria, side by side |
| Check your task files | `qikly --validate my_module.py` | No | Problems in the spec, before any model is called |
| Turn a missed change into a test | `qikly --scaffold my_module.py`, answer the questions, then `qikly --tasks my_module.py` | Yes | Tests written from your answers by an agent that does not see your code, and a repair loop for the code |
| Get pytest drafts for one module, to read and keep | `qikly --scaffold my_module.py`, answer the questions, then `qikly --propose-unit-tests --tasks my_module.py` | Yes | Drafts saved as `.py.txt` files for you to review, from one paid call on your own key that prints its provider, model and limits first |

The evidence so far is small and uneven: see [what it has caught](#examples-of-what-qikly-has-actually-caught)
and [where it fits today](#where-it-fits-today).

## Use it from your coding agent

qikly runs as an [MCP](https://modelcontextprotocol.io) server, tested in VS Code and Claude Code
so far. With [uv](https://docs.astral.sh/uv/) installed there is nothing else to install. In Claude Code:

```bash
claude mcp add qikly -- uvx --from "qikly[mcp]" qikly-mcp
```

In VS Code: [Install qikly MCP](https://vscode.dev/redirect/mcp/install?name=qikly&config=%7B%22name%22%3A%22qikly%22%2C%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22--from%22%2C%22qikly%5Bmcp%5D%22%2C%22qikly-mcp%22%5D%7D).

**No qikly tool returns your acceptance criteria**, on success or on failure.
[`docs/mcp.md`](https://github.com/gal-a/qikly/blob/main/docs/mcp.md) has the tools, other hosts and troubleshooting.

The qikly Skill tells your agent when and how to use qikly. The marketplace
installs the Skill. To run commands, the agent needs the CLI or uv.
[Install it from the marketplace in Codex or Claude Code](https://github.com/gal-a/qikly/blob/main/docs/skill.md#from-the-marketplace),
or use [`qikly --install-skill` for a project-local copy](https://github.com/gal-a/qikly/blob/main/docs/skill.md#from-the-qikly-package).
[Where the Skill has been seen to load](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#the-skill-where-it-has-been-seen-to-load).

## The idea

qikly takes the answer key away from the student. It writes a test suite from
acceptance criteria kept apart from the code. To show that the suite can fail,
a separate coding agent that never sees the criteria repairs a copy of your
code, or writes a new implementation with `--fresh`, until every test passes or
a retry budget runs out, recording every failure, every piece of reasoning and
every diff.

<!-- An image rather than a mermaid block, because PyPI prints mermaid as source.
     It is rendered from the diagram in docs/design_1_case_study.md by
     tools/render_flow_diagram.py, and a test fails when the two drift. -->
<img src="https://raw.githubusercontent.com/gal-a/qikly/main/docs/images/qikly_flow.png" width="660" alt="How a run works. The full specification splits into requirements plus interface, which both agents receive, and acceptance_criteria, which only the test-writing agent receives and which never reaches the coding agent. The coding agent writes the implementation, the test-writing agent writes the pytest suite, and the suite runs. A pass gives converged outputs: code, suite and audit trail. A fail sends pytest's output for the failing tests back to the coding agent as the repair loop, with no acceptance criteria, until the retry budget is spent and the run stops without converging but keeps the audit trail. Unit tests alone are written last, from the code.">

**Purple is what the coding agent can see. Teal is what the standard is
written from.** They never touch. A run that never converges is still worth having: it exits
non-zero, names the blocking tests, and keeps the same complete record. The purple arrows are the repair loop, and that is where
almost all of a run happens: a failing suite sends the agent pytest's output for the failing test,
including its source, it produces a FIX and a PATCH, and the suite runs again,
until the stage passes or the retry budget runs out. It never sees the criteria
themselves, so it cannot write code shaped to a bar it was handed.
`tests/test_withholding.py` fails the build if any call site lets one through.

A run works through three stages, `integration` then `system` then `unit`:

1. **Integration and system tests are generated first**, from the spec alone,
   before any code exists. They cannot see an implementation because there is
   not one yet.
2. **The coding agent writes the implementation**, from the spec minus the
   criteria.
3. **pytest runs.** On failure the model produces a **FIX** (failure summary,
   root cause, plan, and the files it intends to touch) and then a **PATCH**
   (a unified diff of only those files), applied all or nothing. Repeat until
   the stage passes or the budget is spent.
4. **Unit tests are generated last**, once real code exists for them to name.
   This is the only stage allowed to see the implementation.
5. **Clearing a stage re-runs the earlier ones**, so a later fix cannot
   silently break something that already passed.

Most AI test generators write tests from the code, so they can only describe what it already does.
qikly writes the integration and system tests from your acceptance criteria before reading any code,
and `qikly --explain <MY_TASK>` shows, offline and free, what each side was given.
[What makes this different](https://github.com/gal-a/qikly/blob/main/docs/design_3_mechanism.md#what-makes-this-different).

## Two free checks on what your tests are not measuring

**Which criteria your data cannot reach.** `qikly --validate` says when a criterion names a value
no input row holds, so its test passes whatever the code does.

**What your suite would not have noticed.** `qikly --score-suite --tasks X` breaks your converged
code one place at a time and lists what the suite did not notice.

**Which broken inputs your code still accepts.** `qikly --bad-inputs` edits valid inputs in small
ways and lists the edited ones your code still accepts. Free, no model call.

```bash
qikly --bad-inputs target=parser:parse seeds=samples/
qikly --bad-inputs target=parser:parse seeds=samples/ reference=ref:check timeout=10
qikly --bad-inputs my_check.yaml
```

Keys: `target`, `seeds`, `reject`, `after`, `reference`, `catalog`, `timeout` and, under `runs:`,
`name`. [Bad inputs, in full](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#bad-inputs-in-full).

## When a run does not converge

A stall is a normal outcome, not a broken tool: the run exits non-zero, names
the blocking tests, keeps the whole record, and ships nothing.

The first thing to try is **a stronger model**. Then see
[troubleshooting](https://github.com/gal-a/qikly/blob/main/docs/TROUBLESHOOTING.md), the [FAQ](https://github.com/gal-a/qikly/blob/main/docs/FAQ.md) and
[using it on code you already have](https://github.com/gal-a/qikly/blob/main/docs/EXISTING_CODE_AND_HELPERS.md).

## Configuration and LLM provider

Gemini by default; OpenAI and Anthropic are supported. Each agent role (code, tests, review and so on) can use its own provider and model.
[Configuration and provider](https://github.com/gal-a/qikly/blob/main/docs/CONFIGURATION.md).

## More in the guide

- [Good to know](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#good-to-know) and [installing with uv](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#installing-with-uv)
- [How to use the tools](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#how-to-use-the-tools-in-this-project) and [the free commands](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#the-free-commands-in-detail)
- [What `--demo` looks like](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#what---demo-looks-like)
- [Quick start on your own data](https://github.com/gal-a/qikly/blob/main/docs/QUICK_START_ON_YOUR_OWN_DATA.md) and [two kinds of test data](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#two-kinds-of-test-data-from-two-different-sources)
- [Running](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#running) and [output](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#output)
- [Use it in CI](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#use-it-in-ci), also on the [GitHub Marketplace](https://github.com/marketplace/actions/qikly-test-generation)
- [Features](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#features) and [the version check](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#version-check)

## Where it fits today

Built for self-contained Python modules, not a large repository: there is no cross-file index. It
needs GNU `patch`, not the BSD one macOS ships. Patches apply without asking, to a disposable copy,
never your working tree. A run that does not converge is a normal outcome, and test generation can
still miss a criterion you wrote, so check with `--explain` and the generated suite.
**[Every limit, stated plainly](https://github.com/gal-a/qikly/blob/main/docs/WHERE_IT_FITS.md)**.

## Examples of what qikly has actually caught

Specific findings, each with what was run, what it found, and what the result
does not show: money rounded half to even where the criteria said half up, a
boundary decision nobody had made, a seven-test suite that passed everything and
missed half the planted faults, and the two thirds of planted faults that no
suite could have caught because the data never reached them.

[docs/FINDINGS.md](https://github.com/gal-a/qikly/blob/main/docs/FINDINGS.md)

**In other people's libraries:** scored on 50 open-source Python libraries, it
turned up 4 real problems in the libraries themselves, each checked by hand and
reported to the maintainers. 2 are fixed so far:
[cyclopts](https://github.com/BrianPugh/cyclopts/issues/1044) (fixed in 5.4.0) and
[prompt-template](https://github.com/Goldziher/prompt-template/issues/48) (fixed in 1.2.1);
[markdown-code-runner](https://github.com/basnijholt/markdown-code-runner/pull/64) and
[xmltodict](https://github.com/martinblech/xmltodict/pull/437) are awaiting a reply.

## Further reading

| | What is in it |
|---|---|
| **[1. The case](https://github.com/gal-a/qikly/blob/main/docs/design_1_case_study.md)** | Why an agent that writes its own tests is grading its own homework, with one repair followed end to end |
| **[2. How well it works](https://github.com/gal-a/qikly/blob/main/docs/design_2_performance.md)** | The sweeps, what makes a run stall, and the results this project withdrew |
| **[3. How it is built](https://github.com/gal-a/qikly/blob/main/docs/design_3_mechanism.md)** | What separates this from the alternatives, and the agents and what each may read |

## Using qikly? Show it

If `--score` found something your tests missed, a
[star on GitHub](https://github.com/gal-a/qikly) helps the next person find qikly.

If qikly writes the tests for something you maintain, add the badge to its
README. It tells readers the suite was written from the acceptance criteria by
an agent kept apart from the code:

[![tested with qikly](https://img.shields.io/badge/tested_with-qikly-2b8f95)](https://qikly.com/?ref=badge)

```markdown
[![tested with qikly](https://img.shields.io/badge/tested_with-qikly-2b8f95)](https://qikly.com/?ref=badge)
```

## Contributing a task

Users are encouraged to contribute their own tasks. The most useful is a new
example task from a domain the thirteen bundled ones do not cover, under a name that
follows the naming rules so it never clashes with another. [`CONTRIBUTING.md`](https://github.com/gal-a/qikly/blob/main/CONTRIBUTING.md)
has what a task needs and how to check it before sending it. Every accepted
task is credited in the changelog, and its author gets a contributor badge.
Start with a
[task proposal](https://github.com/gal-a/qikly/issues/new?template=task_proposal.yml),
so two people do not write the same one.

## Contributors

Thank you to everyone who has had work merged:

- [@md1qamar](https://github.com/md1qamar), [@anuragb-gif](https://github.com/anuragb-gif), [@Tejas3545](https://github.com/Tejas3545), [@yogeshchoudhary555](https://github.com/yogeshchoudhary555) and [@azmifauzan](https://github.com/azmifauzan): bad-input catalogs and seed packs (SemVer, Indian numbers and currency, email, IP addresses, phone numbers, UUIDs).
- [@jseiden12](https://github.com/jseiden12): typing and the `ty` CI check, the TOML catalog, the `--score-kinds strings` filter, and score and pull request docs.
- [@Aadithya-kl](https://github.com/Aadithya-kl): the release check accepts annotated tags.
- [@kavitaa30](https://github.com/kavitaa30): the `--json` `skipped` count.
- [@jaden2dev](https://github.com/jaden2dev): types for the changed-lines helpers.
- [@mir-ashiq](https://github.com/mir-ashiq): moved packaging, CI and the release to uv.
- [@haseemajaz](https://github.com/haseemajaz): the `--validate` message for UTF-32 task files.
- [@Dev-iL](https://github.com/Dev-iL): the plugin marketplace install, `--propose-unit-tests`, the Skill guides, `--extra-faults` with `--json`, `baseline_tests`, the `PYTEST_ADDOPTS` notice, the usage-report Skill and the uv guidance.
- [@ziv-shapira](https://github.com/ziv-shapira): the `# qikly: skip` fix.
- [@jay23606](https://github.com/jay23606): `min_python` in the try-it list and `--score-kinds loops`.
- [@DevByPurva](https://github.com/DevByPurva): the line in the plain-text report on what the score does not show.
- [@hunkyukang](https://github.com/hunkyukang), [@Vinianonymous](https://github.com/Vinianonymous) and [@Sang0424](https://github.com/Sang0424): tests for the bound maths, for `enrich` and for the two-sided interval.
- [@Beehtrix](https://github.com/Beehtrix): six more typed modules, the standard error message, the duplicate-change wording and the first-run docs.
- [@Souravpandere](https://github.com/Souravpandere): the pull request comment no longer says "Scored commit" when nothing was scored.
- [@chithambarammaha8](https://github.com/chithambarammaha8): the `skipped` count for a whole module.

Want to be on this list? See [`CONTRIBUTING.md`](https://github.com/gal-a/qikly/blob/main/CONTRIBUTING.md); the issues labelled [good first issue](https://github.com/gal-a/qikly/labels/good%20first%20issue) are small and self-contained.

## Where this came from

The separation this tool enforces is ordinary practice in safety-critical engineering, where verification is required to be independent of implementation as part of a V&V (Verification & Validation) methodology for testing. I worked in that setting on General Motors' autonomous vehicle program before building this toolset.

Built by [Gal Arav](https://www.linkedin.com/in/galarav/).

## Privacy

qikly runs on your machine and collects nothing. Your specification and code go
only to the model provider you configured, with your own key; the single other
network call is a version check against two public indexes, which
`QIKLY_NO_VERSION_CHECK=1` turns off. [PRIVACY.md](https://github.com/gal-a/qikly/blob/main/PRIVACY.md).

## License

Apache License 2.0, see [LICENSE](https://github.com/gal-a/qikly/blob/main/LICENSE).
