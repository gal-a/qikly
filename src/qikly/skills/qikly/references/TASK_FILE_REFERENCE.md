# Task file reference

The parts of working on your own data that you look up rather than read
through. The path to a first run is [the quick start](https://github.com/gal-a/qikly/blob/main/docs/QUICK_START_ON_YOUR_OWN_DATA.md); this is what it
deliberately leaves out.

## You probably do not have to write the task file by hand

The criteria usually exist already, in a feature page or a ticket, and the
interface exists in the code. qikly reads both.

```bash
# a markdown page, a ticket export, or a .feature file
qikly --criteria-from feature.md --task-id MY_TASK

# straight from Jira: needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN
qikly --criteria-from-jira PROJ-412 --task-id MY_TASK

# both halves at once: criteria from the page, interface from the module
qikly --scaffold src/metrics/band.py --from-doc feature.md
```

Bullet lists, a headed `Acceptance Criteria` section and Gherkin `Scenario:`
blocks are all understood. Your page stays the source of truth and nobody
retypes anything.

**Document import leaves `requirements` to you.** The coding agent reads
it, and a feature page usually restates its own acceptance criteria in the
prose above them, so lifting requirements across would hand the criteria to the
one agent that must never see them. `qikly --validate` warns if what you write
there restates a criterion.

## Which command depends on which parts you already have

A task file is one YAML file with three parts, and the split above is a split
between them:

1. **`requirements`** what the code must do, in the words a person would use.
   The coding agent reads this.
2. **`interface`** the contract, and a description rather than code: the
   function signatures and the dotted path where the module will live. Both
   agents read it, and neither is handed an implementation to read from it.
   When the integration and system tests are written there is not one yet.
3. **`acceptance_criteria`** what counts as correct, each one checkable and
   naming its boundary value. **Only test generation reads this.**

"Spec" below means 1 and 2 together, which is what the coding agent is given.
A tick means you already have that part. You can install the skill before
writing any of the three parts, so that row leaves all three columns blank.

Integration and system tests use the specification alone. Unit tests also
need the implementation to name real functions. In a full run, the unit
stage reads the private copy after the earlier stages pass. For one existing
module, `qikly --propose-unit-tests --tasks TASK` sends the project file
named by `seed.implementation` to the provider and exports drafts for review.
See the [skill guide](https://github.com/gal-a/qikly/blob/main/docs/skill.md#generate-candidates)
for permissions, validation and adoption.

| Where you are starting | #1 | #2 | #3 | Run | What happens |
|---|:-:|:-:|:-:|---|---|
| Before anything else: see what is withheld | | | | `qikly --explain <MY_TASK>`<br>e.g. `qikly --explain CALC_TAX` | Prints a task file twice, once as each agent receives it, and the difference between them. No API key, no model call, about a second. **You get:** the acceptance criteria on one side and the same file with them cut out on the other, which is the claim everything else rests on. Add `--html` for the same as a page you can share. |
| Just looking | | | | `qikly --demo` | A bundled task end to end in a throwaway folder. Thirty seconds, under a cent. **You get:** a working implementation, three test suites, and the full record of every FIX and PATCH, in a directory you can delete. |
| Code someone else wrote, and you want **that code** verified | | Y | | `qikly --scaffold <MY_MODULE>.py` | Scaffold reads the real signatures out of the file you point it at and fills in **#2** for you. **#1** and **#3** stay yours to write: criteria read out of an implementation can only describe what that implementation already does, which is a bar it passes by construction. **You get:** one task file that tests the code you already have. Add `--fresh` for one that writes a fresh implementation of the same interface instead. |
| You know what it must do, not yet how to check it | Y | | | `qikly --init` | Creates the directory layout and one starter task to edit. Its criteria show the habit that matters most: name the value, not the quality. "100 is accepted and 101 is rejected" forces a test at the boundary; "amounts must be reasonable" does not. **You get:** a task file to fill in, with your fixtures where a run will look for them. |
| Same, but you want a first draft of the bar | Y | Y | | `qikly --tasks <MY_TASKS>`<br>`--generate-criteria` | Drafts **#3** from **#1** alone. **You get:** proposals in your task file. Review at least one before running tests or repairs. |
| The rules are written, but in a ticket | Y | Y | Y | `qikly --criteria-from ticket.md --task-id <MY_TASK>` | Reads **#3** out of a ticket you saved to a file: a bullet list, an "Acceptance Criteria" heading, or Gherkin scenarios. Only that section is read, so pasting a whole ticket does not turn its description into part of the bar, and prose is never split into rules nobody wrote. **You get:** acceptance criteria you already had, in the task file, ready to read over before the first run. |
| You have written all three | Y | Y | Y | `qikly --tasks <MY_TASKS>` | Runs eligible criteria and reports open questions separately. **You get:** an implementation, integration, system and unit suites, a convergence report, and a run summary recording the model and settings that produced them. |
| You have all three but doubt they agree | Y | Y | Y | `qikly --check-criteria`<br>`--tasks <MY_TASKS>` | One model call asking whether any implementation could satisfy the description, **#1** and **#3** at once, and whether any two of **#3** agree with each other. Advisory, and exits non-zero on a contradiction so a pipeline can gate on it. **You get:** a list of the pairs that cannot both hold, before spending a stage budget on them. Two criteria setting different numbers on the same quantity are always reported, since that is a typo rather than a tighter bar. |
| A previous run stopped before finishing | Y | Y | Y | `qikly --tasks <MY_TASKS>`<br>`--resume` | Generating the tests and the first implementation already cost model calls, and they are still on disk. This keeps reusable work. If qikly cannot verify it, start fresh without `--resume`. **You get:** the same outputs as a full run, without paying for the parts already built. |
| You would rather run it from your editor than a terminal | Y | Y | Y | `qikly --install-mcp`<br>add `vscode`, `claude`, `cursor` or `all` | Registers qikly as an MCP server, writing `.mcp.json`, `.vscode/mcp.json` or `.cursor/mcp.json` in the directory you are standing in. Your editor's agent can then run a task, check a run's status, validate a task file or scaffold one. Add `--dry-run` to see which file it would write, and whether it would create or update it, before anything is written. The withholding holds here too: the MCP tools never return the acceptance criteria, and a test fails the build if that changes. Cursor's file is written correctly but not yet confirmed loaded by Cursor. **You get:** the same four commands, reachable from whatever you already work in. For Claude Code it also adds deny rules to `.claude/settings.json` that keep the assistant out of the generated tests; `--lock-task-files` adds the task files. |
| Teach your agent when to use qikly | | | | `qikly --install-skill` | Detects `.claude/`, `.agents/`, `.cursor/`, `.gemini/`, and Copilot instructions under `.github/`. If it finds none, it uses `.claude/` and `.agents/`. Name a host (`claude`, `agents`, `cursor`, `gemini`, `copilot` or `all`) to skip detection. **You get:** a skill in the locations your agents use. The skill teaches the workflow. Enforcement stays in qikly. |

`<MY_TASKS>` is one task_id or several separated by commas. A task_id is a
filename under `inputs_private/config/tasks/` without the `.yaml`:
`--tasks CALC_TAX`, `--tasks CALC_TAX,MERGE_SALES`, or omit it to run every
task found. `<MY_TASK>`, singular, takes exactly one.

`QIKLY_MAX_CALLS=200 qikly` stops at a call limit rather than a bill.

`--scaffold` reads the module path and the real signatures of every public
function straight out of the file. Deriving criteria from the implementation
would turn its current behavior into the expected result, so the resulting
tests could pass even when the implementation has a bug.

If a prior score raised questions, scaffolding can draft requirements and
answers from your README, project docs, docstrings and function
signatures. The prompt leaves out function bodies. qikly marks answers
that need your review with `CHECK`. Drafting sends your documentation to
the configured provider and makes a model call that may cost money. Set
`QIKLY_NO_DRAFT=1` to skip drafting.

## Writing a task by hand

Nothing is written into the package, and nothing is written into your source
tree.

### 1. Make the two directories

Anywhere you want to work. The presence of `inputs_private/` is what marks a
directory as your project.

```bash
mkdir -p inputs_private/config/tasks
mkdir -p inputs_private/data/MY_TASK
```

Or let `qikly --init` create both, plus a starter task to copy.

Until one of those exists, there is nothing marking your directory, and the
fallback in [Where things live](#where-things-live) applies. From a
`pip install -e` checkout that fallback finds the checkout itself, so a run
started in an empty directory writes its outputs there instead of where you
are standing. Make the directory first, or set `QIKLY_PROJECT_ROOT` to say
exactly where you mean.

### 2. Drop your fixture data in

Plain input files, whatever your code should read. CSV, JSON, JSONL, anything.

```bash
cp ~/somewhere/orders_jan.csv inputs_private/data/MY_TASK/input_01.csv
cp ~/somewhere/orders_feb.csv inputs_private/data/MY_TASK/input_02.csv
```

Names are up to you, but they must match what you write in the task's
`inputs:` list below. The generated program opens these **by literal relative
path from your project directory**, so the path in the task file is the path
that gets executed. That is also why the bundled fixtures are copied into
`inputs_private/data/` on first run rather than resolved from inside the
package: the generated code has no way to ask where the package lives.

Fixtures are never overwritten once present, so an edited file stays edited.

### 3. Write the task file

`inputs_private/config/tasks/MY_TASK.yaml`. The filename must match `task_id`.

```yaml
task_id: "MY_TASK"                    # letters/digits/underscore, not starting with a digit
task_name: "Order line-item tax"

description: "Read two CSV files of order line items, validate them, compute
  tax per line, and write the result to a single JSON output alongside a
  reason for every rejected line."

inputs:                               # literal paths, opened by the generated code
  - "inputs_private/data/MY_TASK/input_01.csv"
  - "inputs_private/data/MY_TASK/input_02.csv"

outputs:
  - "outputs/data/MY_TASK/output.json"

interface:                            # what test generation targets
  module: "outputs.agent_src.code.MY_TASK.calc"
  integration_functions:
    - "extract(input_path) -> list[dict]  # reads one input file, returns raw rows"
    - "transform(rows) -> dict  # validates and computes; returns {\"accepted\": [...], \"rejected\": [...]}"
    - "load(data, output_path) -> None  # writes the result as JSON"
  system_entrypoint: "run_calc(input_paths, output_path) -> None  # extract each path, then transform -> load"

requirements:                         # THE DECISIONS. The coding agent sees only this.
  - "Read both CSV files listed in inputs and combine their rows before validation"
  - "Validate each row: order_id, item_price, quantity, tax_rate"
  - "Apply strict, real-world data-quality validation; reject anything malformed or out of range"
  - "For each valid row compute subtotal, tax owed, and line total as currency amounts"
  - "A rejected row is not silently dropped: record it with a brief, specific reason"
  - "Write a single JSON object with two keys, \"accepted\" and \"rejected\""

acceptance_criteria:                  # THE CONSEQUENCES. Withheld from the coding agent.
  - "All computed currency amounts are rounded to two decimal places using round-half-up, not banker's rounding and not truncation"
  - "For every accepted row, the reported total equals the reported subtotal plus the reported tax, exactly, to the cent"
  - "A tax_rate of exactly 0 is valid: the computed tax is 0.00 and the total equals the subtotal"
  - "Each rejected row names the specific field that caused rejection, not a generic message"
```

`interface.module` is the dotted path the generated tests will import. With
no seed, or with a single-file seed, that is
`outputs.agent_src.code.<task_id>.<name>`: the implementation is written
there, so pick the final component freely and the rest is fixed by where
outputs live.

**A package seed is the exception**, because the package keeps its own name
and becomes importable by it: write `interface.module: "mypkg.pricing"`, the
path your own code already uses. See "Seeding a package" below.

### 4. Run it

```bash
qikly --tasks <MY_TASKS>        # or: python run.py --tasks <MY_TASKS>
```

Discovery is automatic; there is no registry to update. Results land in
`outputs/`, and `outputs/reports/iterations/MY_TASK_<timestamp>_report.html`
is the place to start reading.

## Bringing acceptance criteria you have already written

Most teams have not got a blank page here. If you work in Jira, Linear, Azure
DevOps or a design doc, the rules are usually already written down, because the
process asks for them before any code is cut. A ticket routinely looks like
this:

```
PROJ-412  Merge overlapping sales exports

Description
  Combine two CSV exports into one file...

Acceptance Criteria
  - A transaction in both files at the same amount appears once
  - A negative or missing amount is rejected, naming the field
  - Dates must be YYYY-MM-DD
```

Those bullets are exactly what `acceptance_criteria` wants. Save the ticket to
a file and read them out:

```bash
qikly --criteria-from ticket.md                    # print as YAML
qikly --criteria-from ticket.md --task-id MY_TASK  # write into that task
qikly --criteria-from ticket.md >> inputs_private/config/tasks/MY_TASK.yaml
```

It understands plain bullet lists, an "Acceptance Criteria" heading in a longer
document, and Gherkin `Scenario:` blocks with Given/When/Then. Only the criteria
section is read, so pasting a whole ticket does not turn its description into
part of the bar. Only YAML goes to stdout, so the third form above appends a
valid block.

**It will not invent criteria from prose.** A file with no list and no scenarios
returns nothing and says so. A rule that nobody wrote is precisely the invented
standard this tool exists to argue against, and once it is in the file it looks
like every other line.

There is no API token and no vendor integration involved. Copying the ticket
into a file is the whole of it.

**Read what comes out before you run.** Criteria lifted from a ticket are a
draft: tickets are written for people, who fill in gaps that a test cannot. The
criteria are the standard everything else is judged against, so they are worth
a minute of your attention.

## Supplying your own acceptance criteria, code or tests

The loop takes three inputs. **Each one can be yours or generated,
independently and in any combination.**

| Input | Default | To supply your own |
|---|---|---|
| **Acceptance criteria** | Yours | Already the default: write `acceptance_criteria` in the task file, as above, or lift them from a ticket with `--criteria-from` (below). Omit it and add `--generate-criteria` to have a first draft written for you instead. |
| **Implementation** | Generated | `seed.implementation` in the task file. |
| **Test suites** | Generated | `seed.tests`, per stage. |

### Auto-generating acceptance criteria

A task with no `acceptance_criteria` still runs, with a warning rather than an
error, because running one deliberately is a legitimate thing to do. What you
lose is the point of the exercise: test generation has only `requirements` to
work from, the coding agent has nothing sharper to fail against, and the run
usually converges on the first attempt without exercising the loop at all.

**Review a draft before it can drive repairs.** With `--generate-criteria`,
a task with no criteria or only TODOs gets proposals in
`inputs_private/config/tasks/<task_id>.yaml`. Existing TODOs stay in place.
The first run reports new proposals. Later runs report saved proposals.
A draft alone exits **2** for an explicit task. No checks or repairs ran.
Automation that used to draft and run in one command needs a review step.
An empty reply adds nothing. A failed call leaves the file alone.

For example, this invented task has two eligible items and one open choice:

```yaml
acceptance_criteria:
  - "free(49) returns False"
  #? CHECK: Does the threshold include 50?
  - "free(50) returns True"
  - "free(51) returns True"
```

A run generates tests from items 1 and 3, numbered 1 and 2. It can repair
failures of those tests. A pass leaves item 2 open. In the YAML, keep or
correct the answer and remove **all** its `#? CHECK` lines to accept it.
Editing the answer alone leaves it pending. To defer, replace the answer
with `"TODO"`. To leave it unconstrained, write `"doesn't matter"` under
the question. Check with `qikly --validate --tasks SHIP` and rerun with
`qikly --tasks SHIP`, using your task ID. No patch approval accepts a draft.

This also applies to scaffold guesses and flagged documentation examples.
Unflagged documentation drafts, imported criteria and unmarked answers
remain eligible. A missing mark proves nothing about who reviewed an item.
Review older generated files or files whose comments were stripped. qikly
cannot recover missing marks or infer a rule nobody wrote down.
`--propose-unit-tests` still needs complete, readable criteria.

The run summary's `decisions` lists file positions by status, the eligible
positions in criterion order, and which stages generated, reused or took
supplied tests. Missing history means unknown. Coverage labels record
intended coverage of generated tests only. A criterion named by no test
differs from a skipped question. User-supplied suites still run as supplied,
so review their assertions independently. If saved tests cannot be matched
to the task, rerun without `--resume` before using `--take-tests`.
`--compare-criteria` compares suggestions with the eligible items.

The optional `seed:` block:

```yaml
seed:
  # A file or a directory, copied into outputs/agent_src/code/<task_id>/.
  # A single file keeps its own name, which must match interface.module.
  # A directory is treated as a package: see "Seeding a package" below.
  implementation: "seeds/MY_TASK/calc.py"

  # Per stage. Seeding a stage suppresses generation for that stage only.
  tests:
    integration: "seeds/MY_TASK/test_integration.py"
    unit: "seeds/MY_TASK/unit/"
```

Paths are relative to your project directory. Both keys are optional.

**`seed.implementation` is how you point this at code you already have.** The
run skips generating a first implementation and goes straight to testing and
repairing yours. `--scaffold` writes this block for you by default, and `--fresh` writes a
task without it, for a new implementation of the same interface. **`seed.tests` keeps a suite you already trust**, so the loop
repairs the code against your tests rather than its own. Mixing works and is
often what you want: seed the integration stage with your suite and let the
tool generate unit tests against whatever code results.

Three things to know:

- **Seeded test suites are checked before the run starts.** Every file must
  parse, and at least one must be named `test_*.py` and contain a `def test_*`
  function. A problem raises immediately rather than retrying, since there is
  no second sample to draw from a file you wrote.
- **Seeds are installed after the workspace reset, not instead of it.** Every
  run still begins from one declared state, so repeated runs stay comparable
  and no run inherits the previous one's residue.
- **A seeded run measures something different from an unseeded one.** Do not
  pool them in a single rate. The orchestrator prints a NOTE on every seeded
  run to keep that visible.

### Seeding a package, when the implementation is more than one module

**New in 0.5.5.** Point `seed.implementation` at a directory and it is treated
as a package: it is copied in **under its own name**, and the task's code
directory is put on the path for the test run, so the package resolves by the
name your code already uses.

```yaml
interface:
  module: "mypkg.pricing"   # the module under test, by its real import path

seed:
  implementation: "mypkg"   # the package it lives in, copied in whole
```

Inside `mypkg/`, write imports exactly as you already do. All three shapes
work: `from mypkg.money import to_cents`, `from .money import to_cents`, and
`from .utils.rounding import half_up`. No `__init__.py` is required, and one
that is there is kept.

**Every module in the package is visible to the coding agent and every one is
repairable**, and a single patch may change more than one of them. That is the
difference the package form makes: with a single-file seed, a defect in a
helper is found by the tests and cannot be fixed, and the run tells you so
rather than working around it.

**The directory you name is the boundary.** qikly does not follow imports and
decide for itself which of your files an agent may rewrite, because the
transitive closure of a real package has no natural edge and "it rewrote a
shared module I never named" is a worse outcome than naming a folder. So put
inside the seed what you want worked on, and leave a vendor library or a
module you do not want touched outside it.

Data files inside the package are copied too, since your code may open them.
`__pycache__` and `.pyc` files are not: they are stale copies of the very
modules the run is about to rewrite.

Four limits worth knowing before you start:

- **Before 0.5.5 a seeded directory was flattened**, dropping the folder's
  name. If you wrote a task against that behaviour, `interface.module` needs
  the package name adding to it.
- **Modules that import each other circularly at the top level fail**, the
  same way they do in plain Python. This is not something a run can repair.
- **The package's name may not be a standard-library module's name.** A
  package called `json` would shadow the real one for everything the run
  imports, so a seed naming one is refused with a message rather than
  discovered halfway through a stage. Names that clash with an *installed
  third-party* package are not checked, because what is installed varies by
  environment: if your package is called `yaml` or `requests`, rename it or
  seed the single module instead.
- **`seed.implementation` must name the folder itself**, not a path that
  resolves to `.` or `..`. Those are refused too, because the install would
  land outside the task's own directory.

The full matrix of import shapes, including the ones that do not work, is
pinned in `tests/test_multi_module_seed.py`.

## Where things live

Task specs and shared defaults are read from `inputs_private/` in your project
directory if present, otherwise from the copies bundled inside the package, so
a fresh install runs immediately. Resolution is **per file**: dropping one task
spec into `inputs_private/config/tasks/` overrides exactly that task and leaves
everything else in place. Nothing is ever written back into the package.

| Path | Contents |
|---|---|
| `config/tasks/<task_id>.yaml` | One task, as above. |
| `data/<task_id>/` | That task's fixture data. |
| `config/settings.yaml` | Retry budget, stage order, patch size limit. A private copy is overlaid section by section, so state only what you change. |
| `agent_defs/*.md` | The prompts. `code_agent.md` and `test_agent.md` are the two system prompts; the rest are per-mode fragments. Not per-task: editing these changes every task's behaviour. |

Editing the **coding agent's** prompts cannot leak the acceptance criteria.
`code_agent.md`, `fix_prompt.md`, `patch_prompt.md` and the patch retries are
handed a task that has already had the criteria cut out of it, so the template
never receives them and no rewording of it can put them back. Reword those as
freely as you like.

The **test generation** prompts are a different matter. `test_agent.md` and the
`*_test_prompt.md` files are given the criteria on purpose, that being their
job, and the coding agent reads the source of any test that fails. So a prompt
telling test generation to quote each criterion in a comment would put that
text in front of the coding agent by a route the stripping never sees. Edit
those with the split in mind.

To find out whether an edit actually helped, `qikly --compare-prompts TASK` groups
that task's runs by the prompts that produced them. Reading what is already on
disk is free; `--repeats N` runs N more of each arm first.

## Proposing fixture rows

A criterion no input row can trigger produces a test that passes whatever the
code does. Across this project's own measurements roughly two thirds of
deliberately planted faults were missed by every suite for that reason: the bar
was unmeasurable rather than wrong.

```bash
qikly --propose-fixtures --tasks <MY_TASKS>
```

A separate agent reads your criteria and your fixture files and says, for each
criterion, `covered`, the smallest row that would reach it, or `no row` when
no row in a text file could, because the criterion needs a binary input such
as an audio clip or an image. Binary fixtures are named to the agent, never
shown, and never take a proposed row.
The answer goes to `outputs/reports/fixture_proposals/`, laid out with each row
printed under the criterion it exists to reach so you judge the two together.

**It never edits a fixture.** To accept a row, paste it into the named file and
add the same line to `.accepted_proposals` in that folder, so the report's
count of machine-proposed rows stays honest. Do not mark the row itself: a
trailing comment lands inside the last field. To reject one, do nothing.
Two reasons for the gate,
neither about the model being untrustworthy. A row is only right or wrong
relative to its criterion, so it is harder to review than a sentence. And a
fixture set that grows in whatever direction a model finds interesting stops
resembling the data you actually process, at which point every rate measured on
it describes a world that does not exist. The report is capped at eight
proposals per round and prints what share of your rows a machine has written,
so that drift is visible in aggregate rather than one plausible row at a time.

You can of course add rows by hand at any time, and always could. This exists
because noticing *which* criteria have no data behind them is the tedious part.

The refinement loop does this for you on what it adds. When
`refine_acceptance_criteria` finishes with new criteria, it asks for rows the
same way, lists the new criteria first in the report, and logs how many have no
data that reaches them, so a sharper bar does not arrive partly unmeasurable.
It still applies nothing.
