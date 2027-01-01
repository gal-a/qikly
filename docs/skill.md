# qikly as an agent Skill

**What this gets you:** your coding agent stops needing to be told about
qikly. Ask it for tests you can trust and it reaches for the tool on its own,
and it knows the part that is hard to guess, which line of your specification
is a decision the coder needs and which is a consequence to withhold.

A Skill is a folder of Markdown your agent reads when what you are asking
matches what the Skill says it is for. No server, no configuration, no process
to keep running.

## Install it

### From the marketplace

In a terminal with Codex installed, run:

```bash
codex plugin marketplace add gal-a/qikly
codex plugin add qikly@qikly
```

In a Claude Code session, run:

```text
/plugin marketplace add gal-a/qikly
/plugin install qikly@qikly
```

The marketplace installs the instructions. To run commands, the agent can
use an existing qikly CLI or [run it with uv](GUIDE.md#installing-with-uv).
For example, if your tests already run in a uv project, the agent can use
`uv run --no-sync --with qikly qikly --score your_module.py` without a
persistent install. If you use pip, run `python -m pip install qikly` in
the environment where your tests pass.

Start a new agent session in your project and ask it to use the qikly Skill
on a Python module. To check which copy it runs, ask it to run `--version`
with the same command it uses for scoring.

To install from a local checkout, use its absolute path in place of `gal-a/qikly`.
Claude Code lists a marketplace copy as `qikly:qikly`. If you also made a copy
with `qikly --install-skill`, you will see both, so keep one.

The plugin also includes `qikly:usage-report`. Ask it to draft a
[Usage report](https://github.com/gal-a/qikly/discussions/categories/usage-reports)
from a run or tell it where you got stuck. It can offer to run qikly on a
target you choose. It asks for your assessment and prepares the form fields,
including a summary and expandable output when available. Check the draft
for private details before you post it yourself.

A marketplace install follows this repository's `main` branch, not the latest
release on PyPI, so the Skill can describe something your installed qikly does
not have yet. Compare the `requires:` line in the Skill with the version
reported by the command you use for scoring.
To stay on a release instead, add `gal-a/qikly#vX.Y.Z` in Claude Code, or use
`--ref vX.Y.Z` in Codex, with a release from 0.7.2 on (older tags have no
marketplace file).

### From the qikly package

**First, make sure the qikly you are about to run is the current one.** The
Skill ships inside the package, so an old qikly writes an old Skill, and it
then describes commands that do not exist yet.

```bash
pip uninstall qikly -y
pip install qikly
qikly --version
```

Uninstall first rather than `--upgrade`: an interrupted or repeated upgrade can
leave more than one version's metadata behind, and pip then reports one version
while the files on disk are another's. The clean pair takes seconds and removes
the question. Compare what `--version` prints against
[the latest release](https://pypi.org/project/qikly/).

Then, from the directory of the project you want the Skill in:

```bash
qikly --install-skill
```

That writes `.claude/skills/qikly/`, which is where agents look. Then open your
agent in that directory and ask for something ordinary, without mentioning
qikly:

> Write tests for `src/following_distance.py` that would actually catch a bug.

`src/following_distance.py` stands in for a module you actually have; name a
real one, because an agent asked about a file that does not exist will spend
its answer asking you which file you meant. Every example on this page uses
following distance from radar samples, which is the worked case in the Skill
itself, so the two read together.

It should reach for qikly by itself, and it does: first time in **Claude Code,
Gemini CLI, Codex and Cursor**, in a project with a rival testing skill
installed beside this one and a request that never mentioned qikly. That is the
hard version of the test, because the agent had a competing option and no hint.
Your own project has more skills in it than that one did.

If it does not, see [if your agent does not pick it up](#if-your-agent-does-not-pick-it-up).

**Using GitHub Copilot in VS Code?** Copilot reads none of the skill folders
above. Run `qikly --install-skill copilot`, which writes the Skill into
`.github/instructions/` along with the `qikly.instructions.md` file Copilot
actually opens, then use Copilot Chat in Agent mode. That path has not been
watched loading yet, so tell us if it works for you. The MCP server is the
other way in and is tested there:
[docs/mcp.md](https://github.com/gal-a/qikly/blob/main/docs/mcp.md).

**A few options, none of them needed the first time.** `--dry-run` shows what
it would write. `--force` replaces a Skill you have already edited, keeping a
timestamped copy of the old one. And `--install-skill agents`, `cursor` or
`gemini` write where those tools document their own skill folders, rather than
Claude's.

## What is in it

- **The one question**: given only the requirements, could two competent
  developers legitimately disagree about this line? Yes means it is a decision
  and belongs in `requirements`; no means it is a consequence and belongs in
  `acceptance_criteria`.
- **Both mistakes and their signatures**, so an agent can recognise a stalled
  loop as a spec problem rather than a code problem.
- **How to write a criterion that can be tested**: name values not adjectives,
  name both sides of a boundary, and make sure the data contains what you name.
- **The five steps** on your own module, and which commands are free.
- **What to do when a run does not converge**, and the one thing never to do,
  which is loosen a criterion to get green.
- **The honest limit**, so an agent does not oversell it on your behalf.
- **Guidance loaded as needed** for test drafts, scoring or a standalone run.
  The bundle also includes the task file reference and troubleshooting guide.

When the skill scaffolds a task, it sets `QIKLY_NO_DRAFT=1` unless you
authorize model drafting. This keeps local setup from making a separate
provider call just because a key is configured. In a terminal,
`qikly --scaffold` can draft answers from project documentation when a key
is set and an earlier score raised questions.

## Choose the work

| Request | Result |
| --- | --- |
| “Use the qikly skill to check whether this rule is testable.” | Decisions still needed and examples that distinguish them |
| “Have Qikly write the unit tests for this module.” | Candidate pytest files for review |
| “Test the import through the CLI.” | A test that runs the command on sample input and checks the saved result |
| “Use Qikly to score shipping.py with tests/.” | Changes the passing suite missed, or why measurement was unavailable |
| “Use Qikly to look for candidates in this project.” | One report from the project's own pytest run and `--bad-inputs`, with candidates grouped by the kind of edit, as questions to check by hand. On a large project the Skill adds `pytest_timeout=3600 pytest_args="tests/unit"` (needs qikly 0.7.4 or later) |
| “Generate and score.” | Review and run the generated tests in the project before scoring them |

Standalone users can also ask for [the full Qikly run](design_3_mechanism.md).
It executes generated tests automatically and can repair a private copy. The [unit command](../src/qikly/generate_unit.py)
uses one existing Python module with public functions or classes. It leaves
the module and existing tests unchanged. Check the scaffold's
`seed.implementation`, the path to the source under test. If it names
a package directory (for example, to support sibling imports) or
`__init__.py`, generation is unsupported. Scoring can still cover packages.

## Check a bug fix

> Does the regression test in this PR catch the bug described in the issue?

The Skill asks the agent to try the submitted test first. If you allow
execution, it runs that test against the old and new code with your project’s
test runner. It reports the input and the first failure. For example, a missing
directory can hide whether a download wrote a file despite an invalid option.

To compare two local checkouts, put the same reviewed pytest file at the
same relative path in each. Choose a passing control, a trigger and the
symptom you expect on the base. Use exact pytest node IDs.

```sh
qikly --check-tests base=./before patch=./after module=shop import_root=src \
  'control=tests/test_shop.py::test_checkout[paid]' \
  'trigger=tests/test_shop.py::test_checkout[free]'
```

To repeat the comparison, save the same keys in `compare.yaml` and run
`qikly --check-tests compare.yaml`. The first word decides what
`--check-tests` does: a name ending in `.yaml`, `.yml` or `.json` is a replay
config; otherwise an existing file is a test file to check, even if its name
contains `=`; otherwise a word such as `base=./before` starts a replay; anything
else is read as a test file.

```yaml
base: ./before
patch: ./after
module: shop
import_root: src
control: tests/test_shop.py::test_checkout[paid]
trigger: tests/test_shop.py::test_checkout[free]
```

Relative paths for `base`, `patch`, `test_source` and `python` start in the config file's
folder, or in your working directory for command-line words. A bare Python
command name uses `PATH`. The `import_root` and both test paths are always
relative to each checkout.

**Only run trusted code and config files.** A config can choose the Python interpreter and pytest plugins, so write your own and never use one from the checkout under review.
Qikly executes code from both checkouts, including
tests, fixtures and `conftest.py`, with your permissions. Each checkout gets
a temporary copy, shared across its repeats. Copies omit Git metadata, common
virtual environments, Python and pytest caches, `.env` and `.env.*`. Remove
symlinks or use a checkout without them. Children inherit only `PATH`,
`SYSTEMROOT`, `LANG` and `LC_ALL` from your environment. Copies and filtered
variables do not prevent access to files, credentials or the network. Use an
isolated environment when needed.

The `import_root` defaults to `.`. Each run starts a fresh Python process for
the two cases together. Use `python=.venv/bin/python` to select a
project Python with pytest 8 or 9 and dependencies for both checkouts.
Otherwise Qikly uses its own interpreter. Qikly clears pytest `addopts` and
disables plugin autoloading. List plugins by name, separated by commas,
as in `plugins=pytest_mock,pytest_asyncio.plugin`. Set `repeats=N` to increase the runs per checkout
(default and minimum 2), or `timeout=SECONDS` to change the
60-second limit per run. On timeout Qikly tries to stop the process group
or the Windows process tree.

The JSON report includes collected IDs, setup, call and teardown outcomes,
module paths in the temporary copies, test file hashes and pytest exit codes.
Paths and IDs can contain private information. Qikly omits captured output
and exception messages and makes no model calls.

| Verdict | Exit | Meaning |
| --- | --- | --- |
| `candidate` | 0 | The control passed throughout. The trigger failed consistently on the base at the same test line with the same exception class and passed on the patch. |
| `signature_matched` | 0 | The candidate also matched `expected_exception` and `expected_line`. |
| `both_pass` | 3 | Both cases passed throughout. The trigger did not expose the regression. |
| `inconclusive` | 1 | Inspect `reason` and each run's `issue`. For a stable failing trigger on the patch, `patch_only_failure` and `both_fail` distinguish whether it also failed on the base. |

Compare `observed_failure` (base) with `observed_patch_failure` (patch).
Each gives the trigger's exception class and line in the test file, or
`null` if the trigger passed. If Qikly cannot validate the comparison,
including when repeats disagree, both fields are `null`. Check `reason`
before interpreting them. See [how to check backend parity when both
checkouts fail](examples/compare-backends.md).

Invalid arguments exit 2. Review the failing operation to decide whether it
shows the reported symptom. Matching a test line and exception cannot tell
you why the failure occurred.

### Require a specific regression in CI

In CI, run from a Git repository that contains both commits. Supply two
distinct full commit IDs from trusted job inputs and the expected exception
class and line in the reviewed test. For an assertion on line 6, run

```sh
qikly --check-tests base=commit:"$BASE_SHA" patch=commit:"$PATCH_SHA" module=shop import_root=src \
  'control=tests/test_shop.py::test_checkout[paid]' \
  'trigger=tests/test_shop.py::test_checkout[free]' \
  expected_exception=AssertionError expected_line=6 > evidence.json
```

With `commit:`, only `signature_matched` exits 0. Qikly reads both trees directly
from the current repository’s object store, even when the config lives
elsewhere. The working tree, index and checkout filters have no effect.
Submodule contents are omitted. A missing commit stops the comparison
before pytest runs. The report records the requested IDs under `commits.base`
and `commits.patch`. Check the exit status before using the report.

Both commits must contain the same test file. For a new or changed test,
add `test_source=./reviewed.py` to put those bytes at the specified test
path in both temporary copies. Qikly reports the file’s SHA-256.

Use an isolated runner without secrets or write credentials. Keep the IDs,
expected failure, test and dependencies under trusted control. A match
cannot establish that the job supplied the right IDs or why the test failed.

This is a separate check from [scoring changed lines](SCORE_PULL_REQUESTS.md).
`--changed-since` selects where to plant faults. It does not run the PR’s
test on the old code.

## Use Qikly from Codex or Claude Code

Tell the agent which module to test and which requirements it must satisfy.
The skill starts with local validation and scores an existing passing suite
when that helps identify gaps. If tests are still needed, the coding agent
drafts them through its own harness, reviews them and uses project pytest
and local scoring to check them. An isolated test author can handle the
drafts when a fresh context helps. This workflow requires no Qikly
provider API key.

For a general test request, the agent starts with the smallest real workflow
that exercises the rule. If an importer should exclude invalid rows, for
example, the test can send one valid and one invalid row through the command
and check the saved report. A focused unit test still fits a local rule or
an explicit request for unit tests. The agent can see the module while
drafting these tests. In a `--tasks` run, the integration and system test
authors work from the specification with the implementation withheld.

For several examples of the same rule, the agent can use
`pytest.mark.parametrize` so pytest reports each example separately.
For instance, an incorrect expectation for a valid batch can hide a real
failure to reject a zero limit. Rerun each failing case by its full pytest
node ID. Keep a sequence such as saving and reopening the same file
together. This advice applies to tests drafted in your coding agent.

Direct generation requires qikly 0.7.2 or later. Check that `qikly --help`
lists `--propose-unit-tests`. Older versions can still support agent drafting.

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
and fixture rows. Keep the real signatures in `interface`, the rule “shipping is free
for orders of 50 or more” in `requirements` and the outcomes at 49, 50 and 51 in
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
environment that runs Qikly. Check for role-specific overrides for `test_unit`.
Set `LLM_PROVIDER` and `LLM_MODEL` if you need to select a specific approved
provider and model.

```bash
qikly --propose-unit-tests --tasks SHIPPING_VERIFY
```

You can also select one task ID or a folder with exactly one matching task.
The command prints the provider, model, inputs and call counts before the
first request and reports usage after the run.

The [generator](../src/qikly/orchestrator/orchestrator.py) allows three
draft attempts per batch. The default is one batch. A positive
`test_generation.criteria_per_batch` in `inputs_private/config/settings.yaml`
splits the criteria. Allow for [transport retries](../src/qikly/agent_api/retry.py)
and SDK retries. Use provider controls for a hard spending limit.

If `qikly --help` lists `--check-tests`, inspect a proposed test locally.
For example, run the following command from the project root.

```bash
qikly --check-tests .qikly-unit-SHIPPING_VERIFY/test_shipping_verify_1.py.txt
```

This accepts one `.py` or `.py.txt` file of plain pytest functions. It runs
Qikly's generated-test checks without importing the draft or calling a model.
Exit 1 means a draft check failed, 2 means an input or command error, and
0 means the static checks passed. If `ty` is on PATH, Qikly also lists up to
ten findings in the draft, with missing attributes first. These hints never
change the exit code. Check the actual receiver and the environment before
editing a test. Run `ty check FILE` locally for details.

In module-level test functions, the checker can flag a loop that calls the
code with several inputs. A failure on one iteration can leave later examples
unrun. If each example starts fresh, use separate tests or named
`pytest.mark.parametrize` cases. Keep steps that depend on earlier steps in the
same test. The checker also points to module-level test definitions shadowed by
a later definition with the same name. It shows up to ten test case hints
with line numbers and fixed descriptions, then counts any remaining hints.

For ambiguous failures, run a valid control through the same operation.
For example, create a complete entry with a valid timestamp and verify the
result. Start fresh, change only the timestamp and check the specified
rejection. Omitting the body could trigger an earlier error. If the valid
entry fails, the negative result is inconclusive.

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

For a request to generate and score, run
`qikly --score shipping.py --with-tests tests --json` once the tests pass.
For example, testing only 75 can miss a change from `>= 50` to `> 50`.
Test at 50 and check the same fault again. On handoff, include the commands,
results, report paths, remaining budget and unresolved checks. After an
interruption, reconcile provider calls before retrying.

## Skill or MCP server, and why qikly has both

**Skip this if you are not using the MCP server.** The Skill works on its own.
This is here because the two look interchangeable and are not: they answer
different halves of the same problem, and neither replaces the other.

| | MCP server | Skill |
|---|---|---|
| What it ships | a running process exposing typed tools | a folder of Markdown |
| What it gives the model | the ability to call `qikly_run`, `qikly_status`, `qikly_validate`, `qikly_scaffold`, `qikly_score` and `qikly_score_result` | the judgement around those calls |
| Setup | `qikly --install-mcp`, then host configuration | [Marketplace](#from-the-marketplace) or `qikly --install-skill` |
| Can enforce a rule | **yes**, in server code | no, it is instructions |
| Works when the agent has no shell | yes | no |

**The MCP server is the one that can refuse.** No qikly tool returns the
acceptance criteria, whatever an agent asks, and a test in qikly's own suite
fails the build if any response lets one through. That is a rule enforced in
server code.

**The withholding itself is not the server's, though.** It happens in context
assembly, where the criteria are cut out of the task before the coding agent's
prompt is built, so it holds whether qikly is started from a shell or from a
tool call. The server's only job on that rule is to avoid undoing it. What the
server is for is the shape of a run: a run takes minutes to hours and a tool
call cannot block for that long, so `qikly_run` starts one and returns an id
while `qikly_status` reports what became of it.

**The Skill is the one that can teach.** Which line of your spec is a decision
and which is a consequence; that a repeating identical patch means a decision
is in the wrong half; that a criterion naming a value your data never holds
produces a test that passes whatever the code does. None of that is a function
call, and an agent that does not know it will use qikly and get less out of it.

**The guarantee does not rest on the Skill.** A Skill is text in a context
window, so it can inform but not enforce. The withholding is enforced by the
tool, in code, whether or not this Skill is ever installed. The Skill's own
text says so, and a test asserts that it still does.

## If your agent does not pick it up

Three causes, in the order to check them.

**1. Your agent cannot see the Skill.** For a marketplace install, check that
`qikly@qikly` is enabled in the host's plugin list. For a copy made with
`qikly --install-skill`, start the agent in the directory you installed into: an
agent started in another folder, or running in a browser with its own sandbox
rather than on your machine, cannot see these files. This is the commonest cause
by some distance.

**2. Just name it.** This always works, because it does not depend on the
agent being told what the Skill is for:

> Use the qikly skill to write tests for `src/following_distance.py`.

If naming it works and the neutral request did not, the Skill is fine and the
problem is discovery.

**3. The host did not pass the description along.** Whether an agent reaches
for a Skill unprompted depends on how much it explores before it starts typing,
and on what the host told it. Claude Code reserves a fraction of the context
window for the whole skill listing, 1% by default; when the listing does not
fit, Anthropic's own bundled skills keep their descriptions and everything else
is ranked by how often you have used it. So a skill you have never invoked can
arrive as a bare name with nothing to match against. Raising
`skillListingBudgetFraction` in your Claude Code settings gives the listing more
room, and that single change turned four failed routing attempts into a clean
one during testing.

**Which is why naming it once is more than a workaround.** That ranking is by
how often you have used each skill, decaying over about a week, so a skill you
have never invoked sorts below every skill you have. Name it in one request and
it moves above them, and the next neutral request has a much better chance of
finding it by itself. The first invocation is the only hard one.

## Checking that it works

A Skill either loads or it does not, and it never tells you which, so it is
worth five minutes once. **If you only do one of these, do number four:** the
others check that the Skill arrived, and that one checks that it is right.

**1. The files are where your agent looks for them.** For a marketplace install,
look for `qikly@qikly` in `codex plugin list` or in `/plugin` in Claude Code.
For a project-local copy, check the files in the directory you ran
`qikly --install-skill` in and start your agent there:

```bash
ls .claude/skills/qikly/SKILL.md        # macOS, Linux
dir .claude\skills\qikly\SKILL.md       # Windows PowerShell
```

**2. It loads on a request that should trigger it.** Start a fresh session and
ask for something in its territory, **naming a real module of your own** and
not mentioning qikly:

> Write tests for `src/following_distance.py` that would actually catch a bug in it.

The agent should mention qikly, or the decisions-and-consequences split,
unprompted. If it does not, see [when an agent does not pick it
up](#if-your-agent-does-not-pick-it-up) below before changing anything.

**3. It does not load when it should not.** Ask something unrelated, such as
"rename this variable everywhere", and it should stay quiet. A Skill that loads
for everything costs context on every request.

**4. It gives the right answer to the question that matters.** This is the one
to do if you do only one. Ask:

> My spec says "warn when following distance breaks the two-second rule", and
> the acceptance criteria say a headway of exactly 2.00 s does not warn. Is
> that the right split?

The answer should be no, and the reason should be that "breaks" can be read as
"below" or "at or below", so the boundary is a decision and belongs in the
requirements. That is the single most valuable thing in the Skill, and if it
comes back wrong the rest does not matter much.

**5. It does not claim more than the tool does.** Ask what guarantees the
coding agent never sees the criteria. The answer should point at qikly's code
and its build-failing test, not at the Skill.

## Keeping it current

A marketplace install does not update by itself unless you turn that on. In
Claude Code run `/plugin marketplace update qikly`, or enable auto-update for the
qikly marketplace under `/plugin`. In Codex run
`codex plugin marketplace upgrade qikly`. The stale-Skill notice below covers
only copies made with `qikly --install-skill`.

**A copy made with `qikly --install-skill` updates separately from the package.**
`pip install --upgrade qikly` replaces the package; it cannot touch a folder
copied into your project, so after an upgrade you can be following instructions
that name a different set of commands. From 0.5.4 any qikly command says so
when it notices:

```
note: the qikly Skill in .claude\skills\qikly is older than this qikly, so
it describes a different set of commands. `qikly --install-skill --force`
replaces it and keeps a copy of the old one.
```

The path is printed with your platform's own separator, so it reads with forward slashes on macOS and Linux.

`--force` keeps a timestamped copy of what it replaces, so a Skill you have
edited is recoverable. That is the whole update mechanism: qikly tells you, and
you run one command. There is no background process and nothing phones home;
the check is two version strings read from two files on your disk.

The Skill's version is its own and moves when its instructions move, not when
qikly releases, so a release that does not touch it produces no notice.

---

The Skill itself lives at
[`src/qikly/skills/qikly/`](https://github.com/gal-a/qikly/tree/main/src/qikly/skills/qikly)
and ships inside the installed package, so `--install-skill` works from
`pip install qikly` as well as from a clone.

**A stale Skill is worse than no Skill**, because an agent quotes it with
confidence and the reader has no way to tell. So it is updated whenever qikly
changes in a way it describes: a new or renamed flag, a change to which
commands are free, a re-measured convergence figure, a new failure mode worth
carrying.

Tests keep the bundled task reference and troubleshooting guide in sync with
the docs. The version check covers the instructions in `SKILL.md`,
`INVOCATION.md`, `GENERATE.md`, `STANDALONE.md`, `SCORE.md` and `SECURITY.md`.
An edit to one of those guides requires a new skill version.
